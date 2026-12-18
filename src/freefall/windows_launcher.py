"""Windows launcher for the independently built Freefall desktop client."""

from __future__ import annotations

import argparse
import asyncio
import errno
import json
import logging
import os
import re
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from .config import Config

DEFAULT_CODEX_MODEL = "gpt-6.1-terra"

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "build" / "windows-patched" / "freefall-windows.exe"
SPEECH = CLIENT.parent / "speech"
SPEECH_URL = "http://127.0.0.1:8178/v1"
PORT = 8767
CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PREFERENCES = Path.home() / ".freefall" / "windows-patched" / "settings.json"


@dataclass
class Settings:
    model: str = DEFAULT_CODEX_MODEL
    effort: str = "low"
    speech_url: str = SPEECH_URL
    speech_model: str = "whisper-local"

    def config(self, data_dir: Path | None = None) -> Config:
        from .audio.stt import loopback_url

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", self.model):
            raise ValueError("Enter the exact model ID returned by Codex model/list.")
        if self.effort not in {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}:
            raise ValueError("Select a supported reasoning effort.")
        if self.speech_model not in {"whisper-local", "whisper:small", "whisper:turbo"}:
            raise ValueError("Choose a local Whisper speech model.")
        cfg = Config(
            provider=f"chatgpt:{self.model}",
            codex_effort=self.effort,
            decider="local",
            stt=self.speech_model,
            stt_language="ko",
            data_dir=str(data_dir or PREFERENCES.parent),
            max_seconds=540.0,
        )
        cfg.base_urls["whisper-local"] = loopback_url(self.speech_url)
        return cfg

    @classmethod
    def read(cls, path: Path = PREFERENCES) -> Settings:
        try:
            settings = cls(**json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return cls()
        settings.config()
        return settings

    def save(self, path: Path = PREFERENCES) -> None:
        self.config()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = path.with_suffix(".new")
        temp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)


def base_env() -> dict[str, str]:
    keys = set().union(*Config().key_envs.values(), {"CODEX_API_KEY"})
    excluded = {key.upper() for key in keys} | {"FREEFALL_APP_HANDSHAKE", "FREEFALL_OWNER_TOKEN", "FREEFALL_SESSION_CONSENT"}
    env = {key: value for key, value in os.environ.items() if key.upper() not in excluded}
    env["PYTHONPATH"] = os.pathsep.join(map(str, (ROOT / "src", CLIENT.parent / "python")))
    env["PYTHONIOENCODING"] = "utf-8"
    return env


async def transcribe(settings: Settings, pcm: bytes, rate: int) -> str:
    from .audio.stt import make_stt
    from .audio.utterance import clean_transcript, heard_speech, is_stop

    if len(pcm) > rate * 2 * 60 or not heard_speech(pcm, rate):
        raise ValueError("Use a recording with speech, up to 60 seconds long.")
    cfg = settings.config()
    cli = SPEECH / "Release" / "whisper-cli.exe"
    model = SPEECH / "ggml-base.bin"
    if cfg.stt == "whisper-local" and settings.speech_url == SPEECH_URL and cli.is_file() and model.is_file():
        text = await transcribe_bundled(cli, model, pcm, rate)
    else:
        text = await make_stt(cfg.stt, cfg).transcribe(pcm, rate)
    text = clean_transcript(text)
    if not text or is_stop(text) or text.strip(" .!?") in {"그만", "정지", "중지", "멈춰"}:
        raise ValueError("No voice task was submitted.")
    return text


async def transcribe_bundled(cli: Path, model: Path, pcm: bytes, rate: int) -> str:
    from .audio.sources import resample
    from .audio.stt import pcm_to_wav

    # This Windows Whisper release uses narrow argv for paths. The model and
    # the temporary text output both use short, relative ASCII path names.
    wav = pcm_to_wav(resample(pcm, rate, 16000), 16000)
    with tempfile.TemporaryDirectory(dir=model.parent) as folder:
        output = Path(folder) / "transcript"
        child = await asyncio.create_subprocess_exec(
            str(cli),
            "-m",
            model.name,
            "-f",
            "-",
            "-l",
            "ko",
            "-otxt",
            "-of",
            str(output.relative_to(model.parent)),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=str(model.parent),
            creationflags=CREATION_FLAGS,
            env=base_env(),
        )
        try:
            async with asyncio.timeout(75):
                await child.communicate(wav)
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        if child.returncode:
            raise RuntimeError(f"The local Whisper process exited with code {child.returncode}.")
        return output.with_suffix(".txt").read_text(encoding="utf-8")


