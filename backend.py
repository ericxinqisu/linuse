"""linuse backend: find the desktop session, then drive screen / mouse / keyboard / windows.

X11      xdotool (mouse, keys, typing), wmctrl (windows), mss / import / scrot (screenshots)
Wayland  ydotool >= 1.0 + ydotoold (mouse, keys, typing),
         grim / gnome-screenshot / spectacle / xdg-desktop-portal (screenshots),
         sway / kdotool / GNOME "Window Calls" extension / AT-SPI (windows)

Every function either works or exits with one readable line saying what to install or do.
"""
import glob, json, os, shlex, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent

APT = {"xdotool": "xdotool", "wmctrl": "wmctrl", "ydotool": "ydotool", "grim": "grim",
       "gnome-screenshot": "gnome-screenshot", "tesseract": "tesseract-ocr",
       "wl-copy": "wl-clipboard", "xclip": "xclip", "gtk-launch": "libgtk-3-bin"}


def die(msg):
    sys.exit(f"cu: {msg}")


def check_stop():
    if (HERE / "STOP").exists():
        die("STOP file present - refusing to act. Delete it to resume.")


# ---- session / environment -------------------------------------------------

def fix_env(env=None, uid=None, home=None, x11_dir="/tmp/.X11-unix"):
    """Let GUI commands work from SSH, cron or an agent's shell: if DISPLAY / WAYLAND_DISPLAY /
    XAUTHORITY / DBUS_SESSION_BUS_ADDRESS are missing, find the logged-in user's ones."""
    env = os.environ if env is None else env
    uid = os.getuid() if uid is None else uid
    home = Path(home or Path.home())
    run = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}")
    had_display = bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
    if run.is_dir():
        env.setdefault("XDG_RUNTIME_DIR", str(run))
        if not env.get("DBUS_SESSION_BUS_ADDRESS") and (run / "bus").exists():
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={run / 'bus'}"
        if not had_display:
            socks = sorted(p.name for p in run.glob("wayland-*") if not p.name.endswith(".lock"))
            if socks:
                env["WAYLAND_DISPLAY"] = socks[0]
    if not env.get("DISPLAY"):
        xs = sorted(glob.glob(f"{x11_dir}/X*"))
        mine = [x for x in xs if _owner(x) == uid]
        if mine or xs:
            env["DISPLAY"] = ":" + Path((mine or xs)[0]).name[1:]
    if env.get("DISPLAY") and not env.get("XAUTHORITY"):
        cands = [run / "gdm" / "Xauthority", *sorted(run.glob(".mutter-Xwaylandauth.*")),
                 home / ".Xauthority"]
        for c in cands:
            if c.exists():
                env["XAUTHORITY"] = str(c)
                break
    return env


def _owner(path):
    try:
        return os.stat(path).st_uid
    except OSError:
        return None


def session_type(env=None, strict=True):
    env = os.environ if env is None else env
    forced = env.get("CU_SESSION", "").lower()
    if forced in ("x11", "wayland"):
        return forced
    t = env.get("XDG_SESSION_TYPE", "").lower()
    if t in ("x11", "wayland"):
        return t
    if env.get("WAYLAND_DISPLAY"):
        return "wayland"
    if env.get("DISPLAY"):
        return "x11"
    if strict:
        die("no graphical session found. Log in to the desktop on this PC and keep it unlocked "
            "(or set DISPLAY=:0, or WAYLAND_DISPLAY=wayland-0).")
    return None


def desktop():
    return (os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or "").lower()


def have(tool):
    return shutil.which(tool) is not None


def run(cmd, check=True, timeout=30, input=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input)
    except FileNotFoundError:
        die(f"'{cmd[0]}' is not installed. Run ./install.sh (or: sudo apt install "
            f"{APT.get(cmd[0], cmd[0])})")
    except subprocess.TimeoutExpired:
        die(f"'{cmd[0]}' timed out")
    if check and r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        die(f"{cmd[0]} failed: {msg[-1] if msg else 'exit ' + str(r.returncode)}"
            + (ydotool_hint() if cmd[0] == "ydotool" else ""))
    return r.stdout


def _ok(cmd, timeout=20):
    if not have(cmd[0]):
        return False
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).returncode == 0
    except Exception:
        return False


# ---- key names -------------------------------------------------------------

