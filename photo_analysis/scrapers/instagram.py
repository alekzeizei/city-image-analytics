"""
Instagram scraper via instagrapi (unofficial private API).
Collects photos by location ID or hashtag, within a date range.

ВАЖНО: используйте аккаунт-«жертву», не основной. Instagram активно блокирует.
"""
import json
import time
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from instagrapi import Client
from instagrapi.exceptions import (
    LoginRequired, MediaNotFound, PleaseWaitFewMinutes, BadPassword,
    ChallengeRequired, ChallengeError,
)

import config
from geo.extractor import download_image
from storage.db import get_checkpoint, update_checkpoint

log = logging.getLogger(__name__)

# Сколько подряд идущих постов старее чекпоинта нужно увидеть, чтобы остановиться.
# API "recent" не строго хронологический — редкие старые посты появляются среди новых.
_CHECKPOINT_CONSECUTIVE_STOP = 5

# Пауза перед повторным логином после 403 (секунды)
_RELOGIN_WAIT_SEC = 60

_client: Client | None = None
_account_idx: int = 0          # индекс текущего аккаунта в пуле
_all_banned: bool = False       # все аккаунты перебраны — ждём


class InstagramBanned(Exception):
    """Текущий аккаунт/IP заблокирован — нужно переключиться или подождать."""


class AllAccountsBanned(Exception):
    """Все аккаунты в пуле заблокированы."""


# ── helpers ────────────────────────────────────────────────────────────────────

def _session_path(username: str) -> Path:
    """Путь к файлу сессии для конкретного аккаунта."""
    return Path(f"ig_session_{username}.json")


def _resolve_challenge(cl: Client):
    """
    Прохождение верификации Instagram.
    Если Instagram уже одобрил логин (прислал письмо) — просто продолжаем.
    """
    print("\n" + "="*55)
    print("Instagram требует верификацию.")
    print("Если пришло письмо о новом входе — просто нажми Enter.")
    print("Если пришёл код — введи его.")
    print("="*55)

    code = input("Код (или Enter если письмо уже пришло): ").strip()

    try:
        if code:
            cl.challenge_resolve(cl.last_json, code)
        else:
            cl.challenge_resolve(cl.last_json)
        print("✓ Продолжаем...")
    except Exception as e:
        log.warning(f"challenge_resolve: {e} — пробуем продолжить с текущей сессией")

    try:
        cl.get_timeline_feed()
        log.info("Instagram: сессия активна после верификации")
    except Exception:
        raise InstagramBanned("Верификация не пройдена — попробуй снова.")


def _login_account(account: dict, force_relogin: bool = False) -> Client:
    """
    Создаёт/восстанавливает клиент для одного аккаунта.
    Поднимает InstagramBanned если аккаунт/IP заблокирован.
    """
    username = account["username"]
    password = account["password"]
    session_path = _session_path(username)

    cl = Client()

    # Пробуем существующую сессию первой — даже при force_relogin.
    if session_path.exists():
        cl.load_settings(session_path)
        try:
            cl.get_timeline_feed()
            log.info(f"Instagram [{username}]: сессия загружена из кэша")
            return cl
        except LoginRequired:
            # LoginRequired от instagrapi иногда означает 403 (IP-бан), а не просто устаревший токен.
            # Если пробуем уже после force_relogin — значит логин прошёл, но IP всё равно банит → бан.
            if force_relogin:
                raise InstagramBanned(
                    f"[{username}] IP забанен — LoginRequired даже после свежего логина."
                )
            log.info(f"Instagram [{username}]: сессия устарела, пробуем логин...")
        except Exception as e:
            err = str(e)
            if "403" in err or "feedback_required" in err or "checkpoint" in err.lower():
                raise InstagramBanned(
                    f"[{username}] Аккаунт заблокирован (403/feedback). Пробуем следующий."
                ) from e

    if force_relogin:
        log.info(f"Instagram [{username}]: ждём {_RELOGIN_WAIT_SEC}с перед логином...")
        time.sleep(_RELOGIN_WAIT_SEC)

    try:
        cl.login(username, password)
    except ChallengeRequired:
        try:
            _resolve_challenge(cl)
        except (InstagramBanned, ChallengeError) as e:
            raise InstagramBanned(
                f"[{username}] Challenge не пройден, пробуем следующий аккаунт."
            ) from e
    except (ChallengeError, BadPassword) as e:
        raise InstagramBanned(
            f"[{username}] {type(e).__name__} / IP забанен. Пробуем следующий аккаунт."
        ) from e
    except Exception as e:
        err = str(e)
        if "403" in err or "feedback_required" in err:
            raise InstagramBanned(f"[{username}] {e}") from e
        raise

    # После свежего логина проверяем что IP не забанен
    try:
        cl.get_timeline_feed()
    except Exception as e:
        raise InstagramBanned(
            f"[{username}] Логин прошёл, но timeline 403 — IP забанен."
        ) from e

    cl.dump_settings(session_path)
    log.info(f"Instagram [{username}]: успешный логин")
    return cl


