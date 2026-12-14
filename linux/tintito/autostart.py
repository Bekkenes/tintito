"""Start-at-login through an XDG autostart entry.

~/.config/autostart/<app id>.desktop works on GNOME, Plasma, Xfce, and on
Hyprland/Sway sessions started by uwsm or systemd (Omarchy uses uwsm). The
entry runs `tintito --hidden` when "start hidden" is on.
"""

import os
from pathlib import Path

from . import APP_ID

MARKER = "X-TinTito-Autostart=true"


def autostart_path(env=None):
  env = os.environ if env is None else env
  config = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
  return config / "autostart" / f"{APP_ID}.desktop"


def read(env=None):
  """(enabled, hidden) from the current autostart entry."""
  try:
    text = autostart_path(env).read_text(encoding="utf-8")
  except OSError:
    return False, False
  lines = text.splitlines()
  disabled = any(l.strip().lower() in ("hidden=true", "x-gnome-autostart-enabled=false") for l in lines)
  hidden = any(l.startswith("Exec=") and "--hidden" in l for l in lines)
  return not disabled, hidden


def entry(command, hidden):
  exec_line = f"{command} --hidden" if hidden else command
  return "\n".join([
    "[Desktop Entry]",
    "Type=Application",
    "Name=TinTito",
    "Comment=Start TinTito when you log in",
    f"Exec={exec_line}",
    f"Icon={APP_ID}",
    "Terminal=false",
    "X-GNOME-Autostart-enabled=true",
    MARKER,
    "",
  ])


def write(enabled, hidden, command="tintito", env=None):
  """Turn start-at-login on or off. Only removes an entry TinTito wrote."""
  path = autostart_path(env)
  if enabled:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(entry(command, hidden), encoding="utf-8")
    os.replace(tmp, path)
    return
  try:
    text = path.read_text(encoding="utf-8")
  except OSError:
    return
  if MARKER in text:
    path.unlink(missing_ok=True)
  else:
    # Someone wrote their own entry; switch it off instead of deleting it.
    lines = [l for l in text.splitlines() if not l.lower().startswith("hidden=")]
    lines.append("Hidden=true")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