ALIASES = {"control": "ctrl", "ctl": "ctrl", "win": "super", "windows": "super", "cmd": "super",
           "meta": "super", "command": "super", "option": "alt", "return": "enter",
           "escape": "esc", "del": "delete", "ins": "insert", "pgup": "pageup", "pgdn": "pagedown",
           "page_up": "pageup", "page_down": "pagedown", "prior": "pageup", "next": "pagedown",
           "bksp": "backspace", "back": "backspace", "spacebar": "space", "printscreen": "print",
           "prtsc": "print", "arrowup": "up", "arrowdown": "down", "arrowleft": "left",
           "arrowright": "right", "caps": "capslock"}

XDO = {"ctrl": "ctrl", "alt": "alt", "shift": "shift", "super": "super", "enter": "Return",
       "esc": "Escape", "tab": "Tab", "backspace": "BackSpace", "delete": "Delete",
       "insert": "Insert", "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
       "up": "Up", "down": "Down", "left": "Left", "right": "Right", "space": "space",
       "menu": "Menu", "print": "Print", "capslock": "Caps_Lock", "-": "minus", "=": "equal",
       "+": "plus", ",": "comma", ".": "period", "/": "slash", ";": "semicolon",
       "'": "apostrophe", "[": "bracketleft", "]": "bracketright", "\\": "backslash",
       "`": "grave"}

# Linux input-event key codes (linux/input-event-codes.h), used by ydotool
EVK = {"esc": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10,
       "0": 11, "-": 12, "=": 13, "backspace": 14, "tab": 15, "q": 16, "w": 17, "e": 18,
       "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24, "p": 25, "[": 26, "]": 27,
       "enter": 28, "ctrl": 29, "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35, "j": 36,
       "k": 37, "l": 38, ";": 39, "'": 40, "`": 41, "shift": 42, "\\": 43, "z": 44, "x": 45,
       "c": 46, "v": 47, "b": 48, "n": 49, "m": 50, ",": 51, ".": 52, "/": 53, "alt": 56,
       "space": 57, "capslock": 58, "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64,
       "f7": 65, "f8": 66, "f9": 67, "f10": 68, "f11": 87, "f12": 88, "print": 99, "home": 102,
       "up": 103, "pageup": 104, "left": 105, "right": 106, "end": 107, "down": 108,
       "pagedown": 109, "insert": 110, "delete": 111, "super": 125, "menu": 127}
SHIFTED = {"+": "=", "_": "-", "?": "/", ":": ";", '"': "'", "<": ",", ">": ".", "{": "[",
           "}": "]", "|": "\\", "~": "`", "!": "1", "@": "2", "#": "3", "$": "4", "%": "5",
           "^": "6", "&": "7", "*": "8", "(": "9", ")": "0"}


def split_combo(combo):
    """'ctrl+shift+t' -> ['ctrl','shift','t'];  'ctrl++' -> ['ctrl','+']"""
    c = combo.strip()
    if c == "+":
        return ["+"]
    if c.endswith("++"):
        parts = [*c[:-2].split("+"), "+"]
    else:
        parts = c.split("+")
    out = []
    for p in (p.strip() for p in parts):
        if not p:
            continue
        low = ALIASES.get(p.lower(), p.lower())
        known = low in XDO or low in EVK or (low[0] == "f" and low[1:].isdigit())
        out.append(low if len(p) == 1 or known else p)  # keep raw keysyms like XF86AudioMute
    return out


def xdo_combo(parts):
    keys = []
    for p in parts:
        if p in XDO:
            keys.append(XDO[p])
        elif len(p) > 1 and p[0] == "f" and p[1:].isdigit():
            keys.append(p.upper())
        else:
            keys.append(p)  # letters, digits, or any raw X keysym such as XF86AudioMute
    return "+".join(keys)


def ydo_codes(parts):
    codes = []
    for p in parts:
        if p in SHIFTED:
            codes += [EVK["shift"], EVK[SHIFTED[p]]]
        elif p in EVK:
            codes.append(EVK[p])
        else:
            die(f"unknown key '{p}' (on Wayland use names like ctrl, alt, shift, super, enter, "
                "tab, esc, f5, a-z, 0-9, up, pagedown)")
    seen, out = set(), []
    for c in codes:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def ydo_sequence(parts):
    codes = ydo_codes(parts)
    return [f"{c}:1" for c in codes] + [f"{c}:0" for c in reversed(codes)]


