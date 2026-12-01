#!/usr/bin/env python3
"""cu web - fast browser control for command-line agents (drives Chrome/Chromium over CDP).

No screenshots needed: the agent reads pages as text, gets a numbered list of
clickable things, and clicks by number or by visible text. Pages inside iframes
(e.g. NYU Albert / PeopleSoft) are handled: elements are numbered "FRAME:INDEX".

Typical loop:
    cu web start                       (once; opens a dedicated Chrome with saved logins)
    cu web open https://...            -> prints title + url (starts Chrome if needed)
    cu web text                        -> readable page text
    cu web elements                    -> [0:12] a "Weekly Schedule" ...
    cu web click 0:12   (or: cu web click --text "Weekly Schedule")
    cu web type 0:5 "hello" --enter
"""
import argparse, json, os, shutil, socket, subprocess, sys, time
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
PROFILE = Path(os.environ.get("CU_PROFILE") or HERE / "chrome-profile")
SHOTS = HERE / "shots"
PORT = int(os.environ.get("CU_CDP_PORT", "9222"))
CDP = f"http://127.0.0.1:{PORT}"

INTERACTIVE = ("a[href], button, input:not([type=hidden]), select, textarea, summary, "
               "[role=button], [role=link], [role=tab], [role=menuitem], [role=checkbox], "
               "[role=option], [onclick]")

ELEMENTS_JS = """(sel) => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const label = e => (e.innerText || e.getAttribute('aria-label') || e.placeholder ||
    e.value || e.title || e.name || e.alt || '').trim().replace(/\\s+/g, ' ').slice(0, 70);
  return [...document.querySelectorAll(sel)].map((e, i) => ({
    i, tag: e.tagName.toLowerCase(), type: e.type || e.getAttribute('role') || '',
    label: label(e), href: e.getAttribute('href') || '', ok: vis(e)
  })).filter(x => x.ok && (x.label || x.href || x.tag === 'input'));
}"""

BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
            "microsoft-edge", "microsoft-edge-stable", "brave-browser", "vivaldi")
OTHER_PATHS = ("/snap/bin/chromium", "/var/lib/flatpak/exports/bin/com.google.Chrome",
               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               "/Applications/Chromium.app/Contents/MacOS/Chromium")


def die(msg):
    sys.exit(f"cu web: {msg}")


def check_stop():
    if (HERE / "STOP").exists():
        die("STOP file present - refusing to act. Delete it to resume.")


def allowed(url):
    """Optional allowlist: if allowed_domains.txt exists, `open` only goes to those domains."""
    f = HERE / "allowed_domains.txt"
    if not f.exists():
        return True
    host = (urlparse(url).hostname or "").lower()
    doms = [l.strip().lower() for l in f.read_text().splitlines()
            if l.strip() and not l.strip().startswith("#")]
    return any(host == d or host.endswith("." + d) for d in doms)


def port_open():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def chrome_path():
    env = os.environ.get("CU_CHROME")
    if env:
        return env
    for b in BROWSERS:
        p = shutil.which(b)
        if p:
            return p
    for p in OTHER_PATHS:
        if os.path.exists(p):
            return p
    die("Chrome/Chromium not found. Install Google Chrome (.deb from google.com/chrome) or "
        "`sudo snap install chromium`, or set CU_CHROME to its path. (Firefox can't be driven "
        "this way.)")


def start(url=None, headless=False):
    if port_open():
        print(f"already running on port {PORT}")
        return
    PROFILE.mkdir(parents=True, exist_ok=True)
    args = [chrome_path(), f"--remote-debugging-port={PORT}", "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
            "--password-store=basic"]
    if headless:
        args.append("--headless=new")
    args.append(url or "about:blank")
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(80):
        if port_open():
            print(f"started Chrome on port {PORT} (profile: {PROFILE})")
            time.sleep(0.5)
            return
        time.sleep(0.25)
    die("Chrome did not open the debugging port. Close all Chrome windows that use this "
        "profile and try again. (Over SSH? Make sure you are logged in to the desktop, or use "
        "`cu web start --headless`.)")


def cmd_start(a):
    start(a.url, a.headless)


def pick_page(pages, tab):
    """Default: the tab you can see (foreground). Otherwise the index given by --tab."""
    if tab is None:
        for pg in pages:
            try:
                if pg.evaluate("document.visibilityState") == "visible":
                    return pg
            except Exception:
                pass
        return pages[-1]
    try:
        return pages[tab]
    except IndexError:
        die(f"no tab {tab}; run: cu web tabs")


