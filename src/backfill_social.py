#!/usr/bin/env python3
"""Backfill already-rendered YouTube Shorts (short_01..short_13) to TikTok & Make (FB/IG).

Spaces dispatches safely (--delay 90s default) so Make finishes downloading each MP4
from the GitHub `reels-stage` CDN before the next video replaces it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import social_uploaders  # noqa: E402

STATE_PATH = Path.home() / ".local/state/shorts-studio/backfill_state.json"

# Curated high-retention Psychology & Mythology Shorts already rendered & uploaded to YT before Multi-Red
BACKFILL_CANDIDATES = [
    ("short_02_mitologia", "short_02_zeus_vs_odin.mp4"),
    ("short_07_psicologia_benjamin_franklin", "short_07_efecto_benjamin_franklin.mp4"),
    ("short_12_efecto_zeigarnik", "short_12_efecto_zeigarnik.mp4"),
    ("short_09_psicologia_senales_desconfianza", "short_09_senales_desconfianza.mp4"),
    ("short_08_psicologia_regla_5_segundos", "short_08_regla_5_segundos.mp4"),
    ("short_01_psicologia", "short_01_silencio_3_segundos.mp4"),
    ("short_05_mitologia_hades_vs_anubis", "short_05_hades_vs_anubis.mp4"),
    ("short_11_tecnica_espejo", "short_11_tecnica_espejo.mp4"),
    ("short_10_efecto_halo", "short_10_efecto_halo.mp4"),
    ("short_13_paradoja_eleccion", "short_13_paradoja_eleccion.mp4"),
    ("short_04_psicologia_efecto_foco", "short_04_efecto_foco_psicologia.mp4"),
]


def _load_state() -> dict:
    if STATE_PATH.is_file():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"done": []}


def _save_state(st: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_meta(proj_dir: Path, slug: str) -> dict:
    pj = proj_dir / "project.json"
    if pj.is_file():
        d = json.loads(pj.read_text(encoding="utf-8"))
        return {
            "title": d.get("youtube_title") or slug,
            "description": d.get("youtube_description") or "",
            "hashtags": d.get("hashtags") or ["#Shorts", "#psicologia"],
            "pinned_comment": d.get("pinned_comment") or "",
        }
    return {"title": slug, "description": "", "hashtags": ["#Shorts", "#psicologia"]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Redistribuye Shorts ya subidos a YouTube hacia TikTok + Make (FB/IG).")
    ap.add_argument("--limit", type=int, default=1, help="Cuántos Shorts redistribuir en esta ejecución (default: 1)")
    ap.add_argument("--delay", type=int, default=90, help="Segundos entre envíos para que Make descargue cada MP4")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    st = _load_state()
    done_set = set(st.get("done") or [])
    pending: list[tuple[str, Path, dict]] = []
    for folder, fname in BACKFILL_CANDIDATES:
        if folder in done_set:
            continue
        pdir = ROOT_DIR / "projects" / folder
        mp4 = pdir / "output" / fname
        if mp4.is_file():
            pending.append((folder, mp4, _load_meta(pdir, mp4.stem)))

    batch = pending[: max(1, args.limit)]
    if args.dry_run:
        print(json.dumps({"dry_run": True, "pending_total": len(pending), "next_batch": [b[0] for b in batch]}, indent=2))
        return 0

    results = []
    for idx, (folder, mp4, meta) in enumerate(batch):
        res = social_uploaders.crosspost_all(mp4, meta, mp4.stem)
        results.append({"project": folder, "slug": mp4.stem, "social": res})
        if (res.get("webhook") or {}).get("ok") or (res.get("tiktok_inbox") or {}).get("ok"):
            done_set.add(folder)
            st["done"] = sorted(done_set)
            _save_state(st)
        if idx + 1 < len(batch) and args.delay > 0:
            time.sleep(args.delay)

    print(json.dumps({"ok": True, "dispatched": len(results), "remaining": len(pending) - len(batch), "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
