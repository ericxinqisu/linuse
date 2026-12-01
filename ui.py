#!/usr/bin/env python3
"""cu ui - control any desktop app through its accessibility tree (AT-SPI). No screenshots.

Works with GTK and GNOME apps, Qt/KDE apps, LibreOffice, Firefox, and Chrome/Electron apps
(those need --force-renderer-accessibility). Works on X11 and Wayland, and does not need the
window to be in front.

Typical loop:
    cu ui apps                            -> running apps and their windows
    cu ui tree [--app gedit]              -> numbered controls of the active (or named) window
    cu ui click 12   | cu ui click --name "Save"
    cu ui type 7 "hello" [--enter]        -> fill a text field (refuses password fields)
    cu ui text                            -> all readable text in the window
Numbers change when the window changes: run `cu ui tree` again after each action.
"""
import argparse, json, os, sys, time
from pathlib import Path

import backend as B

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "linuse" / "ui_ids.json"

CORE = {"push button", "toggle button", "check box", "radio button", "menu", "menu item",
        "check menu item", "radio menu item", "link", "entry", "password text", "combo box",
        "page tab", "spin button", "slider", "switch", "push button menu", "button",
        "toggle", "tear off menu item"}
ITEMS = {"list item", "tree item", "table cell", "icon", "table row", "tree table"}
TEXTY = {"text", "paragraph", "document text", "terminal", "editbar", "search"}
CONTAINERS = {"application", "frame", "window", "dialog", "panel", "filler", "scroll pane",
              "viewport", "section", "layered pane", "split pane", "tool bar", "menu bar",
              "status bar", "page tab list", "grouping", "form", "root pane", "internal frame",
              "desktop frame", "landmark", "block quote", "list", "table", "tree", "embedded"}
WINDOW_ROLES = {"frame", "window", "dialog", "alert", "file chooser", "color chooser",
                "font chooser"}
CLICK_ACTIONS = ("click", "press", "activate", "jump", "toggle", "open", "select", "showmenu",
                 "expand or contract")

Atspi = None


def atspi():
    global Atspi
    if Atspi is None:
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi as A
        except (ImportError, ValueError) as e:
            B.die(f"AT-SPI is not available ({e}). Run ./install.sh, or: sudo apt install "
                  "python3-gi gir1.2-atspi-2.0 at-spi2-core (and use the venv it creates)")
        A.init()
        try:
            A.set_timeout(1500, 15000)
        except Exception:
            pass
        Atspi = A
    return Atspi


def safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def name(a):
    return (safe(a.get_name, "") or "").strip()


def role(a):
    return safe(a.get_role_name, "") or ""


def states(a):
    return safe(a.get_state_set)


def has(ss, state):
    return bool(ss and ss.contains(getattr(Atspi.StateType, state)))


def children(a, cap=400):
    n = safe(a.get_child_count, 0) or 0
    for i in range(min(n, cap)):
        c = safe(lambda: a.get_child_at_index(i))
        if c is not None:
            yield i, c


def rect(a):
    if safe(a.get_component_iface) is None:
        return None
    r = safe(lambda: Atspi.Component.get_extents(a, Atspi.CoordType.SCREEN))
    return (r.x, r.y, r.width, r.height) if r else None


def actions(a):
    if safe(a.get_action_iface) is None:
        return []
    n = safe(lambda: Atspi.Action.get_n_actions(a), 0) or 0
    return [(safe(lambda i=i: Atspi.Action.get_action_name(a, i), "") or "") for i in range(n)]


def text_of(a, limit=4000):
    if safe(a.get_text_iface) is None:
        return ""
    n = safe(lambda: Atspi.Text.get_character_count(a), 0) or 0
    return (safe(lambda: Atspi.Text.get_text(a, 0, min(n, limit)), "") or "").strip()


def value_of(a):
    if safe(a.get_value_iface) is None:
        return None
    return safe(lambda: Atspi.Value.get_current_value(a))


def is_password(a, r=None):
    return (r or role(a)) == "password text" or "password" in name(a).lower()


