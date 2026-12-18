#!/usr/bin/env python3
"""Generate the ReThinking artwork used by build.sh, following the brand guide
(branding/brand-guide.webp): metallic gold emblem on a deep black field.

    python3 branding/make-branding.py

Writes PNGs (and GRUB fonts) into branding/. The generated files are committed,
so building the OS does not need Python, Pillow or these fonts.

The emblem comes from branding/logo-source.png. If that file is missing it is
cut out of the brand guide. To use a sharper master file of the emblem, save it
as branding/logo-source.png (transparent PNG, square) and run this again.
"""
import os
import subprocess
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "ReThinking"

# Brand guide palette
MIDNIGHT = (9, 9, 10)          # #09090A
GOLD = (225, 171, 70)          # #E1AB46 Champagne gold
IVORY = (248, 246, 240)        # #F8F6F0 Warm ivory
CHARCOAL = (34, 34, 37)        # #222225

# Brand type is Arial; Liberation Sans has the same letter widths and is free.
FONT_DIR = "/usr/share/fonts/truetype/liberation"
SANS_BOLD = os.path.join(FONT_DIR, "LiberationSans-Bold.ttf")
SANS = os.path.join(FONT_DIR, "LiberationSans-Regular.ttf")

GUIDE = os.path.join(HERE, "brand-guide.webp")
GUIDE_EMBLEM_BOX = (160, 368, 573, 789)   # where the core mark sits in the guide
LOGO_SOURCE = os.path.join(HERE, "logo-source.png")