def session(fn, tab=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        die("Missing dependency. Run ./install.sh (or: pip install playwright)")
    if not port_open():
        die("Chrome is not running for the agent. Run: cu web start")
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP)
        ctx = browser.contexts[0]
        pages = [pg for pg in ctx.pages if not pg.url.startswith("devtools://")] or [ctx.new_page()]
        page = pick_page(pages, tab)
        return fn(page)  # leaving the block disconnects but leaves Chrome running


def parse_target(t):
    """'12' -> frame 0 element 12; '2:15' -> frame 2 element 15."""
    f, _, i = str(t).rpartition(":")
    try:
        return int(f or 0), int(i)
    except ValueError:
        die(f"bad element id '{t}' (expected 12 or 2:15; get ids from: cu web elements)")


def locate(page, t):
    fi, ei = parse_target(t)
    frames = page.frames
    if fi >= len(frames):
        die("frame not found; the page changed. Run: cu web elements")
    return frames[fi].locator(INTERACTIVE).nth(ei)


def settle(page, secs=4):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=int(secs * 1000))
    except Exception:
        pass


def where(page):
    return f'{page.title()!r} {page.url}'


# ---- commands -------------------------------------------------------------

def cmd_open(a):
    check_stop()
    url = a.url if "://" in a.url or a.url.startswith("about:") else "https://" + a.url
    if not allowed(url):
        die(f"domain not in allowed_domains.txt: {url}")
    if not port_open():
        start()
    def go(page):
        page.goto(url, wait_until="domcontentloaded", timeout=a.timeout * 1000)
        print(where(page))
    session(go, a.tab)


def cmd_url(a):
    session(lambda page: print(where(page)), a.tab)


def cmd_text(a):
    def go(page):
        parts = []
        for fr in page.frames:
            try:
                sel = a.selector or "body"
                parts.append(fr.inner_text(sel, timeout=3000))
            except Exception:
                continue
        text = "\n".join(p.strip() for p in parts if p.strip())
        text = "\n".join(l.rstrip() for l in text.splitlines() if l.strip())
        print(where(page))
        print(text[:a.max])
        if len(text) > a.max:
            print(f"\n[truncated: {len(text) - a.max} more chars - use --max or --selector]")
    session(go, a.tab)


def cmd_elements(a):
    def go(page):
        n = 0
        print(where(page))
        for fi, fr in enumerate(page.frames):
            try:
                items = fr.evaluate(ELEMENTS_JS, INTERACTIVE)
            except Exception:
                continue
            for it in items:
                if a.find and a.find.lower() not in (it["label"] + it["href"]).lower():
                    continue
                kind = it["tag"] if it["tag"] != "input" else f'input:{it["type"] or "text"}'
                href = f' -> {it["href"][:80]}' if it["href"] else ""
                print(f'[{fi}:{it["i"]}] {kind} "{it["label"]}"{href}')
                n += 1
                if n >= a.limit:
                    print(f"... (limit {a.limit}; use --find or --limit)")
                    return
        if n == 0:
            print("(no interactive elements found - page may still be loading; try: cu web wait)")
    session(go, a.tab)


def _click_text(page, text):
    for exact in (True, False):
        for fr in page.frames:
            try:
                loc = fr.get_by_text(text, exact=exact)
                for k in range(min(loc.count(), 8)):
                    if loc.nth(k).is_visible():
                        loc.nth(k).click(timeout=5000)
                        return True
            except Exception:
                continue
    return False


def cmd_click(a):
    check_stop()
    def go(page):
        if a.text:
            if not _click_text(page, a.text):
                die(f"no visible element with text: {a.text}")
        elif a.target:
            locate(page, a.target).click(timeout=5000)
        else:
            die("give an element id (from `cu web elements`) or --text")
        settle(page)
        print(where(page))
    session(go, a.tab)


def cmd_type(a):
    check_stop()
    def go(page):
        loc = locate(page, a.target)
        if (loc.get_attribute("type") or "").lower() == "password":
            die("refusing to type into a password field - the user must type passwords")
        if a.slow:
            loc.click(timeout=5000)
            page.keyboard.type(a.value, delay=30)
        else:
            loc.fill(a.value, timeout=5000)
        if a.enter:
            page.keyboard.press("Enter")
            settle(page)
        print("ok")
    session(go, a.tab)


def cmd_select(a):
    check_stop()
    def go(page):
        loc = locate(page, a.target)
        try:
            got = loc.select_option(label=a.option, timeout=5000)
        except Exception:
            got = loc.select_option(a.option, timeout=5000)
        settle(page)
        print(f"selected {got}")
    session(go, a.tab)


