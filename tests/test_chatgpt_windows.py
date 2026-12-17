"""Windows tests with real NTFS ACLs and app-server stdio, without a model or login."""

import asyncio
import json
import os
import shutil
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from freefall.providers import chatgpt
from freefall.providers.base import Message, ProviderError
from freefall.types import Frame

if sys.platform != "win32":
    pytest.skip("requires Windows ACLs and subprocess transport", allow_module_level=True)

import _winapi

from freefall.providers import _windows_executable as windows

STUB = Path(__file__).with_name("codex_stub.py")
SE = windows.security


def descriptor(sddl):
    return SE.ConvertStringSecurityDescriptorToSecurityDescriptor(sddl, SE.SDDL_REVISION_1)


@pytest.mark.parametrize(
    "sddl,reject",
    [
        ("D:NO_ACCESS_CONTROL", True),
        ("D:(A;;GRGX;;;WD)", False),
        ("D:(A;;GW;;;WD)", True),
        ("D:(D;;GW;;;WD)(A;;GW;;;WD)", True),
        ("D:(A;OICIIO;GA;;;WD)", False),
        ("D:(A;;GW;;;BA)", False),
        ("D:(XA;;GRGX;;;BU;(Exists WIN://SYSAPPID))", False),
        ("D:(XA;;GW;;;BU;(Exists WIN://SYSAPPID))", True),
    ],
)
def test_dacl_write_grants(sddl, reject):
    assert windows._grants_write(descriptor(sddl), windows._trusted_sids(), windows._REPLACE) is reject


def test_refuses_substituted_drive(monkeypatch):
    monkeypatch.setattr(windows.win32file, "QueryDosDevice", lambda drive: "\\??\\C:\\untrusted\\subdir\0\0")
    assert chatgpt.trusted_executable(sys.executable) is None


def test_find_native_codex_through_trusted_junction(tmp_path, monkeypatch):
    native = tmp_path / "버전 1" / "codex.exe"
    native.parent.mkdir()
    shutil.copyfile(sys.executable, native)
    bin_dir = tmp_path / "bin"
    _winapi.CreateJunction(str(native.parent), str(bin_dir))
    wrapper_dir = tmp_path / "wrapper"
    wrapper_dir.mkdir()
    (wrapper_dir / "codex.cmd").write_text("@echo unsafe", encoding="utf-8")
    (wrapper_dir / "codex.exe").write_text("not a native executable", encoding="utf-8")
    monkeypatch.chdir(native.parent)
    assert chatgpt.find_codex(env={"PATH": f".;{wrapper_dir};{str(native.parent).upper()}"}, home=tmp_path) is None
    assert chatgpt.find_codex(env={"PATH": str(bin_dir)}, home=tmp_path) is None
    monkeypatch.chdir(tmp_path)
    assert chatgpt.find_codex(env={"PATH": f"{wrapper_dir};{bin_dir}"}, home=tmp_path) == str(native)
    assert chatgpt.find_codex(env={"FREEFALL_CODEX_BIN": str(bin_dir / "codex.exe")}) == str(native)
    assert chatgpt.find_codex(env={"FREEFALL_CODEX_BIN": str(wrapper_dir / "codex.cmd"), "PATH": str(bin_dir)}) is None
    assert chatgpt.trusted_executable(str(native) + ":stream.exe") is None


