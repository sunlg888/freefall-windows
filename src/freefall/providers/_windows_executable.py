"""Trust checks for a local Windows executable and its directory chain."""

from __future__ import annotations

import re
import stat
import struct
from pathlib import Path

import ntsecuritycon as rights
import pywintypes
import win32api
import win32con
import win32file
import win32security as security

# Well-known SIDs, independent of the system language. Local/Network Service
# are OS service identities and receive access on stock WindowsApps installs.
_SYSTEM_OWNERS = {
    "S-1-5-18",  # Local System
    "S-1-5-19",  # Local Service
    "S-1-5-20",  # Network Service
    "S-1-5-32-544",  # Builtin Administrators
    "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464",  # TrustedInstaller
}
_REPLACE = (
    rights.DELETE
    | rights.WRITE_DAC
    | rights.WRITE_OWNER
    | rights.FILE_WRITE_ATTRIBUTES
    | rights.GENERIC_ALL
    | rights.GENERIC_WRITE
    | rights.MAXIMUM_ALLOWED
)
# User extended attributes do not change file contents or kernel EAs. Windows
# gives all app packages FILE_WRITE_EA through the WindowsApps KEY_READ ACE.
_WRITE_DATA = rights.FILE_WRITE_DATA | rights.FILE_APPEND_DATA

# Standard/object/callback/callback-object ACEs. pywin32's GetAce cannot
# decode callback ACEs, which are present on Microsoft Store packages.
_ALLOW = {0, 5, 9, 11}
_DENY = {1, 6, 10, 12}
_OBJECT_ALLOW = {5, 11}
_OWNER_RIGHTS = "S-1-3-4"  # this SID only applies to the object's already verified owner


def _grants_write(descriptor, trusted: set[str], mask: int) -> bool:
    """Reject any effective write grant to an untrusted SID, even with a deny.

    Windows validates this self-relative descriptor. Read the DACL's ACE
    headers to inspect known grants without evaluating callback conditions.
    """
    acl = descriptor.GetSecurityDescriptorDacl()
    if acl is None or not acl.IsValid():
        return True  # a NULL DACL grants everyone full access
    data = bytes(descriptor)
    offset = struct.unpack_from("<I", data, 16)[0] + 8  # DACL offset and ACL header
    for _ in range(acl.GetAceCount()):
        kind, flags, size, access = struct.unpack_from("<BBHI", data, offset)
        end = offset + size
        if size < 8 or end > len(data):
            return True
        start = offset + 8  # ACE header and access mask
        offset = end
        if flags & security.INHERIT_ONLY_ACE or kind in _DENY:
            continue
        if kind not in _ALLOW:
            return True
        if access & mask:
            if kind in _OBJECT_ALLOW:
                # Flags indicate an optional 16-byte GUID for each object type.
                object_flags = struct.unpack_from("<I", data, start)[0]
                if object_flags & ~3:
                    return True
                start += 4 + 16 * object_flags.bit_count()
            if start + 8 > end:
                return True
            sid_end = start + 8 + 4 * data[start + 1]
            if sid_end > end or security.ConvertSidToStringSid(security.SID(data[start:sid_end])) not in trusted:
                return True
    return False


def _trusted_sids() -> set[str]:
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        user, _ = security.GetTokenInformation(token, security.TokenUser)
    finally:
        token.Close()
    return _SYSTEM_OWNERS | {security.ConvertSidToStringSid(user)}


def _descriptor(path: Path, *, junction: bool):
    flags = security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION
    if not junction:
        return security.GetNamedSecurityInfo(str(path), security.SE_FILE_OBJECT, flags)
    # Read the junction's own owner and DACL. The target is checked separately.
    handle = win32file.CreateFile(
        str(path),
        rights.READ_CONTROL,
        win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
        None,
        win32con.OPEN_EXISTING,
        win32file.FILE_FLAG_OPEN_REPARSE_POINT | win32con.FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    try:
        return security.GetSecurityInfo(handle, security.SE_FILE_OBJECT, flags)
    finally:
        handle.Close()


def _trusted_path(path: Path, *, executable: bool, junctions: int = 0) -> Path | None:
    # UNC/device paths, alternate data streams and ambiguous Win32 aliases
    # must not be interpreted differently by the ACL and process APIs.
    if not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive):
        return None
    if any(":" in part or part.endswith((".", " ")) or Path(part).is_reserved() for part in path.parts[1:]):
        return None
    try:
        # SUBST can report DRIVE_FIXED while hiding untrusted ancestors.
        device = win32file.QueryDosDevice(path.drive).split("\0", 1)[0]
        if not re.fullmatch(r"\\Device\\HarddiskVolume\d+", device, re.IGNORECASE):
            return None
        if win32file.GetDriveType(path.anchor) != win32con.DRIVE_FIXED:
            return None
        if not win32api.GetVolumeInformation(path.anchor)[3] & win32con.FILE_PERSISTENT_ACLS:
            return None
        trusted = _trusted_sids()
        # Inspect the ancestors from the root down before following a junction.
        for entry in (*reversed(path.parents), path):
            st = entry.lstat()
            is_file = executable and entry == path
            junction = bool(st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if junction and (not executable or is_file or st.st_reparse_tag != stat.IO_REPARSE_TAG_MOUNT_POINT):
                return None
            if not (stat.S_ISREG if is_file else stat.S_ISDIR)(st.st_mode):
                return None
            access = _REPLACE
            if not is_file:
                access |= rights.FILE_DELETE_CHILD  # can remove/rename a protected child
            if junction or entry == path or (executable and entry == path.parent):
                access |= _WRITE_DATA  # can replace contents or plant a neighbouring DLL
            descriptor = _descriptor(entry, junction=junction)
            if security.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner()) not in trusted:
                return None
            if _grants_write(descriptor, trusted | {_OWNER_RIGHTS}, access):
                return None
            if junction:
                if junctions >= 8:
                    return None
                target = Path(entry.readlink().as_posix().removeprefix("//?/"))
                return _trusted_path(target / path.relative_to(entry), executable=True, junctions=junctions + 1)
        # GetBinaryTypeW distinguishes native Win32/Win64 images from wrappers,
        # DOS executables and files that merely have an .exe suffix.
        if not executable or win32file.GetBinaryType(str(path)) in (0, 6):
            return path
    except (OSError, pywintypes.error, ValueError, TypeError, struct.error):
        pass
    return None


def trusted_directory(path: Path) -> bool:
    return _trusted_path(path, executable=False) is not None


def trusted_executable(path: Path) -> str | None:
    real = _trusted_path(path, executable=True) if path.suffix.lower() == ".exe" else None
    return str(real) if real is not None else None
