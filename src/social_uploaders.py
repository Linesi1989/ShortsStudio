"""Multi-platform official uploaders & ready-to-post pack exporter for ShortsStudio.

Supports (100% official APIs, pure Python stdlib, Zero-Secrets config in ~/.config/shorts-studio/social_tokens.json):
- Multi-Red ready-to-post pack (~/Vídeos/Multi-Red/<slug>/) with tailored captions for TikTok, IG, FB
- Facebook Reels (Meta Graph API v21.0 direct binary upload to rupload.facebook.com)
- Instagram Reels (Meta Graph API v21.0 via public video_url)
- TikTok Inbox / Drafts (Official TikTok Content Posting API v2 FILE_UPLOAD)
- Optional generic webhook (Postiz / n8n / Make / Buffer bridge)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request

CONFIG_DIR = Path.home() / ".config" / "shorts-studio"
SOCIAL_TOKENS_PATH = CONFIG_DIR / "social_tokens.json"
MULTI_EXPORT_ROOT = Path.home() / "Vídeos" / "Multi-Red"
GRAPH_VER = "v21.0"


def load_social_config() -> dict:
    if not SOCIAL_TOKENS_PATH.is_file():
        return {}
    try:
        return json.loads(SOCIAL_TOKENS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def init_social_config_template() -> Path:
    """Create a 0600 template file if missing (never overwrites existing secrets)."""
    try:
        SOCIAL_TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not SOCIAL_TOKENS_PATH.is_file():
            tpl = {
                "facebook": {"page_id": "", "page_access_token": ""},
                "instagram": {"ig_user_id": "", "access_token": ""},
                "tiktok": {"access_token": ""},
                "webhook_url": "",
            }
            SOCIAL_TOKENS_PATH.write_text(json.dumps(tpl, indent=2) + "\n", encoding="utf-8")
            os.chmod(SOCIAL_TOKENS_PATH, 0o600)
    except OSError:
        pass
    return SOCIAL_TOKENS_PATH


def interactive_social_setup() -> dict:
    """Interactive terminal wizard to save official FB/IG/TikTok/Webhook credentials (0600)."""
    import getpass

    init_social_config_template()
    cfg = load_social_config()
    cfg.setdefault("facebook", {"page_id": "", "page_access_token": ""})
    cfg.setdefault("instagram", {"ig_user_id": "", "access_token": ""})
    cfg.setdefault("tiktok", {"access_token": ""})
    cfg.setdefault("webhook_url", "")

    print("=== Configuración Multi-Red de ShortsStudio (0 €/mes · APIs Oficiales) ===")
    print("Deja vacío cualquier campo que quieras omitir o mantener igual.\n")

    fb_id = input(f"1) Facebook Page ID [{cfg['facebook'].get('page_id') or 'vacío'}]: ").strip()
    if fb_id:
        cfg["facebook"]["page_id"] = fb_id
    fb_tok = getpass.getpass("   Facebook Page Access Token (oculto, Enter para omitir): ").strip()
    if fb_tok:
        cfg["facebook"]["page_access_token"] = fb_tok

    ig_id = input(f"2) Instagram Business/Creator User ID [{cfg['instagram'].get('ig_user_id') or 'vacío'}]: ").strip()
    if ig_id:
        cfg["instagram"]["ig_user_id"] = ig_id
    ig_tok = getpass.getpass("   Instagram Graph Access Token (oculto, Enter para omitir): ").strip()
    if ig_tok:
        cfg["instagram"]["access_token"] = ig_tok

    tt_tok = getpass.getpass("3) TikTok Content Posting Access Token (oculto, Enter para omitir): ").strip()
    if tt_tok:
        cfg["tiktok"]["access_token"] = tt_tok

    wh = input(f"4) Webhook opcional Postiz/n8n/Make [{cfg.get('webhook_url') or 'vacío'}]: ").strip()
    if wh:
        cfg["webhook_url"] = wh

    SOCIAL_TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SOCIAL_TOKENS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SOCIAL_TOKENS_PATH)
    st = social_status()
    print("\n✓ Configuración guardada en", SOCIAL_TOKENS_PATH, "(permisos 0600)")
    return st


def social_status() -> dict:
    cfg = load_social_config()
    fb = cfg.get("facebook") or {}
    ig = cfg.get("instagram") or {}
    tt = cfg.get("tiktok") or {}
    return {
        "config_path": str(SOCIAL_TOKENS_PATH),
        "youtube": (CONFIG_DIR / "youtube_token.json").is_file(),
        "facebook_reels": bool(fb.get("page_id") and fb.get("page_access_token")),
        "instagram_reels": bool(ig.get("ig_user_id") and ig.get("access_token")),
        "tiktok_inbox": bool(tt.get("access_token") or tt.get("refresh_token")),
        "webhook": bool(cfg.get("webhook_url")),
        "multi_export_dir": str(MULTI_EXPORT_ROOT),
    }


def _clean_tags(tags: list[str], extra: list[str]) -> str:
    seen: list[str] = []
    for t in list(tags) + extra:
        s = str(t or "").strip()
        if not s or s.lower() == "#shorts":
            continue
        if not s.startswith("#"):
            s = "#" + s
        if s.lower() not in {x.lower() for x in seen}:
            seen.append(s)
    return " ".join(seen[:7])


def _resolve_multi_export_root() -> Path:
    try:
        if MULTI_EXPORT_ROOT.parent.is_dir():
            MULTI_EXPORT_ROOT.mkdir(parents=True, exist_ok=True)
            return MULTI_EXPORT_ROOT
    except OSError:
        pass
    fallback = Path(__file__).resolve().parent.parent / "multi_red"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def export_multi_platform_pack(mp4_path: Path, yt_meta: dict, slug: str) -> dict:
    """Export rendered MP4 + platform-tailored captions for TikTok, Instagram Reels & Facebook Reels."""
    dst_dir = _resolve_multi_export_root() / slug
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst_mp4 = dst_dir / f"{slug}.mp4"
    shutil.copy2(mp4_path, dst_mp4)

    title = str(yt_meta.get("title") or slug).replace("#Shorts", "").strip()
    desc = str(yt_meta.get("description") or "").replace("#Shorts", "").strip()
    first_line = desc.splitlines()[0].strip() if desc else title
    pinned = str(yt_meta.get("pinned_comment") or "").strip()
    tags = yt_meta.get("hashtags") or []

    tt_tags = _clean_tags(tags, ["#psicologia", "#parati", "#comunicacion", "#desarrollopersonal"])
    ig_tags = _clean_tags(tags, ["#reels", "#psicologiapractica", "#comunicacion", "#mente"])

    tiktok_cap = f"{title}\n\n{pinned}\n\n{tt_tags}".strip()
    ig_fb_cap = f"{title}\n\n{first_line}\n\n{pinned}\n\nGuarda este vídeo para aplicarlo hoy.\n\n{ig_tags}".strip()

    (dst_dir / "tiktok_caption.txt").write_text(tiktok_cap + "\n", encoding="utf-8")
    (dst_dir / "instagram_facebook_caption.txt").write_text(ig_fb_cap + "\n", encoding="utf-8")
    manifest = {
        "slug": slug,
        "mp4": str(dst_mp4),
        "title": title,
        "tiktok_caption": tiktok_cap,
        "instagram_facebook_caption": ig_fb_cap,
        "pinned_comment": pinned,
    }
    (dst_dir / "social_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def _http_json(url: str, *, method: str = "POST", headers: dict | None = None, data: bytes | None = None, timeout: int = 60) -> dict:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if not raw.strip():
                return {"ok": True}
            try:
                return json.loads(raw)
            except ValueError:
                return {"ok": True, "raw": raw.strip()[:200]}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc


def upload_facebook_reel(mp4_path: Path, caption: str) -> dict:
    """Upload and publish a Facebook Reel via official Meta Graph API (direct binary upload)."""
    fb = (load_social_config().get("facebook") or {})
    page_id = str(fb.get("page_id") or "").strip()
    token = str(fb.get("page_access_token") or "").strip()
    if not (page_id and token):
        return {"ok": False, "skipped": True, "reason": "Configura facebook.page_id y page_access_token en social_tokens.json"}

    # Step 1: Initialize Reels upload session
    start_url = f"https://graph.facebook.com/{GRAPH_VER}/{page_id}/video_reels"
    start_body = urllib.parse.urlencode({"upload_phase": "start", "access_token": token}).encode("utf-8")
    init = _http_json(start_url, data=start_body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    video_id = str(init.get("video_id") or "")
    upload_url = str(init.get("upload_url") or f"https://rupload.facebook.com/video-upload/{GRAPH_VER}/{video_id}")
    if not video_id:
        raise RuntimeError(f"Facebook start no devolvió video_id: {init}")

    # Step 2: Binary upload
    blob = mp4_path.read_bytes()
    _http_json(
        upload_url,
        data=blob,
        headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(len(blob)),
            "Content-Type": "application/octet-stream",
        },
        timeout=180,
    )

    # Step 3: Publish Reel
    fin_body = urllib.parse.urlencode({
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": "PUBLISHED",
        "description": caption[:2200],
        "access_token": token,
    }).encode("utf-8")
    fin = _http_json(start_url, data=fin_body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    return {"ok": bool(fin.get("success", True)), "platform": "facebook_reels", "video_id": video_id}


def upload_instagram_reel(video_public_url: str, caption: str) -> dict:
    """Publish an Instagram Reel via official Meta Graph API (requires HTTPS video_url)."""
    ig = (load_social_config().get("instagram") or {})
    ig_id = str(ig.get("ig_user_id") or "").strip()
    token = str(ig.get("access_token") or "").strip()
    if not (ig_id and token and video_public_url.startswith("https://")):
        return {"ok": False, "skipped": True, "reason": "Requiere instagram.ig_user_id, access_token y video_url HTTPS"}

    create_url = f"https://graph.facebook.com/{GRAPH_VER}/{ig_id}/media"
    body = urllib.parse.urlencode({
        "media_type": "REELS",
        "video_url": video_public_url,
        "caption": caption[:2200],
        "share_to_feed": "true",
        "access_token": token,
    }).encode("utf-8")
    created = _http_json(create_url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    cid = str(created.get("id") or "")
    if not cid:
        raise RuntimeError(f"Instagram container error: {created}")

    # Wait briefly for Meta transcoding container FINISHED
    for _ in range(18):
        st = _http_json(
            f"https://graph.facebook.com/{GRAPH_VER}/{cid}?fields=status_code&access_token={urllib.parse.quote(token)}",
            method="GET",
        )
        code = str(st.get("status_code") or "")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram transcode error: {st}")
        time.sleep(5)

    pub_url = f"https://graph.facebook.com/{GRAPH_VER}/{ig_id}/media_publish"
    pub = _http_json(
        pub_url,
        data=urllib.parse.urlencode({"creation_id": cid, "access_token": token}).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return {"ok": bool(pub.get("id")), "platform": "instagram_reels", "media_id": pub.get("id", "")}


def upload_tiktok_inbox(mp4_path: Path) -> dict:
    """Send MP4 directly to TikTok Creator Inbox (Drafts) via official Content Posting API v2."""
    import tiktok_oauth

    token = tiktok_oauth.get_valid_access_token()
    if not token:
        return {"ok": False, "skipped": True, "reason": "Ejecuta 'shorts-studio tiktok-auth' para autorizar TikTok"}

    blob = mp4_path.read_bytes()
    size = len(blob)
    init = _http_json(
        "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/",
        data=json.dumps({
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": size,
                "chunk_size": size,
                "total_chunk_count": 1,
            }
        }).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
    )
    data = init.get("data") or {}
    up_url = str(data.get("upload_url") or "")
    pub_id = str(data.get("publish_id") or "")
    if not up_url:
        raise RuntimeError(f"TikTok init error: {init}")

    req = urllib.request.Request(
        up_url,
        data=blob,
        headers={
            "Content-Type": "video/mp4",
            "Content-Length": str(size),
            "Content-Range": f"bytes 0-{size - 1}/{size}",
        },
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        if resp.status not in (200, 201, 206):
            raise RuntimeError(f"TikTok PUT HTTP {resp.status}")
    return {"ok": True, "platform": "tiktok_inbox", "publish_id": pub_id}


def _stage_mp4_github_cdn(mp4_path: Path, slug: str) -> dict:
    """Force-push a single-commit orphan branch (reels-stage) with <slug>.mp4 for direct HTTPS CDN URL."""
    import subprocess
    import tempfile

    key_candidates = [Path.home() / ".ssh" / name for name in ("id_ed25519", "id_ed25519_leoraos")]
    existing_keys = [k for k in key_candidates if k.is_file()]
    if not existing_keys:
        return {"ok": False, "error": "No se encontró clave SSH en ~/.ssh/ (id_ed25519)"}
    fname = f"{slug}.mp4"
    try:
        with tempfile.TemporaryDirectory(prefix="leora-reels-stage-") as td:
            td_p = Path(td)
            shutil.copy2(mp4_path, td_p / fname)
            subprocess.run(["git", "-C", td, "init", "-b", "reels-stage"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "-C", td, "config", "user.name", "LeoraOS ShortsStudio"], check=True)
            subprocess.run(["git", "-C", td, "config", "user.email", "linesielorigina@gmail.com"], check=True)
            subprocess.run(["git", "-C", td, "config", "commit.gpgsign", "false"], check=True)
            subprocess.run(["git", "-C", td, "config", "core.compression", "0"], check=True)
            subprocess.run(["git", "-C", td, "config", "pack.compression", "0"], check=True)
            subprocess.run(["git", "-C", td, "remote", "add", "origin", "git@github.com:Linesi1989/LeoraOS-Web.git"], check=True)
            subprocess.run(["git", "-C", td, "add", fname], check=True)
            subprocess.run(["git", "-C", td, "commit", "-m", f"stage: {fname}"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            last_err = ""
            pushed = False
            for ssh_key in existing_keys:
                env = os.environ.copy()
                env["GIT_SSH_COMMAND"] = (
                    f"ssh -i {ssh_key} -o IdentitiesOnly=yes -o BatchMode=yes "
                    f"-o IPQoS=none -o ConnectTimeout=15 -o ServerAliveInterval=15 "
                    f"-o ServerAliveCountMax=3 -o StrictHostKeyChecking=accept-new"
                )
                proc = subprocess.run(
                    ["git", "-C", td, "push", "-f", "origin", "reels-stage"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if proc.returncode == 0:
                    pushed = True
                    break
                last_err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            if not pushed:
                return {"ok": False, "error": last_err[:240]}
        cdn_url = f"https://raw.githubusercontent.com/Linesi1989/LeoraOS-Web/reels-stage/{fname}"
        return {"ok": True, "filename": fname, "cdn_url": cdn_url}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:240]}


def _sync_mp4_to_gdrive_queue(mp4_path: Path, slug: str) -> dict:
    """Upload MP4 to GitHub CDN orphan branch (direct MP4 HTTPS for Meta/IG) + optional GoogleDrive backup."""
    cdn = _stage_mp4_github_cdn(mp4_path, slug)
    cdn_url = cdn.get("cdn_url", "")
    return {
        "ok": bool(cdn.get("ok")),
        "drive_folder": "ShortsStudio-Queue",
        "filename": f"{slug}.mp4",
        "drive_link": cdn_url,
        "direct_video_url": cdn_url,
        "error": cdn.get("error", ""),
    }


def crosspost_all(mp4_path: Path, yt_meta: dict, slug: str, *, public_video_url: str = "") -> dict:
    """Export Multi-Red pack and dispatch to every configured social platform safely."""
    pack = export_multi_platform_pack(mp4_path, yt_meta, slug)
    results: dict[str, dict] = {"multi_red_pack": {"ok": True, "dir": str(Path(pack["mp4"]).parent)}}

    st = social_status()
    if st["facebook_reels"]:
        try:
            results["facebook_reels"] = upload_facebook_reel(mp4_path, pack["instagram_facebook_caption"])
        except Exception as exc:
            results["facebook_reels"] = {"ok": False, "error": str(exc)}
    if st["instagram_reels"] and public_video_url:
        try:
            results["instagram_reels"] = upload_instagram_reel(public_video_url, pack["instagram_facebook_caption"])
        except Exception as exc:
            results["instagram_reels"] = {"ok": False, "error": str(exc)}
    if st["tiktok_inbox"]:
        try:
            results["tiktok_inbox"] = upload_tiktok_inbox(mp4_path)
        except Exception as exc:
            results["tiktok_inbox"] = {"ok": False, "error": str(exc)}

    wh = str(load_social_config().get("webhook_url") or "").strip()
    if wh.startswith(("http://", "https://")):
        try:
            gdrive = _sync_mp4_to_gdrive_queue(mp4_path, slug)
            results["gdrive_queue"] = gdrive
            if not gdrive.get("ok") or not gdrive.get("drive_link"):
                results["webhook"] = {
                    "ok": False,
                    "skipped": True,
                    "reason": f"Staging CDN falló; webhook cancelado: {gdrive.get('error') or 'sin URL'}",
                }
                return results
            payload = dict(pack)
            payload.update({
                "filename": f"{slug}.mp4",
                "drive_folder": "ShortsStudio-Queue",
                "drive_link": gdrive.get("drive_link", ""),
                "direct_video_url": gdrive.get("direct_video_url", ""),
                "gdrive_sync": True,
            })
            results["webhook"] = _http_json(wh, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
        except Exception as exc:
            results["webhook"] = {"ok": False, "error": str(exc)}
    return results
