#!/usr/bin/env python3
"""linuse MCP server: gives Cursor (or Claude Desktop, or any MCP client) control of this Linux
desktop through the same `cu` commands. Speaks MCP over stdio.

Cursor: Settings > MCP > Add server, or ~/.cursor/mcp.json:
  {"mcpServers": {"linuse": {"command": "/home/you/linuse/.venv/bin/python",
                             "args": ["/home/you/linuse/mcp_server.py"]}}}
From another computer over SSH:
  {"mcpServers": {"linuse": {"command": "ssh",
     "args": ["you@ubuntu-box", "/home/you/linuse/.venv/bin/python /home/you/linuse/mcp_server.py"]}}}
"""
import json, os, shlex, subprocess, sys
from pathlib import Path

try:
    from mcp.server.fastmcp import FastMCP, Image
except ImportError:
    sys.exit("linuse MCP server needs the MCP Python SDK 1.x: pip install 'mcp>=1.2,<2'")

HERE = Path(__file__).resolve().parent
CU = [sys.executable, str(HERE / "cu.py")]
MAX_W = int(os.environ.get("CU_MCP_MAX_WIDTH", "1280"))  # screenshots are shrunk to this width
_scale = None  # screen pixels per screenshot pixel, set by `screenshot`

INSTRUCTIONS = """Control this Linux desktop. Prefer the fastest mode that works:
1. Web pages: web_open -> web_text / web_elements -> web_click / web_type. Text only, fast.
   Element ids like 0:12 change after every page change; call web_elements again.
2. Desktop apps: ui_tree (numbered controls of the active window, or app="...") -> ui_click /
   ui_type -> ui_tree again. ui_text reads a window. Works even if the window is not in front.
3. Anything else: screenshot -> mouse / type_text / press_keys -> screenshot to verify.
   ocr and click_text find text on screen. All x,y are pixels of the LAST screenshot image.
Rules: never type passwords (tools refuse password fields; ask the user to sign in themselves).
Do not submit, pay, delete, send or change settings unless the user asked for exactly that.
If a tool says "STOP file present" or "ABORTED ... failsafe", stop and tell the user."""

mcp = FastMCP("linuse", instructions=INSTRUCTIONS)


def cu(*args, timeout=120):
    r = subprocess.run([*CU, *[str(x) for x in args if x is not None]],
                       capture_output=True, text=True, timeout=timeout)
    out, err = (r.stdout or "").strip(), (r.stderr or "").strip()
    if r.returncode != 0:
        raise RuntimeError(err or out or f"cu exited with {r.returncode}")
    return out + (f"\n{err}" if err else "")


def scale():
    global _scale
    if _scale is None:
        w = json.loads(cu("size"))["width"]
        _scale = w / min(w, MAX_W)
    return _scale


def S(v):
    return None if v is None else round(v * scale())


def flag(name, on):
    return name if on else None


# ---- screen ----------------------------------------------------------------------

@mcp.tool()
def screenshot():
    """Screenshot of the whole screen. Use its pixel coordinates for mouse/scroll."""
    global _scale
    info = json.loads(cu("screenshot", "--max-width", MAX_W))
    _scale = info["scale"]
    return [Image(path=info["path"]),
            f'image {info["width"]}x{info["height"]} (screen {info["screen"][0]}x{info["screen"][1]})']


@mcp.tool()
def mouse(action: str, x: int | None = None, y: int | None = None,
          to_x: int | None = None, to_y: int | None = None, amount: int | None = None) -> str:
    """Mouse at screenshot coordinates.
    action: click | double_click | right_click | middle_click | move | drag | scroll.
    drag needs x,y,to_x,to_y. scroll needs amount (+up, -down, in wheel notches; x,y optional)."""
    a = action.lower().replace("-", "_")
    if a == "scroll":
        args = ["scroll", "--", amount or -3]
        if x is not None and y is not None:
            args = ["scroll", "--x", S(x), "--y", S(y), "--", amount or -3]
        return cu(*args)
    if x is None or y is None:
        raise ValueError("x and y are required")
    if a == "move":
        return cu("move", S(x), S(y))
    if a == "drag":
        if to_x is None or to_y is None:
            raise ValueError("drag needs to_x and to_y")
        return cu("drag", S(x), S(y), S(to_x), S(to_y))
    extra = {"click": [], "double_click": ["--double"], "right_click": ["--right"],
             "middle_click": ["--middle"]}.get(a)
    if extra is None:
        raise ValueError(f"unknown action {action}")
    return cu("click", S(x), S(y), *extra)


@mcp.tool()
def type_text(text: str, enter: bool = False, paste: bool = False) -> str:
    """Type text into whatever has keyboard focus. paste=True uses the clipboard (faster for long text)."""
    return cu("type", flag("--enter", enter), flag("--paste", paste), "--", text)


@mcp.tool()
def press_keys(keys: str) -> str:
    """Press key combos, space separated, e.g. "ctrl+l", "alt+tab", "ctrl+a delete", "enter"."""
    return cu("key", *keys.split())


@mcp.tool()
def ocr(find: str | None = None) -> str:
    """Text on screen (via OCR) with screenshot coordinates. find= returns only that phrase."""
    out = json.loads(cu("ocr", "--json", "--find" if find else None, find))
    s = scale()
    for it in out:
        it["x"], it["y"] = round(it["x"] / s), round(it["y"] / s)
        it.pop("box", None)
        it.pop("exact", None)
    return json.dumps(out, ensure_ascii=False)


