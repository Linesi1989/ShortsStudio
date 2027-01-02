#!/usr/bin/env python3
"""ShortsStudio CLI — 100% Free Local YouTube Shorts Factory (TTS + Whisper Karaoke + 1080x1920 MP4)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import time

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import rattle_qa  # noqa: E402
import social_uploaders  # noqa: E402
import subtitle_sync  # noqa: E402
import tiktok_oauth  # noqa: E402
import tts_engine  # noqa: E402
import viral_reverse_engineer  # noqa: E402
import visual_composer  # noqa: E402
import youtube_channel  # noqa: E402
import youtube_uploader  # noqa: E402


def _resolve_asset(raw: str, proj_dir: Path) -> Path:
    p = Path(raw).expanduser()
    if p.is_file():
        return p
    cand = proj_dir / raw
    if cand.is_file():
        return cand
    raise FileNotFoundError(f"Recurso no encontrado: {raw} (buscado en {proj_dir})")


def build_project(project_json: Path) -> dict:
    t0 = time.monotonic()
    proj_dir = project_json.resolve().parent
    spec = json.loads(project_json.read_text(encoding="utf-8"))
    out_dir = proj_dir / "output"
    build_dir = proj_dir / "_build"
    out_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)

    slug = str(spec.get("slug") or proj_dir.name).strip()
    script = str(spec["script"]).strip()
    voice = str(spec.get("voice") or "M2")
    lang = str(spec.get("lang") or "es")
    speed = float(spec.get("speed") or 1.08)

    fmt = str(spec.get("format") or "short").strip().lower()
    is_long = fmt == "long"
    width, height = (1920, 1080) if is_long else (1080, 1920)

    print(f"[1/3] Sintetizando voz local ({voice}, {lang}, {speed}x)…", flush=True)
    voice_wav = build_dir / f"{slug}_voice.wav"
    tts_meta = tts_engine.synthesize_narration(script, voice_wav, voice=voice, lang=lang, speed=speed)

    print(f"[2/3] Sincronizando subtítulos karaoke ({tts_meta['duration_sec']}s)…", flush=True)
    words, aligner = subtitle_sync.align_words(voice_wav, script, tts_meta["duration_sec"], lang=lang)
    ass_path = build_dir / f"{slug}_karaoke.ass"
    subtitle_sync.write_karaoke_ass(
        words,
        ass_path,
        words_per_chunk=int(spec.get("words_per_chunk") or (6 if is_long else 3)),
        play_res_x=width,
        play_res_y=height,
    )

    scene_paths = [_resolve_asset(s, proj_dir) for s in spec.get("scenes", [])]
    motion_cards = None
    if spec.get("motion_cards"):
        motion_cards = []
        for mc in spec["motion_cards"]:
            item_mc = dict(mc)
            item_mc["backdrop_path"] = str(_resolve_asset(str(mc["backdrop_path"]), proj_dir))
            motion_cards.append(item_mc)
    bgm_raw = str(spec.get("bgm") or "").strip()
    bgm_path = _resolve_asset(bgm_raw, proj_dir) if bgm_raw else None

    label = "Vídeo largo 1920x1080" if is_long else "Short vertical 1080x1920"
    mode_lbl = "Kinetic Motion" if motion_cards else "Ken Burns"
    print(f"[3/3] Renderizando {label} [{mode_lbl}] ({len(motion_cards or scene_paths)} escenas)…", flush=True)
    final_mp4 = out_dir / f"{slug}.mp4"
    comp = visual_composer.compose_short(
        scene_paths,
        voice_wav,
        ass_path,
        final_mp4,
        voice_duration=tts_meta["duration_sec"],
        bgm_path=bgm_path,
        bgm_volume=float(spec.get("bgm_volume") or 0.10),
        work_dir=build_dir,
        width=width,
        height=height,
        motion_cards=motion_cards,
    )

    yt_meta = {
        "title": spec.get("youtube_title", slug),
        "description": spec.get("youtube_description", ""),
        "hashtags": spec.get("hashtags", [] if is_long else ["#Shorts"]),
        "pinned_comment": spec.get("pinned_comment", ""),
    }
    meta_path = out_dir / f"{slug}_youtube_upload.json"
    meta_path.write_text(json.dumps(yt_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Auto-export final MP4 + metadata into user's Vídeos folder for easy access in LeoraFinder
    exported_mp4 = ""
    videos_export = Path.home() / "Vídeos" / ("YouTube-Longs" if is_long else "YouTube-Shorts")
    try:
        videos_export.mkdir(parents=True, exist_ok=True)
        dst_mp4 = videos_export / final_mp4.name
        shutil.copy2(final_mp4, dst_mp4)
        shutil.copy2(meta_path, videos_export / meta_path.name)
        exported_mp4 = str(dst_mp4)
    except OSError:
        pass

    qa = rattle_qa.verify_rendered_video(final_mp4, expected_format="long" if is_long else "short")
    multi_pack = None
    if qa.get("ok"):
        try:
            multi_pack = social_uploaders.export_multi_platform_pack(final_mp4, yt_meta, slug)
        except Exception:
            multi_pack = None
        # Free temporary intermediate scene clips after QA passes to protect disk space
        for tmp_vid in build_dir.glob("*.mp4"):
            try:
                tmp_vid.unlink()
            except OSError:
                pass
    report = {
        "ok": bool(qa.get("ok")),
        "slug": slug,
        "mp4": str(final_mp4),
        "exported_mp4": exported_mp4,
        "multi_red_dir": str(Path(multi_pack["mp4"]).parent) if multi_pack else "",
        "size_mb": round(final_mp4.stat().st_size / (1024 * 1024), 2),
        "duration_sec": round(tts_meta["duration_sec"] + 0.55, 2),
        "tts_engine": tts_meta["engine"],
        "subtitle_aligner": aligner,
        "word_count": len(words),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "youtube_metadata": str(meta_path),
        "rattle_qa": qa,
    }
    (out_dir / "render_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def cmd_list() -> int:
    projs = sorted((ROOT_DIR / "projects").glob("*/project.json"))
    for p in projs:
        d = json.loads(p.read_text(encoding="utf-8"))
        mp4 = p.parent / "output" / f"{d.get('slug', p.parent.name)}.mp4"
        st = "LISTO" if mp4.is_file() else "pendiente"
        print(f"• [{st}] {p.parent.name} — {d.get('youtube_title', '')}")
    return 0


def _resolve_project(arg: str) -> Path:
    cand = Path(arg)
    if cand.is_file():
        return cand
    cand = ROOT_DIR / "projects" / arg / "project.json"
    if cand.is_file():
        return cand
    raise SystemExit(f"Proyecto no encontrado: {arg}")


def cmd_upload(project_arg: str, privacy: str, publish_at: str) -> int:
    proj_json = _resolve_project(project_arg)
    spec = json.loads(proj_json.read_text(encoding="utf-8"))
    slug = str(spec.get("slug") or proj_json.parent.name).strip()
    out_dir = proj_json.parent / "output"
    mp4 = out_dir / f"{slug}.mp4"
    meta_path = out_dir / f"{slug}_youtube_upload.json"
    if not mp4.is_file():
        raise SystemExit(f"Primero renderiza el proyecto: shorts-studio build {proj_json.parent.name}")
    fmt = "long" if str(spec.get("format") or "short").strip().lower() == "long" else "short"
    qa = rattle_qa.verify_rendered_video(mp4, expected_format=fmt)
    if not qa.get("ok"):
        print(json.dumps({"ok": False, "blocked_by": "rattle_qa", "qa": qa}, ensure_ascii=False, indent=2))
        raise SystemExit(f"Rattle QA bloqueó la subida: {'; '.join(qa.get('issues') or ['error'])}")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {
        "title": spec.get("youtube_title", slug),
        "description": spec.get("youtube_description", ""),
        "hashtags": spec.get("hashtags", ["#Shorts"]),
        "pinned_comment": spec.get("pinned_comment", ""),
    }
    res = youtube_uploader.upload_short(mp4, meta, privacy=privacy, publish_at=publish_at)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shorts-studio", description="Fábrica local gratuita de YouTube Shorts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_b = sub.add_parser("build", help="Renderizar un proyecto project.json")
    p_b.add_argument("project", help="Ruta a project.json o nombre en projects/")
    sub.add_parser("list", help="Listar proyectos disponibles")
    sub.add_parser("auth", help="Autorizar tu canal de YouTube (OAuth2 oficial, 1 sola vez)")
    p_u = sub.add_parser("upload", help="Subir un Short renderizado directamente a YouTube")
    p_u.add_argument("project", help="Ruta a project.json o nombre en projects/")
    p_u.add_argument("--privacy", choices=("private", "unlisted", "public"), default="private")
    p_u.add_argument("--publish-at", default="", help="Fecha ISO8601 UTC para programar publicación")
    p_p = sub.add_parser("publish", help="Cambiar visibilidad o programar un video ya subido")
    p_p.add_argument("video_id", help="ID del video de YouTube (ej. dgW1r-nSYV8)")
    p_p.add_argument("--privacy", choices=("private", "unlisted", "public"), default="public")
    p_p.add_argument("--publish-at", default="", help="Fecha ISO8601 UTC para programar publicación")
    p_c = sub.add_parser("comment", help="Publicar comentario destacado en un video de YouTube")
    p_c.add_argument("video_id")
    p_c.add_argument("text")
    p_d = sub.add_parser("delete", help="Eliminar un video de YouTube por ID")
    p_d.add_argument("video_id")
    sub.add_parser("stats", help="Consultar suscriptores, vistas y estado del canal")
    sub.add_parser("social-status", help="Ver estado de conectores multi-red (YouTube, FB, IG, TikTok)")
    sub.add_parser("social-setup", help="Asistente interactivo para conectar Facebook Reels, Instagram, TikTok o Webhook")
    sub.add_parser("tiktok-auth", help="Autorizar TikTok Content Posting API (OAuth2 + renovación automática)")
    p_xp = sub.add_parser("crosspost", help="Exportar y publicar un Short en todas las redes configuradas")
    p_xp.add_argument("project", help="Nombre del proyecto en projects/")
    p_xp.add_argument("--video-url", default="", help="URL HTTPS pública opcional para Instagram Reels")
    p_qa = sub.add_parser("qa", help="Ejecutar Rattle QA (vídeo, audio dB, fotogramas) sobre un MP4 o proyecto")
    p_qa.add_argument("target", help="Ruta a un .mp4 o nombre de proyecto en projects/")
    p_rev = sub.add_parser("reverse-engineer", help="Ingeniería inversa cuadro a cuadro de un vídeo viral (URL o MP4)")
    p_rev.add_argument("source", help="URL (YouTube/Reel/TikTok) o ruta a un .mp4 local")
    p_rev.add_argument("--name", default="", help="Nombre opcional para guardar el blueprint")
    ns = ap.parse_args(argv)
    if ns.cmd == "reverse-engineer":
        bp = viral_reverse_engineer.reverse_engineer_video(ns.source, name=ns.name)
        print(json.dumps(bp, ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "qa":
        cand = Path(ns.target)
        if cand.is_file() and cand.suffix.lower() == ".mp4":
            rep = rattle_qa.verify_rendered_video(cand, expected_format="auto")
        else:
            pj = _resolve_project(ns.target)
            spec = json.loads(pj.read_text(encoding="utf-8"))
            slug = str(spec.get("slug") or pj.parent.name).strip()
            fmt = "long" if str(spec.get("format") or "short").strip().lower() == "long" else "short"
            rep = rattle_qa.verify_rendered_video(pj.parent / "output" / f"{slug}.mp4", expected_format=fmt)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep.get("ok") else 1
    if ns.cmd == "list":
        return cmd_list()
    if ns.cmd == "auth":
        youtube_uploader.authorize_youtube()
        print("✓ Canal de YouTube autorizado y guardado en ~/.config/shorts-studio/youtube_token.json")
        return 0
    if ns.cmd == "upload":
        return cmd_upload(ns.project, ns.privacy, ns.publish_at)
    if ns.cmd == "publish":
        res = youtube_uploader.set_video_privacy(ns.video_id, privacy=ns.privacy, publish_at=ns.publish_at)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "comment":
        print(json.dumps(youtube_channel.post_top_comment(ns.video_id, ns.text), ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "delete":
        print(json.dumps(youtube_channel.delete_video(ns.video_id), ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "stats":
        print(json.dumps(youtube_channel.get_channel_and_videos_stats(), ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "social-status":
        social_uploaders.init_social_config_template()
        print(json.dumps(social_uploaders.social_status(), ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "social-setup":
        print(json.dumps(social_uploaders.interactive_social_setup(), ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "tiktok-auth":
        print(json.dumps(tiktok_oauth.interactive_tiktok_auth(), ensure_ascii=False, indent=2))
        return 0
    if ns.cmd == "crosspost":
        pj = _resolve_project(ns.project)
        spec = json.loads(pj.read_text(encoding="utf-8"))
        slug = str(spec.get("slug") or pj.parent.name).strip()
        mp4 = pj.parent / "output" / f"{slug}.mp4"
        if not mp4.is_file():
            raise SystemExit(f"Primero renderiza: shorts-studio build {pj.parent.name}")
        meta_p = pj.parent / "output" / f"{slug}_youtube_upload.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.is_file() else {"title": spec.get("youtube_title", slug)}
        res = social_uploaders.crosspost_all(mp4, meta, slug, public_video_url=ns.video_url)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    build_project(_resolve_project(ns.project))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
