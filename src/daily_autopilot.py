#!/usr/bin/env python3
"""Autonomous daily ShortsStudio daemon: thermal-safe build, YouTube upload, stats & notification."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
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
import social_uploaders  # noqa: E402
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
    motion_cards: list[dict] = []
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
        motion_cards.append({
            "backdrop_path": str(bg),
            "kicker": c.get("kicker", ""),
            "headline": c.get("headline", ""),
            "subline": c.get("subline", ""),
            "badge": c.get("badge", ""),
            "accent": list(c.get("accent") or (22, 48, 88)),
        })

    # Prefer ShortsStudio royalty-free BGM pack when mood or default is set
    bgm_val = str(item.get("bgm") or "").strip()
    bgm_mood = str(item.get("bgm_mood") or "").strip()
    if bgm_mood:
        cand_bgm = ROOT_DIR / "assets" / "bgm" / f"{bgm_mood}.mp3"
        if cand_bgm.is_file():
            bgm_val = str(cand_bgm)
    if not bgm_val or not Path(bgm_val).is_file():
        fallback_bgm = ROOT_DIR / "assets" / "bgm" / "psico_tension.mp3"
        if fallback_bgm.is_file():
            bgm_val = str(fallback_bgm)

    spec = {
        "slug": item["id"],
        "format": item.get("format", "short"),
        "lang": item.get("lang", "es"),
        "voice": item.get("voice", "M2"),
        "speed": float(item.get("speed", 1.08)),
        "words_per_chunk": int(item.get("words_per_chunk", 6 if is_long else 3)),
        "bgm": bgm_val,
        "bgm_volume": float(item.get("bgm_volume", 0.09)),
        "scenes": scenes,
        "motion_cards": motion_cards if item.get("motion_mode", "kinetic") != "static" else [],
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


PEAK_UTC_HOURS = (11, 16, 20)


def _next_publish_slots(count: int) -> list[str]:
    """Return ISO8601 UTC publish_at slots (empty string = immediate public for first if count==1)."""
    if count <= 1:
        return [""]
    now = datetime.now(timezone.utc)
    slots: list[str] = []
    day_offset = 0
    while len(slots) < count:
        base_day = (now + timedelta(days=day_offset)).replace(minute=0, second=0, microsecond=0)
        for hr in PEAK_UTC_HOURS:
            cand = base_day.replace(hour=hr)
            if cand > now + timedelta(minutes=20):
                slots.append(cand.strftime("%Y-%m-%dT%H:%M:%SZ"))
                if len(slots) >= count:
                    break
        day_offset += 1
    return slots


def run_daily(*, force: bool = False, dry_run: bool = False, privacy_override: str = "", count: int = 1) -> int:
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

    batch = pending[: max(1, min(3, int(count)))]
    slots = _next_publish_slots(len(batch))
    privacy = privacy_override or str(queue.get("default_privacy") or "public")
    if dry_run:
        print(json.dumps({
            "dry_run": True,
            "today": today,
            "batch": [{"id": it["id"], "title": it["youtube_title"], "publish_at": sl or "immediate"} for it, sl in zip(batch, slots)],
            "remaining_in_queue": len(pending),
            "privacy": privacy,
            "social": social_uploaders.social_status(),
            "cpu_temp_c": _cpu_temp_c(),
        }, ensure_ascii=False, indent=2))
        return 0

    uploaded_reports = []
    for item, pub_at in zip(batch, slots):
        if not _cool_wait(max_c=72.0):
            print("Abortado por temperatura alta de CPU (>72°C durante 5 min).")
            return 1

        proj_json = _materialize_project(item)
        rep = shorts_cli.build_project(proj_json)
        if not rep.get("ok"):
            print(f"Rattle QA bloqueó {item['id']}; se detiene este ítem.")
            continue
        meta = json.loads(Path(rep["youtube_metadata"]).read_text(encoding="utf-8"))
        up = youtube_uploader.upload_short(
            Path(rep["mp4"]),
            meta,
            privacy="private" if pub_at else privacy,
            publish_at=pub_at,
        )
        social_res = social_uploaders.crosspost_all(Path(rep["mp4"]), meta, item["id"])

        comment_res = None
        if up.get("video_id") and meta.get("pinned_comment") and not pub_at:
            try:
                comment_res = youtube_channel.post_top_comment(up["video_id"], meta["pinned_comment"])
            except Exception:
                comment_res = {"ok": False, "note": "Requiere reautorizar con scope youtube.force-ssl"}

        item["status"] = "done"
        item["published_date"] = today
        item["publish_at"] = pub_at or "immediate"
        item["video_id"] = up.get("video_id", "")
        item["studio_url"] = up.get("studio_url", "")
        _save_json(QUEUE_PATH, queue)

        state["last_run_date"] = today
        state.setdefault("history", []).append({
            "date": today,
            "id": item["id"],
            "video_id": up.get("video_id", ""),
            "privacy": up.get("privacy", ""),
            "publish_at": pub_at,
            "cpu_after_c": _cpu_temp_c(),
            "comment": comment_res,
            "social": social_res,
        })
        _save_json(STATE_PATH, state)
        uploaded_reports.append({"item": item["id"], "upload": up, "social": social_res})

    _snapshot_stats()
    remaining_after = max(0, len(pending) - len(uploaded_reports))
    extra_warn = " ⚠️ Quedan <=2 días: genera otro lote semanal." if remaining_after <= 6 else ""
    _notify(
        f"ShortsStudio · {len(uploaded_reports)} vídeo(s) programado(s)",
        f"Restan {remaining_after} en cola + Multi-Red actualizado.{extra_warn}",
    )
    print(json.dumps({"ok": True, "count": len(uploaded_reports), "results": uploaded_reports}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Piloto automático diario de ShortsStudio (hasta 3 Shorts/día + Multi-Red)")
    ap.add_argument("--force", action="store_true", help="Ejecutar aunque ya haya corrido hoy")
    ap.add_argument("--dry-run", action="store_true", help="Mostrar qué se publicaría hoy sin renderizar")
    ap.add_argument("--count", type=int, default=1, help="Cantidad de Shorts a producir/programar hoy (1 a 3)")
    ap.add_argument("--privacy", choices=("", "private", "unlisted", "public"), default="")
    ns = ap.parse_args(argv)
    return run_daily(force=ns.force, dry_run=ns.dry_run, privacy_override=ns.privacy, count=ns.count)


if __name__ == "__main__":
    raise SystemExit(main())
