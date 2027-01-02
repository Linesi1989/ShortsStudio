"""Fast kinetic spring-physics motion graphics renderer for ShortsStudio (PIL -> FFmpeg pipe, 30 FPS).

Optimized for thermal-safe CPU rendering (~6-10x faster than full-frame RGBA redraw):
- Pre-composites backdrop + tint + vignette ONCE into an RGB parallax canvas
- Renders animated card + typography only inside its compact bounding box (not full 1080x1920)
- Caches the completed static card RGBA layer after t >= 0.72s (~94% of frames)
- Draws the live gold progress bar directly in RGB on each frame
"""
from __future__ import annotations

import math
from pathlib import Path
import subprocess
import textwrap
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from card_renderer import FALLBACK_FONT, FONT_BOLD, FONT_MED, FONT_REG, GOLD, GOLD_DIM, TEXT_MAIN, TEXT_MUTED

FPS = 30
PAPER_BG = (244, 242, 236)
PAPER_GRID = (224, 220, 210)
PAPER_INK = (18, 22, 30)
PAPER_RED = (200, 30, 30)
PAPER_MUTED = (86, 94, 108)


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    for cand in (path, FALLBACK_FONT):
        if cand.is_file():
            return ImageFont.truetype(str(cand), size=size)
    return ImageFont.load_default()


def _ease_out_cubic(t: float) -> float:
    x = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - x) ** 3


def _ease_out_back(t: float, overshoot: float = 1.15) -> float:
    x = max(0.0, min(1.0, t))
    c3 = overshoot + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + overshoot * ((x - 1.0) ** 2)


