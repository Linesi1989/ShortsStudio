#!/usr/bin/env python3
"""Thermal-safe sequential batch builder + YouTube uploader for ShortsStudio."""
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

import shorts_cli  # noqa: E402
import youtube_uploader  # noqa: E402


def _cpu_temp_c() -> float:
    best = 0.0
    for p in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            v = int(p.read_text().strip()) / 1000.0
            if 20.0 < v < 115.0:
                best = max(best, v)
        except Exception:
            pass
    return round(best, 1)


def _cool_down_if_needed(max_c: float = 74.0) -> None:
    t = _cpu_temp_c()
    while t > max_c:
        print(f"[THERMAL] CPU a {t}°C (> {max_c}°C), esperando 15s de enfriamiento…", flush=True)
        time.sleep(15)
        t = _cpu_temp_c()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Renderizado y subida en lote con control térmico")
    ap.add_argument("projects", nargs="+", help="Nombres de proyectos en projects/")
    ap.add_argument("--privacy", choices=("private", "unlisted", "public"), default="private")
    ap.add_argument("--no-upload", action="store_true")
    ns = ap.parse_args(argv)

    results: list[dict] = []
    for name in ns.projects:
        _cool_down_if_needed()
        t_start = _cpu_temp_c()
        print(f"\n=== [{name}] CPU={t_start}°C ===", flush=True)
        proj_json = shorts_cli._resolve_project(name)
        rep = shorts_cli.build_project(proj_json)
        entry = {"project": name, "render": rep, "cpu_after_c": _cpu_temp_c()}
        if not ns.no_upload:
            mp4 = Path(rep["mp4"])
            meta = json.loads(Path(rep["youtube_metadata"]).read_text(encoding="utf-8"))
            up = youtube_uploader.upload_short(mp4, meta, privacy=ns.privacy)
            entry["upload"] = up
            print(f"✓ SUBIDO: {up.get('studio_url')} ({up.get('privacy')})", flush=True)
        results.append(entry)

    out_rep = ROOT_DIR / "batch_last_report.json"
    out_rep.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n=== BATCH COMPLETE ({len(results)} videos) -> {out_rep} ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
