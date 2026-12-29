"""Broadcast-quality 100% local neural TTS engine for ShortsStudio (Supertonic + Piper fallback)."""
from __future__ import annotations

import getpass
import json
from pathlib import Path
import shutil
import subprocess
import sys

_USER = getpass.getuser()
SUPERTONIC_PY = Path(f"/media/{_USER}/IA Local/local-tts-engine/.venv/bin/python")
PIPER_WORKER = next(
    (p for p in (Path.home() / "Aitana/src/piper_worker.py", Path("/opt/leoraos/aitana/src/piper_worker.py")) if p.is_file()),
    Path.home() / "Aitana/src/piper_worker.py",
)
PIPER_MODELS = (
    Path(f"/media/{_USER}/IA Local/local-tts-engine/models/piper/es_MX-claude-high.onnx"),
    Path.home() / "Aitana/resources/voices/es_ES-davefx-medium.onnx",
    Path("/opt/leoraos/aitana/resources/voices/es_ES-davefx-medium.onnx"),
)


def _audio_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        text=True,
        timeout=10,
    ).strip()
    return float(out)


def _master_voice_wav(raw_wav: Path, out_wav: Path) -> Path:
    """Normalize voiceover to YouTube Shorts broadcast loudness (-14 LUFS) with gentle clarity EQ."""
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(raw_wav),
        "-af", "highpass=f=75,acompressor=threshold=-18dB:ratio=3:attack=5:release=60,loudnorm=I=-14:TP=-1.5:LRA=9",
        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
        str(out_wav),
    ]
    subprocess.run(cmd, check=True, timeout=180)
    return out_wav


def _synth_supertonic(text: str, raw_wav: Path, *, voice: str = "M2", lang: str = "es", speed: float = 1.08) -> bool:
    if not SUPERTONIC_PY.is_file():
        return False
    code = (
        "import json, sys, supertonic\n"
        "cfg = json.loads(sys.stdin.read())\n"
        "tts = supertonic.TTS(auto_download=False)\n"
        "style = tts.get_voice_style(cfg['voice'])\n"
        "wav, _ = tts.synthesize(cfg['text'], style, total_steps=8, speed=cfg['speed'], silence_duration=0.22, lang=cfg['lang'])\n"
        "tts.save_audio(wav, cfg['out'])\n"
    )
    payload = json.dumps({"text": text, "voice": voice, "lang": lang, "speed": float(speed), "out": str(raw_wav)})
    proc = subprocess.run(
        [str(SUPERTONIC_PY), "-c", code],
        input=payload,
        text=True,
        capture_output=True,
        timeout=480,
    )
    return proc.returncode == 0 and raw_wav.is_file() and raw_wav.stat().st_size > 4000


def _synth_piper(text: str, raw_wav: Path) -> bool:
    model = next((m for m in PIPER_MODELS if m.is_file()), None)
    if not (PIPER_WORKER.is_file() and model):
        return False
    proc = subprocess.run(
        [sys.executable, str(PIPER_WORKER), "--model", str(model), "--output", str(raw_wav)],
        input=text.encode("utf-8"),
        capture_output=True,
        timeout=90,
    )
    return proc.returncode == 0 and raw_wav.is_file() and raw_wav.stat().st_size > 4000


def synthesize_narration(
    text: str,
    out_wav: Path,
    *,
    voice: str = "M2",
    lang: str = "es",
    speed: float = 1.08,
) -> dict:
    """Render narration text to mastered 48 kHz mono WAV and return engine + duration metadata."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_wav = out_wav.with_name(out_wav.stem + "_raw.wav")
    engine = "supertonic"
    ok = _synth_supertonic(text, raw_wav, voice=voice, lang=lang, speed=speed)
    if not ok:
        engine = "piper"
        ok = _synth_piper(text, raw_wav)
    if not ok:
        raise RuntimeError("No se pudo sintetizar la voz (ni Supertonic ni Piper disponibles).")
    _master_voice_wav(raw_wav, out_wav)
    try:
        raw_wav.unlink()
    except OSError:
        pass
    dur = _audio_duration(out_wav)
    return {"engine": engine, "voice": voice, "lang": lang, "wav": str(out_wav), "duration_sec": round(dur, 3)}
