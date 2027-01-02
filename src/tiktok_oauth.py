"""Official TikTok OAuth2 v2 helper with automatic refresh_token renewal (0 €/mes, stdlib only)."""
from __future__ import annotations

import getpass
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
SOCIAL_TOKENS_PATH = CONFIG_DIR / "social_tokens.json"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
DEFAULT_REDIRECT_URI = "https://linesi1989.github.io/LeoraOS-Web/"
DEFAULT_SCOPES = "user.info.basic,video.upload,video.publish"


def _load_cfg() -> dict:
    if not SOCIAL_TOKENS_PATH.is_file():
        return {}
    try:
        return json.loads(SOCIAL_TOKENS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cfg(cfg: dict) -> None:
    SOCIAL_TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SOCIAL_TOKENS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SOCIAL_TOKENS_PATH)


def _post_form(url: str, params: dict[str, str]) -> dict:
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Cache-Control": "no-cache",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"TikTok OAuth HTTP {exc.code}: {raw}") from exc


def _extract_code(raw_input: str) -> str:
    txt = raw_input.strip()
    if "code=" in txt:
        parsed = urllib.parse.urlparse(txt)
        qs = urllib.parse.parse_qs(parsed.query)
        vals = qs.get("code") or []
        if vals:
            return urllib.parse.unquote(vals[0])
    return urllib.parse.unquote(txt)


def _store_token_response(cfg: dict, tt: dict, tok: dict) -> dict:
    now = int(time.time())
    access = str(tok.get("access_token") or "").strip()
    if not access:
        err = tok.get("error_description") or tok.get("error") or str(tok)
        raise RuntimeError(f"TikTok no devolvió access_token: {err}")
    tt["access_token"] = access
    tt["expires_at"] = now + int(tok.get("expires_in") or 86400) - 120
    if tok.get("refresh_token"):
        tt["refresh_token"] = str(tok["refresh_token"]).strip()
        tt["refresh_expires_at"] = now + int(tok.get("refresh_expires_in") or 31536000) - 3600
    if tok.get("open_id"):
        tt["open_id"] = str(tok["open_id"]).strip()
    if tok.get("scope"):
        tt["scope"] = str(tok["scope"]).strip()
    cfg["tiktok"] = tt
    _save_cfg(cfg)
    return {
        "ok": True,
        "open_id": tt.get("open_id", ""),
        "scope": tt.get("scope", ""),
        "expires_in_sec": max(0, tt["expires_at"] - now),
        "has_refresh_token": bool(tt.get("refresh_token")),
    }


def refresh_access_token(cfg: dict | None = None) -> str:
    """Refresh TikTok access_token using stored refresh_token + client credentials."""
    cfg = cfg if cfg is not None else _load_cfg()
    tt = cfg.get("tiktok") or {}
    ck = str(tt.get("client_key") or "").strip()
    cs = str(tt.get("client_secret") or "").strip()
    rt = str(tt.get("refresh_token") or "").strip()
    if not (ck and cs and rt):
        return str(tt.get("access_token") or "").strip()
    tok = _post_form(
        TOKEN_URL,
        {
            "client_key": ck,
            "client_secret": cs,
            "grant_type": "refresh_token",
            "refresh_token": rt,
        },
    )
    _store_token_response(cfg, tt, tok)
    return str(cfg["tiktok"]["access_token"])


def get_valid_access_token() -> str:
    """Return a valid TikTok access_token, refreshing automatically if near expiry."""
    cfg = _load_cfg()
    tt = cfg.get("tiktok") or {}
    access = str(tt.get("access_token") or "").strip()
    expires_at = int(tt.get("expires_at") or 0)
    if access and (expires_at == 0 or time.time() < expires_at):
        return access
    if tt.get("refresh_token") and tt.get("client_key") and tt.get("client_secret"):
        return refresh_access_token(cfg)
    return access


def interactive_tiktok_auth() -> dict:
    """Interactive terminal OAuth2 wizard (Zero-Secrets: never prints secrets, saves 0600)."""
    cfg = _load_cfg()
    tt = dict(cfg.get("tiktok") or {})
    print("=== Autorización Oficial TikTok Content Posting API (0 €/mes) ===")
    print("Tus claves se guardan localmente en ~/.config/shorts-studio/social_tokens.json (permisos 0600).\n")

    cur_ck = str(tt.get("client_key") or "")
    ck = input(f"1) Sandbox Client Key [{('configurada' if cur_ck else 'vacío')}]: ").strip() or cur_ck
    cs_in = getpass.getpass("2) Sandbox Client Secret (oculto, Enter para mantener): ").strip()
    cs = cs_in or str(tt.get("client_secret") or "")
    cur_ru = str(tt.get("redirect_uri") or DEFAULT_REDIRECT_URI)
    ru = input(f"3) Redirect URI [{cur_ru}]: ").strip() or cur_ru
    if not (ck and cs):
        raise SystemExit("Faltan Client Key y/o Client Secret de TikTok Sandbox.")

    tt["client_key"] = ck
    tt["client_secret"] = cs
    tt["redirect_uri"] = ru
    cfg["tiktok"] = tt
    _save_cfg(cfg)

    state = secrets.token_urlsafe(16)
    auth_params = urllib.parse.urlencode({
        "client_key": ck,
        "scope": DEFAULT_SCOPES,
        "response_type": "code",
        "redirect_uri": ru,
        "state": state,
    })
    url = f"{AUTH_URL}?{auth_params}"
    print("\nAbre esta URL en tu navegador y autoriza tu cuenta de TikTok:\n")
    print(url)
    print("\nAl aceptar, el navegador te redirigirá a tu Redirect URI con '?code=...' en la barra de direcciones.")
    try:
        webbrowser.open(url)
    except Exception:
        pass

    raw = input("\n4) Pega aquí la URL completa de redirección (o solo el valor de code): ").strip()
    code = _extract_code(raw)
    if not code:
        raise SystemExit("No se recibió ningún código de autorización.")

    tok = _post_form(
        TOKEN_URL,
        {
            "client_key": ck,
            "client_secret": cs,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": ru,
        },
    )
    res = _store_token_response(cfg, tt, tok)
    print("\n✓ TikTok autorizado correctamente con renovación automática (refresh_token guardado en 0600).")
    return res