def _make_client(force_relogin: bool = False) -> Client:
    """
    Возвращает активный клиент из пула аккаунтов.
    При бане автоматически переключается на следующий аккаунт.
    Если все аккаунты перебраны — поднимает AllAccountsBanned.
    """
    global _client, _account_idx, _all_banned

    if _all_banned:
        raise AllAccountsBanned("Все аккаунты заблокированы. Добавьте новые в config.")

    accounts = config.INSTAGRAM_ACCOUNTS
    if not accounts:
        raise AllAccountsBanned("INSTAGRAM_ACCOUNTS пуст в config.py")

    if _client and not force_relogin:
        return _client

    # Пробуем аккаунты начиная с текущего индекса
    start_idx = _account_idx
    attempts   = 0

    while attempts < len(accounts):
        account = accounts[_account_idx]
        try:
            cl = _login_account(account, force_relogin=force_relogin)
            _client = cl
            log.info(f"Instagram: активен аккаунт [{account['username']}] (#{_account_idx})")
            return cl
        except InstagramBanned as e:
            log.warning(f"Instagram: аккаунт #{_account_idx} ({account['username']}) забанен — {e}")
            _client = None
            _account_idx = (_account_idx + 1) % len(accounts)
            attempts += 1

            if _account_idx != start_idx:
                log.info(
                    f"Instagram: переключаемся на аккаунт #{_account_idx} "
                    f"({accounts[_account_idx]['username']}), "
                    f"ждём {config.INSTAGRAM_SWITCH_DELAY}с..."
                )
                time.sleep(config.INSTAGRAM_SWITCH_DELAY)

    _all_banned = True
    raise AllAccountsBanned(
        f"Все {len(accounts)} аккаунтов заблокированы. "
        "Добавьте новые аккаунты в config.INSTAGRAM_ACCOUNTS."
    )


def _get_best_url(media, cl: Client) -> str | None:
    """
    Извлекает URL превью/фото из объекта медиа.
    Для альбомов (type=8) из hashtag-ленты resources часто пустые —
    делаем отдельный запрос media_info для получения полных данных.
    """
    # Тип 1 (фото) и 2 (видео/reel) — thumbnail_url есть напрямую
    if media.thumbnail_url:
        return str(media.thumbnail_url)

    # Тип 8 (альбом) — пробуем resources
    if hasattr(media, "resources") and media.resources:
        for res in media.resources:
            url = res.thumbnail_url
            if url:
                return str(url)

    # Если resources пустые (типично для альбомов из hashtag-ленты) — запрашиваем полный медиа
    if media.media_type == 8:
        try:
            full = cl.media_info(media.pk)
            if full.resources:
                url = full.resources[0].thumbnail_url
                if url:
                    return str(url)
            if full.thumbnail_url:
                return str(full.thumbnail_url)
        except Exception:
            pass

    return None


