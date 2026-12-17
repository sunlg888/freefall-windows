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
    guard = single_instance()
    try:
        return desktop()
    finally:
        guard.Close()


if __name__ == "__main__":
    raise SystemExit(main())
