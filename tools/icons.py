#!/usr/bin/env python3
"""Make the app icons from assets/tito-badge.png (needs Pillow).

Writes assets/tito-grid.json, the start screen portrait as colours for the demo
MUD, and public/icons/: icon-*.png, the badge on a dark ground and inside the
safe zone for maskable icons, and badge.png, the badge alone for the app bar.
Then run tools/android_icons.py and linux/tools/icons.py for the native apps.
"""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BACKGROUND = "#101723"


def badge(size):
    """The badge, trimmed to its edge, as a size x size transparent image."""
    img = Image.open(ROOT / "assets/tito-badge.png").convert("RGBA")
    # Ignore near-invisible pixels in the cut-out's margin.
    box = img.getchannel("A").point(lambda a: 255 if a > 32 else 0).getbbox()
    side = max(box[2] - box[0], box[3] - box[1])
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    left, top = cx - side // 2, cy - side // 2
    return img.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)


def on_canvas(size, badge_size, background=(0, 0, 0, 0)):
    out = Image.new("RGBA", (size, size), background)
    art = badge(badge_size)
    out.alpha_composite(art, ((size - badge_size) // 2, (size - badge_size) // 2))
    return out


def main():
    out = ROOT / "public/icons"
    for size in (180, 192, 512):
        on_canvas(size, round(size * 0.8), BACKGROUND).save(out / f"icon-{size}.png", optimize=True)
    badge(162).save(out / "badge.png", optimize=True)

    portrait = Image.open(ROOT / "public/tito.png").convert("RGBA")
    grid = [[None if a < 110 else f"#{r:02x}{g:02x}{b:02x}"
             for r, g, b, a in (portrait.getpixel((x, y)) for x in range(portrait.width))]
            for y in range(portrait.height)]
    (ROOT / "assets/tito-grid.json").write_text(json.dumps(grid, separators=(",", ":")))


if __name__ == "__main__":
    main()
