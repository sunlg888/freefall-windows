"""Windows filename queries. Use only local paths and validate every index hit."""
import os
import re
import subprocess
import time
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .windows_actions import DOCS, folders


def normalize(value):
    return re.sub(r"[\W_]+", "", value.casefold())


ALIASES = {"엑셀": ("xlsx", "xls"), "워드": ("docx", "doc"), "파워포인트": ("pptx", "ppt"),
           "사진": ("jpg", "jpeg", "png"), "피디에프": ("pdf",)}
ALIASES.update({x[1:]: (x[1:],) for x in DOCS})
EXT = re.compile(r"(?:^|[\s.])(" + "|".join(ALIASES) + r")(?=\s|$)", re.I)
MODIFIED = re.compile(r"오늘|어제|그제|그저께|이번\s*주|지난\s*주|이번\s*달|지난\s*달|최근\s*\d+\s*일")
FILLER = re.compile(r"(?:^|\s)(?:최근에?|가장|최신|마지막으로|수정한|수정된|저장한|작성한|만든|작성된|관련된?|이름에|들어간|포함된|포함한|파일|문서|폴더|중에|중)(?=\s|$)")


@dataclass
class Query:
    words: list[str]
    extensions: tuple
    dates: tuple
    newest: bool

    @classmethod
    def parse(cls, name, directory=False):
        ext = None if directory else EXT.search(name)
        if ext:
            name = name[:ext.start()] + " " + name[ext.end():]
        date = MODIFIED.search(name)
        dates = ()
        if date:
            tag = date[0].replace(" ", "")
            today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            day = timedelta(days=1)
            if "주" in tag:
                start = today - (today.weekday() + (7 if "지난" in tag else 0)) * day
                end = start + 7 * day
            elif "달" in tag:
                start = today.replace(day=1)
                if "지난" in tag:
                    start = (start - day).replace(day=1)
                end = (start + 32 * day).replace(day=1)
            elif tag.startswith("최근"):
                end = today + day
                start = end - min(36500, int(re.search(r"\d+", tag)[0])) * day
            else:
                start = today - {"오늘": 0, "어제": 1, "그제": 2, "그저께": 2}[tag] * day
                end = start + day
            dates = start.timestamp(), end.timestamp()
            name = name[:date.start()] + " " + name[date.end():]
        newest = bool(re.search(r"최신|가장\s*최근|마지막으로", name))
        words = [normalize(w) for w in FILLER.sub(" ", name).split() if normalize(w)]
        return cls(words, ALIASES[ext[1].lower()] if ext else (), dates, newest)

    def score(self, path, directory):
        if self.extensions and path.suffix.lower()[1:] not in self.extensions:
            return None
        base = normalize(path.name if directory else path.stem)
        if not all(w in base for w in self.words):
            return None
        try:
            stamp = path.stat().st_mtime
            if path.is_dir() != directory or path.is_symlink() or os.path.isjunction(path):
                return None
        except OSError:
            return None
        if self.dates and not self.dates[0] <= stamp < self.dates[1]:
            return None
        return int(base == "".join(self.words)), stamp


def everything_cli():
    winget = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Packages"
    paths = [Path(os.environ["ProgramFiles"]) / "Everything" / "es.exe",
             *winget.glob("voidtools.Everything.Cli_Microsoft.Winget.Source_*/es.exe")]
    return next((p for p in paths if p.is_file()), None)


def everything(es, keys):
    # The console code page can lose Korean and other Unicode filenames.
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "results.txt"
        subprocess.run([str(es), "-n", "200", "-utf8-bom", "-export-txt", str(output), *keys],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4,
                       creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        return [Path(line) for line in output.read_text(encoding="utf-8-sig").splitlines()]


def indexed(query, cancel):
    """Index providers are optional. Filtering and ranking always run locally."""
    keys = [w for w in query.words if w.isalnum()]
    if not keys:
        return
    es = everything_cli()
    if es and not cancel.is_set():
        try:
            results = everything(es, keys)
            if results:
                yield from results
                return
        except (UnicodeError, OSError, subprocess.SubprocessError):
            pass
    import pythoncom
    from win32com.client import Dispatch

    def read():
        conn = Dispatch("ADODB.Connection")
        conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        try:
            cond = " AND ".join(f"System.FileName LIKE '%{key}%'" for key in keys)
            rows, _ = conn.Execute("SELECT TOP 200 System.ItemPathDisplay FROM SYSTEMINDEX WHERE " + cond)
            result = []
            while not rows.EOF and not cancel.is_set():
                value = rows.Fields.Item(0).Value
                if value:
                    result.append(Path(value))
                rows.MoveNext()
            return result
        finally:
            conn.Close()

    pythoncom.CoInitialize()
    try:
        try:
            paths = read()
        except (pythoncom.com_error, AttributeError):
            paths = []
    finally:
        pythoncom.CoUninitialize()
    yield from paths


def search(name, directory, current, scoped, cancel, *, local_only=False, exact=False):
    q = Query.parse(name, directory)
    if not (q.words or q.extensions or q.dates or q.newest):
        return []
    hits = {}

    def add(path):
        if path.is_absolute() and not str(path).startswith("\\\\"):
            score = q.score(path, directory)
            if score and (not exact or score[0]):
                hits[path] = score

    if current and current.is_dir():
        for path in current.iterdir():
            if cancel.is_set():
                return []
            add(path)
    if not hits and not local_only:
        if not scoped:
            for path in indexed(q, cancel):
                if cancel.is_set():
                    return []
                add(path)
        roots = [current] if scoped else [v for k, v in folders().items() if k != "홈"]
        if current and not scoped:
            roots.insert(0, current)
        if hits:
            roots = []
        deadline = time.monotonic() + 5
        for root in dict.fromkeys(roots):
            if not root or not root.is_dir() or root == Path(root.anchor):
                continue
            for base, dirs, files in os.walk(root):
                if cancel.is_set():
                    return []
                if time.monotonic() >= deadline or len(hits) >= 200:
                    break
                dirs[:] = [d for d in dirs if not d.startswith(".") and not os.path.isjunction(os.path.join(base, d))]
                for entry in dirs if directory else files:
                    if all(w in normalize(entry) for w in q.words):
                        add(Path(base) / entry)
    ranked = sorted(sorted(hits), key=lambda p: hits[p][1] if q.newest else hits[p], reverse=True)
    if ranked and q.newest:
        ranked = [p for p in ranked if hits[p][1] == hits[ranked[0]][1]]
    elif ranked and hits[ranked[0]][0]:
        ranked = [p for p in ranked if hits[p][0]]
    return ranked[:20]
