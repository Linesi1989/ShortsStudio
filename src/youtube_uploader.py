"""Official YouTube Data API v3 OAuth2 & Resumable Shorts Uploader (pure Python stdlib)."""
from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

CONFIG_DIR = Path.home() / ".config" / "shorts-studio"
CLIENT_SECRETS_PATH = CONFIG_DIR / "client_secrets.json"
TOKEN_PATH = CONFIG_DIR / "youtube_token.json"

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl"


def _load_client_config(secrets_path: Path = CLIENT_SECRETS_PATH) -> dict:
    if not secrets_path.is_file():
        raise FileNotFoundError(
            f"Falta el archivo oficial OAuth2: {secrets_path}\n"
            "Pasos (1 sola vez, gratis en Google Cloud Console):\n"
            "  1. Abre https://console.cloud.google.com/apis/library/youtube.googleapis.com y habilita 'YouTube Data API v3'.\n"
            "  2. En 'Credenciales' -> 'Crear credenciales' -> 'ID de cliente OAuth' -> tipo 'Aplicación de escritorio'.\n"
            f"  3. Descarga el JSON y guárdalo como: {secrets_path}\n"
            "  4. Ejecuta: shorts-studio auth"
        )
    raw = json.loads(secrets_path.read_text(encoding="utf-8"))
    cfg = raw.get("installed") or raw.get("web") or raw
    if not cfg.get("client_id") or not cfg.get("client_secret"):
        raise ValueError(f"Archivo OAuth2 inválido (faltan client_id/client_secret): {secrets_path}")
    return cfg


