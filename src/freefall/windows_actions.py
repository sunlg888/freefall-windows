"""Literal Windows actions. No shell command evaluation."""
import os
import re
import subprocess
import time
from pathlib import Path

FOLDERS = {"다운로드": "Downloads", "바탕화면": "Desktop", "문서": "Documents",
           "사진": "Pictures", "동영상": "Videos", "음악": "Music", "홈": ""}
APPS = {"메모장": "notepad", "계산기": "calc", "탐색기": "explorer", "파일 탐색기": "explorer",
        "그림판": "mspaint", "엑셀": "excel", "워드": "winword", "파워포인트": "powerpnt",
        "크롬": "chrome", "엣지": "msedge", "카카오톡": "kakaotalk"}
DOCS = {".xlsx", ".docx", ".pptx", ".txt", ".pdf", ".csv", ".png", ".jpg", ".jpeg"}
WINDOW = {"최대화": 3, "최소화": 6, "복원": 9}


def intent(text):
    line = text.strip().rstrip(".!").strip()
    line = re.sub(r"^(?:내\s*)?(?:PC|컴퓨터|피씨|윈도우)(?:에서|에\s*있는|에)\s*", "", line, flags=re.I)
    suffix = r"\s*(?:해|시켜)?\s*(?:줘|주세요|봐|봐줘|보세요|해줘|해 주세요)?"
    m = re.fullmatch(r"(?:(?:현재|이|활성)\s*)?(?:창[을를]?\s*)?(최대화|최소화|복원)" + suffix, line)
    if m:
        return "window", m[1]
    m = re.fullmatch(r'(.+?)(?:을|를)?\s*(찾아|검색|열어|열기|실행|켜|띄워|들어가|이동|접속)' + suffix, line)
    if not m:
        return None
    name = m[1].strip().strip('"')
    if re.search(r"하고 |해서 |열고 |그리고 |[\r\n]", name):
        return None
    if m[2] in ("찾아", "검색"):
        return "search", name.removesuffix(" 파일").strip()
    if name in ("아까 그 파일", "그 파일", "아까 파일", "방금 찾은 파일"):
        return "last", name
    if m[2] in ("들어가", "이동", "접속"):
        return "path", re.sub(r"(?:으로|로|에)$", "", name).strip().removesuffix("폴더").strip()
    folder = name.removesuffix("폴더").strip()
    if folder in FOLDERS or name.endswith("폴더") or re.match(r"^[A-Za-z]:[\\/]", name):
        return "path", folder
    if Path(name).suffix.lower() in DOCS:
        return "file", name
    if re.fullmatch(r"[\w .()+-]{1,80}", name):
        return "app", name
    return None


def folders():
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    result = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        for label, default in FOLDERS.items():
            reg = {"Downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "Documents": "Personal",
                   "Pictures": "My Pictures", "Music": "My Music", "Videos": "My Video"}.get(default, default)
            try:
                result[label] = Path(os.path.expandvars(winreg.QueryValueEx(k, reg)[0]))
            except OSError:
                result[label] = Path.home() / default
    return result


def app_path(name):
    import winreg
    stem = APPS.get(name, name.casefold().removesuffix(".exe"))
    if not re.fullmatch(r"[\w .()+-]+", stem) or stem in (".", ".."):
        return None
    exe = stem + ".exe"
    system = Path(os.environ["SystemRoot"])
    path = (system if stem == "explorer" else system / "System32") / exe
    if path.is_file():
        return path
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, "Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe) as k:
                path = Path(os.path.expandvars(winreg.QueryValueEx(k, "")[0].strip('"')))
                if path.is_absolute() and path.name.casefold() == exe and path.is_file():
                    return path
        except OSError:
            continue
    return None


def find(name, cancel, exact=False):
    if not name or any(c in name for c in "\\/:"):
        raise ValueError("검색할 파일 이름을 입력하세요.")
    hits = []
    roots = folders()
    for root in dict.fromkeys(p for k, p in roots.items() if k != "홈"):
        for base, dirs, files in os.walk(root):
            if cancel.is_set():
                return []
            dirs[:] = [d for d in dirs if not os.path.isjunction(os.path.join(base, d))]
            for file in files:
                if (file.casefold() == name.casefold() if exact else name.casefold() in file.casefold()):
                    hits.append(Path(base) / file)
                    if len(hits) >= 20:
                        return hits
    return hits