@mcp.tool()
def click_text(text: str, index: int = 0, double: bool = False) -> str:
    """OCR the screen and click a visible phrase, e.g. "Save as". index picks among repeats."""
    return cu("click-text", "--index", index, flag("--double", double), "--", text)


@mcp.tool()
def windows(focus: str | None = None) -> str:
    """List open windows, or bring one to the front: focus="Firefox" (title or app name)."""
    return cu("focus", "--", focus) if focus else cu("windows")


@mcp.tool()
def launch(command: str) -> str:
    """Start an app, e.g. "gnome-calculator", "libreoffice --writer", "code", "nautilus"."""
    return cu("launch", "--", command)


@mcp.tool()
def doctor() -> str:
    """Report which modes work on this machine and what is missing."""
    return cu("doctor")


# ---- accessibility (any desktop app) ----------------------------------------------

def _win(app, window, all_windows):
    return ["--app", app] * bool(app) + ["--window", window] * bool(window) + \
           ["--all"] * bool(all_windows)


@mcp.tool()
def ui_apps() -> str:
    """Running apps and their windows, as seen by the accessibility tree."""
    return cu("ui", "apps")


@mcp.tool()
def ui_tree(app: str | None = None, window: str | None = None, find: str | None = None,
            limit: int = 150, all_windows: bool = False) -> str:
    """Numbered controls (buttons, fields, menus, list items) of the active window, or of the
    app/window named. Use the numbers with ui_click / ui_type. @x,y are screen pixels."""
    return cu("ui", "tree", *_win(app, window, all_windows), "--find" if find else None, find,
              "--limit", limit)


@mcp.tool()
def ui_text(app: str | None = None, window: str | None = None, max_chars: int = 6000) -> str:
    """All readable text of the active window (or the app/window named)."""
    return cu("ui", "text", *_win(app, window, False), "--max", max_chars)


@mcp.tool()
def ui_click(id: int | None = None, name: str | None = None, mouse: bool = False) -> str:
    """Press a control: id from ui_tree, or name="Save". mouse=True does a real mouse click."""
    if id is None and not name:
        raise ValueError("give id (from ui_tree) or name")
    args = ["ui", "click"] + ([str(id)] if id is not None else ["--name", name])
    return cu(*args, flag("--mouse", mouse))


@mcp.tool()
def ui_type(id: int, text: str, enter: bool = False, append: bool = False) -> str:
    """Set the text of a field from ui_tree (replaces it unless append=True). Refuses passwords."""
    return cu("ui", "type", flag("--enter", enter), flag("--append", append), "--", str(id), text)


# ---- web (dedicated Chrome) ------------------------------------------------------

def _tab(tab):
    return ["--tab", tab] if tab is not None else []


@mcp.tool()
def web_open(url: str, tab: int | None = None) -> str:
    """Open a URL in the agent's Chrome (starts it if needed; logins are kept between runs)."""
    return cu("web", "open", *_tab(tab), "--", url)


@mcp.tool()
def web_text(max_chars: int = 6000, selector: str | None = None, tab: int | None = None) -> str:
    """Readable text of the current page, including iframes."""
    return cu("web", "text", "--max", max_chars, *(["--selector", selector] if selector else []),
              *_tab(tab))


@mcp.tool()
def web_elements(find: str | None = None, limit: int = 80, tab: int | None = None) -> str:
    """Numbered links/buttons/inputs like [0:12] a "Weekly Schedule". find= filters by text."""
    return cu("web", "elements", *(["--find", find] if find else []), "--limit", limit, *_tab(tab))


@mcp.tool()
def web_click(id: str | None = None, text: str | None = None, tab: int | None = None) -> str:
    """Click an element by id from web_elements (e.g. "0:12"), or by visible text."""
    if text:
        return cu("web", "click", "--text", text, *_tab(tab))
    return cu("web", "click", id, *_tab(tab))


@mcp.tool()
def web_type(id: str, text: str, enter: bool = False, tab: int | None = None) -> str:
    """Fill an input by id from web_elements. Refuses password fields."""
    return cu("web", "type", *_tab(tab), flag("--enter", enter), "--", id, text)


@mcp.tool()
def web_screenshot(full_page: bool = False, tab: int | None = None):
    """Screenshot of the current page only (not the desktop)."""
    info = json.loads(cu("web", "shot", flag("--full", full_page), *_tab(tab)))
    return Image(path=info["path"])


WEB_CMDS = {"press", "scroll", "back", "wait", "tabs", "newtab", "url", "select", "status",
            "start", "quit"}


@mcp.tool()
def web_command(command: str) -> str:
    """Other browser commands, written like the CLI:
    "press Enter" | "scroll 2" (pages, - is up) | "back" | "wait --text Schedule" |
    "wait --url /home" | "tabs" | "newtab https://x.com" | "url" | "select 0:7 'Spring 2026'" |
    "status" | "start" | "quit". Add "--tab N" to pick a tab."""
    args = shlex.split(command)
    if not args or args[0] not in WEB_CMDS:
        raise ValueError(f"unknown web command; use one of {sorted(WEB_CMDS)}")
    return cu("web", *args)


if __name__ == "__main__":
    mcp.run()
