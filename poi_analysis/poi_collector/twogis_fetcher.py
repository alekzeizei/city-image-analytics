"""
Получение POI из 2ГИС через Catalog API.

API бесплатно после регистрации на https://dev.2gis.ru (1000 req/day).
Ключ передаётся через:
  - аргумент fetch()
  - переменную окружения TWOGIS_API_KEY
  - файл .twogis_key рядом со скриптом

Лимит API: radius <= 2000 м. Большие bbox автоматически разбиваются на тайлы.
"""

from __future__ import annotations

import math
import os
import time
import logging
from dataclasses import dataclass
from pathlib import Path

import requests

log = logging.getLogger(__name__)

CATALOG_URL = "https://catalog.api.2gis.com/3.0/items"
TILE_RADIUS_M = 500           # радиус одного тайла (max API = 2000)
PAGE_SIZE = 10                # max по API
MAX_PAGES = 10                # 100 объектов на тайл (лимит бесплатного ключа)
REQUEST_PAUSE = 0.25          # пауза между запросами

FIELDS = ",".join([
    "items.point",
    "items.name",
    "items.rubrics",
    "items.address",
    "items.contact_groups",
    "items.schedule",
])

RUBRIC_TO_TAG: dict[str, tuple[str, str]] = {
    "Гостиницы":                ("tourism", "hotel"),
    "Хостелы":                  ("tourism", "hostel"),
    "Мотели":                   ("tourism", "motel"),
    "Гостевые дома":            ("tourism", "guest_house"),
    "Базы отдыха":              ("tourism", "camp_site"),
    "Санатории":                ("tourism", "hotel"),
    "Апартаменты":              ("tourism", "guest_house"),
    "Музеи":                    ("tourism", "museum"),
    "Галереи":                  ("tourism", "gallery"),
    "Достопримечательности":    ("tourism", "attraction"),
    "Туристические агентства":  ("office", "travel_agent"),
    "Туристические базы":       ("tourism", "camp_site"),
    "Сувениры":                 ("shop", "souvenir"),
    "Подарки":                  ("shop", "gift"),
    "Антиквариат":              ("shop", "antiques"),
    "Экскурсионные бюро":       ("office", "tour_operator"),
    "Рестораны":                ("amenity", "restaurant"),
    "Кафе":                     ("amenity", "cafe"),
    "Бары":                     ("amenity", "bar"),
    "Быстрое питание":          ("amenity", "fast_food"),
    "Столовые":                 ("amenity", "fast_food"),
    "Кофейни":                  ("amenity", "cafe"),
    "Аптеки":                   ("amenity", "pharmacy"),
    "Больницы":                 ("amenity", "hospital"),
    "Поликлиники":              ("amenity", "clinic"),
    "Стоматологии":             ("amenity", "dentist"),
    "Школы":                    ("amenity", "school"),
    "Детские сады":             ("amenity", "kindergarten"),
    "Колледжи":                 ("amenity", "college"),
    "Университеты":             ("amenity", "university"),
    "Банки":                    ("amenity", "bank"),
    "Банкоматы":                ("amenity", "atm"),
    "Почтовые отделения":       ("amenity", "post_office"),
    "Супермаркеты":             ("shop", "supermarket"),
    "Продуктовые магазины":     ("shop", "grocery"),
    "Магазины":                 ("shop", "convenience"),
    "Спа-салоны":               ("leisure", "spa"),
    "Парки":                    ("leisure", "park"),
    "Кинотеатры":               ("amenity", "cinema"),
    "Театры":                   ("amenity", "theatre"),
    "Спортивные комплексы":     ("leisure", "sports_centre"),
    "Ветеринарные клиники":     ("amenity", "veterinary"),
    "Рынки":                    ("amenity", "marketplace"),
    "Монастыри":                ("historic", "monastery"),
    "Церкви":                   ("historic", "church"),
    "Храмы":                    ("historic", "church"),
    "Соборы":                   ("historic", "church"),
    "Заправки":                 ("amenity", "fuel"),
    "Аренда коттеджей / гостевых домов": ("tourism", "guest_house"),
    "Аренда домов":             ("tourism", "guest_house"),
    "Базы отдыха":              ("tourism", "camp_site"),
    "Пристани":                 ("leisure", "marina"),
    "Яхт-клубы":               ("leisure", "marina"),
    "Пляжи":                    ("leisure", "beach_resort"),
    "Часовни":                  ("historic", "church"),
    "Горнолыжные трассы":       ("leisure", "ski"),
    "Горнолыжные комплексы":    ("leisure", "ski"),
    "Художественные выставки":  ("tourism", "gallery"),
    "Культурно-досуговые центры": ("tourism", "attraction"),
    "Парки культуры и отдыха":  ("leisure", "park"),
    "Смотровые площадки":       ("tourism", "viewpoint"),
    "Санатории":                ("tourism", "hotel"),
    "Пансионаты":               ("tourism", "guest_house"),
}


@dataclass
class RawPOI:
    twogis_id: str
    lat: float
    lon: float
    name: str
    rubric: str | None = None
    amenity: str | None = None
    tourism: str | None = None
    shop: str | None = None
    leisure: str | None = None
    historic: str | None = None
    office: str | None = None
    phone: str | None = None
    website: str | None = None
    address: str | None = None
    source: str = "2gis"


def _resolve_key(api_key: str | None) -> str | None:
    if api_key:
        return api_key
    env = os.environ.get("TWOGIS_API_KEY")
    if env:
        return env
    key_file = Path(__file__).parent.parent / ".twogis_key"
    if key_file.exists():
        return key_file.read_text().strip()
    return None