# ---- pointer scale (Wayland HiDPI) -------------------------------------------

def pointer_scale():
    """Screenshot pixels per pointer unit. 1 on X11. On Wayland with display scaling, set
    CU_SCALE (e.g. 2 for 200%) so screenshot coordinates land in the right place."""
    try:
        return float(os.environ.get("CU_SCALE", "1")) or 1.0
    except ValueError:
        return 1.0


def ydotool_hint():
    return (" | ydotool needs ydotoold running with access to /dev/uinput. Run: "
            "./install.sh --wayland  (or log in with 'Ubuntu on Xorg' instead)")


# ---- mouse / keyboard --------------------------------------------------------

def mouse_pos():
    if session_type() == "x11" and have("xdotool"):
        out = run(["xdotool", "getmouselocation", "--shell"], check=False)
        v = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        try:
            return int(v["X"]), int(v["Y"])
        except (KeyError, ValueError):
            return None
    return None  # Wayland does not let clients read the global pointer position


def guard():
    """Refuse to act if STOP exists or the mouse sits in the top-left corner (failsafe)."""
    check_stop()
    p = mouse_pos()
    if p and p[0] <= 1 and p[1] <= 1:
        die("ABORTED: mouse is in the top-left corner (failsafe). Move it away to resume.")


def _ydo_xy(x, y):
    s = pointer_scale()
    return str(round(x / s)), str(round(y / s))


def move(x, y):
    if session_type() == "x11":
        run(["xdotool", "mousemove", str(x), str(y)])
    else:
        px, py = _ydo_xy(x, y)
        run(["ydotool", "mousemove", "--absolute", "-x", px, "-y", py])


XBTN = {"left": "1", "middle": "2", "right": "3"}
YBTN = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}


def click(x=None, y=None, button="left", count=1):
    if session_type() == "x11":
        cmd = ["xdotool"]
        if x is not None:
            cmd += ["mousemove", str(x), str(y)]
        cmd += ["click", "--repeat", str(count), "--delay", "90", XBTN[button]]
        run(cmd)
    else:
        if x is not None:
            move(x, y)
            time.sleep(0.05)
        run(["ydotool", "click", "-r", str(count), "-D", "90", YBTN[button]])


def drag(x1, y1, x2, y2):
    mx, my = (x1 + x2) // 2, (y1 + y2) // 2
    if session_type() == "x11":
        run(["xdotool", "mousemove", str(x1), str(y1), "mousedown", "1", "sleep", "0.15",
             "mousemove", str(mx), str(my), "sleep", "0.1", "mousemove", str(x2), str(y2),
             "sleep", "0.15", "mouseup", "1"])
    else:
        move(x1, y1)
        run(["ydotool", "click", "0x40"])
        time.sleep(0.15)
        move(mx, my)
        time.sleep(0.1)
        move(x2, y2)
        time.sleep(0.15)
        run(["ydotool", "click", "0x80"])


def scroll(amount):
    """amount > 0 scrolls up, < 0 scrolls down (wheel notches)."""
    if amount == 0:
        return
    if session_type() == "x11":
        run(["xdotool", "click", "--repeat", str(abs(amount)), "--delay", "30",
             "4" if amount > 0 else "5"])
    else:
        step = 1 if amount > 0 else -1
        for _ in range(abs(amount)):
            run(["ydotool", "mousemove", "--wheel", "-x", "0", "-y", str(step)])
            time.sleep(0.03)


def key(parts):
    if session_type() == "x11":
        run(["xdotool", "key", "--clearmodifiers", xdo_combo(parts)])
    else:
        run(["ydotool", "key", *ydo_sequence(parts)])


def set_clipboard(text):
    if session_type() == "wayland" and have("wl-copy"):
        subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE).communicate(text.encode())
    elif have("xclip"):
        subprocess.Popen(["xclip", "-selection", "clipboard"],
                         stdin=subprocess.PIPE).communicate(text.encode())
    else:
        die("pasting needs wl-clipboard (Wayland) or xclip (X11): run ./install.sh")


def type_text(text, paste=False):
    if paste:
        set_clipboard(text)
        time.sleep(0.1)
        key(["ctrl", "v"])
        return
    if session_type() == "x11":
        run(["xdotool", "type", "--delay", "12", "--clearmodifiers", "--", text], timeout=300)
    elif text.isascii():
        run(["ydotool", "type", "-d", "12", "--", text], timeout=300)
    else:  # ydotool can only type what a US keyboard has; paste the rest
        type_text(text, paste=True)


