#!/usr/bin/env python3
"""Make the Linux icon set from the shared artwork (needs Pillow).

- io.github.bekkenes.tintito: the app icon (public/icons/icon-1024.png)
- io.github.bekkenes.tintito-tray: the mascot alone, transparent, for the
  tray, where a dark tile would look like a hole in a light panel

The pixel art is scaled with nearest-neighbour so it stays crisp.
"""

import re
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "linux/icons/hicolor"
APP_ID = "io.github.bekkenes.tintito"
APP_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
TRAY_SIZES = (16, 22, 24, 32, 48, 64)


def mascot():
  svg = (ROOT / "public/tintito-logo.svg").read_text()
  img = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
  for m in re.finditer(r'<rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)" fill="#([0-9a-f]{6})"', svg):
    x, y, w, h = (int(v) for v in m.groups()[:4])
    color = tuple(int(m.group(5)[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
    img.paste(color, (x, y, x + w, y + h))
  return img.crop(img.getbbox())


def square(img):
  side = max(img.size)
  out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
  out.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
  return out


def main():
  app = Image.open(ROOT / "public/icons/icon-1024.png").convert("RGBA")
  for size in APP_SIZES:
    d = OUT / f"{size}x{size}/apps"
    d.mkdir(parents=True, exist_ok=True)
    # 1024 is 40 art pixels on a grid; downscale smoothly below 64 so small
    # sizes do not lose whole rows, and keep it crisp above.
    resample = Image.NEAREST if size >= 128 else Image.LANCZOS
    app.resize((size, size), resample).save(d / f"{APP_ID}.png", optimize=True)
  tray = square(mascot())
  for size in TRAY_SIZES:
    d = OUT / f"{size}x{size}/apps"
    d.mkdir(parents=True, exist_ok=True)
    tray.resize((size, size), Image.NEAREST if size % tray.width == 0 else Image.LANCZOS).save(
      d / f"{APP_ID}-tray.png", optimize=True)
  return 0


if __name__ == "__main__":
  sys.exit(main())
