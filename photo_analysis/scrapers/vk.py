"""
VK scraper via vk_api.
Собирает фото по геолокации (photos.search) и хэштегу (newsfeed.search).
Дополнительно: подтягивает город из профиля пользователя.
"""
import json
import time
import logging
from datetime import datetime, timezone
from typing import Iterator

import vk_api

import config
from storage.db import get_checkpoint, update_checkpoint

log = logging.getLogger(__name__)

_vk_session = None


def _get_vk():
    global _vk_session
    if _vk_session is None:
        session    = vk_api.VkApi(token=config.VK["token"])
        _vk_session = session.get_api()
    return _vk_session


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ts(dt_str: str) -> int:
    return int(datetime.fromisoformat(dt_str).replace(tzinfo=timezone.utc).timestamp())


def _parse_photo(item: dict, city_cfg: dict, caption: str = "") -> dict:
    taken_at = datetime.fromtimestamp(item.get("date", 0), tz=timezone.utc)

    lat = item.get("lat")
    lon = item.get("long")

    # Наибольший доступный размер
    sizes = item.get("sizes", [])
    url = None
    if sizes:
        best = max(sizes, key=lambda s: s.get("width", 0) * s.get("height", 0))
        url  = best.get("url")

    hashtags = [w.lstrip("#") for w in caption.split() if w.startswith("#")]

    return {
        "city_name":        city_cfg["name"],
        "platform":         "vk",
        "platform_id":      f"{item['owner_id']}_{item['id']}",
        "user_platform_id": str(item["owner_id"]),
        "username":         None,   # заполняется позже при обогащении
        "taken_at":         taken_at,
        "lat":              lat,
        "lon":              lon,
        "caption":          caption,
        "hashtags":         json.dumps(hashtags, ensure_ascii=False),
        "photo_url":        url,
        "local_path":       None,
        "user_type":        "unknown",
    }


# ── Geo search ────────────────────────────────────────────────────────────────

def scrape_by_location(city_cfg: dict) -> Iterator[dict]:
    """
    photos.search с привязкой к координатам города.
    VK API возвращает максимум 1000 фото за запрос (offset + count).
    """
    vk   = _get_vk()
    city = city_cfg["name"]
    lat, lon = city_cfg["lat"], city_cfg["lon"]
    radius   = int(city_cfg["radius_km"] * 1000)
    ts_from  = _ts(city_cfg["date_from"])
    ts_to    = _ts(city_cfg["date_to"])
    limit    = config.MAX_PHOTOS_PER_SOURCE

    checkpoint = get_checkpoint(city, "vk", "location", f"{lat},{lon}")
    if checkpoint and checkpoint.tzinfo is None:
        checkpoint = checkpoint.replace(tzinfo=timezone.utc)
    if checkpoint:
        log.info(f"VK geo {city}: чекпоинт {checkpoint.date()} — остановимся на этой дате")

    offset = 0
    total_yielded = 0

    while total_yielded < limit:
        batch_size = min(1000, limit - total_yielded)
        try:
            resp = vk.photos.search(
                lat=lat, long=lon,
                radius=radius,
                start_time=ts_from,
                end_time=ts_to,
                count=batch_size,
                offset=offset,
                sort=0,           # 0 = по дате (новее сначала)
            )
        except vk_api.exceptions.ApiError as e:
            log.error(f"VK photos.search error: {e}")
            break

        items = resp.get("items", [])
        if not items:
            break

        reached_checkpoint = False
        for item in items:
            taken_at = datetime.fromtimestamp(item.get("date", 0), tz=timezone.utc)

            if checkpoint and taken_at < checkpoint:
                log.info(f"VK geo {city}: достигли чекпоинта {checkpoint.date()}, стоп")
                reached_checkpoint = True
                break

            row = _parse_photo(item, city_cfg)
            yield row
            total_yielded += 1
            update_checkpoint(city, "vk", "location", f"{lat},{lon}", taken_at)

            if total_yielded >= limit:
                break

        time.sleep(config.REQUEST_DELAY_SEC)
        offset += len(items)

        if reached_checkpoint or len(items) < batch_size:
            break

    log.info(f"VK geo ({city}) → {total_yielded} фото")


# ── Hashtag search ────────────────────────────────────────────────────────────

