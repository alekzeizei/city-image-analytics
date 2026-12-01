"""
Классификация пользователей на местных и туристов.

Логика:
  1. VK: если город профиля совпадает с исследуемым → local (приоритет)
  2. Если у пользователя N+ фото, все уложились в M дней → tourist
  3. Если фото распределены на T+ дней → local
  4. Иначе (мало фото / неопределённый паттерн) → tourist
     (предположение: случайный путешественник с одним фото скорее турист)

Пороги задаются в config.
"""
import logging
from collections import defaultdict
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select, update, and_

import config
from storage.db import get_engine, photos_table, users_table

log = logging.getLogger(__name__)


def _day_span(dates: list[datetime]) -> int:
    if len(dates) < 2:
        return 0
    dates_sorted = sorted(d for d in dates if d is not None)
    return (dates_sorted[-1] - dates_sorted[0]).days


def classify_users(city_name: str, vk_city_aliases: list[str] | None = None):
    """
    Проставляет user_type в таблице users и photos для конкретного города.
    vk_city_aliases — список вариантов написания города в VK профилях.
    Unknown → tourist (пользователь с малым числом фото скорее всего приезжий).
    """
    eng = get_engine()
    aliases = [a.lower() for a in (vk_city_aliases or [city_name])]

    # Собираем все фото города, группируем по пользователям
    with eng.connect() as conn:
        rows = conn.execute(
            select(
                photos_table.c.id,
                photos_table.c.platform,
                photos_table.c.user_platform_id,
                photos_table.c.taken_at,
            ).where(photos_table.c.city_name == city_name)
        ).fetchall()

        user_rows = conn.execute(select(users_table)).fetchall()

    # Профильные города VK
    profile_cities: dict[str, str | None] = {
        f"{r.platform}:{r.platform_id}": r.profile_city
        for r in user_rows
    }

    # Группируем фото по пользователю
    user_photos: dict[str, list] = defaultdict(list)
    for r in rows:
        key = f"{r.platform}:{r.user_platform_id}"
        user_photos[key].append(r)

    decisions: dict[str, str] = {}   # key → user_type
    # Причина решения для статистики
    reasons:   dict[str, str] = {}

    for key, photos in user_photos.items():
        platform, uid = key.split(":", 1)

        # Нет ID пользователя (Instagram Graph API) → турист по умолчанию
        if not uid or uid == "None":
            decisions[key] = "tourist"
            reasons[key]   = "no_user_id"
            continue

        # Приоритет 1: VK профильный город
        if platform == "vk":
            pcity = profile_cities.get(key)
            if pcity and pcity.lower() in aliases:
                decisions[key] = "local"
                reasons[key]   = "vk_profile_city"
                continue

        if len(photos) < config.TOURIST_MIN_PHOTOS:
            # Мало фото — недостаточно данных, считаем туристом
            decisions[key] = "tourist"
            reasons[key]   = "too_few_photos"
            continue

        dates = [p.taken_at for p in photos if p.taken_at]
        span  = _day_span(dates)

        if span <= config.TOURIST_MAX_DAYS:
            decisions[key] = "tourist"
            reasons[key]   = f"short_span_{span}d"
        elif span >= config.LOCAL_MIN_SPREAD_DAYS:
            decisions[key] = "local"
            reasons[key]   = f"long_span_{span}d"
        else:
            # Промежуточный диапазон — тоже турист
            decisions[key] = "tourist"
            reasons[key]   = f"mid_span_{span}d"

    # Записываем в БД
    with eng.begin() as conn:
        for key, utype in decisions.items():
            platform, uid = key.split(":", 1)
            conn.execute(
                update(photos_table)
                .where(and_(
                    photos_table.c.city_name        == city_name,
                    photos_table.c.platform          == platform,
                    photos_table.c.user_platform_id  == uid,
                ))
                .values(user_type=utype)
            )
            conn.execute(
                update(users_table)
                .where(and_(
                    users_table.c.platform    == platform,
                    users_table.c.platform_id == uid,
                ))
                .values(user_type=utype)
            )

    # ── Статистика ────────────────────────────────────────────────────────────
    counts = defaultdict(int)
    for v in decisions.values():
        counts[v] += 1

    total_users  = len(decisions)
    total_photos = len(rows)

    log.info(f"{'─'*55}")
    log.info(f"Классификация пользователей: {city_name}")
    log.info(f"  Всего пользователей: {total_users}")
    log.info(f"  Всего фото:          {total_photos}")
    log.info(f"  local:   {counts['local']:5d} польз. "
             f"({counts['local']/total_users*100:.1f}%)")
    log.info(f"  tourist: {counts['tourist']:5d} польз. "
             f"({counts['tourist']/total_users*100:.1f}%)")

    # Разбивка причин
    reason_counts = defaultdict(int)
    for r in reasons.values():
        # Группируем по префиксу
        prefix = r.split("_")[0] if r.startswith(("too", "vk", "short", "long", "mid")) else r
        reason_counts[prefix] += 1
    log.info(f"  Причины: vk_profile={reason_counts['vk']} | "
             f"few_photos={reason_counts['too']} | "
             f"short_span={reason_counts['short']} | "
             f"long_span={reason_counts['long']} | "
             f"mid_span={reason_counts['mid']}")

    # Фото по типу пользователя
    photo_type_counts = defaultdict(int)
    for r in rows:
        key = f"{r.platform}:{r.user_platform_id}"
        photo_type_counts[decisions.get(key, "unknown")] += 1
    log.info(f"  Фото local:   {photo_type_counts['local']:6d} "
             f"({photo_type_counts['local']/total_photos*100:.1f}%)")
    log.info(f"  Фото tourist: {photo_type_counts['tourist']:6d} "
             f"({photo_type_counts['tourist']/total_photos*100:.1f}%)")

    # По платформам
    platform_counts: dict[str, defaultdict] = {}
    for r in rows:
        key = f"{r.platform}:{r.user_platform_id}"
        utype = decisions.get(key, "unknown")
        if r.platform not in platform_counts:
            platform_counts[r.platform] = defaultdict(int)
        platform_counts[r.platform][utype] += 1
    for platform, pc in sorted(platform_counts.items()):
        log.info(f"  {platform:12s}: local={pc['local']}, tourist={pc['tourist']}")
    log.info(f"{'─'*55}")

    return dict(decisions)
