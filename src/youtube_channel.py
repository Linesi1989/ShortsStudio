"""YouTube Data API v3 channel management: comments, stats, listing, and cleanup (pure stdlib)."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

import youtube_uploader

API_BASE = "https://www.googleapis.com/youtube/v3"


def _api_request(
    endpoint: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    payload: dict | None = None,
) -> dict:
    token = youtube_uploader.get_valid_access_token()
    url = f"{API_BASE}/{endpoint}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8").strip()
            return json.loads(raw) if raw else {"ok": True}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"YouTube API error ({exc.code}) en {endpoint}: {detail}") from exc


def post_top_comment(video_id: str, text: str) -> dict:
    """Post an engagement comment on a YouTube video/Short."""
    res = _api_request(
        "commentThreads",
        method="POST",
        params={"part": "snippet"},
        payload={
            "snippet": {
                "videoId": video_id,
                "topLevelComment": {"snippet": {"textOriginal": text.strip()}},
            }
        },
    )
    return {"ok": bool(res.get("id")), "comment_id": res.get("id", ""), "video_id": video_id}


def delete_video(video_id: str) -> dict:
    """Permanently delete a video from the authenticated channel."""
    _api_request("videos", method="DELETE", params={"id": video_id})
    return {"ok": True, "deleted_video_id": video_id}


def get_channel_and_videos_stats(max_results: int = 20) -> dict:
    """Return channel subscriber/view totals plus stats for the latest uploaded videos."""
    ch = _api_request("channels", params={"part": "snippet,statistics,contentDetails", "mine": "true"})
    items = ch.get("items") or []
    if not items:
        return {"ok": False, "error": "No se encontró canal asociado."}
    c0 = items[0]
    uploads_pl = ((c0.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads", "")
    vids: list[dict] = []
    if uploads_pl:
        pl = _api_request(
            "playlistItems",
            params={"part": "contentDetails", "playlistId": uploads_pl, "maxResults": str(min(50, max_results))},
        )
        ids = [it["contentDetails"]["videoId"] for it in pl.get("items", []) if it.get("contentDetails", {}).get("videoId")]
        if ids:
            vd = _api_request("videos", params={"part": "snippet,status,statistics", "id": ",".join(ids)})
            for it in vd.get("items", []):
                sn = it.get("snippet") or {}
                st = it.get("status") or {}
                stats = it.get("statistics") or {}
                vids.append({
                    "id": it.get("id"),
                    "title": sn.get("title", ""),
                    "privacy": st.get("privacyStatus", ""),
                    "publish_at": st.get("publishAt"),
                    "views": int(stats.get("viewCount") or 0),
                    "likes": int(stats.get("likeCount") or 0),
                    "comments": int(stats.get("commentCount") or 0),
                })
    c_stats = c0.get("statistics") or {}
    return {
        "ok": True,
        "channel_title": (c0.get("snippet") or {}).get("title", ""),
        "subscribers": int(c_stats.get("subscriberCount") or 0),
        "total_views": int(c_stats.get("viewCount") or 0),
        "video_count": int(c_stats.get("videoCount") or 0),
        "videos": vids,
    }
