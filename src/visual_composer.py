"""FFmpeg vertical 1080x1920 Shorts composer (Ken Burns motion, xfade, auto-ducked BGM, ASS burn)."""
from __future__ import annotations

from pathlib import Path
import subprocess

FPS = 30
WIDTH = 1080
HEIGHT = 1920


def _ass_filter_escape(path: Path) -> str:
    s = str(path.resolve())
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _scene_zoom_expr(idx: int, frames: int) -> tuple[str, str, str]:
    """Return smooth Ken Burns (zoom, x, y) expressions alternating motion per scene."""
    f = max(1, frames)
    mode = idx % 4
    if mode == 0:
        # Smooth slow zoom-in centered
        return f"min(zoom+0.0012,1.14)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if mode == 1:
        # Gentle zoom-out from 1.14 to 1.00
        return f"max(1.14-0.14*on/{f},1.0)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if mode == 2:
        # Slow pan right while zoomed 1.10
        return "1.10", f"(iw-iw/zoom)*on/{f}", "ih/2-(ih/zoom/2)"
    # Slow upward drift while zoomed 1.10
    return "1.10", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*(1-on/{f})"


def _render_scene_clip(
    image_path: Path,
    out_mp4: Path,
    duration: float,
    scene_idx: int,
    *,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> Path:
    frames = max(15, int(round(duration * FPS)))
    z_expr, x_expr, y_expr = _scene_zoom_expr(scene_idx, frames)
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={FPS},"
        "eq=contrast=1.05:saturation=1.08,"
        "vignette=PI/5,format=yuv420p"
    )
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-threads", "4",
        "-loop", "1", "-i", str(image_path),
        "-vf", vf,
        "-t", f"{duration:.3f}",
        "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-an", str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=360)
    return out_mp4


def _concat_with_xfade(clips: list[Path], durations: list[float], out_mp4: Path, fade_sec: float = 0.35) -> Path:
    if len(clips) == 1:
        clips[0].replace(out_mp4)
        return out_mp4
    inputs: list[str] = []
    for c in clips:
        inputs.extend(["-i", str(c)])
    filters: list[str] = []
    cur_label = "[0:v]"
    acc_dur = durations[0]
    for i in range(1, len(clips)):
        offset = max(0.2, acc_dur - fade_sec)
        nxt_label = f"[v{i}]" if i < len(clips) - 1 else "[vout]"
        filters.append(f"{cur_label}[{i}:v]xfade=transition=fade:duration={fade_sec:.2f}:offset={offset:.3f}{nxt_label}")
        cur_label = nxt_label
        acc_dur = offset + durations[i]
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-threads", "4",
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=360)
    return out_mp4


def compose_short(
    scene_images: list[Path],
    voice_wav: Path,
    ass_path: Path,
    out_mp4: Path,
    *,
    voice_duration: float,
    bgm_path: Path | None = None,
    bgm_volume: float = 0.11,
    work_dir: Path | None = None,
    width: int = WIDTH,
    height: int = HEIGHT,
    motion_cards: list[dict] | None = None,
) -> dict:
    """Compose complete vertical (1080x1920) or horizontal (1920x1080) MP4 with motion, BGM & subs."""
    n_scenes = len(motion_cards) if motion_cards else len(scene_images)
    if n_scenes == 0:
        raise ValueError("Se requiere al menos 1 imagen o tarjeta animada de escena.")
    tmp = work_dir or out_mp4.parent / "_build"
    tmp.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    fade_sec = 0.30 if n_scenes > 1 else 0.0
    total_target = voice_duration + 0.55
    # Account for xfade overlap so final visual length matches audio + 0.55s outro
    per_scene = (total_target + fade_sec * (n_scenes - 1)) / n_scenes
    per_scene = max(2.2, per_scene)

    clips: list[Path] = []
    durs: list[float] = []
    if motion_cards:
        import motion_renderer
        for idx, card in enumerate(motion_cards):
            clip_p = tmp / f"scene_{idx:02d}.mp4"
            motion_renderer.render_kinetic_card_clip(
                clip_p,
                backdrop_path=Path(card["backdrop_path"]),
                kicker=str(card.get("kicker") or ""),
                headline=str(card.get("headline") or ""),
                subline=str(card.get("subline") or ""),
                badge=str(card.get("badge") or ""),
                duration=per_scene,
                scene_idx=idx,
                width=width,
                height=height,
                accent=tuple(card.get("accent") or (24, 52, 86)),
                theme=str(card.get("theme") or "dark_gold"),
            )
            clips.append(clip_p)
            durs.append(per_scene)
    else:
        for idx, img in enumerate(scene_images):
            clip_p = tmp / f"scene_{idx:02d}.mp4"
            _render_scene_clip(img, clip_p, per_scene, idx, width=width, height=height)
            clips.append(clip_p)
            durs.append(per_scene)

    joined = tmp / "visual_joined.mp4"
    _concat_with_xfade(clips, durs, joined, fade_sec=fade_sec)

    ass_esc = _ass_filter_escape(ass_path)
    if bgm_path and bgm_path.is_file():
        fade_out_st = max(0.5, total_target - 1.2)
        fc = (
            f"[0:v]ass='{ass_esc}'[vfinal];"
            f"[2:a]volume={bgm_volume:.3f},afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out_st:.2f}:d=1.2[bgm];"
            "[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[afinal]"
        )
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", "-threads", "4",
            "-i", str(joined),
            "-i", str(voice_wav),
            "-stream_loop", "-1", "-i", str(bgm_path),
            "-filter_complex", fc,
            "-map", "[vfinal]", "-map", "[afinal]",
            "-t", f"{total_target:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(out_mp4),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", "-threads", "4",
            "-i", str(joined),
            "-i", str(voice_wav),
            "-vf", f"ass='{ass_esc}'",
            "-map", "0:v", "-map", "1:a",
            "-t", f"{total_target:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(out_mp4),
        ]
    subprocess.run(cmd, check=True, timeout=420)

    probe = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate:format=duration,size", "-of", "json", str(out_mp4)],
        text=True,
        timeout=10,
    )
    return {"output": str(out_mp4), "probe": probe}