def cmd_press(a):
    check_stop()
    def go(page):
        page.keyboard.press(a.key)
        settle(page, 2)
        print("ok")
    session(go, a.tab)


def cmd_scroll(a):
    def go(page):
        page.evaluate(f"window.scrollBy(0, {a.amount * 600})")
        print("ok")
    session(go, a.tab)


def cmd_back(a):
    check_stop()
    def go(page):
        page.evaluate("setTimeout(() => history.back(), 0)")
        time.sleep(0.8)
        # (no page.title()/url here: they can hang or be stale right after a back navigation)
        print("ok - run `cu web url` or `cu web text` to see the page")
    session(go, a.tab)


def cmd_wait(a):
    def go(page):
        end = time.time() + a.timeout
        while time.time() < end:
            for fr in page.frames:
                try:
                    if a.text and fr.get_by_text(a.text).first.is_visible(timeout=200):
                        print(f"found: {a.text}"); return
                except Exception:
                    pass
            if a.url and a.url in page.url:
                print(f"url matches: {page.url}"); return
            if not a.text and not a.url:
                time.sleep(a.timeout); print("ok"); return
            time.sleep(0.3)
        die("timed out waiting")
    session(go, a.tab)


def cmd_shot(a):
    def go(page):
        SHOTS.mkdir(exist_ok=True)
        p = SHOTS / (a.out or time.strftime("web_%Y%m%d_%H%M%S.png"))
        page.screenshot(path=str(p), full_page=a.full)
        print(json.dumps({"path": str(p)}))
    session(go, a.tab)


def cmd_tabs(a):
    def go(page):
        pages = [pg for pg in page.context.pages if not pg.url.startswith("devtools://")]
        for i, pg in enumerate(pages):
            mark = "*" if pg is page else " "
            print(f"[{i}]{mark}{pg.title()!r} {pg.url}")
        print("(* = default tab for commands)")
    session(go)


def cmd_newtab(a):
    check_stop()
    def go(page):
        if a.url and not allowed(a.url):
            die(f"domain not in allowed_domains.txt: {a.url}")
        pg = page.context.new_page()
        pg.bring_to_front()
        if a.url:
            pg.goto(a.url, wait_until="domcontentloaded", timeout=30000)
        print(where(pg))
    session(go)


def cmd_status(a):
    print("running" if port_open() else "not running (run: cu web start)")


def cmd_quit(a):
    if not port_open():
        print("not running"); return
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(CDP)
        try:
            b.new_browser_cdp_session().send("Browser.close")
        except Exception:
            pass
    print("closed the agent's Chrome (logins are kept in the profile)")


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--tab", type=int, default=None, help="tab index (default: the visible tab)")
    common.add_argument("--timeout", type=int, default=30)
    p = argparse.ArgumentParser(prog="cu web", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)

    def add(name, f, **kw):
        x = s.add_parser(name, parents=[common], **kw)
        x.set_defaults(f=f)
        return x

    x = add("start", cmd_start); x.add_argument("url", nargs="?")
    x.add_argument("--headless", action="store_true", help="no window (no manual sign-in possible)")
    add("status", cmd_status)
    add("quit", cmd_quit)
    x = add("open", cmd_open); x.add_argument("url")
    add("url", cmd_url)
    x = add("text", cmd_text); x.add_argument("--max", type=int, default=6000)
    x.add_argument("--selector")
    x = add("elements", cmd_elements); x.add_argument("--find")
    x.add_argument("--limit", type=int, default=80)
    x = add("click", cmd_click); x.add_argument("target", nargs="?"); x.add_argument("--text")
    x = add("type", cmd_type); x.add_argument("target"); x.add_argument("value")
    x.add_argument("--enter", action="store_true"); x.add_argument("--slow", action="store_true")
    x = add("select", cmd_select); x.add_argument("target"); x.add_argument("option")
    x = add("press", cmd_press); x.add_argument("key", help="e.g. Enter, Tab, Control+a")
    x = add("scroll", cmd_scroll); x.add_argument("amount", type=int, help="+down / -up (pages)")
    add("back", cmd_back)
    x = add("wait", cmd_wait); x.add_argument("--text"); x.add_argument("--url")
    x = add("shot", cmd_shot); x.add_argument("--out"); x.add_argument("--full", action="store_true")
    add("tabs", cmd_tabs)
    x = add("newtab", cmd_newtab); x.add_argument("url", nargs="?")
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
