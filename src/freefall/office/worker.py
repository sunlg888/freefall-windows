"""PowerPoint worker. One STA, one user submission, private pipes to the native client."""
import difflib
import hashlib
import json
import sys

import pythoncom
import win32gui
import win32process
from win32com.client import dynamic


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def units(text):
    return len(text.encode("utf-16-le")) // 2


def geometry(shape):
    return tuple(round(getattr(shape, k), 2) for k in ("Left", "Top", "Width", "Height", "Rotation"))


def window_id(hwnd):
    return win32process.GetWindowThreadProcessId(hwnd)[1]


def same_com(a, b):
    return a._oleobj_.QueryInterface(pythoncom.IID_IUnknown) == b._oleobj_.QueryInterface(pythoncom.IID_IUnknown)


class Slide:
    def __init__(self, hwnd, pid):
        self.hwnd, self.pid = hwnd, pid
        self.check_front()
        self.app = dynamic.Dispatch(pythoncom.GetActiveObject("PowerPoint.Application").QueryInterface(pythoncom.IID_IDispatch))
        self.window = self.app.ActiveWindow
        self.doc = self.app.ActivePresentation
        self.slide = self.window.View.Slide
        self.check()
        sel = self.window.Selection
        selected = None
        if sel.Type == 3 and sel.TextRange.Length:
            r = sel.TextRange
            selected = (sel.ShapeRange.Item(1).Id, r.Start, r.Start + r.Length)
        self.ranges = {}
        self.selection = selected
        self.edited = False
        self.expected = {}
        self.layouts = {}
        self.shapes = {}
        total = 0
        for i in range(1, self.slide.Shapes.Count + 1):
            shape = self.slide.Shapes.Item(i)
            if not shape.HasTextFrame or not shape.TextFrame.HasText:
                continue
            sid = shape.Id
            if selected and sid != selected[0]:
                continue
            full = shape.TextFrame.TextRange
            self.shapes[sid] = shape
            self.layouts[sid] = geometry(shape)
            self.expected[sid] = full.Text
            offset = 0
            for n, para in enumerate(full.Text.split("\r"), 1):
                start = full.Start + offset
                end = start + units(para)
                offset += units(para) + 1
                if selected:
                    start, end = max(start, selected[1]), min(end, selected[2])
                if end <= start:
                    continue
                text = full.Characters(start - full.Start + 1, end - start).Text
                if not text.strip():
                    continue
                total += len(text)
                require(total <= 8000 and len(self.ranges) < 80, "select a smaller text range")
                self.ranges[f"s{sid}p{n}"] = [sid, start - full.Start, text]
        if selected:
            require(self.ranges, "unsupported selection; select editable text")
        self.check()

    def check_front(self):
        require(win32gui.GetForegroundWindow() == self.hwnd and window_id(self.hwnd) == self.pid
                and win32gui.GetClassName(self.hwnd) == "PPTFrameClass", "PowerPoint window changed")

    def check(self):
        self.check_front()
        caption = self.window.Caption
        windows = []
        def collect(h, _):
            if win32gui.GetClassName(h) == "PPTFrameClass" and win32gui.IsWindowVisible(h):
                title = win32gui.GetWindowText(h)
                if title == caption or title.startswith(caption + " - "):
                    windows.append(h)
        win32gui.EnumWindows(collect, None)
        require(windows == [self.hwnd] and caption and self.window.Active
                and same_com(self.app.ActiveWindow, self.window)
                and same_com(self.app.ActivePresentation, self.doc)
                and same_com(self.window.View.Slide, self.slide), "PowerPoint target changed")

    def context(self):
        identity = hashlib.sha256(f"{self.pid}:{self.doc.FullName}".encode()).hexdigest()[:24]
        return dict(document=identity, window=self.hwnd, slide=self.slide.SlideID, selected=bool(self.selection),
                    paragraphs={key: value[2] for key, value in self.ranges.items()})

    def execute(self, data):
        from . import validate
        validate(data)
        self.check()
        require(not self.doc.ReadOnly and not self.doc.Final, "read-only or final presentation")
        if self.selection and not self.edited:
            sel = self.window.Selection
            require(sel.Type == 3 and sel.ShapeRange.Item(1).Id == self.selection[0]
                    and sel.TextRange.Start == self.selection[1]
                    and sel.TextRange.Start + sel.TextRange.Length == self.selection[2], "selection changed")
        op = data["op"]
        if op == "save":
            require(self.doc.Path and not self.doc.Path.lower().startswith(("http:", "https:")), "save needs existing local file")
            self.doc.Save()
            self.check()
            require(self.doc.Saved, "save not verified")
            return {"saved": True}
        key = data["id"]
        require(key in self.ranges, "office_retry: invalid paragraph id")
        sid, offset, text = self.ranges[key]
        shape = self.shapes[sid]
        full = shape.TextFrame.TextRange
        require(shape.Id == sid and full.Text == self.expected[sid] and geometry(shape) == self.layouts[sid],
                "text or layout changed")
        old = data["old"]
        require(text.count(old) == 1, "office_retry: quote a unique exact substring")
        pos = text.index(old)
        start = offset + units(text[:pos]) + 1
        r = full.Characters(start, units(old))
        require(r.Text == old, "range changed")
        self.check()
        self.app.StartNewUndoEntry()
        if op == "red":
            r.Font.Color.RGB = 255
            require(full.Characters(start, units(old)).Font.Color.RGB == 255
                    and full.Text == self.expected[sid], "color not verified")
        else:
            new = data["new"]
            # Work backwards so unchanged runs keep their fonts and paragraph marks.
            parts = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
            require(len(parts) <= 120, "office_retry: use a smaller change")
            before = self.expected[sid]
            prefix = before.encode("utf-16-le")[:(start-1)*2].decode("utf-16-le")
            expected = prefix + new + before[len(prefix)+len(old):]
            for tag, a, b, c, d in reversed(parts):
                if tag == "equal":
                    continue
                self.check_front()
                point = start + units(old[:a])
                live = shape.TextFrame.TextRange
                if a == b:
                    if a:
                        size = units(old[a-1])
                        live.Characters(point-size, size).InsertAfter(new[c:d])
                    else:
                        live.Characters(point, units(old[0])).InsertBefore(new[c:d])
                else:
                    live.Characters(point, units(old[a:b])).Text = new[c:d]
            require(shape.TextFrame.TextRange.Text == expected, "text not verified")
            self.expected[sid] = expected
            self.ranges[key][2] = text.replace(old, new, 1)
            for ref in self.ranges.values():
                if ref[0] == sid and ref[1] > offset:
                    ref[1] += units(new) - units(old)
        self.check()
        require(geometry(shape) == self.layouts[sid], "layout changed; inspect before continuing")
        self.edited = True
        return {"verified": op, "id": key, "text": self.ranges[key][2]}


def main():
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        slide = Slide(*map(int, sys.argv[1:]))
        print(json.dumps(slide.context()), flush=True)
        for line in sys.stdin:
            try:
                response = slide.execute(json.loads(line))
            except ValueError as exc:
                response = {"error": str(exc)}
            except Exception as exc:
                response = {"error": f"PowerPoint COM failed; verify document before retry ({type(exc).__name__})"}
            print(json.dumps(response), flush=True)
    except Exception as exc:
        print(json.dumps({"error": str(exc)[:200]}), flush=True)
    finally:
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    main()
