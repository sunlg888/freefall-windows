import unittest
from freefall.windows_actions import intent


class WindowsCommands(unittest.TestCase):
    def test_direct(self):
        for text, result in [
            ("엑셀 열어줘", ("app", "엑셀")),
            ("메모장 실행해줘", ("app", "메모장")),
            ("다운로드 폴더 열어줘", ("path", "다운로드")),
            ("보고서 파일 찾아줘", ("search", "보고서")),
            ("아까 그 파일 열어", ("last", "아까 그 파일")),
            ("현재 창 최대화해줘", ("window", "최대화")),
        ]:
            self.assertEqual(intent(text), result)

    def test_launch_phrasing(self):
        for verb in ("켜줘", "켜봐", "열어줘", "열어봐", "실행해줘", "실행해봐"):
            self.assertEqual(intent("그림판 " + verb), ("app", "그림판"))
            self.assertEqual(intent("내 PC에 PEGASUS " + verb), ("app", "PEGASUS"))

    def test_complex(self):
        for text in ("A열 기준으로 정렬해", "엑셀 열고 A열 정렬해줘", "cmd /c whoami 실행"):
            self.assertIsNone(intent(text))

class RouterTests(unittest.TestCase):
    def test_plan(self):
        from freefall.windows_router import plan, Step
        self.assertEqual(plan("문서폴더에 들어가봐"), ([Step("open", "path", "문서")], ""))
        self.assertEqual(plan("그림판 켜서 졸라맨 그려줘"), ([Step("open", "app", "그림판")], "졸라맨 그려줘"))
        self.assertEqual(plan("이 폴더에 저산화 연소분위기 제출용 PDF 열어봐")[0][0].kind, "file")

    def test_search(self):
        import tempfile
        import threading
        from pathlib import Path
        from unittest.mock import patch
        from freefall.windows_router import Context, route

        with tempfile.TemporaryDirectory() as directory, patch("os.startfile", create=True) as opening:
            folder = Path(directory)
            ctx = Context(folder=directory)
            stop = threading.Event()
            for name in ("A_저산화-연소분위기 제출용.pdf", "B_저산화 연소분위기.pdf", "저산화 제출용.txt"):
                (folder / name).touch()
            self.assertFalse(route("이 폴더에서 오늘 수정한 저산화 PDF 열어봐", ctx, stop, print))
            self.assertEqual(len(ctx.choices), 2)
            selected = ctx.choices[1]
            opening.assert_not_called()
            route("2번", ctx, stop, print)
            opening.assert_called_once_with(selected)
            route("이 폴더에 저산화 연소분위기 제출용 PDF 열어봐", ctx, stop, print)
            self.assertEqual(Path(ctx.file).name, "A_저산화-연소분위기 제출용.pdf")
            opening.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                route("그 파일 열어봐", ctx, stop, print)
            stop.set()
            self.assertFalse(route("그 파일 열어봐", ctx, stop, print))

    def test_permissions(self):
        from types import SimpleNamespace
        from freefall.server.dispatch import WireSink
        session = SimpleNamespace(cfg=SimpleNamespace(windows_context=True), mode="drive", consent=True,
                                  local=False, owner=True, target_app=None, capture_mode="screen", platform="windows")
        sink = SimpleNamespace(s=session, scripted=False)
        self.assertTrue(WireSink.desktop_tools(sink))
        for key, value in (("consent", False), ("owner", False), ("mode", "dry-run"), ("target_app", "excel")):
            previous = getattr(session, key)
            setattr(session, key, value)
            self.assertFalse(WireSink.desktop_tools(sink))
            setattr(session, key, previous)
