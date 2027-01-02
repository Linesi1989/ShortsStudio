"""Frame-by-frame viral video reverse-engineering blueprint extractor for ShortsStudio.

Inspired by Lleyson IA's viral reverse-engineering workflow:
- Accepts any local MP4 or URL (YouTube Shorts, Reels, TikTok via yt-dlp)
- Measures exact duration, resolution, FPS, scene-cut timestamps & average cut rhythm (ffmpeg)
- Measures audio loudness/dynamics (mean/max dB) to calibrate BGM & voice ducking
- Extracts dominant color palette & classifies visual style (editorial_paper vs dark_cinema)
- Writes a structured JSON + Markdown blueprint under ShortsStudio/referencias/
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
REFS_DIR = ROOT_DIR / "referencias"


def _slugify(raw: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", raw).strip("_").lower()
    return (s or "viral_ref")[:42]


def _download_if_url(source: str, work_dir: Path) -> tuple[Path, str]:
    p = Path(source).expanduser()
    if p.is_file():
        return p.resolve(), p.stem
    if not source.startswith(("http://", "https://")):
        raise FileNotFoundError(f"Fuente no encontrada: {source}")
    ytdlp = shutil.which("yt-dlp") or str(Path.home() / ".local/bin/yt-dlp")
    out_tpl = str(work_dir / "ref.%(ext)s")
    proc = subprocess.run(
        [ytdlp, "-f", "mp4/bestvideo+bestaudio/best", "--merge-output-format", "mp4", "--no-playlist", "-o", out_tpl, source],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp error: {(proc.stderr or proc.stdout)[:280]}")
    mp4s = sorted(work_dir.glob("ref.*"))
    if not mp4s:
        raise RuntimeError("yt-dlp no generó archivo de vídeo.")
    return mp4s[0], _slugify(source.rstrip("/").split("/")[-1])


def _probe_video(mp4: Path) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(mp4)],
        text=True,
        timeout=30,
    )
    data = json.loads(out)
    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    fps_raw = str(v_stream.get("r_frame_rate") or "30/1")
    num, den = (fps_raw.split("/") + ["1"])[:2]
    fps = round(float(num) / max(1.0, float(den)), 2)
    dur = round(float((data.get("format") or {}).get("duration") or v_stream.get("duration") or 0.0), 2)
    w = int(v_stream.get("width") or 0)
    h = int(v_stream.get("height") or 0)
    return {"duration_sec": dur, "width": w, "height": h, "fps": fps, "vertical": h >= w}


def _detect_scene_cuts(mp4: Path, threshold: float = 0.26) -> list[float]:
    proc = subprocess.run(
        ["ffmpeg", "-i", str(mp4), "-vf", f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=90,
    )
    times = [round(float(m), 2) for m in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", proc.stderr or "")]
    dedup: list[float] = []
    for t in times:
        if not dedup or (t - dedup[-1]) >= 0.35:
            dedup.append(t)
    return dedup


def _measure_audio_db(mp4: Path) -> dict:
    proc = subprocess.run(
        ["ffmpeg", "-i", str(mp4), "-af", "volumedetect", "-vn", "-sn", "-dn", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    txt = proc.stderr or ""
    mean_m = re.search(r"mean_volume:\s*(-?[0-9.]+)\s*dB", txt)
    max_m = re.search(r"max_volume:\s*(-?[0-9.]+)\s*dB", txt)
    return {
        "mean_db": float(mean_m.group(1)) if mean_m else -16.0,
        "max_db": float(max_m.group(1)) if max_m else -1.0,
    }


def _sample_palette(mp4: Path, duration: float, work_dir: Path) -> dict:
    stamps = [min(0.8, duration * 0.1), duration * 0.45, max(0.2, duration * 0.82)]
    rgb_samples: list[tuple[int, int, int]] = []
    lumas: list[float] = []
    for idx, ts in enumerate(stamps):
        fp = work_dir / f"s_{idx}.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", str(mp4), "-frames:v", "1", str(fp)],
            check=False,
            timeout=20,
        )
        if not fp.is_file():
            continue
        im = Image.open(fp).convert("RGB").resize((48, 48))
        px = list(im.getdata())
        avg_r = sum(c[0] for c in px) // len(px)
        avg_g = sum(c[1] for c in px) // len(px)
        avg_b = sum(c[2] for c in px) // len(px)
        rgb_samples.append((avg_r, avg_g, avg_b))
        lumas.append(0.299 * avg_r + 0.587 * avg_g + 0.114 * avg_b)
    avg_luma = round(sum(lumas) / max(1, len(lumas)), 1)
    hexes = [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in rgb_samples]
    theme = "editorial_paper" if avg_luma >= 155.0 else "dark_gold"
    return {"avg_luma": avg_luma, "dominant_hex": hexes, "recommended_theme": theme}


def reverse_engineer_video(source: str, *, name: str = "") -> dict:
    """Analyze a viral video frame-by-frame and save a reusable ShortsStudio style blueprint."""
    REFS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="shorts-rev-") as td:
        td_p = Path(td)
        mp4, auto_slug = _download_if_url(source, td_p)
        slug = _slugify(name or auto_slug)
        probe = _probe_video(mp4)
        cuts = _detect_scene_cuts(mp4)
        audio = _measure_audio_db(mp4)
        palette = _sample_palette(mp4, max(1.0, probe["duration_sec"]), td_p)

    dur = max(1.0, probe["duration_sec"])
    scene_count = len(cuts) + 1
    avg_cut_sec = round(dur / max(1, scene_count), 2)
    hook_cuts_3s = sum(1 for t in cuts if t <= 3.0)
    words_chunk = 2 if avg_cut_sec <= 2.2 else 3

    blueprint = {
        "ok": True,
        "slug": slug,
        "source": source,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "video": probe,
        "pacing": {
            "cut_count": len(cuts),
            "scene_count": scene_count,
            "avg_cut_sec": avg_cut_sec,
            "hook_cuts_first_3s": hook_cuts_3s,
            "cut_timestamps": cuts[:24],
        },
        "audio": audio,
        "visual": palette,
        "shorts_studio_recipe": {
            "motion_mode": "kinetic",
            "motion_theme": palette["recommended_theme"],
            "words_per_chunk": words_chunk,
            "speed": 1.12 if avg_cut_sec <= 2.5 else 1.08,
            "bgm_volume": 0.11 if audio["mean_db"] > -14.0 else 0.09,
            "recommended_scenes": max(4, min(8, scene_count)),
        },
    }

    bp_json = REFS_DIR / f"{slug}_blueprint.json"
    bp_json.write_text(json.dumps(blueprint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    bp_md = REFS_DIR / f"{slug}_blueprint.md"
    bp_md.write_text(
        f"# Blueprint Viral — {slug}\n\n"
        f"- **Fuente:** `{source}`\n"
        f"- **Formato:** `{probe['width']}x{probe['height']}` · `{probe['duration_sec']}s` · `{probe['fps']} FPS`\n"
        f"- **Ritmo:** `{len(cuts)}` cortes detectados (`{avg_cut_sec}s/plano`, `{hook_cuts_3s}` cortes en los primeros 3s)\n"
        f"- **Audio:** media `{audio['mean_db']} dB` · pico `{audio['max_db']} dB`\n"
        f"- **Estilo visual detectado:** `{palette['recommended_theme']}` (luminancia `{palette['avg_luma']}`, paleta `{', '.join(palette['dominant_hex'])}`)\n"
        f"- **Receta ShortsStudio:** `motion_theme={palette['recommended_theme']}`, `words_per_chunk={words_chunk}`, `speed={blueprint['shorts_studio_recipe']['speed']}`, `bgm_volume={blueprint['shorts_studio_recipe']['bgm_volume']}`\n",
        encoding="utf-8",
    )
    blueprint["blueprint_json"] = str(bp_json)
    blueprint["blueprint_md"] = str(bp_md)
    return blueprint
