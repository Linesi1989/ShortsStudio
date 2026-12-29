#!/usr/bin/env python3
"""Rattle Pre-Upload Quality Gate for ShortsStudio: verifies real video streams, audio loudness & non-black/non-frozen frames."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image, ImageChops, ImageStat


def _ffprobe_info(mp4: Path) -> dict:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(mp4),
        ],
        text=True,
        timeout=15,
    )
    return json.loads(out)


def _volumedetect(mp4: Path) -> dict:
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(mp4), "-af", "volumedetect", "-f", "null", "-"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=45,
    )
    stderr = p.stderr or ""
    m_mean = re.search(r"mean_volume:\s*(-?[0-9.]+)\s*dB", stderr)
    m_max = re.search(r"max_volume:\s*(-?[0-9.]+)\s*dB", stderr)
    return {
        "mean_db": float(m_mean.group(1)) if m_mean else None,
        "max_db": float(m_max.group(1)) if m_max else None,
    }


def _check_visual_frames(mp4: Path, duration: float) -> dict:
    stamps = [
        round(max(0.5, duration * 0.12), 2),
        round(max(1.0, duration * 0.50), 2),
        round(max(1.5, duration * 0.85), 2),
    ]
    imgs: list[Image.Image] = []
    stddevs: list[float] = []
    with tempfile.TemporaryDirectory(prefix="shorts-qa-") as td:
        for i, ts in enumerate(stamps):
            fp = Path(td) / f"f{i}.jpg"
            subprocess.run(
                ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(ts), "-i", str(mp4), "-frames:v", "1", "-q:v", "4", str(fp)],
                timeout=15,
                check=False,
            )
            if fp.is_file():
                im = Image.open(fp).convert("RGB").resize((180, 320))
                imgs.append(im)
                st = ImageStat.Stat(im)
                stddevs.append(round(sum(st.stddev) / 3.0, 2))
    if len(imgs) < 2:
        return {"ok": False, "reason": "could_not_extract_frames", "stddevs": stddevs}
    non_black = all(sd >= 12.0 for sd in stddevs)
    diffs = []
    for a, b in zip(imgs, imgs[1:]):
        diff_stat = ImageStat.Stat(ImageChops.difference(a, b))
        diffs.append(round(sum(diff_stat.mean) / 3.0, 2))
    has_motion = any(d >= 1.5 for d in diffs)
    return {
        "ok": non_black and has_motion,
        "non_black": non_black,
        "has_motion": has_motion,
        "stddevs": stddevs,
        "frame_diffs": diffs,
    }


def verify_rendered_video(mp4_path: Path | str, *, expected_format: str = "auto") -> dict:
    """Run real ffprobe + volumedetect + 3-frame visual proof before allowing YouTube upload."""
    mp4 = Path(mp4_path)
    if not mp4.is_file() or mp4.stat().st_size < 50_000:
        msg = f"Archivo MP4 inválido o demasiado pequeño: {mp4}"
        return {"ok": False, "error": msg, "issues": [msg]}

    info = _ffprobe_info(mp4)
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream or not a_stream:
        msg = "Falta pista de vídeo o de audio en el MP4"
        return {"ok": False, "error": msg, "issues": [msg]}

    w = int(v_stream.get("width") or 0)
    h = int(v_stream.get("height") or 0)
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    fps_raw = str(v_stream.get("avg_frame_rate") or "0/1")
    num, den = (fps_raw.split("/") + ["1"])[:2]
    fps = round(float(num) / max(1.0, float(den)), 2)

    fmt_ok = True
    if expected_format == "short":
        fmt_ok = (h > w and w >= 720 and dur >= 8.0 and dur <= 180.0)
    elif expected_format == "long":
        fmt_ok = (w > h and w >= 1280 and dur >= 30.0)
    else:
        fmt_ok = (w >= 720 and h >= 720 and dur >= 8.0)

    vol = _volumedetect(mp4)
    mean_db = vol.get("mean_db")
    max_db = vol.get("max_db")
    audio_ok = (mean_db is not None and mean_db > -42.0) and (max_db is not None and max_db > -18.0)

    vis = _check_visual_frames(mp4, dur)
    issues = []
    if not fmt_ok:
        issues.append(f"Resolución/duración fuera de rango ({w}x{h}, {dur:.1f}s, formato={expected_format})")
    if fps < 23.0:
        issues.append(f"FPS demasiado bajo ({fps})")
    if not audio_ok:
        issues.append(f"Audio demasiado bajo o mudo (mean={mean_db} dB, max={max_db} dB)")
    if not vis.get("ok"):
        issues.append(f"Fallo visual en fotogramas (non_black={vis.get('non_black')}, motion={vis.get('has_motion')})")

    return {
        "ok": len(issues) == 0,
        "mp4": str(mp4),
        "size_mb": round(mp4.stat().st_size / (1024 * 1024), 2),
        "video": {"width": w, "height": h, "fps": fps, "duration_sec": round(dur, 2), "codec": v_stream.get("codec_name")},
        "audio": {"codec": a_stream.get("codec_name"), "mean_db": mean_db, "max_db": max_db, "ok": audio_ok},
        "visual": vis,
        "issues": issues,
    }