def scrape_by_hashtag(city_cfg: dict) -> Iterator[dict]:
    """
    newsfeed.search по хэштегу.
    Возвращает записи; из каждой берём вложенные фото.
    """
    vk     = _get_vk()
    city   = city_cfg["name"]
    limit  = config.MAX_PHOTOS_PER_SOURCE
    ts_from = _ts(city_cfg["date_from"])
    ts_to   = _ts(city_cfg["date_to"])
    date_from = datetime.fromisoformat(city_cfg["date_from"]).replace(tzinfo=timezone.utc)

    for tag in city_cfg.get("hashtags", []):
        tag_clean  = tag.lstrip("#")
        checkpoint = get_checkpoint(city, "vk", "hashtag", tag_clean)
        if checkpoint and checkpoint.tzinfo is None:
            checkpoint = checkpoint.replace(tzinfo=timezone.utc)

        log.info(
            f"VK hashtag #{tag_clean}"
            + (f" (чекпоинт: {checkpoint.date()})" if checkpoint else "")
            + "..."
        )
        start_from    = None
        total_yielded = 0

        while total_yielded < limit:
            try:
                params = dict(
                    q=f"#{tag_clean}",
                    count=200,
                    start_time=ts_from,
                    end_time=ts_to,
                    extended=0,
                )
                if start_from:
                    params["start_from"] = start_from

                resp = vk.newsfeed.search(**params)
            except vk_api.exceptions.ApiError as e:
                log.error(f"VK newsfeed.search #{tag_clean}: {e}")
                break

            items     = resp.get("items", [])
            next_from = resp.get("next_from")

            reached_checkpoint = False
            for post in items:
                post_ts = datetime.fromtimestamp(post.get("date", 0), tz=timezone.utc)

                # VK newsfeed идёт newest→oldest: пост старее date_from — дальше нет смысла
                if post_ts < date_from:
                    log.info(f"  VK #{tag_clean}: достигли date_from {date_from.date()}, стоп")
                    reached_checkpoint = True
                    break

                if checkpoint and post_ts < checkpoint:
                    log.info(f"  VK #{tag_clean}: достигли чекпоинта {checkpoint.date()}, стоп")
                    reached_checkpoint = True
                    break

                text        = post.get("text", "")
                attachments = post.get("attachments", [])
                for att in attachments:
                    if att["type"] == "photo":
                        row = _parse_photo(att["photo"], city_cfg, caption=text)
                        row["user_platform_id"] = str(post.get("from_id", ""))
                        yield row
                        total_yielded += 1
                        update_checkpoint(city, "vk", "hashtag", tag_clean, post_ts)
                        if total_yielded >= limit:
                            break
                if reached_checkpoint or total_yielded >= limit:
                    break

            time.sleep(config.REQUEST_DELAY_SEC)
            if reached_checkpoint or not next_from or not items:
                break
            start_from = next_from

        log.info(f"  VK #{tag_clean} → {total_yielded} фото")


# ── User profile enrichment ───────────────────────────────────────────────────

def get_user_profile(vk_user_id: int) -> dict:
    """
    Подтягивает профиль VK пользователя: город и дату рождения.
    Возвращает dict с ключами city (str|None) и age (int|None).
    """
    if vk_user_id <= 0:
        return {"city": None, "age": None}   # группа, не пользователь
    vk = _get_vk()
    try:
        resp = vk.users.get(user_ids=vk_user_id, fields="city,bdate")
        if not resp:
            return {"city": None, "age": None}
        data = resp[0]
        city = data.get("city", {}).get("title")
        age  = _parse_age(data.get("bdate"))
        return {"city": city, "age": age}
    except Exception:
        return {"city": None, "age": None}


def _parse_age(bdate: str | None) -> int | None:
    """Парсит дату рождения VK (DD.MM.YYYY или DD.MM) → возраст."""
    if not bdate:
        return None
    parts = bdate.split(".")
    if len(parts) < 3:
        return None   # только день.месяц без года
    try:
        from datetime import date
        birth = date(int(parts[2]), int(parts[1]), int(parts[0]))
        today = date.today()
        return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    except Exception:
        return None


def enrich_users_city(city_name: str, target_city_names: list[str]):
    """
    Обходит всех VK-пользователей в БД без указания типа
    и проставляет user_type=local, если их profile_city совпадает.
    Также собирает возраст из bdate.
    Вызывается из pipeline после сбора данных.
    """
    from storage.db import get_engine, users_table
    from sqlalchemy import select, update, and_
    eng = get_engine()

    normalized = [c.lower() for c in target_city_names]

    with eng.connect() as conn:
        rows = conn.execute(
            select(users_table).where(
                and_(
                    users_table.c.platform == "vk",
                    users_table.c.profile_city.is_(None),
                )
            )
        ).fetchall()

    log.info(f"Обогащаем {len(rows)} VK пользователей из БД...")
    for row in rows:
        uid     = int(row.platform_id)
        profile = get_user_profile(uid)
        city    = profile["city"]
        age     = profile["age"]
        user_type = "local" if (city and city.lower() in normalized) else None
        with eng.begin() as conn:
            conn.execute(
                update(users_table)
                .where(users_table.c.id == row.id)
                .values(
                    profile_city = city,
                    age          = age,
                    user_type    = user_type or row.user_type,
                )
            )
        time.sleep(0.34)   # VK rate limit: 3 req/s