def interactive(a, r, ss):
    if r in CORE:
        return True
    if r in TEXTY and has(ss, "EDITABLE"):
        return True
    acts = actions(a)
    if r in ITEMS and (acts or has(ss, "SELECTABLE")):
        return True
    return bool(acts) and r not in CONTAINERS and r not in WINDOW_ROLES


# ---- apps and windows ----------------------------------------------------------

def apps():
    atspi()
    return list(children(Atspi.get_desktop(0), 1000))


def app_windows(app):
    return [(i, w) for i, w in children(app, 100)]


def list_windows():
    """Window list for desktops without a window API (GNOME on Wayland)."""
    out = []
    for _, app in apps():
        pid = safe(app.get_process_id)
        for _, w in app_windows(app):
            ss = states(w)
            r = rect(w) or (None, None, None, None)
            out.append({"id": f"{pid}", "title": name(w), "app": name(app), "pid": pid,
                        "x": r[0], "y": r[1], "width": r[2], "height": r[3],
                        "active": has(ss, "ACTIVE"), "role": role(w)})
    return out


def focus_window(w):
    for _, app in apps():
        if safe(app.get_process_id) != w.get("pid"):
            continue
        for _, win in app_windows(app):
            if name(win) == w["title"] and safe(lambda: Atspi.Component.grab_focus(win)):
                return True
    return False


def pick_windows(app_q=None, win_q=None, every=False):
    """-> [(app, pid, window_index, window)]. Default: the active window, plus open popups and
    dialogs of the same app (menus, file choosers)."""
    found = []
    for _, app in apps():
        an = name(app)
        if app_q and app_q.lower() not in an.lower():
            continue
        for wi, w in app_windows(app):
            if win_q and win_q.lower() not in name(w).lower():
                continue
            found.append((app, safe(app.get_process_id), wi, w, states(w)))
    if not found:
        B.die(f"no window matches (app={app_q!r} window={win_q!r}). See: cu ui apps")
    if every:
        return [f[:4] for f in found if has(f[4], "SHOWING") or len(found) == 1]
    active = [f for f in found if has(f[4], "ACTIVE")]
    if not active:
        if not (app_q or win_q):
            B.die("no active window reported. Name one: cu ui tree --app NAME (see: cu ui apps)")
        showing = [f for f in found if has(f[4], "SHOWING")] or found
        return [showing[0][:4]]
    main = active[0]
    extra = [f for f in found if f[0] == main[0] and f is not main and has(f[4], "SHOWING")
             and role(f[3]) != "frame"]
    return [main[:4]] + [f[:4] for f in extra]


def walk(root, path, out, budget, depth=0):
    if depth > 60:
        return
    for i, c in children(root):
        budget[0] -= 1
        if budget[0] <= 0:
            return
        ss = states(c)
        if ss is not None and not has(ss, "SHOWING"):
            continue
        out.append((path + [i], c, ss))
        walk(c, path + [i], out, budget, depth + 1)


def describe(a, r, ss, with_rect=True):
    n = name(a)
    bits = [r, json.dumps(n[:80], ensure_ascii=False)]
    if r in ("entry", "text", "combo box", "spin button", "document text", "search"):
        t = "" if is_password(a, r) else text_of(a, 200)
        if t and t != n:
            bits.append("= " + json.dumps(t[:80], ensure_ascii=False))
    v = value_of(a) if r in ("slider", "spin button", "progress bar", "scroll bar") else None
    if v is not None:
        bits.append(f"value={v:g}")
    flags = [f for f, s in (("disabled", not (has(ss, "ENABLED") or has(ss, "SENSITIVE"))),
                            ("focused", has(ss, "FOCUSED")), ("checked", has(ss, "CHECKED")),
                            ("selected", has(ss, "SELECTED")), ("expanded", has(ss, "EXPANDED")))
             if s]
    if flags:
        bits.append("(" + ",".join(flags) + ")")
    if with_rect:
        rc = rect(a)
        if rc and rc[2] > 0:
            bits.append(f"@{rc[0] + rc[2] // 2},{rc[1] + rc[3] // 2}")
    return " ".join(bits)


def save_cache(items):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"time": time.time(), "items": items}))


def load_cache():
    try:
        return json.loads(CACHE.read_text())["items"]
    except Exception:
        B.die("no element numbers yet. Run: cu ui tree")


