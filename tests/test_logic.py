"""Pure-logic tests (no desktop needed): python3 -m unittest discover tests"""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backend as B
import ocr
import web


class Keys(unittest.TestCase):
    def test_split(self):
        self.assertEqual(B.split_combo("ctrl+shift+T"), ["ctrl", "shift", "t"])
        self.assertEqual(B.split_combo("Control+L"), ["ctrl", "l"])
        self.assertEqual(B.split_combo("ctrl++"), ["ctrl", "+"])
        self.assertEqual(B.split_combo("+"), ["+"])
        self.assertEqual(B.split_combo("Return"), ["enter"])
        self.assertEqual(B.split_combo("XF86AudioMute"), ["XF86AudioMute"])

    def test_xdotool(self):
        self.assertEqual(B.xdo_combo(B.split_combo("ctrl+l")), "ctrl+l")
        self.assertEqual(B.xdo_combo(B.split_combo("alt+F4")), "alt+F4")
        self.assertEqual(B.xdo_combo(B.split_combo("enter")), "Return")
        self.assertEqual(B.xdo_combo(B.split_combo("super")), "super")
        self.assertEqual(B.xdo_combo(B.split_combo("pagedown")), "Next")

    def test_ydotool(self):
        self.assertEqual(B.ydo_sequence(["ctrl", "l"]), ["29:1", "38:1", "38:0", "29:0"])
        self.assertEqual(B.ydo_sequence(["ctrl", "+"]), ["29:1", "42:1", "13:1", "13:0", "42:0", "29:0"])
        with self.assertRaises(SystemExit):
            B.ydo_sequence(["nosuchkey"])


class Env(unittest.TestCase):
    def test_finds_wayland_and_x(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"; run.mkdir()
            (run / "bus").touch(); (run / "wayland-0").touch(); (run / "wayland-0.lock").touch()
            (run / ".mutter-Xwaylandauth.ABC").touch()
            xdir = Path(d) / "x11"; xdir.mkdir(); (xdir / "X0").touch()
            env = {"XDG_RUNTIME_DIR": str(run)}
            B.fix_env(env, uid=os.getuid(), home=d, x11_dir=str(xdir))
            self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-0")
            self.assertEqual(env["DISPLAY"], ":0")
            self.assertTrue(env["XAUTHORITY"].endswith(".mutter-Xwaylandauth.ABC"))
            self.assertIn("unix:path=", env["DBUS_SESSION_BUS_ADDRESS"])
            self.assertEqual(B.session_type(env), "wayland")

    def test_keeps_existing(self):
        env = {"DISPLAY": ":1", "XAUTHORITY": "/x", "XDG_SESSION_TYPE": "x11"}
        B.fix_env(env, uid=12345, home="/nonexistent", x11_dir="/nonexistent")
        self.assertEqual(env["DISPLAY"], ":1")
        self.assertEqual(B.session_type(env), "x11")
        self.assertEqual(B.session_type({"XDG_SESSION_TYPE": "tty", "DISPLAY": ":0"}), "x11")
        self.assertEqual(B.session_type({"CU_SESSION": "wayland", "DISPLAY": ":0"}), "wayland")
        self.assertIsNone(B.session_type({}, strict=False))


def tess(words):
    """fake pytesseract dict: words = [(text, left, top, w, h, line)]"""
    d = {k: [] for k in ("text", "conf", "left", "top", "width", "height", "block_num",
                         "par_num", "line_num")}
    for t, x, y, w, h, ln in words:
        for k, v in zip(d, (t, 90, x, y, w, h, 1, 1, ln)):
            d[k].append(v)
    return d


class Ocr(unittest.TestCase):
    def setUp(self):
        self.lines = ocr.group_lines(tess([
            ("My", 10, 10, 20, 10, 1), ("Weekly", 40, 10, 60, 10, 1), ("Schedule", 110, 10, 80, 10, 1),
            ("Weekly", 10, 50, 60, 10, 2), ("Grades", 80, 50, 60, 10, 2), ("", 0, 0, 0, 0, 2)]))

    def test_lines(self):
        self.assertEqual([l["text"] for l in self.lines], ["My Weekly Schedule", "Weekly Grades"])

    def test_phrase_spans_words(self):
        h = ocr.find_phrase(self.lines, "weekly  schedule")
        self.assertEqual(len(h), 1)
        self.assertEqual(h[0]["text"], "Weekly Schedule")
        self.assertEqual((h[0]["x"], h[0]["y"]), ((40 + 190) // 2, 15))

    def test_exact_first(self):
        h = ocr.find_phrase(self.lines, "Grades")
        self.assertTrue(h[0]["exact"])
        self.assertEqual(len(ocr.find_phrase(self.lines, "weekly")), 2)

    def test_upscale_factor(self):
        l = ocr.group_lines(tess([("Hi", 20, 40, 10, 10, 1)]), factor=2)
        self.assertEqual((l[0]["x"], l[0]["y"]), (12, 22))


class Web(unittest.TestCase):
    def test_parse_target(self):
        self.assertEqual(web.parse_target("12"), (0, 12))
        self.assertEqual(web.parse_target("2:15"), (2, 15))
        with self.assertRaises(SystemExit):
            web.parse_target("x")

    def test_allowlist(self):
        f = web.HERE / "allowed_domains.txt"
        if f.exists():
            self.skipTest("real allowed_domains.txt present")
        try:
            f.write_text("# c\nnyu.edu\n")
            self.assertTrue(web.allowed("https://albert.nyu.edu/x"))
            self.assertTrue(web.allowed("https://nyu.edu"))
            self.assertFalse(web.allowed("https://evilnyu.edu"))
        finally:
            f.unlink()
        self.assertTrue(web.allowed("https://anything.com"))


if __name__ == "__main__":
    unittest.main()