def installed(name, cancel):
    import pythoncom
    import winreg
    from win32com.client import Dispatch
    from win32com.shell import shell, shellcon

    stem = APPS.get(name, name.casefold().removesuffix(".exe"))
    labels = {name.casefold(), stem}
    path = app_path(name)
    if path:
        return path, {stem}
    candidates = set()
    uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view) as root:
                    for i in range(winreg.QueryInfoKey(root)[0]):
                        if cancel.is_set():
                            return None, set()
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                                if winreg.QueryValueEx(key, "DisplayName")[0].casefold() in labels:
                                    folder = winreg.QueryValueEx(key, "InstallLocation")[0]
                                    exe = Path(folder) / (stem + ".exe")
                                    if exe.is_absolute() and exe.is_file():
                                        candidates.add(exe)
                        except OSError:
                            continue
            except OSError:
                continue
    def resolve_links():
        ws = Dispatch("WScript.Shell")
        for key in ("PROGRAMS", "COMMON_PROGRAMS", "DESKTOPDIRECTORY", "COMMON_DESKTOPDIRECTORY"):
            base = Path(shell.SHGetFolderPath(0, getattr(shellcon, "CSIDL_" + key), 0, 0))
            for link in base.glob("**/*.lnk" if "PROGRAMS" in key else "*.lnk"):
                if cancel.is_set():
                    return None, set()
                if link.stem.casefold() not in labels:
                    continue
                shortcut = ws.CreateShortcut(str(link))
                exe = Path(shortcut.TargetPath)
                if exe.is_relative_to(Path(os.environ["SystemRoot"]) / "Installer"):
                    exe = Path(shortcut.WorkingDirectory) / (stem + ".exe")
                if exe.is_absolute() and exe.suffix.lower() == ".exe" and exe.is_file():
                    candidates.add(exe)
        if len(candidates) > 1:
            raise ValueError("같은 이름의 프로그램이 여러 개입니다. 실행 파일 이름을 지정하세요.")
        if candidates:
            exe = candidates.pop()
            return exe, {exe.stem.casefold()}
        apps = Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        matches = [item.Path for item in apps.Items() if item.Name.casefold() in labels] if apps else []
        if len(matches) == 1:
            return "shell:AppsFolder\\" + matches[0], labels
        return None, set()

    pythoncom.CoInitialize()
    try:
        return resolve_links()
    finally:
        pythoncom.CoUninitialize()


def snapshot(stems):
    import win32ts
    import win32gui
    import win32process
    import win32api
    session = win32ts.ProcessIdToSessionId(win32api.GetCurrentProcessId())
    pids = {pid for sid, pid, exe, _ in win32ts.WTSEnumerateProcesses(None, 1, 0)
            if sid == session and exe.casefold().removesuffix(".exe") in stems}
    windows = set()

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if pid in pids:
                windows.add((pid, hwnd))

    win32gui.EnumWindows(collect, None)
    return pids, windows, win32gui.GetForegroundWindow()


def activate_window(pid, hwnd):
    import win32gui
    import win32process
    if win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
        return False
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, 9)
    if win32gui.GetForegroundWindow() != hwnd:
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
    return win32gui.GetForegroundWindow() == hwnd


def launch_app(name, cancel, report):
    target, stems = installed(name, cancel)
    if cancel.is_set():
        return "중단", None
    if not target:
        return f"{name} 실행 실패 · 일치하는 프로그램을 찾지 못했습니다.", None
    if "calc" in stems:
        stems.add("calculatorapp")
    before, old, front = snapshot(stems)
    if isinstance(target, Path):
        proc = subprocess.Popen([str(target)], cwd=target.parent)
        report(f"Windows 실행 요청 · {target} · 요청 PID={proc.pid}")
    else:
        os.startfile(target)
        report(f"Windows 실행 요청 · {target}")
    end = time.monotonic() + 12
    candidate = None
    stable_since = 0.0
    while not cancel.wait(0.2):
        pids, windows, current = snapshot(stems)
        new = windows - old
        active = {pair for pair in windows if pair[1] == current and current != front}
        match = next(iter(new or active), None)
        if candidate != match:
            stable_since = time.monotonic()
        if match and time.monotonic() - stable_since >= (1.6 if "excel" in stems else 0.6):
            pid, hwnd = match
            if not cancel.is_set() and not activate_window(pid, hwnd):
                report("창 생성 확인 · Windows가 전면 전환을 허용하지 않았습니다.")
            kind = "새 창" if match in new else "기존 창 활성화"
            process = "새 프로세스" if pid not in before else "기존 프로세스"
            return f"{name} · {kind} 확인 · {process} PID={pid} HWND={hwnd}", None
        candidate = match
        if time.monotonic() >= end:
            if windows:
                return f"{name} · 기존 창 있음 · 새 창 또는 활성화 미확인", None
            if pids:
                return f"{name} · 프로세스만 확인 PID={sorted(pids)} · 창 미확인", None
            return f"{name} 실행 실패 · 프로세스와 창 미확인", None
    return "중단", None


def direct(task, hwnd, last, cancel, report=lambda line: None):
    import win32gui
    kind, name = task
    if cancel.is_set():
        return "중단", None
    if kind == "window":
        if not hwnd or not win32gui.IsWindow(hwnd):
            raise ValueError("먼저 조작할 창을 선택하세요.")
        import ctypes
        from ctypes import wintypes
        if not ctypes.windll.user32.ShowWindowAsync(wintypes.HWND(hwnd), WINDOW[name]):
            raise OSError("창 상태 변경 실패")
        return name + " 요청 · " + win32gui.GetWindowText(hwnd), None
    if kind == "app":
        return launch_app(name, cancel, report)
    if kind in ("search", "file"):
        hits = find(name, cancel, kind == "file")
        if kind == "search" or len(hits) != 1:
            return ("\n".join(map(str, hits)) or "일치하는 파일 없음"), hits[0] if len(hits) == 1 else False
        path = hits[0]
    elif kind == "last":
        if not last:
            raise ValueError("파일을 특정할 수 없습니다. 이름이나 전체 경로를 지정하세요.")
        path = last
    else:
        path = folders().get(name, Path(name))
    if not path.is_absolute() or not path.exists():
        raise ValueError("폴더 또는 파일의 전체 경로를 확인하세요.")
    folder = path.is_dir()
    if not folder and path.suffix.lower() not in DOCS:
        raise ValueError("자동으로 열 수 없는 파일 형식입니다.")
    if not cancel.is_set():
        os.startfile(str(path))
    return "열기 요청 · " + str(path), None if folder else path
