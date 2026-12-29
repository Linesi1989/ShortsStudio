"""Offline editorial neo-noir visual card renderer for ShortsStudio (1080x1920 & 1920x1080)."""
from __future__ import annotations

from pathlib import Path
import textwrap
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

_INTER_DIR = Path.home() / ".local/share/fonts/Inter"
FONT_BOLD = _INTER_DIR / "InterDisplay-Bold.otf"
FONT_MED = _INTER_DIR / "Inter-Medium.otf"
FONT_REG = _INTER_DIR / "Inter-Regular.otf"
FALLBACK_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

GOLD = (255, 214, 10)
GOLD_DIM = (212, 168, 52)
TEXT_MAIN = (246, 248, 252)
TEXT_MUTED = (186, 198, 216)


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    for cand in (path, FALLBACK_FONT):
        if cand.is_file():
            return ImageFont.truetype(str(cand), size=size)
    return ImageFont.load_default()


def _cover_crop(img: Image.Image, w: int, h: int, *, focus_y: float = 0.5) -> Image.Image:
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - w) // 2)
    top = max(0, min(nh - h, int(round((nh - h) * focus_y))))
    return resized.crop((left, top, left + w, top + h))


def _tint_backdrop(img: Image.Image, accent: tuple[int, int, int], blur: float = 5.0, dark: float = 0.50) -> Image.Image:
    base = img.convert("RGB")
    if blur > 0:
        base = base.filter(ImageFilter.GaussianBlur(radius=blur))
    base = ImageEnhance.Brightness(base).enhance(dark)
    base = ImageEnhance.Contrast(base).enhance(1.16)
    overlay = Image.new("RGBA", base.size, (*accent, 34))
    out = Image.alpha_composite(base.convert("RGBA"), overlay)
    return out


def render_editorial_card(
    out_path: Path,
    *,
    backdrop_path: Path,
    kicker: str,
    headline: str,
    subline: str = "",
    badge: str = "",
    width: int = 1080,
    height: int = 1920,
    accent: tuple[int, int, int] = (24, 52, 86),
    focus_y: float = 0.45,
) -> Path:
    """Render a high-contrast dark-cinema editorial card with true RGBA compositing."""
    is_wide = width > height
    bg = _cover_crop(Image.open(backdrop_path), width, height, focus_y=focus_y)
    canvas = _tint_backdrop(bg, accent=accent, blur=1.8 if is_wide else 1.5, dark=0.76)

    # True RGBA overlay layer so backdrops shine through smoothly
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    # Gentle top and bottom readability vignettes
    for y in range(0, height, 6):
        alpha = 0
        if y < height * 0.42:
            alpha = int(115 * (1.0 - y / (height * 0.42)))
        if y > height * 0.62:
            alpha = max(alpha, int(175 * (y - height * 0.62) / (height * 0.38)))
        if alpha > 0:
            draw.rectangle([(0, y), (width, y + 6)], fill=(6, 10, 18, min(185, alpha)))

    # Frosted dark-obsidian glass card in upper safe zone (bottom karaoke subs stay 100% clear)
    pad_x = 120 if is_wide else 82
    card_top = 95 if is_wide else 225
    card_h = 415 if is_wide else 510
    card_box = [pad_x, card_top, width - pad_x, card_top + card_h]
    draw.rounded_rectangle(card_box, radius=30, fill=(9, 13, 22, 188), outline=(*GOLD, 195), width=3)

    # Top gold accent bar inside card
    draw.rounded_rectangle([pad_x + 44, card_top + 40, pad_x + 144, card_top + 48], radius=4, fill=(*GOLD, 255))

    f_kicker = _font(FONT_MED, 25 if is_wide else 28)
    f_badge = _font(FONT_BOLD, 25 if is_wide else 28)
    f_head = _font(FONT_BOLD, 64 if is_wide else 64)
    f_sub = _font(FONT_REG, 30 if is_wide else 32)

    tx = pad_x + 44
    ty = card_top + 68
    if kicker:
        draw.text((tx, ty), kicker.upper(), font=f_kicker, fill=(*GOLD, 255))
        ty += 48

    if badge:
        bw = int(draw.textlength(badge, font=f_badge)) + 40
        bx2 = width - pad_x - 44
        bx1 = bx2 - bw
        draw.rounded_rectangle([bx1, card_top + 34, bx2, card_top + 84], radius=22, fill=(*GOLD, 245))
        draw.text((bx1 + 20, card_top + 43), badge, font=f_badge, fill=(10, 14, 24, 255))

    wrap_chars = 32 if is_wide else 20
    for line in textwrap.wrap(headline, width=wrap_chars)[:3]:
        draw.text((tx, ty), line, font=f_head, fill=(*TEXT_MAIN, 255))
        ty += 76

    if subline:
        ty += 14
        sub_wrap = 56 if is_wide else 34
        for line in textwrap.wrap(subline, width=sub_wrap)[:3]:
            draw.text((tx, ty), line, font=f_sub, fill=(*TEXT_MUTED, 250))
            ty += 42

    brand_y = 44 if is_wide else 160
    f_brand = _font(FONT_MED, 22 if is_wide else 24)
    draw.text((pad_x, brand_y), "PSICOLOGÍA ESTRATÉGICA · MENTE & COMUNICACIÓN", font=f_brand, fill=(*GOLD_DIM, 225))

    final = Image.alpha_composite(canvas, layer).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_path, format="JPEG", quality=93, optimize=True)
    return out_path