async def list_models(settings: Settings) -> dict[str, dict]:
    from .providers import chatgpt

    try:
        provider = chatgpt.create("", settings.config())
        client = await provider._client()
        return await client.models()
    finally:
        await chatgpt.close_all()


async def serve_managed(settings: Settings, port: int) -> None:
    from .providers import chatgpt
    from .server import OWNER_TOKEN_ENV, serve

    if len(os.environ.get(OWNER_TOKEN_ENV, "")) < 32:
        raise ValueError("The managed Brain needs a launcher token.")
    cfg = settings.config()
    # Keep the same token if the first bind fails before the launcher can connect.
    token = os.environ[OWNER_TOKEN_ENV]

    def ready(bound_port: int) -> None:
        print(f"FREEFALL_READY {bound_port}", flush=True)

    async def serve_on_port():
        try:
            await serve("127.0.0.1", port, cfg, ready=ready, control_channel=False)
        except OSError as exc:
            if exc.errno not in {errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", 10048)}:
                raise
            os.environ[OWNER_TOKEN_ENV] = token
            logging.info("Brain port %s is busy; requesting a free loopback port", port)
            await serve("127.0.0.1", 0, cfg, ready=ready, control_channel=False)

    serving = asyncio.create_task(serve_on_port())
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()

    def watch_stdin():
        def apply(updated):
            cfg.provider = updated.provider
            cfg.codex_effort = updated.codex_effort
            cfg.stt = updated.stt
            cfg.base_urls.update(updated.base_urls)
            print("FREEFALL_UPDATED", flush=True)

        for line in sys.stdin.buffer:
            data = json.loads(line)
            updated = Settings(**data["settings"]).config()
            loop.call_soon_threadsafe(apply, updated)
        try:
            loop.call_soon_threadsafe(stopped.set)
        except RuntimeError:
            pass

    threading.Thread(target=watch_stdin, daemon=True).start()
    stop = asyncio.create_task(stopped.wait())
    try:
        done, _ = await asyncio.wait({serving, stop}, return_when=asyncio.FIRST_COMPLETED)
        if serving in done:
            serving.result()
    finally:
        serving.cancel()
        stop.cancel()
        await asyncio.gather(serving, stop, return_exceptions=True)
        await chatgpt.close_all()


class Brain:
    """One local process per launcher. Only a fresh client proof crosses each session."""
    def __init__(self, settings, report, port=PORT):
        from .server import OWNER_TOKEN_ENV

        self.settings = settings
        self.token = secrets.token_hex(32)
        self.report = report
        self.lines = queue.Queue()
        self.port = None
        self.sessions = 0
        self.codex_threads = 0
        self.proc = subprocess.Popen(
            [str(Path(sys.executable).with_name("python.exe")), "-X", "utf8", "-B",
             "-m", "freefall.windows_launcher", "--serve", "--port", str(port),
             "--settings-json", json.dumps(asdict(settings))],
            env={**base_env(), OWNER_TOKEN_ENV: self.token}, cwd=ROOT,
            creationflags=CREATION_FLAGS, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", bufsize=1,
        )
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            line = line.rstrip()
            if "Codex thread requested_model=" in line:
                self.codex_threads += 1
            if line.startswith("FREEFALL_READY "):
                self.port = int(line.split()[1])
                self.report(f"Brain PID={self.proc.pid} · 127.0.0.1:{self.port}")
            elif line == "FREEFALL_UPDATED":
                self.lines.put(line)
            else:
                self.report(line)
        self.lines.put("종료")

    async def connect(self, settings, cancel):
        async with asyncio.timeout(20):
            while not self.port:
                if self.proc.poll() is not None:
                    raise RuntimeError("Brain 시작 실패")
                if cancel.is_set():
                    return
                await asyncio.sleep(0.05)
            if self.proc.poll() is not None:
                raise RuntimeError("Brain이 종료되었습니다. Launcher를 다시 실행하세요.")
            if settings != self.settings:
                update = dict(settings=asdict(settings))
                self.proc.stdin.write(json.dumps(update) + "\n")
                self.proc.stdin.flush()
                while self.lines.empty():
                    await asyncio.sleep(0.05)
                if self.lines.get_nowait() != "FREEFALL_UPDATED":
                    raise RuntimeError("Brain 설정 적용 실패")
                self.settings = settings

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(12)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def single_instance():
    import win32api
    import win32event

    # The handle keeps the mutex alive for the life of this launcher.
    handle = win32event.CreateMutex(None, False, "Local\\FreefallPatchedWindowsLauncher")
    if win32api.GetLastError() == 183:
        handle.Close()
        raise RuntimeError("The patched Freefall launcher is already open.")
    return handle


class Connection:
    """Pipe between the floating view and its single native protocol client."""

    def __init__(self, brain, settings, mode, target, notify):
        self.scope = mode, target, settings
        self.notify = notify
        self.proc = None
        self.closed = threading.Event()
        self.outgoing = queue.Queue()
        self.thread = threading.Thread(target=self.run, args=(brain,), daemon=True)
        self.thread.start()

    def run(self, brain):
        from .server import OWNER_APP_ROLE, OWNER_BRAIN_ROLE, owner_proof

        mode, target, settings = self.scope
        try:
            asyncio.run(brain.connect(settings, self.closed))
            if self.closed.is_set():
                return
            nonce = secrets.token_hex(24)
            proof = ":".join((nonce, owner_proof(brain.token, OWNER_APP_ROLE, nonce),
                              owner_proof(brain.token, OWNER_BRAIN_ROLE, nonce)))
            env = dict(base_env(), FREEFALL_APP_HANDSHAKE=proof, FREEFALL_FLOATING="1",
                       FREEFALL_LAUNCHER_PID=str(os.getpid()))
            env.pop("FREEFALL_AUTOPILOT", None)
            if mode == "Autopilot":
                if target:
                    raise ValueError("Autopilot은 전체 화면에서만 사용할 수 있습니다.")
                env["FREEFALL_AUTOPILOT"] = "1"
                mode = "drive"
            if mode == "drive":
                env["FREEFALL_SESSION_CONSENT"] = "drive"
                if not target:
                    env["FREEFALL_OFFICE_PY"] = str(Path(sys.executable).with_name("python.exe"))
            self.proc = subprocess.Popen(
                [str(CLIENT), "--brain", f"ws://127.0.0.1:{brain.port}/v1/session",
                 "--mode", mode, *(["--private", target] if target else [])],
                cwd=ROOT, env=env, creationflags=CREATION_FLAGS, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", bufsize=1)
            if mode == "drive":
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(self.proc.pid)
            threading.Thread(target=self.write, args=(brain,), daemon=True).start()
            detail = ""
            for line in self.proc.stdout:
                detail = line.strip()
                try:
                    item = json.loads(line)
                except ValueError:
                    item = dict(event="log", message=detail)
                if isinstance(item, dict):
                    self.notify(self, item)
            if not self.closed.is_set():
                raise RuntimeError("클라이언트 연결 종료 · " + detail)
        except Exception as exc:
            self.notify(self, dict(event="disconnect", message=str(exc)))
        finally:
            self.outgoing.put(None)

    def write(self, brain):
        try:
            with self.proc.stdin as stream:
                while (request := self.outgoing.get()) is not None:
                    # Apply the settings captured at Enter before forwarding this
                    # turn. The authenticated client and its session stay alive.
                    cfg = request.pop("_settings", None)
                    if cfg is not None and cfg != brain.settings:
                        try:
                            asyncio.run(brain.connect(cfg, self.closed))
                        except Exception as exc:
                            self.notify(self, dict(event="error", message=str(exc)))
                            continue
                        if self.closed.is_set():
                            return
                    stream.write(json.dumps(request, ensure_ascii=False) + "\n")
                    stream.flush()
        except OSError:
            return

    def stop(self):
        self.outgoing.put({"stop": True})
        if self.proc and self.proc.poll() is None:
            import win32gui
            import win32process
            def dismiss(h, _):
                if win32process.GetWindowThreadProcessId(h)[1] == self.proc.pid and win32gui.GetClassName(h) == "#32770":
                    win32gui.PostMessage(h, 0x10, 0, 0)
            win32gui.EnumWindows(dismiss, None)

    def close(self):
        self.closed.set()
        self.stop()
        self.outgoing.put(None)
        self.thread.join(4)
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait()


def desktop():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
    import ctypes
    from ctypes import wintypes
    import win32gui
    import win32process

    root = tk.Tk()
    root.title("Freefall for Windows")
    root.attributes("-topmost", True)
    # Leave application menus and toolbars clear. Anchor to the work area
    # so the taskbar remains accessible when the settings panel expands.
    import win32api
    bottom = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0)))["Work"][3]
    root.geometry(f"-12-{max(0, root.winfo_screenheight() - bottom) + 10}")
    root.resizable(False, False)
    settings = Settings.read()
    events = queue.Queue()
    connection = None
    cancelled = threading.Event()
    previous = 0
    voice_busy = False
    status = tk.StringVar(value="대기 중")
    answer = tk.StringVar()
    shortcut = tk.StringVar()
    mode = tk.StringVar(value="dry-run")
    target = tk.StringVar()
    model = tk.StringVar(value=settings.model)
    effort = tk.StringVar(value=settings.effort)
    speech = tk.StringVar(value=settings.speech_model)
    url = tk.StringVar(value=settings.speech_url)
    top = ttk.Frame(root, padding=(8,5))
    top.pack(fill="x")
    entry = ttk.Entry(top, width=43)
    entry.pack(side="left", fill="x", expand=True, padx=(0,5))
    line = ttk.Frame(root, padding=(10,0,10,4))
    line.pack(fill="x")
    indicator = ttk.Label(line, textvariable=mode)
    indicator.pack(side="left")
    ttk.Label(line, textvariable=status, width=38).pack(side="left", padx=10)
    ttk.Label(line, textvariable=shortcut).pack(side="right")
    ttk.Label(root, textvariable=answer, wraplength=490, justify="left").pack(anchor="w", padx=10)
    panel = ttk.Frame(root, padding=8)
    choices = {}
    model_box = ttk.Combobox(panel, textvariable=model, state="readonly")
    effort_box = ttk.Combobox(panel, textvariable=effort, state="readonly")
    for row,(name,widget) in enumerate([
        ("모델",model_box), ("추론 강도",effort_box),
        ("대상 앱 · 빈칸은 전체",ttk.Entry(panel,textvariable=target)),
        ("음성",ttk.Combobox(panel,textvariable=speech,values=["whisper-local","whisper:small","whisper:turbo"],state="readonly")),
        ("Whisper URL",ttk.Entry(panel,textvariable=url))]):
        ttk.Label(panel,text=name).grid(row=row,column=0,sticky="w")
        widget.grid(row=row,column=1,sticky="ew")
    panel.columnconfigure(1,weight=1)
    log = tk.Text(panel, height=12, width=62, wrap="word", state="disabled")
    log.grid(row=6,column=0,columnspan=3,sticky="ew",pady=5)
    def post(source, data):
        events.put((source, data))
    def emit(kind, **data):
        post(None,dict(event=kind,**data))
    brain = Brain(settings, lambda msg: emit("log", message=msg))
    def append(text):
        log.configure(state="normal")
        log.insert("end", text+"\n")
        log.see("end")
        log.configure(state="disabled")
    def toggle():
        if panel.winfo_manager():
            panel.pack_forget()
        else:
            panel.pack(fill="x")
            if not choices:
                models()
    def selected():
        if choices and model.get() not in choices:
            raise ValueError(f"사용할 수 없는 모델입니다. {model.get()}")
        if choices and effort.get() not in choices[model.get()]:
            raise ValueError("지원되는 추론 강도를 선택하세요.")
        cfg = Settings(model.get().strip(), effort.get(), url.get().strip(), speech.get())
        cfg.config()
        return cfg
    def disconnect(*changes):
        nonlocal connection
        if changes:  # Tk variable trace; widgets are already gone on shutdown.
            indicator.configure(textvariable=mode, foreground="")
        if connection:
            old, connection = connection, None
            old.close()
            status.set("설정 변경 · 다음 입력 시 재연결")
    def activate():
        nonlocal connection
        if mode.get() != "Autopilot" or connection is not None:
            return
        try:
            cfg = selected()
            if target.get().strip():
                raise ValueError("Autopilot을 사용하려면 설정에서 대상 앱을 비워 주세요.")
            if not messagebox.askyesno(
                "Freefall Autopilot",
                "이번 연결에서 전체 컴퓨터 제어와 주 화면 공유를 허용할까요?\n"
                "클릭, 드래그, 키 입력, 앱 실행, 문서 편집과 저장은 추가 확인 없이 실행됩니다.\n"
                "위험 작업 보호는 유지됩니다. 중지 버튼 또는 Esc 두 번으로 중단하세요.",
                default="no", parent=root,
            ):
                mode.set("dry-run")
                status.set("승인 거부 · 실행하지 않음")
                return
            if cfg != brain.settings:
                cfg.save()
            connection = Connection(brain, cfg, "Autopilot", "", post)
            status.set("자율주행 연결 중")
        except Exception as exc:
            mode.set("dry-run")
            answer.set(str(exc))
    def stop():
        cancelled.set()
        if connection:
            connection.stop()
        status.set("중단 요청")
    def submit(_=None):
        nonlocal connection
        text = entry.get().strip()
        if not text:
            return
        try:
            cfg = selected()
            app = target.get().strip()
            if mode.get() == "Autopilot" and connection is None:
                activate()
                if connection is None:
                    return
            if mode.get()=="background" and not app:
                raise ValueError("Background에는 대상 앱이 필요합니다.")
            if connection is None:
                if mode.get()=="drive" and not messagebox.askyesno(
                        "Freefall Drive",f"{app or '전체 화면'} 공유와 실제 입력을 이번 연결에서 허용할까요?\n중지 또는 Esc 두 번으로 중단합니다.",
                        default="no",parent=root):
                    status.set("승인 거부 · 실행하지 않음")
                    return
                if cfg != brain.settings:
                    cfg.save()
                connection = Connection(brain,cfg,mode.get(),app,post)
            if panel.winfo_manager():
                toggle()
            answer.set("")
            status.set("처리 중")
            append("› "+text)
            entry.delete(0,"end")
            root.update_idletasks()
            if mode.get() in ("drive", "Autopilot") and connection.proc:
                ctypes.windll.user32.AllowSetForegroundWindow(connection.proc.pid)
            if mode.get() in ("drive", "Autopilot") and previous and win32gui.IsWindow(previous):
                try:
                    win32gui.SetForegroundWindow(previous)
                except Exception:
                    status.set("이전 창 전환 미확인")
            request = {"text":text, "_settings":cfg}
            if (mode.get() in ("drive", "Autopilot") and not app and previous
                    and win32gui.IsWindow(previous) and win32gui.GetClassName(previous) == "PPTFrameClass"):
                request.update(hwnd=previous, pid=win32process.GetWindowThreadProcessId(previous)[1])
            connection.outgoing.put(request)
        except Exception as exc:
            answer.set(str(exc))
    def work(fn):
        def run():
            try:
                fn()
            except Exception as exc:
                emit("error",message=str(exc))
        threading.Thread(target=run,daemon=True).start()
    def voice(file=None):
        nonlocal voice_busy
        if voice_busy:
            return
        cfg = selected()
        voice_busy = True
        cancelled.clear()
        status.set("음성 인식" if file else "녹음 중 · 6초")
        def record():
            try:
                if file:
                    from .audio.sources import read_wav
                    pcm, rate = read_wav(file)
                else:
                    import sounddevice as sd
                    rate = 16000
                    chunks = []
                    with sd.RawInputStream(samplerate=rate,channels=1,dtype="int16") as stream:
                        for _ in range(60):
                            if cancelled.is_set():
                                return
                            chunks.append(bytes(stream.read(1600)[0]))
                    pcm = b"".join(chunks)
                text = asyncio.run(transcribe(cfg,pcm,rate))
                if not cancelled.is_set():
                    emit("transcript",text=text)
            finally:
                emit("voice_end")
        work(record)
    def wav():
        path = filedialog.askopenfilename(filetypes=[("PCM WAV","*.wav")])
        if path:
            voice(path)
    def models():
        work(lambda:emit("models",models=asyncio.run(list_models(settings))))
    def update_model(event=None):
        options = choices.get(model.get(), [])
        effort_box.configure(values=options)
        if effort.get() not in options:
            effort.set("")
        try:
            cfg = selected()
            if event is not None:
                cfg.save()
                append(f"다음 명령부터 {cfg.model} / {cfg.effort}")
        except Exception as exc:
            answer.set(str(exc))
    model_box.bind("<<ComboboxSelected>>", update_model)
    effort_box.bind("<<ComboboxSelected>>", update_model)
    for variable in (mode,target,speech,url):
        variable.trace_add("write",disconnect)
    selector = ttk.Combobox(top,textvariable=mode,values=("dry-run","drive","background","Autopilot"),width=11,state="readonly")
    selector.pack(side="left")
    selector.bind("<<ComboboxSelected>>", lambda _: activate())
    for label, fn in (("중지",stop),("마이크",voice),("설정·기록",toggle)):
        ttk.Button(top,text=label,width=8,command=fn).pack(side="left")
    ttk.Button(panel,text="모델 조회",command=models).grid(row=0,column=2)
    ttk.Button(panel,text="WAV 열기",command=wav).grid(row=5,column=0)
    entry.bind("<Return>",submit)
    entry.bind("<Escape>",lambda _:stop())
    def hotkeys():
        user = ctypes.windll.user32
        for mods,name in ((2,"Ctrl+Space"),(3,"Ctrl+Alt+Space")):
            if user.RegisterHotKey(None,1,mods|0x4000,32):
                emit("shortcut",text=name)
                msg = wintypes.MSG()
                while user.GetMessageW(ctypes.byref(msg),None,0,0)>0:
                    if msg.message == 0x312:
                        emit("focus")
                return
        emit("shortcut",text="단축키 충돌")
    threading.Thread(target=hotkeys,daemon=True).start()

    def render(data):
        nonlocal connection, voice_busy
        event = data["event"]
        if event=="ready":
            append("Session "+data["session"])
            if mode.get() == "Autopilot":
                indicator.configure(textvariable="", text="● 자율주행 활성", foreground="#b42318")
                if status.get() == "자율주행 연결 중":
                    status.set("대기 중")
        elif event=="task":
            t=data["task"]
            state=t.get("outcome") or t["state"]
            status.set({"active":"작업 중","done":"계획 완료" if mode.get()=="dry-run" else "작업 완료",
                        "asked":"답변을 입력하세요","stopped":"실행 실패 또는 거부",
                        "cancelled":"중단됨","unverified":"결과 미확인"}.get(state,state))
            if state=="done" and not answer.get() and t["notes"]:
                answer.set(t["notes"][-1][:250])
            append(f"#{t['task_id']} · {state}")
        elif event=="say":
            answer.set(data["text"][:300])
            append(data["text"])
        elif event=="label" and data["label"] not in ("Listening","Paused"):
            status.set(data["label"])
        elif event=="cancelled":
            status.set("중단됨")
        elif event in ("error","disconnect"):
            if event=="disconnect":
                connection=None
                if mode.get() == "Autopilot":
                    mode.set("dry-run")
            status.set("오류")
            if event == "disconnect" or not answer.get().startswith("자율주행 차단 · "):
                answer.set(data["message"][:250])
            append(data["message"])
        elif event=="command":
            if not data["ok"]:
                answer.set(data["error"])
            append(json.dumps(data,ensure_ascii=False)[:450])
        elif event=="log":
            append(data["message"])
        elif event=="shortcut":
            shortcut.set(data["text"])
        elif event=="focus":
            root.deiconify()
            root.lift()
            entry.focus_force()
        elif event=="transcript":
            entry.delete(0,"end")
            entry.insert(0,data["text"])
            status.set("확인 후 Enter")
        elif event=="voice_end":
            voice_busy=False
        elif event=="models":
            choices.clear()
            choices.update({k:[e["reasoningEffort"] for e in v.get("supportedReasoningEfforts") or []]
                            for k,v in data["models"].items() if not v.get("hidden")})
            model_box.configure(values=list(choices))
            if choices:
                update_model()
            else:
                answer.set("Codex에서 사용 가능한 모델을 찾지 못했습니다.")
    def poll():
        nonlocal previous
        h=win32gui.GetForegroundWindow()
        if h and win32gui.IsWindow(h):
            try:
                pid=win32process.GetWindowThreadProcessId(h)[1]
                if pid!=os.getpid() and not (connection and connection.proc and connection.proc.pid==pid):
                    previous=h
            except Exception:
                pass
        for _ in range(100):
            try:
                source,data=events.get_nowait()
            except queue.Empty:
                break
            if source is None or source is connection:
                render(data)
        root.after(60,poll)
    entry.focus_set()
    root.after(60,poll)
    try:
        root.mainloop()
    finally:
        cancelled.set()
        disconnect()
        brain.close()
    return 0




def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("This launcher runs on Windows.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--settings-json", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if args.serve:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
        asyncio.run(serve_managed(Settings(**json.loads(args.settings_json)), args.port))
        return 0
    try:
        guard = single_instance()
    except RuntimeError as exc:
        import win32api
        win32api.MessageBox(0, str(exc), "Freefall", 0x40)
        return 2
    try:
        return desktop()
    finally:
        guard.Close()


if __name__ == "__main__":
    raise SystemExit(main())
