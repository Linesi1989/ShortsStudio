#!/usr/bin/env python3
"""Procedural royalty-free BGM loop composer for ShortsStudio (pure Python + ffmpeg, 0 dependencies)."""
from __future__ import annotations

import math
from pathlib import Path
import struct
import subprocess
import tempfile
import wave

SAMPLE_RATE = 44100
ROOT_DIR = Path(__file__).resolve().parent.parent
BGM_DIR = ROOT_DIR / "assets" / "bgm"


def _midi_to_hz(note: int) -> float:
    return 440.0 * (2.0 ** ((note - 69) / 12.0))


def _env(t: float, dur: float, attack: float = 0.04, release: float = 0.25) -> float:
    if t < 0.0 or t > dur:
        return 0.0
    if t < attack:
        return t / max(1e-4, attack)
    if t > dur - release:
        return max(0.0, (dur - t) / max(1e-4, release))
    return 1.0


def _synth_loop(
    *,
    bpm: float,
    bars: int,
    chords: list[tuple[int, int, int]],
    arp_pattern: list[int],
    bass_octave: int = -12,
    pulse_depth: float = 0.16,
    warmth: float = 0.55,
) -> list[tuple[float, float]]:
    """Synthesize a seamless multi-layer stereo ambient/cinematic music loop."""
    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0
    total_sec = bar_sec * bars
    n_samples = int(round(total_sec * SAMPLE_RATE))
    left = [0.0] * n_samples
    right = [0.0] * n_samples

    # 1. Warm harmonic pad + deep bass per bar
    for b_idx in range(bars):
        chord = chords[b_idx % len(chords)]
        start_s = int(b_idx * bar_sec * SAMPLE_RATE)
        end_s = min(n_samples, int((b_idx + 1) * bar_sec * SAMPLE_RATE))
        bass_hz = _midi_to_hz(chord[0] + bass_octave)
        pad_freqs = [_midi_to_hz(n) for n in chord]
        for i in range(start_s, end_s):
            t = (i - start_s) / SAMPLE_RATE
            e = _env(t, bar_sec, attack=0.35, release=0.40)
            pulse = 1.0 - pulse_depth * 0.5 * (1.0 - math.cos(2.0 * math.pi * (t / beat_sec)))
            # Smooth bass (fundamental + gentle 2nd harmonic)
            bass = (0.72 * math.sin(2.0 * math.pi * bass_hz * t) + 0.18 * math.sin(4.0 * math.pi * bass_hz * t)) * 0.24 * e * pulse
            # Stereo detuned pad
            pl = 0.0
            pr = 0.0
            for idx_n, hz in enumerate(pad_freqs):
                det = 0.35 if idx_n % 2 == 0 else -0.35
                w1 = math.sin(2.0 * math.pi * (hz + det) * t)
                w2 = math.sin(2.0 * math.pi * (hz - det) * t)
                h2 = warmth * 0.22 * math.sin(4.0 * math.pi * hz * t)
                pl += (w1 + h2) * 0.11
                pr += (w2 + h2) * 0.11
            left[i] += bass + pl * e * pulse
            right[i] += bass + pr * e * pulse

    # 2. Gentle crystalline arpeggio motif (eighth notes)
    step_sec = beat_sec * 0.5
    steps_per_bar = 8
    for b_idx in range(bars):
        chord = chords[b_idx % len(chords)]
        for st in range(steps_per_bar):
            deg = arp_pattern[st % len(arp_pattern)]
            if deg < 0:
                continue
            note = chord[deg % len(chord)] + (12 if deg >= len(chord) else 0)
            hz = _midi_to_hz(note)
            t0 = b_idx * bar_sec + st * step_sec
            s0 = int(t0 * SAMPLE_RATE)
            dur = step_sec * 1.65
            s1 = min(n_samples, s0 + int(dur * SAMPLE_RATE))
            pan = 0.35 if (st % 2 == 0) else 0.65
            for i in range(s0, s1):
                dt = (i - s0) / SAMPLE_RATE
                decay = math.exp(-dt * 4.2) * _env(dt, dur, attack=0.012, release=0.08)
                sig = (math.sin(2.0 * math.pi * hz * dt) + 0.28 * math.sin(4.0 * math.pi * hz * dt)) * 0.13 * decay
                left[i] += sig * (1.0 - pan * 0.5)
                right[i] += sig * (0.5 + pan * 0.5)

    # 3. Soft stereo delay tail (subtle spatial depth)
    delay_l = int(beat_sec * 0.75 * SAMPLE_RATE)
    delay_r = int(beat_sec * 0.50 * SAMPLE_RATE)
    for i in range(n_samples):
        if i >= delay_l:
            left[i] += right[i - delay_l] * 0.18
        if i >= delay_r:
            right[i] += left[i - delay_r] * 0.16

    # 4. Seamless boundary micro-fade (zero loop click) + soft peak limiting
    fade_n = min(1200, n_samples // 10)
    peak = max(0.01, max(max(abs(x) for x in left), max(abs(x) for x in right)))
    gain = 0.82 / peak
    out: list[tuple[float, float]] = []
    for i in range(n_samples):
        f = 1.0
        if i < fade_n:
            f = i / fade_n
        elif i >= n_samples - fade_n:
            f = (n_samples - 1 - i) / fade_n
        l_val = max(-0.98, min(0.98, left[i] * gain * f))
        r_val = max(-0.98, min(0.98, right[i] * gain * f))
        out.append((l_val, r_val))
    return out


PRESETS: dict[str, dict] = {
    "psico_tension": {
        "bpm": 92.0, "bars": 4,
        "chords": [(50, 53, 57), (46, 50, 53), (48, 52, 55), (45, 48, 52)],  # Dm - Bb - C - Am
        "arp_pattern": [0, 2, 1, 3, -1, 2, 1, 0],
        "pulse_depth": 0.24, "warmth": 0.42,
    },
    "psico_reflexion": {
        "bpm": 78.0, "bars": 4,
        "chords": [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)],  # Am - F - C - G
        "arp_pattern": [0, -1, 1, 2, -1, 3, 2, -1],
        "pulse_depth": 0.10, "warmth": 0.65,
    },
    "psico_revelacion": {
        "bpm": 100.0, "bars": 4,
        "chords": [(53, 57, 60), (55, 59, 62), (57, 60, 64), (50, 53, 57)],  # F - G - Am - Dm
        "arp_pattern": [0, 1, 2, 3, 2, 1, 2, 3],
        "pulse_depth": 0.20, "warmth": 0.55,
    },
    "psico_nocturno": {
        "bpm": 72.0, "bars": 4,
        "chords": [(48, 51, 55), (44, 48, 51), (46, 50, 53), (43, 46, 50)],  # Cm - Ab - Bb - Gm
        "arp_pattern": [0, -1, 2, -1, 1, -1, 3, -1],
        "pulse_depth": 0.08, "warmth": 0.72,
    },
}


