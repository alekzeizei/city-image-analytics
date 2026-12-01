"""
Получение POI из OpenStreetMap через Overpass API.

Запрашиваем все объекты с тегами, характерными для организаций/мест:
  amenity, tourism, shop, leisure, historic, office
в заданном bounding box или радиусе.
"""

from __future__ import annotations

import time
import logging
from dataclasses import dataclass, field

import requests

log = logging.getLogger(__name__)

OVERPASS_SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "academic-poi-collector/1.0 (thesis research)"})


def _overpass_post(query: str, timeout_s: int = 90) -> dict:
    """POST-запрос к Overpass, автоматически переключает серверы."""
    last_exc: Exception | None = None
    for url in OVERPASS_SERVERS:
        try:
            resp = _SESSION.post(url, data={"data": query}, timeout=timeout_s + 10)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            log.warning("Overpass %s — ошибка: %s", url, exc)
            last_exc = exc
            time.sleep(5)
    raise RuntimeError(f"Все Overpass-серверы недоступны. Последняя ошибка: {last_exc}")

# Теги, которые вытаскиваем
INTEREST_TAGS = ["amenity", "tourism", "shop", "leisure", "historic", "office"]

# Уличная мебель и инфраструктура без аналитической ценности
AMENITY_BLOCKLIST = {
    "bench", "waste_basket", "waste_disposal", "recycling", "litter_basket",
    "drinking_water", "water_point", "fountain",
    "bicycle_parking", "motorcycle_parking", "parking_space", "parking_entrance",
    "vending_machine", "photo_booth",
    "telephone", "post_box", "letter_box",
    "clock", "toilets", "shower",
    "charging_station", "compressed_air",
    "dog_toilet", "waste_transfer_station",
    "grit_bin", "ticket_validator",
}


@dataclass
class RawPOI:
    osm_id: str
    osm_type: str  # node | way | relation
    lat: float
    lon: float
    name: str
    amenity: str | None = None
    tourism: str | None = None
    shop: str | None = None
    leisure: str | None = None
    historic: str | None = None
    office: str | None = None
    website: str | None = None
    phone: str | None = None
    opening_hours: str | None = None
    extra_tags: dict = field(default_factory=dict)
    source: str = "osm"


def _build_query(bbox: tuple[float, float, float, float]) -> str:
    """
    bbox = (min_lat, min_lon, max_lat, max_lon) — стандарт Overpass
    """
    s, w, n, e = bbox
    bbox_str = f"{s},{w},{n},{e}"

    tag_filters = "\n".join(
        f'  nwr["{tag}"]({bbox_str});' for tag in INTEREST_TAGS
    )

    return f"""
[out:json][timeout:90];
(
{tag_filters}
);
out center tags;
"""


def _parse_element(elem: dict) -> RawPOI | None:
    """Парсит одиночный элемент из Overpass JSON-ответа."""
    osm_type = elem.get("type", "node")
    tags = elem.get("tags") or {}

    # координаты: node — прямые, way/relation — center
    if osm_type == "node":
        lat = elem.get("lat")
        lon = elem.get("lon")
    else:
        center = elem.get("center") or {}
        lat = center.get("lat")
        lon = center.get("lon")

    if lat is None or lon is None:
        return None

    name = tags.get("name") or tags.get("name:ru") or tags.get("name:en") or ""

    # пропускаем уличную мебель
    if tags.get("amenity") in AMENITY_BLOCKLIST:
        return None

    # пропускаем объекты без имени и без смысловых тегов
    if not name and not any(tags.get(t) for t in INTEREST_TAGS):
        return None

    extra = {
        k: v for k, v in tags.items()
        if k not in {
            "name", "name:ru", "name:en", "amenity", "tourism",
            "shop", "leisure", "historic", "office",
            "website", "phone", "opening_hours",
        }
    }

    return RawPOI(
        osm_id=str(elem.get("id", "")),
        osm_type=osm_type,
        lat=float(lat),
        lon=float(lon),
        name=name,
        amenity=tags.get("amenity"),
        tourism=tags.get("tourism"),
        shop=tags.get("shop"),
        leisure=tags.get("leisure"),
        historic=tags.get("historic"),
        office=tags.get("office"),
        website=tags.get("website"),
        phone=tags.get("phone"),
        opening_hours=tags.get("opening_hours"),
        extra_tags=extra,
    )


def fetch(
    bbox: tuple[float, float, float, float],
) -> list[RawPOI]:
    """
    Загружает POI из OSM для bbox = (min_lat, min_lon, max_lat, max_lon).
    Возвращает список RawPOI.
    """
    query = _build_query(bbox)
    log.info("OSM: Overpass POST-запрос для bbox %s", bbox)

    data = _overpass_post(query)

    pois: list[RawPOI] = []
    seen_coords: set[tuple[float, float]] = set()

    for elem in data.get("elements", []):
        poi = _parse_element(elem)
        if poi is None:
            continue
        key = (round(poi.lat, 6), round(poi.lon, 6))
        if key not in seen_coords:
            seen_coords.add(key)
            pois.append(poi)

    log.info("OSM: получено %d POI", len(pois))
    return pois