# ---- screen ------------------------------------------------------------------

def _shot_mss(path):
    import mss, mss.tools
    with mss.mss() as m:
        img = m.grab(m.monitors[0])  # all monitors together
        mss.tools.to_png(img.rgb, img.size, output=str(path))
    return True


def _shot_portal(path):
    """xdg-desktop-portal Screenshot (GNOME/KDE Wayland). GNOME may ask once for permission."""
    import gi
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    token = f"cu{os.getpid()}"
    sender = bus.get_unique_name()[1:].replace(".", "_")
    req = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    loop, res = GLib.MainLoop(), {}

    def on_response(_c, _s, _o, _i, _sig, params):
        code, results = params.unpack()
        res.update(code=code, uri=results.get("uri"))
        loop.quit()

    sub = bus.signal_subscribe("org.freedesktop.portal.Desktop", "org.freedesktop.portal.Request",
                               "Response", req, None, Gio.DBusSignalFlags.NONE, on_response)
    bus.call_sync("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                  "org.freedesktop.portal.Screenshot", "Screenshot",
                  GLib.Variant("(sa{sv})", ("", {"handle_token": GLib.Variant("s", token),
                                                 "interactive": GLib.Variant("b", False)})),
                  None, Gio.DBusCallFlags.NONE, 10000, None)
    GLib.timeout_add_seconds(20, loop.quit)
    loop.run()
    bus.signal_unsubscribe(sub)
    if res.get("code") != 0 or not res.get("uri"):
        return False
    shutil.move(GLib.filename_from_uri(res["uri"])[0], str(path))
    return True


def screenshot(path):
    path = str(path)
    if session_type() == "x11":
        tries = [("mss", lambda: _shot_mss(path)),
                 ("import", lambda: _ok(["import", "-silent", "-window", "root", path])),
                 ("scrot", lambda: _ok(["scrot", "-o", path])),
                 ("gnome-screenshot", lambda: _ok(["gnome-screenshot", "-f", path]))]
    else:
        tries = [("grim", lambda: _ok(["grim", path])),
                 ("gnome-screenshot", lambda: _ok(["gnome-screenshot", "-f", path])),
                 ("spectacle", lambda: _ok(["spectacle", "-b", "-n", "-f", "-o", path])),
                 ("portal", lambda: _shot_portal(path))]
    errors = []
    for name, fn in tries:
        try:
            Path(path).unlink(missing_ok=True)
            if fn() and Path(path).exists() and Path(path).stat().st_size > 0:
                return name
            errors.append(f"{name}: no image")
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}"[:120])
    die("could not take a screenshot (" + "; ".join(errors) + "). Run ./install.sh")


def screen_size():
    if session_type() == "x11" and have("xdotool"):
        w, h = run(["xdotool", "getdisplaygeometry"]).split()
        return int(w), int(h)
    from PIL import Image
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.png"
        screenshot(p)
        with Image.open(p) as im:
            return im.size


# ---- windows -----------------------------------------------------------------

def _wmctrl_windows():
    if not (have("wmctrl") and os.environ.get("DISPLAY")):
        return []
    out = run(["wmctrl", "-lpGx"], check=False)
    active = None
    if have("xdotool"):
        a = run(["xdotool", "getactivewindow"], check=False).strip()
        active = int(a) if a.isdigit() else None
    wins = []
    for line in out.splitlines():
        f = line.split(None, 9)
        if len(f) < 9:
            continue
        title = f[9] if len(f) > 9 else ""
        if not title.strip():
            continue
        wid = int(f[0], 16)
        wins.append({"id": f[0], "title": title, "app": f[7].split(".")[-1], "pid": int(f[2]),
                     "x": int(f[3]), "y": int(f[4]), "width": int(f[5]), "height": int(f[6]),
                     "active": wid == active, "sticky": f[1] == "-1"})
    return wins


def _sway_windows():
    tree = json.loads(run(["swaymsg", "-t", "get_tree", "-r"]))
    wins = []

    def walk(n):
        if n.get("pid") and n.get("type") in ("con", "floating_con"):
            r = n.get("rect", {})
            wins.append({"id": str(n["id"]), "title": n.get("name") or "",
                         "app": n.get("app_id") or (n.get("window_properties") or {}).get("class", ""),
                         "pid": n["pid"], "x": r.get("x"), "y": r.get("y"),
                         "width": r.get("width"), "height": r.get("height"),
                         "active": bool(n.get("focused"))})
        for c in n.get("nodes", []) + n.get("floating_nodes", []):
            walk(c)
    walk(tree)
    return wins


