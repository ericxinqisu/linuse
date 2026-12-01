#!/usr/bin/env python3
"""cu - computer-use CLI for Linux (Ubuntu and other desktops, X11 or Wayland).

Lets a command-line agent (Grok bot, Cursor, any shell-capable AI) see the screen and drive
any app. Every command prints plain text or JSON.

Three modes, fastest first:
  cu web ...    a dedicated Chrome, read as text, click by number  (cu web --help)
  cu ui  ...    any desktop app via its accessibility tree         (cu ui --help)
  cu screenshot / ocr / click / type / key ...   raw pixels, works on anything

Safety: a file named STOP next to this script makes every action refuse to run.
On X11, moving the mouse into the top-left screen corner aborts actions (failsafe).
"""
import argparse, json, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SHOTS = HERE / "shots"

import backend as B


def shot_path(name=None):
    SHOTS.mkdir(exist_ok=True)
    auto = sorted(SHOTS.glob("shot_*.png"))
    for old in auto[:-100]:  # keep the newest 100 automatic screenshots
        old.unlink(missing_ok=True)
    return SHOTS / (name or time.strftime("shot_%Y%m%d_%H%M%S_") + f"{time.time_ns() % 10**6:06d}.png")


def _img():
    from PIL import Image
    return Image


def grab():
    """Screenshot -> PIL image (also saved to a temp file in shots/)."""
    p = shot_path("_last.png")
    B.screenshot(p)
    return _img().open(p)


def scaled(a, v):
    return round(v * a.scale) if v is not None else None


# ---- commands ------------------------------------------------------------------

def cmd_screenshot(a):
    p = shot_path(a.out)
    B.screenshot(p)
    Image = _img()
    with Image.open(p) as im:
        w, h = im.size
        scale = 1.0
        if a.max_width and w > a.max_width:
            scale = w / a.max_width
            im = im.convert("RGB").resize((a.max_width, round(h / scale)), Image.LANCZOS)
            im.save(p)
        iw, ih = im.size
    print(json.dumps({"path": str(p), "width": iw, "height": ih, "screen": [w, h],
                      "scale": round(scale, 4)}))


def cmd_size(a):
    w, h = B.screen_size()
    print(json.dumps({"width": w, "height": h, "mouse": B.mouse_pos(),
                      "session": B.session_type()}))


def cmd_move(a):
    B.guard(); B.move(scaled(a, a.x), scaled(a, a.y)); print("ok")


def cmd_click(a):
    B.guard()
    button = "right" if a.right else "middle" if a.middle else "left"
    B.click(scaled(a, a.x), scaled(a, a.y), button, 2 if a.double else 1)
    print("ok")


def cmd_drag(a):
    B.guard()
    B.drag(*(scaled(a, v) for v in (a.x1, a.y1, a.x2, a.y2)))
    print("ok")


def cmd_type(a):
    B.guard()
    B.type_text(a.text, paste=a.paste)
    if a.enter:
        B.key(["enter"])
    print("ok")


def cmd_key(a):
    B.guard()
    for combo in a.combos:
        B.key(B.split_combo(combo))
        time.sleep(0.05)
    print("ok")


def cmd_scroll(a):
    B.guard()
    if a.x is not None and a.y is not None:
        B.move(scaled(a, a.x), scaled(a, a.y))
    B.scroll(a.amount)
    print("ok")


def cmd_windows(a):
    src, wins = B.windows()
    if a.json:
        print(json.dumps(wins, indent=1))
        return
    for w in wins:
        geo = f'{w.get("x")},{w.get("y")} {w.get("width")}x{w.get("height")}'
        print(f'{"*" if w.get("active") else " "} "{w["title"]}"  app={w.get("app") or "?"} '
              f'pid={w.get("pid")} at {geo}')
    print(f"(* = active; source: {src})")


def cmd_focus(a):
    B.check_stop()
    w = B.focus(a.title)
    print(json.dumps({"focused": w["title"]}))


