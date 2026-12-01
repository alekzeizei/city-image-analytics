"""
Instagram scraper via official Facebook Graph API.
Работает по хэштегам — геопоиск в официальном API недоступен.
Не требует российского IP.

Требует: ig_hashtag_ids в конфиге города — {хэштег: hashtag_id}
Доступные поля: id, media_url, timestamp, caption, media_type, permalink
"""
import json
import time
import logging
from datetime import datetime, timezone
from typing import Iterator

import requests

import config
from storage.db import get_checkpoint, update_checkpoint

log = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v22.0"
IG_USER_ID = "17841440083576005"

# recent_media поддерживает все поля + пагинацию
FIELDS_RECENT = "id,media_url,timestamp,permalink"
# top_media — меньше полей, без пагинации, лимит ≤ 10
FIELDS_TOP    = "id,media_url,timestamp,permalink"


class GraphAPIError(Exception):
    pass


def _get(endpoint: str, params: dict) -> dict:
    p = {**params, "access_token": config.INSTAGRAM_GRAPH_TOKEN}
    resp = requests.get(f"{GRAPH_BASE}/{endpoint}", params=p, timeout=30)
    data = resp.json()
    if "error" in data:
        raise GraphAPIError(data["error"].get("message", str(data["error"])))
    return data


def _parse_media(item: dict, city_cfg: dict) -> dict | None:
    ts = item.get("timestamp")
    if not ts:
        return None
    taken_at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if taken_at.tzinfo is None:
        taken_at = taken_at.replace(tzinfo=timezone.utc)

    url = item.get("media_url")
    if not url:
        return None

    caption  = item.get("caption", "") or ""
    hashtags = [w.lstrip("#") for w in caption.split() if w.startswith("#")]

    return {
        "city_name":        city_cfg["name"],
        "platform":         "instagram",
        "platform_id":      str(item["id"]),
        "user_platform_id": None,
        "username":         None,
        "taken_at":         taken_at,
        "lat":              None,
        "lon":              None,
        "caption":          caption,
        "hashtags":         json.dumps(hashtags, ensure_ascii=False),
        "photo_url":        url,
        "local_path":       None,
        "user_type":        "tourist",
    }


def _scrape_endpoint(hashtag_id: str, tag: str, city_cfg: dict,
                     endpoint: str = "recent_media") -> Iterator[dict]:
    city      = city_cfg["name"]
    date_from = datetime.fromisoformat(city_cfg["date_from"]).replace(tzinfo=timezone.utc)
    date_to   = datetime.fromisoformat(city_cfg["date_to"]).replace(tzinfo=timezone.utc)
    # top_media — «лучшие» посты всех времён, не хронологические → чекпоинт не применяем
    if endpoint == "top_media":
        checkpoint = None
    else:
        checkpoint = get_checkpoint(city, "instagram_graph", f"hashtag_{endpoint}", tag)
        if checkpoint and checkpoint.tzinfo is None:
            checkpoint = checkpoint.replace(tzinfo=timezone.utc)

    log.info(f"Instagram Graph #{tag} ({endpoint})"
             + (f" чекпоинт={checkpoint.date()}" if checkpoint else ""))

    fields = FIELDS_TOP if endpoint == "top_media" else FIELDS_RECENT
    limit  = 25

    count  = 0
    cursor = None

    while count < config.MAX_PHOTOS_PER_SOURCE:
        params = {"user_id": IG_USER_ID, "fields": fields, "limit": limit}
        if cursor:
            params["after"] = cursor

        try:
            data = _get(f"{hashtag_id}/{endpoint}", params)
        except GraphAPIError as e:
            log.error(f"Graph API #{tag}: {e}")
            break

        items  = data.get("data", [])
        paging = data.get("paging", {})
        cursor = paging.get("cursors", {}).get("after")

        if not items:
            break

        stop = False
        for item in items:
            row = _parse_media(item, city_cfg)
            if row is None:
                continue
            t = row["taken_at"]

            if t < date_from:
                log.info(f"  #{tag}: достигли date_from, стоп")
                stop = True; break

            if checkpoint and t < checkpoint:
                log.info(f"  #{tag}: достигли чекпоинта {checkpoint.date()}, стоп")
                stop = True; break

            if t > date_to:
                continue

            yield row
            count += 1
            update_checkpoint(city, "instagram_graph", f"hashtag_{endpoint}", tag, t)

            if count >= config.MAX_PHOTOS_PER_SOURCE:
                stop = True; break

        time.sleep(config.REQUEST_DELAY_SEC)

        if stop or not cursor or not paging.get("next"):
            break

    log.info(f"  #{tag} ({endpoint}) → {count} фото")


def scrape_by_hashtag(city_cfg: dict) -> Iterator[dict]:
    """Собирает медиа по ig_hashtag_ids из конфига города."""
    if not config.INSTAGRAM_GRAPH_TOKEN:
        return

    known_ids: dict = city_cfg.get("ig_hashtag_ids", {})
    if not known_ids:
        log.info(f"Instagram Graph: нет ig_hashtag_ids для {city_cfg['name']}")
        return

    for tag, hashtag_id in known_ids.items():
        if not hashtag_id:
            continue
        yield from _scrape_endpoint(hashtag_id, tag, city_cfg, "recent_media")
        yield from _scrape_endpoint(hashtag_id, tag, city_cfg, "top_media")