def _prepare_backdrop_rgb(backdrop_path: Path, width: int, height: int, accent: tuple[int, int, int]) -> Image.Image:
    """Pre-render oversized darkened, tinted, and vignetted RGB backdrop ONCE for zero-overhead parallax."""
    pad = 80
    tw, th = width + pad, height + pad
    img = Image.open(backdrop_path).convert("RGB")
    iw, ih = img.size
    scale = max(tw / iw, th / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - tw) // 2)
    top = max(0, (nh - th) // 2)
    cropped = resized.crop((left, top, left + tw, top + th))
    blurred = cropped.filter(ImageFilter.GaussianBlur(radius=1.6))
    dark = ImageEnhance.Brightness(blurred).enhance(0.72)
    contrast = ImageEnhance.Contrast(dark).enhance(1.16)
    base = Image.alpha_composite(contrast.convert("RGBA"), Image.new("RGBA", (tw, th), (*accent, 38)))

    # Bake vertical readability vignette directly onto oversized canvas once
    vig = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    draw = ImageDraw.Draw(vig, "RGBA")
    for y in range(0, th, 8):
        alpha = 0
        if y < th * 0.42:
            alpha = int(120 * (1.0 - y / (th * 0.42)))
        if y > th * 0.60:
            alpha = max(alpha, int(185 * (y - th * 0.60) / (th * 0.40)))
        if alpha > 0:
            draw.rectangle([(0, y), (tw, y + 8)], fill=(6, 10, 18, min(190, alpha)))
    return Image.alpha_composite(base, vig).convert("RGB")


def _build_paper_canvas_rgb(width: int, height: int) -> Image.Image:
    im = Image.new("RGB", (width, height), PAPER_BG)
    dr = ImageDraw.Draw(im)
    step = 48
    for x in range(0, width, step):
        dr.line([(x, 0), (x, height)], fill=PAPER_GRID, width=1)
    for y in range(0, height, step):
        dr.line([(0, y), (width, y)], fill=PAPER_GRID, width=1)
    return im


def _render_card_box(
    *,
    card_w: int,
    card_h: int,
    t: float,
    is_paper: bool,
    accent_col: tuple[int, int, int],
    ink_col: tuple[int, int, int],
    sub_col: tuple[int, int, int],
    kicker: str,
    badge: str,
    head_lines: list[str],
    sub_lines: list[str],
    f_kicker,
    f_badge,
    f_head,
    f_sub,
) -> tuple[Image.Image, float]:
    """Render ONLY the compact card bounding box (card_w x card_h) with clean alpha."""
    box = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(box, "RGBA")
    txt_ov = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(txt_ov, "RGBA")

    c_alpha = _ease_out_cubic(t / 0.28)
    draw.rounded_rectangle(
        [0, 0, card_w - 1, card_h - 1],
        radius=30,
        fill=(255, 255, 255, int(238 * c_alpha)) if is_paper else (9, 13, 22, int(192 * c_alpha)),
        outline=(*accent_col, int(215 * c_alpha)),
        width=3,
    )

    bar_w = int(round(118 * _ease_out_cubic((t - 0.08) / 0.40)))
    if bar_w > 6 and c_alpha > 0.05:
        tdraw.rounded_rectangle([44, 40, 44 + bar_w, 48], radius=4, fill=(*accent_col, int(255 * c_alpha)))

    if badge:
        b_a = _ease_out_cubic((t - 0.14) / 0.28)
        if b_a > 0.04:
            bw = int(tdraw.textlength(badge, font=f_badge)) + 40
            bx2 = card_w - 44
            bx1 = bx2 - bw
            tdraw.rounded_rectangle([bx1, 34, bx2, 84], radius=22, fill=(*accent_col, int(245 * b_a)))
            badge_txt_col = (255, 255, 255) if is_paper else (10, 14, 24)
            tdraw.text((bx1 + 20, 43), badge, font=f_badge, fill=(*badge_txt_col, int(255 * b_a)))

    tx, ty = 44, 68
    if kicker:
        k_a = _ease_out_cubic((t - 0.10) / 0.28)
        k_dx = int(round((1.0 - k_a) * 18))
        if k_a > 0.04:
            tdraw.text((tx + k_dx, ty), kicker.upper(), font=f_kicker, fill=(*accent_col, int(255 * k_a)))
        ty += 48

    for li, line in enumerate(head_lines):
        h_a = _ease_out_cubic((t - (0.18 + li * 0.09)) / 0.30)
        h_dy = int(round((1.0 - h_a) * 20))
        if h_a > 0.04:
            if is_paper and li == len(head_lines) - 1 and " " in line:
                lead, kw = line.rsplit(" ", 1)
                tdraw.text((tx, ty + h_dy), lead + " ", font=f_head, fill=(*ink_col, int(255 * h_a)))
                kw_x = tx + int(tdraw.textlength(lead + " ", font=f_head))
                tdraw.text((kw_x, ty + h_dy), kw, font=f_head, fill=(*PAPER_RED, int(255 * h_a)))
            else:
                tdraw.text((tx, ty + h_dy), line, font=f_head, fill=(*ink_col, int(255 * h_a)))
        ty += 74

    if sub_lines:
        ty += 12
        s_a = _ease_out_cubic((t - 0.36) / 0.32)
        s_dy = int(round((1.0 - s_a) * 14))
        for line in sub_lines:
            if s_a > 0.04:
                tdraw.text((tx, ty + s_dy), line, font=f_sub, fill=(*sub_col, int(250 * s_a)))
            ty += 40

    # Progress bar track baked into box
    if c_alpha > 0.05:
        track_col = (18, 22, 30, int(34 * c_alpha)) if is_paper else (255, 255, 255, int(42 * c_alpha))
        tdraw.rounded_rectangle([44, card_h - 26, card_w - 44, card_h - 20], radius=3, fill=track_col)

    return Image.alpha_composite(box, txt_ov), c_alpha


def render_kinetic_card_clip(
    out_mp4: Path,
    *,
    backdrop_path: Path,
    kicker: str,
    headline: str,
    subline: str = "",
    badge: str = "",
    duration: float = 8.0,
    scene_idx: int = 0,
    width: int = 1080,
    height: int = 1920,
    accent: tuple[int, int, int] = (24, 52, 86),
    theme: str = "dark_gold",
    fps: int = FPS,
) -> Path:
    """Stream animated composited RGB frames directly into ffmpeg H.264 MP4 (~6-10x faster)."""
    is_wide = width > height
    is_paper = str(theme or "").strip().lower() == "editorial_paper"
    n_frames = max(fps, int(round(duration * fps)))
    paper_base = _build_paper_canvas_rgb(width, height) if is_paper else None
    bg_big = None if is_paper else _prepare_backdrop_rgb(backdrop_path, width, height, accent)

    pad_x = 120 if is_wide else 82
    card_top_final = 95 if is_wide else 225
    card_h = 415 if is_wide else 470
    card_w = width - 2 * pad_x

    f_kicker = _font(FONT_MED, 25 if is_wide else 28)
    f_badge = _font(FONT_BOLD, 25 if is_wide else 28)
    f_head = _font(FONT_BOLD, 62 if is_wide else 60)
    f_sub = _font(FONT_REG, 30 if is_wide else 31)
    f_brand = _font(FONT_MED, 22 if is_wide else 24)

    head_lines = textwrap.wrap(headline, width=32 if is_wide else 20)[:3]
    sub_lines = textwrap.wrap(subline, width=56 if is_wide else 34)[:3] if subline else []

    accent_col = PAPER_RED if is_paper else GOLD
    brand_col = PAPER_MUTED if is_paper else GOLD_DIM
    ink_col = PAPER_INK if is_paper else TEXT_MAIN
    sub_col = PAPER_MUTED if is_paper else TEXT_MUTED

    hdr_txt = f"// 0{scene_idx + 1} — {(kicker or 'análisis').lower()}" if is_paper else "PSICOLOGÍA ESTRATÉGICA · MENTE & COMUNICACIÓN"
    brand_y = 44 if is_wide else 160

    # Pre-render static full-opacity brand header strip & completed card (reused for ~94% of frames!)
    brand_strip = Image.new("RGBA", (card_w, 44), (0, 0, 0, 0))
    ImageDraw.Draw(brand_strip, "RGBA").text((0, 0), hdr_txt, font=f_brand, fill=(*brand_col, 225))
    static_card, _ = _render_card_box(
        card_w=card_w, card_h=card_h, t=2.0, is_paper=is_paper,
        accent_col=accent_col, ink_col=ink_col, sub_col=sub_col,
        kicker=kicker, badge=badge, head_lines=head_lines, sub_lines=sub_lines,
        f_kicker=f_kicker, f_badge=f_badge, f_head=f_head, f_sub=f_sub,
    )

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-threads", "4",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps),
        "-i", "pipe:0",
        "-c:v", "libx264", "-preset", "superfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-an",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    pb_x1, pb_x2 = pad_x + 44, pad_x + card_w - 44

    try:
        for fi in range(n_frames):
            t = fi / float(fps)
            prog = fi / max(1.0, float(n_frames - 1))

            if is_paper and paper_base is not None:
                frame = paper_base.copy()
            else:
                dx = int(round(40 + (32 * prog if scene_idx % 2 == 0 else -32 * prog)))
                dy = int(round(40 + (22 * math.sin(prog * math.pi))))
                frame = bg_big.crop((dx, dy, dx + width, dy + height))

            if t >= 0.72:
                # Fast path (94% of frames): single C-level paste of cached brand + card
                frame.paste(brand_strip, (pad_x, brand_y), brand_strip)
                frame.paste(static_card, (pad_x, card_top_final), static_card)
                pb_y = card_top_final + card_h - 26
                pb_fill = pb_x1 + max(8, int(round((pb_x2 - pb_x1) * prog)))
                ImageDraw.Draw(frame).rounded_rectangle([pb_x1, pb_y, pb_fill, pb_y + 6], radius=3, fill=accent_col)
            else:
                brand_a = int(225 * _ease_out_cubic(t / 0.30))
                if brand_a > 6:
                    b_tmp = Image.new("RGBA", (card_w, 44), (0, 0, 0, 0))
                    ImageDraw.Draw(b_tmp, "RGBA").text((0, 0), hdr_txt, font=f_brand, fill=(*brand_col, brand_a))
                    frame.paste(b_tmp, (pad_x, brand_y), b_tmp)

                c_anim = _ease_out_back(t / 0.45, overshoot=0.65)
                ct = card_top_final + int(round((1.0 - c_anim) * 56))
                card_img, c_alpha = _render_card_box(
                    card_w=card_w, card_h=card_h, t=t, is_paper=is_paper,
                    accent_col=accent_col, ink_col=ink_col, sub_col=sub_col,
                    kicker=kicker, badge=badge, head_lines=head_lines, sub_lines=sub_lines,
                    f_kicker=f_kicker, f_badge=f_badge, f_head=f_head, f_sub=f_sub,
                )
                frame.paste(card_img, (pad_x, ct), card_img)
                if c_alpha > 0.05:
                    pb_y = ct + card_h - 26
                    pb_fill = pb_x1 + max(8, int(round((pb_x2 - pb_x1) * prog)))
                    ImageDraw.Draw(frame).rounded_rectangle([pb_x1, pb_y, pb_fill, pb_y + 6], radius=3, fill=accent_col)

            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
    stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait(timeout=180)
    if rc != 0:
        raise RuntimeError(f"motion_renderer ffmpeg failed (rc={rc}): {stderr_out[:300]}")
    return out_mp4