def _tile_centers(
    bbox: tuple[float, float, float, float],
    radius_m: float,
) -> list[tuple[float, float]]:
    """Сетка центров тайлов, покрывающих bbox без пропусков."""
    min_lat, min_lon, max_lat, max_lon = bbox

    # шаг в градусах (тайлы перекрываются на 20%)
    step_lat = radius_m * 1.6 / 111320
    mid_lat = (min_lat + max_lat) / 2
    step_lon = radius_m * 1.6 / (111320 * math.cos(math.radians(mid_lat)))

    centers = []
    lat = min_lat + step_lat / 2
    while lat <= max_lat + step_lat / 2:
        lon = min_lon + step_lon / 2
        while lon <= max_lon + step_lon / 2:
            centers.append((lat, lon))
            lon += step_lon
        lat += step_lat
    return centers


def _map_rubrics(rubrics: list[dict]) -> tuple[str | None, str | None, str | None, str | None, str | None, str | None]:
    for r in rubrics:
        name = r.get("name", "")
        if name in RUBRIC_TO_TAG:
            key, val = RUBRIC_TO_TAG[name]
            m = {k: None for k in ("amenity", "tourism", "shop", "leisure", "historic", "office")}
            m[key] = val
            return name, m["amenity"], m["tourism"], m["shop"], m["leisure"], m["office"]
    first = rubrics[0].get("name") if rubrics else None
    return first, None, None, None, None, None


def _extract_contact(contact_groups: list[dict]) -> tuple[str | None, str | None]:
    phone, website = None, None
    for group in contact_groups:
        for item in group.get("contacts", []):
            ctype = item.get("type")
            val = item.get("value", "")
            if ctype == "phone" and not phone:
                phone = val
            elif ctype in ("website", "url") and not website:
                website = val
    return phone, website


def _fetch_tile(
    session: requests.Session,
    key: str,
    center_lat: float,
    center_lon: float,
    radius: int,
) -> list[dict]:
    """Загружает все страницы одного тайла, возвращает список items."""
    items_all: list[dict] = []

    for page in range(1, MAX_PAGES + 1):
        params = {
            "key": key,
            "point": f"{center_lon},{center_lat}",
            "radius": radius,
            "page_size": PAGE_SIZE,
            "page": page,
            "fields": FIELDS,
            "locale": "ru_RU",
            "type": "branch",
        }
        headers = {"User-Agent": "academic-poi-collector/1.0 (thesis research)"}

        try:
            resp = session.get(CATALOG_URL, params=params, headers=headers, timeout=20)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            log.warning("2ГИС HTTP ошибка (тайл %.4f,%.4f стр.%d): %s", center_lat, center_lon, page, exc)
            break

        meta_code = data.get("meta", {}).get("code", 200)
        if meta_code == 404:
            break  # нет результатов на этой странице — нормально
        if meta_code != 200:
            err = data.get("meta", {}).get("error", {}).get("message", "")
            if "page" in err.lower():
                break  # достигли последней страницы
            log.warning("2ГИС API ошибка %s: %s", meta_code, err)
            break

        items = data.get("result", {}).get("items", [])
        items_all.extend(items)

        total = data.get("result", {}).get("total", 0)
        if page * PAGE_SIZE >= total or not items:
            break

        time.sleep(REQUEST_PAUSE)

    return items_all


def fetch(
    bbox: tuple[float, float, float, float],
    api_key: str | None = None,
) -> list[RawPOI]:
    """
    bbox = (min_lat, min_lon, max_lat, max_lon).
    Автоматически разбивает на тайлы если область > TILE_RADIUS_M.
    """
    key = _resolve_key(api_key)
    if not key:
        log.warning(
            "2ГИС: ключ не найден. Зарегистрируйтесь на https://dev.2gis.ru "
            "и передайте через --twogis-key или TWOGIS_API_KEY. Источник пропущен."
        )
        return []

    min_lat, min_lon, max_lat, max_lon = bbox
    centers = _tile_centers(bbox, TILE_RADIUS_M)
    log.info("2ГИС: %d тайлов для покрытия bbox", len(centers))

    session = requests.Session()
    seen_ids: set[str] = set()
    pois: list[RawPOI] = []

    for i, (clat, clon) in enumerate(centers, 1):
        log.debug("2ГИС тайл %d/%d (%.4f, %.4f)", i, len(centers), clat, clon)
        items = _fetch_tile(session, key, clat, clon, TILE_RADIUS_M)

        for item in items:
            item_id = str(item.get("id", ""))
            if item_id in seen_ids:
                continue

            point = item.get("point") or {}
            lat = point.get("lat")
            lon = point.get("lon")
            if lat is None or lon is None:
                continue

            # строгая фильтрация по bbox
            if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                continue

            seen_ids.add(item_id)

            rubrics = item.get("rubrics", [])
            rubric, amenity, tourism, shop, leisure, office = _map_rubrics(rubrics)
            phone, website = _extract_contact(item.get("contact_groups", []))

            pois.append(RawPOI(
                twogis_id=item_id,
                lat=lat,
                lon=lon,
                name=item.get("name", ""),
                rubric=rubric,
                amenity=amenity,
                tourism=tourism,
                shop=shop,
                leisure=leisure,
                historic=None,  # 2ГИС не даёт historic, но рубрика «Монастыри» → historic
                office=office,
                phone=phone,
                website=website,
                address=item.get("address_name", ""),
            ))

        time.sleep(REQUEST_PAUSE)

    # Исправляем historic из rubric для монастырей/церквей
    for p in pois:
        if p.rubric in ("Монастыри", "Церкви", "Храмы", "Соборы"):
            p.historic = "church"

    log.info("2ГИС: итого %d уникальных POI (%d тайлов)", len(pois), len(centers))
    return pois