def _media_to_row(media, city_cfg: dict, cl: Client) -> dict:
    taken_at = media.taken_at
    if taken_at and taken_at.tzinfo is None:
        taken_at = taken_at.replace(tzinfo=timezone.utc)

    hashtags = []
    caption  = ""
    if media.caption_text:
        caption  = media.caption_text
        hashtags = [w.lstrip("#") for w in caption.split() if w.startswith("#")]

    lat = lon = None
    if media.location:
        lat = media.location.lat
        lon = media.location.lng

    url = _get_best_url(media, cl)

    return {
        "city_name":        city_cfg["name"],
        "platform":         "instagram",
        "platform_id":      str(media.id),
        "user_platform_id": str(media.user.pk),
        "username":         media.user.username,
        "taken_at":         taken_at,
        "lat":              lat,
        "lon":              lon,
        "caption":          caption,
        "hashtags":         json.dumps(hashtags, ensure_ascii=False),
        "photo_url":        url,
        "local_path":       None,
        "user_type":        "unknown",
    }


def scrape_by_location(city_cfg: dict) -> Iterator[dict]:
    """Собирает медиа по Instagram location ID."""
    loc_id = city_cfg.get("ig_location_id")
    if not loc_id:
        return

    city      = city_cfg["name"]
    date_from = datetime.fromisoformat(city_cfg["date_from"]).replace(tzinfo=timezone.utc)
    date_to   = datetime.fromisoformat(city_cfg["date_to"]).replace(tzinfo=timezone.utc)

    checkpoint = get_checkpoint(city, "instagram", "location", str(loc_id))
    if checkpoint and checkpoint.tzinfo is None:
        checkpoint = checkpoint.replace(tzinfo=timezone.utc)
    if checkpoint:
        log.info(f"Instagram location {loc_id}: чекпоинт {checkpoint.date()}")

    try:
        cl = _make_client()
    except (InstagramBanned, AllAccountsBanned) as e:
        log.error(f"Instagram: {e}")
        return

    count = 0
    old_streak = 0

    try:
        medias = cl.location_medias_v1(
            loc_id,
            amount=config.MAX_PHOTOS_PER_SOURCE,
            tab_key="edge_location_to_media",
        )
    except Exception as e:
        log.error(f"Instagram location {loc_id}: {e}")
        return

    for media in medias:
        if count >= config.MAX_PHOTOS_PER_SOURCE:
            break

        t = media.taken_at
        if t and t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)

        if t and t < date_from:
            log.info(f"Instagram location {loc_id}: достигли date_from, стоп")
            break

        # Останавливаемся только если N постов ПОДРЯД старее чекпоинта
        if checkpoint and t and t < checkpoint:
            old_streak += 1
            if old_streak >= _CHECKPOINT_CONSECUTIVE_STOP:
                log.info(f"Instagram location {loc_id}: чекпоинт достигнут, стоп")
                break
            continue   # один старый пост — пропускаем, не стопаемся
        else:
            old_streak = 0

        if t and t > date_to:
            continue
        if media.media_type not in (1, 2, 8):
            continue

        row = _media_to_row(media, city_cfg, cl)
        if not row["photo_url"]:
            continue   # нет превью — бесполезен для анализа
        yield row
        count += 1

        if t:
            update_checkpoint(city, "instagram", "location", str(loc_id), t)

        time.sleep(config.REQUEST_DELAY_SEC)

    log.info(f"Instagram location {loc_id} → {count} фото")