def find_node(pid, path):
    for _, app in apps():
        if safe(app.get_process_id) == pid:
            node = app
            for i in path:
                node = safe(lambda: node.get_child_at_index(i))
                if node is None:
                    return app, None
            return app, node
    return None, None


def resolve(eid):
    it = load_cache().get(str(eid))
    if not it:
        B.die(f"no element [{eid}]. Run: cu ui tree")
    app, node = find_node(it["pid"], it["path"])
    if app is None:
        B.die(f"the app of element [{eid}] has closed. Run: cu ui tree")
    if node is not None and role(node) == it["role"] and name(node) == it["name"]:
        return node, it
    if it["name"]:  # tree shifted: look for the same control by role + name
        hits = []
        for _, w in app_windows(app):
            walk(w, [], hits, [20000])
        for _, c, _ in hits:
            if role(c) == it["role"] and name(c) == it["name"]:
                return c, it
    B.die(f"element [{eid}] is gone - the window changed. Run: cu ui tree")


def by_name(text, a):
    q = text.lower()
    best = []
    for app, pid, wi, w in pick_windows(a.app, a.window):
        nodes = []
        walk(w, [wi], nodes, [a.budget])
        for path, c, ss in nodes:
            r = role(c)
            if not interactive(c, r, ss):
                continue
            n = name(c).lower()
            if n == q:
                best.append((0, c, r))
            elif q in n:
                best.append((1, c, r))
    if not best:
        B.die(f"no control named '{text}' in the window. Run: cu ui tree --find \"{text}\"")
    best.sort(key=lambda b: b[0])
    return best[0][1], {"role": best[0][2], "name": name(best[0][1])}


def target(a):
    if getattr(a, "name", None):
        return by_name(a.name, a)
    if a.id is None:
        B.die("give an element number (from `cu ui tree`) or --name")
    return resolve(a.id)


# ---- commands ------------------------------------------------------------------

def cmd_apps(a):
    for i, app in apps():
        wins = app_windows(app)
        if not wins and not a.all:
            continue
        print(f'app "{name(app)}" pid {safe(app.get_process_id)}')
        for wi, w in wins:
            ss = states(w)
            mark = " *active*" if has(ss, "ACTIVE") else ("" if has(ss, "SHOWING") else " (hidden)")
            print(f'   {role(w)} "{name(w)}"{mark}')


def cmd_tree(a):
    items, n, shown = {}, 0, 0
    for app, pid, wi, w in pick_windows(a.app, a.window, a.all):
        print(f'== {role(w)} "{name(w)}"  app "{name(app)}" pid {pid}')
        nodes = []
        walk(w, [wi], nodes, [a.budget])
        for path, c, ss in nodes:
            r = role(c)
            if not interactive(c, r, ss):
                continue
            n += 1
            items[str(n)] = {"pid": pid, "path": path, "role": r, "name": name(c)}
            line = describe(c, r, ss, not a.no_coords)
            if a.find and a.find.lower() not in line.lower():
                continue
            if shown < a.limit:
                print(f"[{n}] {line}")
            shown += 1
    save_cache(items)
    if shown > a.limit:
        print(f"... {shown - a.limit} more (use --find or --limit)")
    if n == 0:
        print("(no controls found. The app may not expose accessibility: Qt apps need "
              "QT_ACCESSIBILITY=1, Chrome/Electron need --force-renderer-accessibility. "
              "Fall back to: cu screenshot / cu ocr)")


def cmd_text(a):
    out, last = [], None
    for app, pid, wi, w in pick_windows(a.app, a.window, a.all):
        out.append(f'== {role(w)} "{name(w)}"  app "{name(app)}"')
        nodes = []
        walk(w, [wi], nodes, [a.budget])
        for _, c, ss in nodes:
            r = role(c)
            if r == "password text" or r in CONTAINERS or r in WINDOW_ROLES:
                continue
            t = (text_of(c) or name(c)).replace("￼", "").strip()
            if t and t != last:
                out.append(t)
                last = t
    text = "\n".join(out)
    print(text[:a.max])
    if len(text) > a.max:
        print(f"\n[truncated: {len(text) - a.max} more chars - use --max]")