def _gnome_ext(method, *args):
    """GNOME Shell extension 'Window Calls' (extensions.gnome.org/extension/4724)."""
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    sig = "(u)" if args else None
    v = bus.call_sync("org.gnome.Shell", "/org/gnome/Shell/Extensions/Windows",
                      "org.gnome.Shell.Extensions.Windows", method,
                      GLib.Variant(sig, args) if sig else None, None,
                      Gio.DBusCallFlags.NONE, 3000, None)
    return v.unpack()[0] if v and v.n_children() else None


def _gnome_windows():
    items = json.loads(_gnome_ext("List"))
    wins = []
    for w in items:
        title = w.get("title")
        if title is None:
            try:
                title = _gnome_ext("GetTitle", w["id"])
            except Exception:
                title = ""
        wins.append({"id": str(w["id"]), "title": title or "", "app": w.get("wm_class", ""),
                     "pid": w.get("pid"), "active": bool(w.get("focus")),
                     "x": w.get("x"), "y": w.get("y"), "width": w.get("width"),
                     "height": w.get("height")})
    return wins


def _kde_windows():
    ids = run(["kdotool", "search", "--name", "."], check=False).split()
    active = run(["kdotool", "getactivewindow"], check=False).strip()
    return [{"id": i, "title": run(["kdotool", "getwindowname", i], check=False).strip(),
             "app": "", "pid": None, "active": i == active} for i in ids]


def windows():
    """Returns (source, [window dicts])."""
    if session_type() == "x11":
        return "wmctrl", _wmctrl_windows()
    sources = []
    if os.environ.get("SWAYSOCK") and have("swaymsg"):
        sources.append(("sway", _sway_windows))
    if "kde" in desktop() and have("kdotool"):
        sources.append(("kdotool", _kde_windows))
    if "gnome" in desktop() or "ubuntu" in desktop():
        sources.append(("gnome-window-calls", _gnome_windows))
    for name, fn in sources:
        try:
            return name, fn()
        except Exception:
            continue
    import ui  # AT-SPI: works on any desktop, but cannot raise windows on GNOME Wayland
    return "at-spi", ui.list_windows()


def focus(query):
    q = query.lower()
    src, wins = windows()
    m = [w for w in wins if q in (w["title"] or "").lower() or q in (w.get("app") or "").lower()]
    m.sort(key=lambda w: (w.get("sticky", False), q not in (w["title"] or "").lower()))
    if not m:
        die(f"no window matching '{query}'. See: cu windows")
    w = m[0]
    if src == "wmctrl":
        run(["wmctrl", "-ia", w["id"]])
    elif src == "sway":
        run(["swaymsg", f"[con_id={w['id']}]", "focus"])
    elif src == "kdotool":
        run(["kdotool", "windowactivate", w["id"]])
    elif src == "gnome-window-calls":
        _gnome_ext("Activate", int(w["id"]))
    else:
        xw = [x for x in _wmctrl_windows() if q in x["title"].lower()]  # XWayland windows
        if xw:
            run(["wmctrl", "-ia", xw[0]["id"]])
            return xw[0]
        import ui
        if not ui.focus_window(w):
            die("GNOME on Wayland does not let tools raise windows. Options: install the "
                "'Window Calls' GNOME extension, use `cu ui ...` (works without focus), or log "
                "in with 'Ubuntu on Xorg'.")
    time.sleep(0.2)
    return w


def launch(command):
    args = shlex.split(command)
    if not args:
        die("nothing to launch")
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              start_new_session=True)
    if have(args[0]):
        p = subprocess.Popen(args, **kw)
        return {"launched": command, "pid": p.pid}
    desktop_id = args[0][:-8] if args[0].endswith(".desktop") else args[0]
    if have("gtk-launch"):
        r = subprocess.run(["gtk-launch", desktop_id, *args[1:]], capture_output=True, text=True)
        if r.returncode == 0:
            return {"launched": desktop_id, "via": "gtk-launch"}
    die(f"'{args[0]}' is not a command or an installed app (.desktop id). "
        "Try: ls /usr/share/applications")
