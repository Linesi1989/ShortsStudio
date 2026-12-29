#!/usr/bin/env python3
"""Autonomous daily ShortsStudio daemon: thermal-safe build, YouTube upload, stats & notification."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import card_renderer  # noqa: E402
import shorts_cli  # noqa: E402
import youtube_channel  # noqa: E402
import youtube_uploader  # noqa: E402

QUEUE_PATH = ROOT_DIR / "content_queue.json"
STATE_DIR = Path.home() / ".local" / "state" / "shorts-studio"
STATE_PATH = STATE_DIR / "autopilot_state.json"
STATS_LOG = STATE_DIR / "stats_history.jsonl"

BACKDROPS = {
    "s1_01": ROOT_DIR / "projects/short_01_psicologia/assets/scene_01.jpg",
    "s1_02": ROOT_DIR / "projects/short_01_psicologia/assets/scene_02.jpg",
    "s1_03": ROOT_DIR / "projects/short_01_psicologia/assets/scene_03.jpg",
    "s1_04": ROOT_DIR / "projects/short_01_psicologia/assets/scene_04.jpg",
    "s4_01": ROOT_DIR / "projects/short_04_psicologia_efecto_foco/assets/scene_01.jpg",
    "s4_02": ROOT_DIR / "projects/short_04_psicologia_efecto_foco/assets/scene_02.jpg",
    "s4_03": ROOT_DIR / "projects/short_04_psicologia_efecto_foco/assets/scene_03.jpg",
}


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


def _cool_wait(max_c: float = 72.0, max_wait_sec: int = 300) -> bool:
    waited = 0
    while _cpu_temp_c() > max_c:
        if waited >= max_wait_sec:
            return False
        time.sleep(15)
        waited += 15
    return True


def _notify(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "-a", "ShortsStudio", title, body], timeout=5, check=False)
        except Exception:
            pass


def _load_json(path: Path, default: dict) -> dict:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _materialize_project(item: dict) -> Path:
    proj_dir = ROOT_DIR / "projects" / item["id"]
    assets_dir = proj_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    is_long = str(item.get("format") or "short").lower() == "long"
    w, h = (1920, 1080) if is_long else (1080, 1920)
    scenes: list[str] = []
    for idx, c in enumerate(item.get("cards", []), 1):
        bg = BACKDROPS.get(c.get("backdrop", "s1_01"), BACKDROPS["s1_01"])
        out_img = assets_dir / f"scene_{idx:02d}.jpg"
        card_renderer.render_editorial_card(
            out_img,
            backdrop_path=bg,
            kicker=c.get("kicker", ""),
            headline=c.get("headline", ""),
            subline=c.get("subline", ""),
            badge=c.get("badge", ""),
            width=w,
            height=h,
            accent=tuple(c.get("accent") or (22, 48, 88)),
        )
        scenes.append(f"assets/scene_{idx:02d}.jpg")

    spec = {
        "slug": item["id"],
        "format": item.get("format", "short"),
        "lang": item.get("lang", "es"),
        "voice": item.get("voice", "M2"),
        "speed": float(item.get("speed", 1.08)),
        "words_per_chunk": int(item.get("words_per_chunk", 6 if is_long else 3)),
        "bgm": item.get("bgm", ""),
        "bgm_volume": float(item.get("bgm_volume", 0.09)),
        "scenes": scenes,
        "script": item["script"],
        "youtube_title": item["youtube_title"],
        "youtube_description": item["youtube_description"],
        "hashtags": item.get("hashtags", ["#Shorts"]),
        "pinned_comment": item.get("pinned_comment", ""),
    }
    proj_json = proj_dir / "project.json"
    _save_json(proj_json, spec)
    return proj_json


def _snapshot_stats() -> None:
    try:
        st = youtube_channel.get_channel_and_videos_stats(max_results=20)
        if st.get("ok"):
            st["ts"] = datetime.now(timezone.utc).isoformat()
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            with STATS_LOG.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(st, ensure_ascii=False) + "\n")
    except Exception:
        pass


def run_daily(*, force: bool = False, dry_run: bool = False, privacy_override: str = "") -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    state = _load_json(STATE_PATH, {"last_run_date": "", "history": []})
    if not force and not dry_run and str(state.get("last_run_date") or "") >= today:
        print(f"Ya existe publicación cubierta hasta {state.get('last_run_date')} (hoy {today}). Usa --force para ejecutar otro.")
        return 0

    queue = _load_json(QUEUE_PATH, {"items": []})
    pending = [it for it in queue.get("items", []) if it.get("status") == "pending"]
    if not pending:
        _notify("ShortsStudio — Cola vacía", "Ya se publicaron todos los guiones de content_queue.json. Pide un nuevo lote.")
        print("Cola vacía: no hay elementos pendientes en content_queue.json.")
        return 0

    item = pending[0]
    privacy = privacy_override or str(queue.get("default_privacy") or "public")
    if dry_run:
        print(json.dumps({
            "dry_run": True,
            "today": today,
            "next_item": item["id"],
            "title": item["youtube_title"],
            "remaining_in_queue": len(pending),
            "privacy": privacy,
            "cpu_temp_c": _cpu_temp_c(),
        }, ensure_ascii=False, indent=2))
        return 0

    if not _cool_wait(max_c=72.0):
        print("Abortado por temperatura alta de CPU (>72°C durante 5 min).")
        return 1

    proj_json = _materialize_project(item)
    rep = shorts_cli.build_project(proj_json)
    meta = json.loads(Path(rep["youtube_metadata"]).read_text(encoding="utf-8"))
    up = youtube_uploader.upload_short(Path(rep["mp4"]), meta, privacy=privacy)

    comment_res = None
    if up.get("video_id") and meta.get("pinned_comment"):
        try:
            comment_res = youtube_channel.post_top_comment(up["video_id"], meta["pinned_comment"])
        except Exception:
            comment_res = {"ok": False, "note": "Requiere reautorizar con scope youtube.force-ssl"}

    item["status"] = "done"
    item["published_date"] = today
    item["video_id"] = up.get("video_id", "")
    item["studio_url"] = up.get("studio_url", "")
    _save_json(QUEUE_PATH, queue)

    state["last_run_date"] = today
    state.setdefault("history", []).append({
        "date": today,
        "id": item["id"],
        "video_id": up.get("video_id", ""),
        "privacy": up.get("privacy", ""),
        "cpu_after_c": _cpu_temp_c(),
        "comment": comment_res,
    })
    _save_json(STATE_PATH, state)
    _snapshot_stats()

    _notify(
        "ShortsStudio · Vídeo diario subido",
        f"{item['youtube_title'][:65]}\nEstado: {up.get('privacy')} · Restan {len(pending) - 1} en cola.",
    )
    print(json.dumps({"ok": True, "item": item["id"], "upload": up, "comment": comment_res}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Piloto automático diario de ShortsStudio")
    ap.add_argument("--force", action="store_true", help="Ejecutar aunque ya haya corrido hoy")
    ap.add_argument("--dry-run", action="store_true", help="Mostrar qué se publicaría hoy sin renderizar")
    ap.add_argument("--privacy", choices=("", "private", "unlisted", "public"), default="")
    ns = ap.parse_args(argv)
    return run_daily(force=ns.force, dry_run=ns.dry_run, privacy_override=ns.privacy)


if __name__ == "__main__":
    raise SystemExit(main())
