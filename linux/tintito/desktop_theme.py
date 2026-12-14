"""Read the desktop's colour theme and turn it into TinTito CSS variables.

Today this knows Omarchy: the current theme lives in
~/.local/state/omarchy/current/theme (newer) or ~/.config/omarchy/current/theme
(older), as colors.toml, or as alacritty.toml for themes that predate it.
Other desktops simply get no "Desktop" theme. No GTK here, so it is tested
on its own.
"""

import os
import re
import tomllib
from pathlib import Path

HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def theme_dirs(home=None, env=None):
  """Candidate directories for the current desktop theme, best first."""
  env = os.environ if env is None else env
  home = Path(home or Path.home())
  dirs = []
  if env.get("TINTITO_THEME_DIR"):
    dirs.append(Path(env["TINTITO_THEME_DIR"]))
  state = Path(env.get("XDG_STATE_HOME") or home / ".local/state")
  config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
  dirs.append(state / "omarchy/current/theme")
  dirs.append(config / "omarchy/current/theme")
  return dirs


def watch_paths(home=None, env=None):
  """Directories to watch for theme switches: each theme dir and its parent."""
  out = []
  for d in theme_dirs(home, env):
    out.append(d.parent)
    out.append(d)
  return out


def _hex(value):
  if not isinstance(value, str):
    return None
  m = HEX.match(value.strip().replace("0x", "#"))
  return "#" + m.group(1).lower() if m else None


def _rgb(h):
  return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
  """Blend hex colour a towards b by t (0..1)."""
  ra, rb = _rgb(a), _rgb(b)
  return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ra, rb))


def rgba(h, alpha):
  r, g, b = _rgb(h)
  return f"rgba({r}, {g}, {b}, {alpha})"


def luminance(h):
  def ch(c):
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
  r, g, b = (ch(c) for c in _rgb(h))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _from_alacritty(data):
  colors = data.get("colors", {})
  primary = colors.get("primary", {})
  normal = colors.get("normal", {})
  bright = colors.get("bright", {})
  out = {
    "background": primary.get("background"),
    "foreground": primary.get("foreground"),
    "muted": bright.get("black"),
    "bright_foreground": bright.get("white"),
  }
  for name in ("red", "green", "yellow", "blue", "magenta", "cyan"):
    out[name] = normal.get(name)
    out["bright_" + name] = bright.get(name)
  sel = colors.get("selection", {})
  out["selection"] = sel.get("background")
  out["accent"] = normal.get("blue")
  return out


def read_palette(theme_dir):
  """Raw colour names from a theme directory, or None."""
  theme_dir = Path(theme_dir)
  for name, convert in (("colors.toml", lambda d: d), ("alacritty.toml", _from_alacritty)):
    path = theme_dir / name
    try:
      with open(path, "rb") as f:
        data = convert(tomllib.load(f))
    except (OSError, tomllib.TOMLDecodeError):
      continue
    palette = {k: _hex(v) for k, v in data.items() if _hex(v)}
    mode = data.get("mode") if isinstance(data.get("mode"), str) else None
    if palette.get("background") and palette.get("foreground"):
      if mode:
        palette["mode"] = mode
      return palette
  return None


def theme_name(theme_dir):
  theme_dir = Path(theme_dir)
  for candidate in (theme_dir.parent / "theme.name", theme_dir / "theme.name"):
    try:
      name = candidate.read_text(encoding="utf-8").strip()
    except OSError:
      continue
    if name:
      return pretty(name)
  try:
    target = theme_dir.resolve().name
  except OSError:
    target = ""
  return pretty(target) if target and target != "theme" else ""


def pretty(slug):
  return " ".join(w.capitalize() for w in re.split(r"[-_ ]+", slug) if w)


def css_vars(p):
  """Map an Omarchy palette onto the variables in public/style.css."""
  bg, fg = p["background"], p["foreground"]
  dark = p.get("mode", "dark" if luminance(bg) < 0.35 else "light") != "light"
  accent = p.get("accent") or p.get("blue") or fg
  muted = p.get("dark_foreground") or mix(fg, bg, 0.4)
  faint = p.get("muted") or mix(fg, bg, 0.6)
  page = p.get("dark_background") or mix(bg, "#000000" if dark else "#ffffff", 0.25)
  surface = p.get("lighter_background") or mix(bg, fg, 0.06)
  bright = p.get("bright_foreground") or fg

  def c(name, fallback):
    return p.get(name) or fallback

  ink = bg if luminance(accent) > 0.25 else "#ffffff"
  v = {
    "--bg": page,
    "--bg-2": mix(page, bg, 0.5),
    "--surface": surface,
    "--surface-2": mix(surface, fg, 0.05),
    "--surface-3": mix(surface, fg, 0.1),
    "--border": mix(bg, fg, 0.16),
    "--border-strong": mix(bg, fg, 0.28),
    "--fg": fg,
    "--muted": muted,
    "--faint": faint,
    "--accent": accent,
    "--accent-2": mix(accent, bright, 0.3),
    "--accent-ink": ink,
    "--steel": c("blue", accent),
    "--success": c("green", accent),
    "--warning": c("yellow", accent),
    "--error": c("red", accent),
    "--term-bg": bg,
    "--term-fg": fg,
    "--term-selection": rgba(p["selection"], 0.9) if p.get("selection") else rgba(accent, 0.24),
    "--dot": rgba(fg, 0.08),
    "--shadow": "0 22px 60px rgba(0, 0, 0, 0.42)" if dark else "0 22px 60px rgba(0, 0, 0, 0.16)",
  }
  # The same ANSI mapping Omarchy uses for its terminals.
  ansi = [
    c("black", mix(bg, fg, 0.12) if dark else mix(fg, bg, 0.2)),
    c("red", "#e06c75"), c("green", "#98c379"), c("yellow", "#e5c07b"),
    c("blue", "#61afef"), c("magenta", "#c678dd"), c("cyan", "#56b6c2"), fg,
    faint,
  ]
  for name in ("red", "green", "yellow", "blue", "magenta", "cyan"):
    ansi.append(c("bright_" + name, ansi[["red", "green", "yellow", "blue", "magenta", "cyan"].index(name) + 1]))
  ansi.append(bright)
  for i, color in enumerate(ansi):
    v[f"--ansi-{i}"] = color
  return {"mode": "dark" if dark else "light", "vars": v}


def current_theme(home=None, env=None):
  """{'name', 'mode', 'source', 'vars'} for the desktop theme, or None."""
  for d in theme_dirs(home, env):
    palette = read_palette(d)
    if palette:
      result = css_vars(palette)
      result["name"] = theme_name(d)
      result["source"] = "omarchy"
      return result
  return None