def build_bgm_pack(out_dir: Path = BGM_DIR) -> list[dict]:
    """Generate and master all 4 ShortsStudio mood loops as 192 kbps MP3 files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    built: list[dict] = []
    for name, cfg in PRESETS.items():
        samples = _synth_loop(**cfg)
        mp3_path = out_dir / f"{name}.mp3"
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav_path = Path(tf.name)
        try:
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                buf = bytearray(len(samples) * 4)
                for idx, (lv, rv) in enumerate(samples):
                    struct.pack_into("<hh", buf, idx * 4, int(lv * 32767), int(rv * 32767))
                wf.writeframes(buf)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(wav_path),
                    "-af", "lowpass=f=8500,loudnorm=I=-18:TP=-1.5:LRA=9",
                    "-c:a", "libmp3lame", "-b:a", "192k",
                    str(mp3_path),
                ],
                check=True,
                timeout=60,
            )
            built.append({
                "name": name,
                "path": str(mp3_path),
                "size_kb": round(mp3_path.stat().st_size / 1024, 1),
                "duration_sec": round(len(samples) / SAMPLE_RATE, 2),
            })
        finally:
            wav_path.unlink(missing_ok=True)
    return built


if __name__ == "__main__":
    import json
    print(json.dumps(build_bgm_pack(), indent=2, ensure_ascii=False))