def _save_token(token_data: dict, token_path: Path = TOKEN_PATH) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = token_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(token_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(token_path)


def _post_form(url: str, params: dict) -> dict:
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Error OAuth2 ({exc.code}): {detail}") from exc


def authorize_youtube(
    secrets_path: Path = CLIENT_SECRETS_PATH,
    token_path: Path = TOKEN_PATH,
    timeout_sec: int = 180,
) -> dict:
    """Run local loopback OAuth2 flow so the user authorizes YouTube uploads once."""
    cfg = _load_client_config(secrets_path)
    state = secrets.token_urlsafe(24)
    result: dict = {}

    class _CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result["code"] = (qs.get("code") or [""])[0]
            result["state"] = (qs.get("state") or [""])[0]
            result["error"] = (qs.get("error") or [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = (
                "<h2>✅ Canal de YouTube autorizado para ShortsStudio</h2>"
                "<p>Puedes cerrar esta pestaña y volver a la terminal.</p>"
                if result["code"] and not result["error"]
                else f"<h2>⚠️ Autorización cancelada: {result['error']}</h2>"
            )
            self.wfile.write(msg.encode("utf-8"))

        def log_message(self, _fmt, *_args):
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}"
    server.timeout = timeout_sec

    params = urllib.parse.urlencode({
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })
    url = f"{AUTH_URL}?{params}"
    print(f"Abriendo autorización oficial de Google:\n  {url}", flush=True)
    webbrowser.open(url)
    server.handle_request()
    server.server_close()

    if result.get("error"):
        raise RuntimeError(f"Autorización rechazada: {result['error']}")
    if not result.get("code") or result.get("state") != state:
        raise RuntimeError("No se recibió código OAuth2 válido (tiempo agotado o state inválido).")

    tok = _post_form(TOKEN_URL, {
        "code": result["code"],
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    })
    tok["obtained_at"] = int(time.time())
    _save_token(tok, token_path)
    return tok


def get_valid_access_token(
    secrets_path: Path = CLIENT_SECRETS_PATH,
    token_path: Path = TOKEN_PATH,
) -> str:
    if not token_path.is_file():
        raise FileNotFoundError(
            f"Aún no has autorizado tu canal ({token_path} no existe). Ejecuta primero: shorts-studio auth"
        )
    tok = json.loads(token_path.read_text(encoding="utf-8"))
    obtained = int(tok.get("obtained_at") or 0)
    expires_in = int(tok.get("expires_in") or 3500)
    if tok.get("access_token") and time.time() < obtained + expires_in - 120:
        return str(tok["access_token"])

    refresh_token = tok.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("El token expiró y no incluye refresh_token. Ejecuta: shorts-studio auth")
    cfg = _load_client_config(secrets_path)
    refreshed = _post_form(TOKEN_URL, {
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })
    tok["access_token"] = refreshed["access_token"]
    tok["expires_in"] = refreshed.get("expires_in", 3600)
    tok["obtained_at"] = int(time.time())
    _save_token(tok, token_path)
    return str(tok["access_token"])


def upload_short(
    video_path: Path,
    meta: dict,
    *,
    privacy: str = "private",
    publish_at: str = "",
    category_id: str = "27",
) -> dict:
    """Upload a vertical MP4 Short to YouTube using the official Resumable Upload API."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video no encontrado: {video_path}")
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("privacy debe ser private, unlisted o public")

    access_token = get_valid_access_token()
    tags = [str(t).lstrip("#").strip() for t in meta.get("hashtags", []) if str(t).strip()]
    status_obj: dict = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if publish_at:
        status_obj["privacyStatus"] = "private"
        status_obj["publishAt"] = publish_at

    body = json.dumps({
        "snippet": {
            "title": str(meta.get("title") or video_path.stem)[:100],
            "description": str(meta.get("description") or "")[:5000],
            "tags": tags[:15],
            "categoryId": str(category_id),
        },
        "status": status_obj,
    }).encode("utf-8")

    file_size = video_path.stat().st_size
    init_req = urllib.request.Request(
        f"{UPLOAD_URL}?uploadType=resumable&part=snippet,status",
        data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(init_req, timeout=30) as resp:
            upload_uri = resp.headers.get("Location")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Error iniciando subida YouTube ({exc.code}): {detail}") from exc

    if not upload_uri:
        raise RuntimeError("YouTube no devolvió URI de subida resumible.")

    video_bytes = video_path.read_bytes()
    put_req = urllib.request.Request(
        upload_uri,
        data=video_bytes,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Length": str(file_size),
            "Content-Type": "video/mp4",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(put_req, timeout=300) as resp:
            created = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Error subiendo MP4 a YouTube ({exc.code}): {detail}") from exc

    vid_id = created.get("id", "")
    actual_privacy = (created.get("status") or {}).get("privacyStatus") or status_obj["privacyStatus"]
    return {
        "ok": bool(vid_id),
        "video_id": vid_id,
        "url": f"https://youtube.com/shorts/{vid_id}" if vid_id else "",
        "studio_url": f"https://studio.youtube.com/video/{vid_id}/edit" if vid_id else "",
        "privacy": actual_privacy,
        "publish_at": publish_at or None,
        "pinned_comment_text": meta.get("pinned_comment", ""),
    }


def set_video_privacy(
    video_id: str,
    *,
    privacy: str = "public",
    publish_at: str = "",
) -> dict:
    """Update privacyStatus (public/unlisted/private) or schedule publishAt on an existing YouTube video."""
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("privacy debe ser private, unlisted o public")
    access_token = get_valid_access_token()
    status_obj: dict = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if publish_at:
        status_obj["privacyStatus"] = "private"
        status_obj["publishAt"] = publish_at
    body = json.dumps({"id": video_id, "status": status_obj}).encode("utf-8")
    req = urllib.request.Request(
        f"{VIDEOS_URL}?part=status",
        data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            updated = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Error actualizando privacidad ({exc.code}): {detail}") from exc
    st = updated.get("status") or {}
    return {
        "ok": True,
        "video_id": video_id,
        "privacy": st.get("privacyStatus", privacy),
        "publish_at": st.get("publishAt") or (publish_at or None),
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
    }