def cmd_launch(a):
    B.check_stop()
    print(json.dumps(B.launch(a.command)))


def cmd_ocr(a):
    import ocr
    lines = ocr.read_screen(grab())
    if a.find:
        hits = ocr.find_phrase(lines, a.find)
        if a.json:
            print(json.dumps(hits))
        else:
            print("\n".join(f'{h["x"]},{h["y"]}\t{h["text"]}\t(line: {h["line"]})' for h in hits)
                  or f"not found: {a.find}")
        return
    if a.words:
        items = [w | {"x": w["x"] + w["w"] // 2, "y": w["y"] + w["h"] // 2}
                 for l in lines for w in l["words"]]
    else:
        items = [{k: l[k] for k in ("text", "x", "y", "box")} for l in lines]
    if a.json:
        print(json.dumps(items))
    else:
        print("\n".join(f'{i["x"]},{i["y"]}\t{i["text"]}' for i in items))


def cmd_click_text(a):
    B.guard()
    import ocr
    hits = ocr.find_phrase(ocr.read_screen(grab()), a.text)
    if len(hits) <= a.index:
        B.die(f"text not found on screen: {a.text} (try: cu ocr, or a shorter phrase)")
    h = hits[a.index]
    B.click(h["x"], h["y"], "right" if a.right else "left", 2 if a.double else 1)
    print(json.dumps({"clicked": {k: h[k] for k in ("text", "x", "y")}, "matches": len(hits)}))


def cmd_doctor(a):
    import importlib.util, shutil, subprocess
    def mod(m):
        return importlib.util.find_spec(m) is not None
    s = B.session_type(strict=False)
    env = {k: os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
                                          "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP")}
    tools = {t: B.have(t) for t in ("xdotool", "wmctrl", "ydotool", "grim", "gnome-screenshot",
                                    "spectacle", "tesseract", "wl-copy", "xclip", "swaymsg",
                                    "kdotool")}
    ydo_sock = any(Path(p).exists() for p in (os.environ.get("YDOTOOL_SOCKET", ""),
                                              "/tmp/.ydotool_socket"))
    gi_atspi = False
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi  # noqa: F401
        gi_atspi = True
    except Exception:
        pass
    a11y = None
    if B.have("gsettings"):
        a11y = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface",
                               "toolkit-accessibility"], capture_output=True, text=True).stdout.strip()
    import web
    try:
        chrome = web.chrome_path()
    except SystemExit:
        chrome = None
    info = {
        "session": s, "env": env, "tools": tools, "ydotoold_socket": ydo_sock,
        "python": {"PIL": mod("PIL"), "mss": mod("mss"), "pytesseract": mod("pytesseract"),
                   "playwright": mod("playwright"), "gi.Atspi": gi_atspi, "mcp": mod("mcp")},
        "toolkit_accessibility": a11y, "chrome": chrome, "STOP": (HERE / "STOP").exists(),
    }
    x11 = s == "x11"
    verdict = {
        "web": bool(chrome and info["python"]["playwright"]),
        "ui": gi_atspi,
        "screenshot": (x11 and (info["python"]["mss"] or B.have("import"))) or
                      (s == "wayland" and (tools["grim"] or tools["gnome-screenshot"] or
                                           tools["spectacle"] or gi_atspi)),
        "mouse_keyboard": (x11 and tools["xdotool"]) or (s == "wayland" and tools["ydotool"] and ydo_sock),
        "ocr": tools["tesseract"] and info["python"]["pytesseract"],
        "windows": (x11 and tools["wmctrl"]) or s == "wayland",
    }
    info["works"] = verdict
    print(json.dumps(info, indent=1))
    if s == "wayland" and not verdict["mouse_keyboard"]:
        print("\nWayland: mouse/keyboard need ydotoold: ./install.sh --wayland  "
              "(or pick 'Ubuntu on Xorg' on the login screen). `cu ui` and `cu web` work anyway.")


