#!/usr/bin/env bash
# linuse installer for Ubuntu / Debian (on other distros install the same packages by hand).
#
#   ./install.sh             system packages, Python venv, accessibility on, the `cu` command
#   ./install.sh --wayland   also run ydotoold so mouse/keyboard work on Wayland
#   ./install.sh --cursor    also add the linuse MCP server to ~/.cursor/mcp.json
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WAYLAND=0; CURSOR=0
for a in "$@"; do
  case "$a" in
    --wayland) WAYLAND=1 ;;
    --cursor) CURSOR=1 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $a"; exit 1 ;;
  esac
done
say() { printf '\n== %s\n' "$*"; }

if command -v apt-get >/dev/null; then
  say "System packages (needs sudo)"
  sudo apt-get update -qq
  sudo apt-get install -y python3 python3-venv python3-pip python3-gi gir1.2-atspi-2.0 \
    at-spi2-core xdotool wmctrl xclip wl-clipboard tesseract-ocr gnome-screenshot libgtk-3-bin
  if [ "$WAYLAND" = 1 ]; then
    sudo apt-get install -y ydotool grim || sudo apt-get install -y ydotool
  fi
else
  echo "Not an apt system. Install: xdotool wmctrl xclip wl-clipboard tesseract python3-gobject"
  echo "at-spi2-core (+ ydotool on Wayland), then re-run this script to make the venv."
fi

say "Python environment ($DIR/.venv)"
# --system-site-packages so the venv sees python3-gi (AT-SPI) from apt
python3 -m venv --system-site-packages "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q pillow mss pytesseract playwright
"$DIR/.venv/bin/pip" install -q "mcp>=1.2,<2" || echo "!! MCP server (for Cursor) needs Python 3.10+; the CLI still works."
# Playwright only attaches to your installed Chrome, so no browser download is needed.

say "Accessibility on (lets cu ui read Qt, Chrome and other apps)"
gsettings set org.gnome.desktop.interface toolkit-accessibility true 2>/dev/null \
  || echo "(could not set it now; run this from the desktop: gsettings set org.gnome.desktop.interface toolkit-accessibility true)"

say "The cu command"
mkdir -p "$HOME/.local/bin"
ln -sf "$DIR/cu" "$HOME/.local/bin/cu"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) echo "cu -> $DIR/cu" ;;
  *) echo "cu -> $DIR/cu   (open a new terminal, or log out and in, so ~/.local/bin is on PATH)" ;;
esac

if ! command -v google-chrome >/dev/null && ! command -v chromium >/dev/null \
   && ! command -v chromium-browser >/dev/null && [ ! -x /snap/bin/chromium ] \
   && ! command -v microsoft-edge >/dev/null && ! command -v brave-browser >/dev/null; then
  say "No Chrome/Chromium found - web mode needs one (Firefox can't be driven this way)"
  echo "  Google Chrome: download the .deb from https://www.google.com/chrome/ then"
  echo "                 sudo apt install ./google-chrome-stable_current_amd64.deb"
  echo "  or Chromium:   sudo snap install chromium"
fi

if [ "$WAYLAND" = 1 ]; then
  say "ydotoold (Wayland mouse/keyboard)"
  ver="$(dpkg-query -W -f='${Version}' ydotool 2>/dev/null || echo unknown)"
  case "$ver" in
    0.*) echo "!! ydotool $ver from apt is too old (need 1.0+). Build it from"
         echo "   https://github.com/ReimuNotMoe/ydotool or choose 'Ubuntu on Xorg' at login." ;;
  esac
  YD="$(command -v ydotoold || true)"
  if [ -n "$YD" ]; then
    sudo tee /etc/systemd/system/linuse-ydotoold.service >/dev/null <<EOF
[Unit]
Description=ydotoold for linuse (virtual input device; socket owned by $USER)

[Service]
ExecStart=$YD --socket-path=/tmp/.ydotool_socket --socket-own=$(id -u):$(id -g)
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
    sudo systemctl daemon-reload
    sudo systemctl enable --now linuse-ydotoold.service
    sudo systemctl --no-pager --lines=3 status linuse-ydotoold.service || true
    echo "Tip: for exact clicks on Wayland turn off mouse acceleration:"
    echo "  gsettings set org.gnome.desktop.peripherals.mouse accel-profile flat"
    echo "With display scaling (e.g. 200%), also export CU_SCALE=2."
  else
    echo "!! ydotoold not found."
  fi
fi

if [ "$CURSOR" = 1 ]; then
  say "Cursor MCP config (~/.cursor/mcp.json)"
  "$DIR/.venv/bin/python" - "$DIR" <<'EOF'
import json, sys, shutil
from pathlib import Path
d = sys.argv[1]
p = Path.home() / ".cursor" / "mcp.json"
p.parent.mkdir(exist_ok=True)
cfg = {}
if p.exists():
    shutil.copy(p, p.with_suffix(".json.bak"))
    cfg = json.loads(p.read_text() or "{}")
cfg.setdefault("mcpServers", {})["linuse"] = {
    "command": f"{d}/.venv/bin/python", "args": [f"{d}/mcp_server.py"]}
p.write_text(json.dumps(cfg, indent=2) + "\n")
print(f"added 'linuse' to {p}. Restart Cursor (or toggle it in Settings > MCP).")
EOF
fi

say "Check"
"$DIR/cu" doctor || true
echo
echo "Next: cu web open https://example.com   |   cu ui tree   |   cu screenshot"
