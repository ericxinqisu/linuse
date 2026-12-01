# linuse (`cu`) - computer-use CLI + MCP server for Linux (Ubuntu)

The Linux version of [winuse](https://github.com/ericxinqisu/winuse). It lets an AI agent
(Grok bot, Cursor, anything that can run shell commands or speak MCP) see and control a Linux
desktop: any app, and a browser. Works on X11 and Wayland, locally or over SSH.

Three modes, fastest first:

| Mode | Use for | How it sees | Speed |
|---|---|---|---|
| `cu web ...` | Web pages | Page text + numbered links/buttons (Chrome over CDP, iframes included) | ~0.5 s, no screenshots |
| `cu ui ...` | **Any desktop app** (Files, Settings, LibreOffice, VS Code, gedit, ...) | The app's accessibility tree: numbered buttons, fields, menus | ~0.5-3 s, no screenshots |
| `cu screenshot / ocr / click / type / key ...` | Anything else, or when the others can't see it | Pixels + OCR | Slower: screenshot -> look -> act |

## Install (once)
```bash
git clone https://github.com/ericxinqisu/linuse ~/linuse
cd ~/linuse
./install.sh            # add --cursor to register the MCP server in Cursor
cu doctor               # shows what works on this machine
```
`install.sh` (Ubuntu/Debian) installs `xdotool wmctrl tesseract-ocr python3-gi gir1.2-atspi-2.0
gnome-screenshot xclip wl-clipboard`, makes a venv in `.venv`, turns on desktop accessibility
(`toolkit-accessibility`) and links `~/.local/bin/cu`.

You also need **Google Chrome or Chromium** for `cu web` (Firefox can't be driven over CDP).

Then: Settings > Power > Screen Blank = Never, and turn off automatic screen lock, so the
desktop stays on and unlocked for the agent.

### X11 or Wayland?
Run `echo $XDG_SESSION_TYPE`.
- **x11** (choose "Ubuntu on Xorg" with the gear icon on the login screen): everything works.
  This is the recommended setup for Ubuntu 22.04 / 24.04.
- **wayland** (the Ubuntu default): `cu web` and `cu ui` work fully. Screenshots work
  (gnome-screenshot / grim / portal). Mouse and keyboard need `ydotool` 1.0+:
  `./install.sh --wayland`. That sets up a `ydotoold` service; Ubuntu 22.04's packaged ydotool
  is too old. For exact clicks, turn off mouse acceleration
  (`gsettings set org.gnome.desktop.peripherals.mouse accel-profile flat`) and, with display
  scaling, `export CU_SCALE=2` (for 200%). GNOME on Wayland doesn't let tools raise windows.
  Install the "Window Calls" GNOME extension to make `cu windows` / `cu focus` work there.
  On Ubuntu 25.10+ there is no Xorg session, so this is the path.

## Use with Cursor (MCP)
`./install.sh --cursor` adds this to `~/.cursor/mcp.json` (or add it yourself in Settings > MCP):
```json
{ "mcpServers": { "linuse": {
    "command": "/home/YOU/linuse/.venv/bin/python",
    "args": ["/home/YOU/linuse/mcp_server.py"] } } }
```
**Cursor on another computer (Mac/Windows) controlling this Linux box:** run the server over
SSH (key-based login, no password prompt):
```json
{ "mcpServers": { "linuse": {
    "command": "ssh",
    "args": ["YOU@ubuntu-box", "/home/YOU/linuse/.venv/bin/python /home/YOU/linuse/mcp_server.py"] } } }
```
The server finds the logged-in desktop by itself (DISPLAY, Wayland socket, D-Bus).

Tools (21): `screenshot mouse type_text press_keys ocr click_text windows launch doctor`,
`ui_apps ui_tree ui_text ui_click ui_type`, `web_open web_text web_elements web_click web_type
web_screenshot web_command`. Screenshots are shrunk to 1280 px wide (`CU_MCP_MAX_WIDTH`), and
mouse coordinates are in that image's pixels, so the model can click what it sees.
[.cursor/rules/linuse.mdc](.cursor/rules/linuse.mdc) is a rule you can copy into Cursor's
User Rules.

## Use with Grok bot (or any shell agent)
The bot runs `cu <command>` (or `~/linuse/cu <command>`) and reads the output. **Ask any AI to
write a guide for your bot**, like [GUIDE_EXAMPLE.md](GUIDE_EXAMPLE.md), and paste it into the
bot's instructions. If the bot reaches this PC over SSH, the commands still drive the desktop
that is logged in on the screen.

## Browser commands (`cu web <command>`)
    start [url] [--headless]    open the agent's Chrome (own profile in ./chrome-profile, port 9222)
    status | quit               is it running? / close it (logins are kept)
    open URL                    go to a page (starts Chrome if needed)
    text [--max N] [--selector] readable text of the page (all iframes)
    elements [--find s]         numbered links/buttons/inputs: [FRAME:INDEX] kind "label" -> href
    click ID | --text "label"   click by number or visible text
    type ID "text" [--enter]    fill an input (refuses password fields)
    select ID "option"          pick from a dropdown
    press KEY                   Enter, Tab, Control+a ...
    scroll N | back | wait --text "..." | wait --url part | shot [--full]
    tabs | newtab [URL] | url   (default tab = the visible one; --tab N to pick)

Sign in to your sites once yourself in that Chrome window (approve 2FA on your phone, tick
"remember this device"). The login stays in `chrome-profile/`. It never touches your normal
Chrome profile.

## App commands (`cu ui <command>`): accessibility tree
    apps                        running apps and their windows (* = active)
    tree [--app A] [--window W] [--find s] [--all]
                                numbered controls: [12] push button "Save" @640,480
    click ID | --name "Save"    press it (uses the control's own action; --mouse for a real click)
    type ID "text" [--enter] [--append]   set a text field (refuses password fields)
    focus ID                    give it keyboard focus
    text [--app A] [--max N]    all readable text in the window

Works without the window being in front, and on Wayland. Numbers change when the window
changes: run `cu ui tree` again after each action. Chrome, VS Code, Slack and other Electron
apps only show their contents if started with `--force-renderer-accessibility`. Qt apps need
`QT_ACCESSIBILITY=1` if they show nothing.

## Screen commands (`cu <command>`)
    screenshot [--out f.png] [--max-width N]   JSON with image path (saved in ./shots)
    size | windows | focus "Firefox" | launch "gnome-calculator"
    click X Y [--double] [--right] | move X Y | drag X1 Y1 X2 Y2
    type "text" [--enter] [--paste] | key ctrl+l [more keys...]
    scroll -5 [--x X --y Y]         negative = down (wheel notches)
    ocr [--find "Weekly Schedule"] [--json] [--words]   text lines with click coordinates
    click-text "Weekly Schedule"    OCR the screen and click that phrase (multi-word OK)
    doctor                          what works here and what is missing

## Safety
- A file named `STOP` in this folder makes every action refuse to run (`touch ~/linuse/STOP`).
- On X11, moving the mouse into the top-left corner of the screen aborts screen commands (failsafe).
- `web type` and `ui type` refuse password fields; the user types passwords and approves 2FA.
- Optional: rename `allowed_domains.example.txt` to `allowed_domains.txt` to restrict
  `web open` / `web newtab` to listed domains.
- It acts as you. Tell the bot to only READ, and never submit, pay, or change settings.
- The agent's Chrome listens on 127.0.0.1:9222 only, but anything running on this PC can use it.
- The `--wayland` setup runs `ydotoold` as root with its socket owned by you. Any program
  running as you can then type and click. Remove it with
  `sudo systemctl disable --now linuse-ydotoold`.

## Settings (environment variables)
`CU_SESSION=x11|wayland` (override detection), `CU_SCALE` (Wayland HiDPI pointer scale),
`CU_CHROME` (browser path), `CU_PROFILE` (browser profile dir), `CU_CDP_PORT` (default 9222),
`CU_MCP_MAX_WIDTH` (MCP screenshot width, default 1280).

## Files
`cu.py` CLI and screen mode | `backend.py` X11/Wayland input, screenshots, windows |
`ui.py` accessibility mode | `web.py` browser mode | `ocr.py` OCR lines/phrases |
`mcp_server.py` MCP server | `install.sh` | `tests/` (`python3 -m unittest discover tests`)