def build_parser():
    p = argparse.ArgumentParser(prog="cu", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True, metavar="command")
    sc = argparse.ArgumentParser(add_help=False)
    sc.add_argument("--scale", type=float, default=1.0,
                    help="multiply coordinates by this (the 'scale' printed by screenshot --max-width)")

    x = s.add_parser("screenshot", help="save a screenshot, print JSON with its path")
    x.add_argument("--out"); x.add_argument("--max-width", type=int, default=0,
                                            help="shrink to this width (prints the scale)")
    x.set_defaults(f=cmd_screenshot)
    s.add_parser("size", help="screen size, mouse position, session").set_defaults(f=cmd_size)
    x = s.add_parser("move", parents=[sc]); x.add_argument("x", type=int); x.add_argument("y", type=int)
    x.set_defaults(f=cmd_move)
    x = s.add_parser("click", parents=[sc], help="click X Y [--double] [--right]")
    x.add_argument("x", type=int); x.add_argument("y", type=int)
    x.add_argument("--double", action="store_true"); x.add_argument("--right", action="store_true")
    x.add_argument("--middle", action="store_true"); x.set_defaults(f=cmd_click)
    x = s.add_parser("drag", parents=[sc], help="drag X1 Y1 X2 Y2")
    for n in ("x1", "y1", "x2", "y2"):
        x.add_argument(n, type=int)
    x.set_defaults(f=cmd_drag)
    x = s.add_parser("type", help='type "text" [--enter] [--paste]'); x.add_argument("text")
    x.add_argument("--enter", action="store_true")
    x.add_argument("--paste", action="store_true", help="paste via clipboard instead of typing")
    x.set_defaults(f=cmd_type)
    x = s.add_parser("key", help="key ctrl+l | enter | alt+tab  (several: key ctrl+a delete)")
    x.add_argument("combos", nargs="+"); x.set_defaults(f=cmd_key)
    x = s.add_parser("scroll", parents=[sc], help="scroll N (+up / -down) [--x X --y Y]")
    x.add_argument("amount", type=int); x.add_argument("--x", type=int); x.add_argument("--y", type=int)
    x.set_defaults(f=cmd_scroll)
    x = s.add_parser("windows", help="list windows"); x.add_argument("--json", action="store_true")
    x.set_defaults(f=cmd_windows)
    x = s.add_parser("focus", help='bring a window to front: focus "Firefox"')
    x.add_argument("title"); x.set_defaults(f=cmd_focus)
    x = s.add_parser("launch", help='start an app: launch "gnome-calculator"')
    x.add_argument("command"); x.set_defaults(f=cmd_launch)
    x = s.add_parser("ocr", help="text on screen with click coordinates")
    x.add_argument("--find"); x.add_argument("--json", action="store_true")
    x.add_argument("--words", action="store_true", help="one entry per word instead of per line")
    x.set_defaults(f=cmd_ocr)
    x = s.add_parser("click-text", help='OCR the screen and click a phrase: click-text "Save as"')
    x.add_argument("text"); x.add_argument("--index", type=int, default=0)
    x.add_argument("--double", action="store_true"); x.add_argument("--right", action="store_true")
    x.set_defaults(f=cmd_click_text)
    s.add_parser("doctor", help="check what works on this machine").set_defaults(f=cmd_doctor)
    s.add_parser("web", help="browser mode: cu web --help")
    s.add_parser("ui", help="accessibility mode: cu ui --help")
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    B.fix_env()
    if argv[:1] == ["web"]:  # fast browser mode: works on any OS
        import web
        web.main(argv[1:])
        return
    if not sys.platform.startswith("linux"):
        sys.exit("cu: this is the Linux version (screen and ui modes need Linux). "
                 "For Windows use winuse.")
    if argv[:1] == ["ui"]:
        import ui
        ui.main(argv[1:])
        return
    a = build_parser().parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