def out(*parts):
    path = os.path.join(HERE, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def extract_emblem():
    """Cut the emblem out of the brand guide and make its dark field transparent.

    The guide shows the mark on a near-black card. Each pixel is "un-mixed" from
    that card colour, so the gold keeps its exact colour and soft edges, and the
    result can be placed on any dark background."""
    im = Image.open(GUIDE).convert("RGB").crop(GUIDE_EMBLEM_BOX)
    w, h = im.size
    # Card colour: median of the corners.
    corners = [im.getpixel(p) for p in [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
    res = Image.new("RGBA", im.size)
    src, dst = im.load(), res.load()
    for y in range(h):
        for x in range(w):
            c = src[x, y]
            a = max((c[i] - bg[i]) / (255 - bg[i]) for i in range(3))
            a = 0.0 if a < 0.03 else min(1.0, a)
            if a == 0:
                dst[x, y] = (0, 0, 0, 0)
            else:
                col = tuple(max(0, min(255, int((c[i] - bg[i] * (1 - a)) / a))) for i in range(3))
                dst[x, y] = col + (int(a * 255),)
    # Keep only the circle (drops stray card-edge pixels).
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).ellipse((1, 1, w - 2, h - 2), fill=255)
    alpha = Image.composite(res.getchannel("A"), Image.new("L", im.size, 0), mask)
    res.putalpha(alpha)
    res = res.crop(res.getbbox())
    side = max(res.size)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.alpha_composite(res, ((side - res.width) // 2, (side - res.height) // 2))
    sq.save(LOGO_SOURCE)


def emblem(size):
    """The core mark: gold R + rising arrow + circular ring, on transparency."""
    if not os.path.exists(LOGO_SOURCE):
        extract_emblem()
    logo = Image.open(LOGO_SOURCE).convert("RGBA")
    return logo.resize((size, size), Image.LANCZOS)


def text_image(text, height, font_path, colour, tracking=0.0):
    """Text drawn large then reduced, cropped to its ink, on transparency."""
    s = 4
    font = ImageFont.truetype(font_path, height * s)
    spacing = int(height * s * tracking)
    total = sum(font.getlength(ch) for ch in text) + spacing * (len(text) - 1)
    asc, desc = font.getmetrics()
    mask = Image.new("L", (int(total) + 8 * s, asc + desc), 0)
    d = ImageDraw.Draw(mask)
    x = 4 * s
    for ch in text:
        d.text((x, 0), ch, font=font, fill=255)
        x += font.getlength(ch) + spacing
    mask = mask.crop(mask.getbbox())
    img = Image.new("RGBA", mask.size, colour + (255,))
    img.putalpha(mask)
    return img.resize((max(1, img.width // s), max(1, img.height // s)), Image.LANCZOS)


def wordmark(height):
    """"ReThinking" in Warm ivory, Arial Bold style (as the guide's headline)."""
    return text_image(NAME, height, SANS_BOLD, IVORY)


def lockup(emblem_size, word_height, gap):
    """Emblem above the wordmark, with clear space between them."""
    e = emblem(emblem_size)
    w = wordmark(word_height)
    width = max(e.width, w.width)
    height = e.height + gap + w.height
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    img.alpha_composite(e, ((width - e.width) // 2, 0))
    img.alpha_composite(w, ((width - w.width) // 2, e.height + gap))
    return img


def background(size, glow_center=None):
    """Deep black field, a faint warm light behind the mark, and the guide's
    champagne-gold bar along the top edge."""
    w, h = size
    cx, cy = glow_center or (w // 2, h // 2)
    bg = Image.new("RGB", size, MIDNIGHT)
    g = Image.new("L", size, 0)
    r = int(min(w, h) * 0.42)
    ImageDraw.Draw(g).ellipse((cx - r, cy - r, cx + r, cy + r), fill=70)
    g = g.filter(ImageFilter.GaussianBlur(r // 2))
    bg = Image.composite(Image.new("RGB", size, (40, 30, 12)), bg, g).convert("RGBA")
    ImageDraw.Draw(bg).rectangle((0, 0, w, max(4, h // 110)), fill=GOLD + (255,))
    return bg


def main():
    # Logo files
    lockup(360, 56, 28).save(out("logo.png"))
    emblem(256).save(out("emblem.png"))

    # Desktop wallpaper (also the login-screen background)
    w, h = 1920, 1080
    wp = background((w, h), glow_center=(w // 2, int(h * 0.44)))
    lk = lockup(int(h * 0.30), int(h * 0.05), int(h * 0.03))
    top = (h - lk.height) // 2 - int(h * 0.03)
    wp.alpha_composite(lk, ((w - lk.width) // 2, top))
    tag = text_image("A clear, confident identity built around a rising idea.",
                     int(h * 0.017), SANS, (150, 146, 138))
    wp.alpha_composite(tag, ((w - tag.width) // 2, top + lk.height + int(h * 0.03)))
    wp.convert("RGB").save(out("wallpaper.png"), optimize=True)

    # Boot menu (GRUB) background: emblem and name at the top, menu below
    gb = background((w, h), glow_center=(w // 2, int(h * 0.22)))
    e = emblem(int(h * 0.22))
    gb.alpha_composite(e, ((w - e.width) // 2, int(h * 0.07)))
    wm = wordmark(int(h * 0.045))
    gb.alpha_composite(wm, ((w - wm.width) // 2, int(h * 0.07) + e.height + int(h * 0.025)))
    # A Charcoal card behind the menu, like the panels in the brand guide. The
    # theme puts the menu and GRUB's loading text area on top of it.
    d = ImageDraw.Draw(gb)
    d.rounded_rectangle((int(w * 0.25), int(h * 0.47), int(w * 0.75), int(h * 0.86)),
                        radius=int(h * 0.018), fill=CHARCOAL + (255,), outline=(58, 54, 46, 255), width=2)
    gb.convert("RGB").save(out("grub", "background.png"), optimize=True)
    # Selected menu entry: a champagne-gold bar
    for n, wd in (("c", 8), ("w", 6), ("e", 6)):
        Image.new("RGBA", (wd, 36), GOLD + (255,)).save(out("grub", f"select_{n}.png"))

    # Boot splash (Plymouth)
    lockup(240, 36, 22).save(out("plymouth", "logo.png"))
    Image.new("RGBA", (4, 4), GOLD + (255,)).save(out("plymouth", "bar.png"))
    Image.new("RGBA", (4, 4), CHARCOAL + (255,)).save(out("plymouth", "bar-bg.png"))

    # GRUB fonts (Arial-compatible)
    for old in os.listdir(out("grub")):
        if old.endswith(".pf2"):
            os.remove(out("grub", old))
    for size in (16, 20):
        subprocess.run(["grub-mkfont", "-s", str(size), "-o", out("grub", f"sans_{size}.pf2"), SANS], check=True)
    # Small monospace font for GRUB's text area: GRUB makes that area at least
    # 80x24 characters, so this keeps it inside the menu card.
    subprocess.run(["grub-mkfont", "-s", "12", "-o", out("grub", "mono_12.pf2"),
                    os.path.join(FONT_DIR, "LiberationMono-Regular.ttf")], check=True)
    print("Branding written to", HERE)


if __name__ == "__main__":
    main()