def _mouse_click(node):
    rc = rect(node)
    if not rc or rc[2] <= 0:
        B.die("this control has no action and no position; try: cu ui focus ID then cu key enter")
    B.click(rc[0] + rc[2] // 2, rc[1] + rc[3] // 2)
    return "mouse"


def cmd_click(a):
    B.check_stop()
    node, it = target(a)
    acts = [x.lower() for x in actions(node)]
    how = None
    if not a.mouse:
        for want in CLICK_ACTIONS:
            if want in acts:
                if safe(lambda: Atspi.Action.do_action(node, acts.index(want))):
                    how = f"action '{want}'"
                break
        if how is None and acts and acts[0] not in ("setfocus", "focus"):
            if safe(lambda: Atspi.Action.do_action(node, 0)):
                how = f"action '{acts[0]}'"
    if how is None:
        B.guard()
        how = _mouse_click(node)
    time.sleep(0.3)
    print(f'ok - clicked {it["role"]} "{it["name"]}" via {how}. Run `cu ui tree` to see the result.')


def cmd_type(a):
    B.check_stop()
    node, it = target(a)
    if is_password(node):
        B.die("refusing to type into a password field - the user must type passwords")
    done = False
    if safe(node.get_editable_text_iface) is not None:
        if a.append:
            n = safe(lambda: Atspi.Text.get_character_count(node), 0) or 0
            done = safe(lambda: Atspi.EditableText.insert_text(node, n, a.value, len(a.value)))
        else:
            done = safe(lambda: Atspi.EditableText.set_text_contents(node, a.value))
    if not done:  # fall back to real keystrokes
        B.guard()
        safe(lambda: Atspi.Component.grab_focus(node))
        time.sleep(0.1)
        if not a.append:
            B.key(["ctrl", "a"])
        B.type_text(a.value)
    if a.enter:
        acts = [x.lower() for x in actions(node)]
        if not ("activate" in acts and safe(lambda: Atspi.Action.do_action(node, acts.index("activate")))):
            safe(lambda: Atspi.Component.grab_focus(node))
            B.key(["enter"])
    print("ok")


def cmd_focus(a):
    B.check_stop()
    node, it = target(a)
    ok = safe(lambda: Atspi.Component.grab_focus(node))
    print("ok" if ok else "the app refused focus")


def build_parser():
    p = argparse.ArgumentParser(prog="cu ui", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    win = argparse.ArgumentParser(add_help=False)
    win.add_argument("--app", help="app name contains this (see: cu ui apps)")
    win.add_argument("--window", help="window title contains this")
    win.add_argument("--all", action="store_true", help="every showing window of the app(s)")
    win.add_argument("--budget", type=int, default=6000, help="max nodes to visit")

    x = s.add_parser("apps", help="running apps and their windows")
    x.add_argument("--all", action="store_true", help="include apps without windows")
    x.set_defaults(f=cmd_apps)
    x = s.add_parser("tree", parents=[win], help="numbered controls of a window")
    x.add_argument("--find"); x.add_argument("--limit", type=int, default=150)
    x.add_argument("--no-coords", action="store_true"); x.set_defaults(f=cmd_tree)
    x = s.add_parser("text", parents=[win], help="readable text of a window")
    x.add_argument("--max", type=int, default=6000); x.set_defaults(f=cmd_text)
    x = s.add_parser("click", parents=[win], help="press a control by number or --name")
    x.add_argument("id", nargs="?"); x.add_argument("--name")
    x.add_argument("--mouse", action="store_true", help="real mouse click at its center")
    x.set_defaults(f=cmd_click)
    x = s.add_parser("type", parents=[win], help="set the text of a field")
    x.add_argument("id", nargs="?"); x.add_argument("value"); x.add_argument("--name")
    x.add_argument("--enter", action="store_true"); x.add_argument("--append", action="store_true")
    x.set_defaults(f=cmd_type)
    x = s.add_parser("focus", parents=[win], help="give a control keyboard focus")
    x.add_argument("id", nargs="?"); x.add_argument("--name"); x.set_defaults(f=cmd_focus)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    atspi()
    a.f(a)


if __name__ == "__main__":
    main()