def scrape_by_hashtag(city_cfg: dict) -> Iterator[dict]:
    """Собирает медиа по хэштегам из конфига города."""
    hashtags = city_cfg.get("hashtags", [])
    if not hashtags:
        return

    city      = city_cfg["name"]
    date_from = datetime.fromisoformat(city_cfg["date_from"]).replace(tzinfo=timezone.utc)
    date_to   = datetime.fromisoformat(city_cfg["date_to"]).replace(tzinfo=timezone.utc)

    try:
        cl = _make_client()
    except (InstagramBanned, AllAccountsBanned) as e:
        log.error(f"Instagram: {e}")
        return

    for tag in hashtags:
        tag_clean  = tag.lstrip("#")
        checkpoint = get_checkpoint(city, "instagram", "hashtag", tag_clean)
        if checkpoint and checkpoint.tzinfo is None:
            checkpoint = checkpoint.replace(tzinfo=timezone.utc)

        log.info(
            f"Instagram hashtag #{tag_clean}"
            + (f" (чекпоинт: {checkpoint.date()})" if checkpoint else "")
            + "..."
        )
        count      = 0
        old_streak = 0   # счётчик подряд идущих постов старее чекпоинта

        medias = None
        relogin_done = False
        try:
            medias = cl.hashtag_medias_v1(
                tag_clean,
                amount=config.MAX_PHOTOS_PER_SOURCE,
                tab_key="recent",
            )
        except (LoginRequired, PleaseWaitFewMinutes) as e:
            log.warning(f"Instagram #{tag_clean}: {e} — перелогиниваемся...")
            try:
                cl = _make_client(force_relogin=True)
                relogin_done = True
            except (InstagramBanned, AllAccountsBanned) as ban:
                log.error(f"Instagram: {ban}")
                return
            # Одна попытка после перелогина
            try:
                medias = cl.hashtag_medias_v1(
                    tag_clean,
                    amount=config.MAX_PHOTOS_PER_SOURCE,
                    tab_key="recent",
                )
            except Exception as e2:
                log.warning(f"Instagram #{tag_clean}: после перелогина снова {e2} — пропускаем тег")
                continue
        except Exception as e:
            log.error(f"Instagram hashtag #{tag_clean}: {e}")
            continue

        if medias is None:
            continue

        try:
            for media in medias:
                if count >= config.MAX_PHOTOS_PER_SOURCE:
                    break

                t = media.taken_at
                if t and t.tzinfo is None:
                    t = t.replace(tzinfo=timezone.utc)

                # Жёсткая граница — старее date_from не бывает ничего нужного
                if t and t < date_from:
                    log.info(f"  #{tag_clean}: достигли date_from {date_from.date()}, стоп")
                    break

                # Чекпоинт: останавливаемся только после N постов подряд
                if checkpoint and t and t < checkpoint:
                    old_streak += 1
                    if old_streak >= _CHECKPOINT_CONSECUTIVE_STOP:
                        log.info(f"  #{tag_clean}: чекпоинт {checkpoint.date()} достигнут, стоп")
                        break
                    continue
                else:
                    old_streak = 0

                if t and t > date_to:
                    continue
                if media.media_type not in (1, 2, 8):
                    continue

                row = _media_to_row(media, city_cfg, cl)
                if not row["photo_url"]:
                    log.debug(f"  #{tag_clean}: нет URL для {media.pk} (type={media.media_type}), пропуск")
                    continue

                yield row
                count += 1

                if t:
                    update_checkpoint(city, "instagram", "hashtag", tag_clean, t)

                time.sleep(config.REQUEST_DELAY_SEC)

        except (LoginRequired, PleaseWaitFewMinutes) as e:
            log.warning(f"  #{tag_clean}: сессия прервана ({e}) — прогресс сохранён в чекпоинте")
            try:
                cl = _make_client(force_relogin=True)
            except (InstagramBanned, AllAccountsBanned) as ban:
                log.error(f"Instagram: {ban}")
                return   # прекращаем весь Instagram-сбор

        log.info(f"  #{tag_clean} → {count} фото")


def find_location_id(lat: float, lng: float) -> list[dict]:
    """
    Ищет Instagram location pk по координатам (авторизованный запрос).
    Возвращает список ближайших мест с pk, названием и координатами.
    """
    try:
        cl = _make_client()
    except (InstagramBanned, AllAccountsBanned) as e:
        log.error(f"Instagram: {e}")
        return []
    results = cl.location_search(lat=lat, lng=lng)
    return [{"pk": r.pk or r.external_id, "name": r.name, "lat": r.lat, "lng": r.lng}
            for r in results[:15]]