@pytest.mark.parametrize("entry,access", [("exe", "FW"), ("parent", "0x2"), ("ancestor", "0x40"), ("junction", "0x2")])
def test_refuses_executable_replaceable_via_ntfs(tmp_path, entry, access):
    ancestor = tmp_path / "ancestor"
    native = ancestor / "bin" / "codex.exe"
    native.parent.mkdir(parents=True)
    shutil.copyfile(sys.executable, native)
    junction = tmp_path / "junction"
    _winapi.CreateJunction(str(native.parent), str(junction))
    alias = junction / "codex.exe"
    assert chatgpt.trusted_executable(alias) == str(native)
    insecure = {"exe": native, "parent": native.parent, "ancestor": ancestor, "junction": junction}[entry]
    # Apply the grant to this throwaway object only, with OPEN_REPARSE_POINT
    # so this also exercises an unsafe junction that points at a safe target.
    handle = windows.win32file.CreateFile(
        str(insecure),
        windows.rights.READ_CONTROL | windows.rights.WRITE_DAC,
        7,
        None,
        windows.win32con.OPEN_EXISTING,
        windows.win32file.FILE_FLAG_OPEN_REPARSE_POINT | windows.win32con.FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    flags = SE.DACL_SECURITY_INFORMATION
    old = SE.GetSecurityInfo(handle, SE.SE_FILE_OBJECT, flags).GetSecurityDescriptorDacl()
    try:
        grant = descriptor(f"D:P(A;;FA;;;OW)(A;;{access};;;WD)").GetSecurityDescriptorDacl()
        SE.SetSecurityInfo(
            handle, SE.SE_FILE_OBJECT, flags | SE.PROTECTED_DACL_SECURITY_INFORMATION, None, None, grant, None
        )
        assert chatgpt.trusted_executable(alias) is None
    finally:
        SE.SetSecurityInfo(
            handle, SE.SE_FILE_OBJECT, flags | SE.UNPROTECTED_DACL_SECURITY_INFORMATION, None, None, old, None
        )
        handle.Close()


def test_windows_app_server_round_trip(tmp_path):
    workdir = tmp_path / "한글 작업 폴더"
    workdir.mkdir()
    log = workdir / "호출 기록.jsonl"
    child_env = chatgpt.child_env(sys.executable, {**os.environ, "openai_api_key": "unused-test-key"})
    assert not any(k.upper().endswith("API_KEY") for k in child_env)
    assert Path(child_env["SYSTEMROOT"]).is_dir()
    child_env.update(CODEX_STUB_LOG=str(log), CODEX_STUB_LINES=json.dumps([['done "확인했습니다"']]))
    image = BytesIO()
    Image.new("RGB", (16, 16), "red").save(image, "JPEG")
    frame = Frame(image.getvalue(), 16, 16, 0)
    transports = []

    def factory(argv, cwd):
        transport = chatgpt.ProcessTransport([sys.executable, "-X", "utf8", str(STUB), *argv[1:]], cwd, child_env)
        transports.append(transport)
        return transport

    argv = chatgpt.launch_argv(sys.executable, run=lambda args: chatgpt._run([sys.executable, str(STUB), *args[1:]]))
    provider = chatgpt.ChatGPTProvider(argv=argv, workdir=str(workdir), transport_factory=factory)

    async def run():
        try:
            return "".join(
                [str(line) async for line in provider.stream([Message("user", "무슨 색인가요?")], images=[frame])]
            )
        finally:
            await chatgpt.close_all()

    assert asyncio.run(run()) == 'done "확인했습니다"\n'
    argv_log, *events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert Path(argv_log["cwd"]) == workdir
    assert "OPENAI_API_KEY" not in argv_log["env"]
    assert any(event["in"].get("method") == "mcpServerStatus/list" for event in events)
    turn = next(event["in"]["params"] for event in events if event["in"].get("method") == "turn/start")
    assert turn["input"][0] == {"type": "image", "url": frame.data_url()}
    assert turn["input"][1]["text"] == "무슨 색인가요?"
    assert len(transports) == 1 and transports[0].proc.returncode == 0


def test_windows_refuses_api_key_account(monkeypatch):
    async def shared(*args):
        return type("Client", (), {"account": {"type": "apiKey"}})()

    monkeypatch.setattr(chatgpt, "shared_client", shared)
    with pytest.raises(ProviderError, match="not signed in with ChatGPT"):
        asyncio.run(chatgpt.ChatGPTProvider(argv=["unused"]).warm())
