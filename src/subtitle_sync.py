"""Word-level Whisper alignment + viral Shorts karaoke ASS subtitle builder (1080x1920)."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

WHISPER_PY = Path.home() / ".local/share/uv/tools/watch-skill/bin/python"
WHISPER_CACHE = Path.home() / ".watch-skill/models"


def _fmt_ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _whisper_word_timestamps(wav_path: Path, lang: str = "es") -> list[dict]:
    """Extract exact word-level timestamps offline via local faster-whisper (int8 CPU)."""
    if not WHISPER_PY.is_file():
        return []
    code = (
        "import json, sys\n"
        "from faster_whisper import WhisperModel\n"
        "cfg = json.loads(sys.stdin.read())\n"
        "m = WhisperModel('base', device='cpu', compute_type='int8', download_root=cfg['cache'], cpu_threads=4, local_files_only=True)\n"
        "segs, _ = m.transcribe(cfg['wav'], language=cfg['lang'], word_timestamps=True, vad_filter=True)\n"
        "words = []\n"
        "for seg in segs:\n"
        "    for w in (seg.words or []):\n"
        "        tok = (w.word or '').strip()\n"
        "        if tok:\n"
        "            words.append({'word': tok, 'start': round(float(w.start), 3), 'end': round(float(w.end), 3)})\n"
        "print(json.dumps(words, ensure_ascii=False))\n"
    )
    payload = json.dumps({"wav": str(wav_path), "lang": lang, "cache": str(WHISPER_CACHE)})
    try:
        proc = subprocess.run(
            [str(WHISPER_PY), "-c", code],
            input=payload,
            text=True,
            capture_output=True,
            timeout=90,
        )
        if proc.returncode == 0 and proc.stdout.strip().startswith("["):
            data = json.loads(proc.stdout.strip())
            if isinstance(data, list) and len(data) >= 4:
                return data
    except Exception:
        pass
    return []


def _fallback_word_timestamps(script_text: str, duration_sec: float) -> list[dict]:
    """Deterministic proportional word timing fallback if Whisper is unavailable."""
    tokens = [w for w in re.split(r"\s+", script_text.strip()) if w]
    if not tokens:
        return []
    weights = [max(2, len(re.sub(r"[^\w]", "", w))) + (3 if w.endswith((".", "!", "?", ":")) else 0) for w in tokens]
    total_w = float(sum(weights))
    usable = max(0.5, duration_sec - 0.35)
    t = 0.12
    out = []
    for tok, w in zip(tokens, weights):
        dt = usable * (w / total_w)
        out.append({"word": tok, "start": round(t, 3), "end": round(t + dt, 3)})
        t += dt
    return out


def align_words(wav_path: Path, script_text: str, duration_sec: float, *, lang: str = "es") -> tuple[list[dict], str]:
    words = _whisper_word_timestamps(wav_path, lang=lang)
    if words:
        return words, "faster_whisper_local"
    return _fallback_word_timestamps(script_text, duration_sec), "proportional_fallback"


def write_karaoke_ass(
    words: list[dict],
    out_ass: Path,
    *,
    words_per_chunk: int = 3,
    highlight_bgr: str = "&H000AD6FF&",  # Vibrant gold (#FFD60A in ASS BGR)
    play_res_x: int = 1080,
    play_res_y: int = 1920,
) -> Path:
    """Write punchy karaoke ASS subtitles tuned for 9:16 Shorts or 16:9 long-form cinema."""
    is_wide = play_res_x > play_res_y
    font_size = 54 if is_wide else 64
    margin_v = 85 if is_wide else 400
    margin_h = 140 if is_wide else 100
    max_chars = 44 if is_wide else 22
    chunk_size = max(words_per_chunk, 6) if is_wide else words_per_chunk
    header = "\n".join([
        "[Script Info]",
        "Title: ShortsStudio Viral Karaoke",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Viral,DejaVu Sans,{font_size},&H00FFFFFF,&H000AD6FF,&H00101218,&H88000000,-1,0,0,0,100,100,1,0,1,5,3,2,{margin_h},{margin_h},{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])
    events: list[str] = []
    i = 0
    n = len(words)
    while i < n:
        chunk = words[i : i + chunk_size]
        trimmed: list[dict] = []
        char_len = 0
        for j, item in enumerate(chunk):
            wlen = len(str(item["word"]))
            if j > 0 and (char_len + 1 + wlen) > max_chars:
                break
            trimmed.append(item)
            char_len += wlen + (1 if j > 0 else 0)
            if j > 0 and str(item["word"]).endswith((".", "!", "?", ":")):
                break
        chunk = trimmed or chunk[:1]
        i += len(chunk)

        for active_idx, cur in enumerate(chunk):
            st = float(cur["start"])
            en = float(cur["end"])
            if active_idx + 1 < len(chunk):
                en = max(en, float(chunk[active_idx + 1]["start"]))
            if en <= st + 0.04:
                en = st + 0.12
            parts = []
            for k, item in enumerate(chunk):
                wtxt = _esc_ass(str(item["word"]).upper())
                if k == active_idx:
                    parts.append(f"{{\\c{highlight_bgr}\\fscx108\\fscy108}}{wtxt}{{\\c&H00FFFFFF&\\fscx100\\fscy100}}")
                else:
                    parts.append(wtxt)
            line_txt = "{\\an2}" + " ".join(parts)
            events.append(f"Dialogue: 0,{_fmt_ass_time(st)},{_fmt_ass_time(en)},Viral,,0,0,0,,{line_txt}")

    out_ass.parent.mkdir(parents=True, exist_ok=True)
    out_ass.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return out_ass
