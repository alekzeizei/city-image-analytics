#!/usr/bin/env python3
"""
Сборщик POI для курсовой работы (малые города, цифровые образы, пространственные паттерны).

Использование:
  python collect_poi.py --city Плёс
  python collect_poi.py --city Суздаль --twogis-key ВАШИ_КЛЮЧ
  python collect_poi.py --bbox 56.82 41.45 56.88 41.57 --out data_poi/ples_poi.gpkg
  python collect_poi.py --city Юрьевец --no-twogis

Получить бесплатный ключ 2ГИС: https://dev.2gis.ru (вкладка «Ключи»)
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# ── Города из config (если есть), иначе встроенный справочник ──────────────

BUILTIN_CITIES: dict[str, tuple[float, float]] = {
    "Плёс":       (57.4586, 41.5133),
    "Суздаль":    (56.4200, 40.4487),
    "Юрьевец":    (57.3186, 43.1140),
    "Мышкин":     (57.7879, 38.4536),
    "Тутаев":     (57.8843, 39.5446),
    "Углич":      (57.5272, 38.3175),
    "Гороховец":  (56.2003, 42.6759),
    "Чухлома":    (58.7488, 42.6878),
    "Галич":      (58.3806, 42.3486),
    "Кинешма":    (57.4442, 42.1657),
    "Тотьма":     (59.9736, 42.7620),
    "Кимры":      (56.8726, 37.3553),
}

# Полуразмер bbox в градусах (~5 км при lat≈57°)
DEFAULT_HALF_DEG = 0.045


def _bbox_from_city(city_name: str) -> tuple[float, float, float, float]:
    """Ищет город в config.CITIES, потом в BUILTIN_CITIES."""
    coords: tuple[float, float] | None = None

    try:
        sys.path.insert(0, str(Path(__file__).parent))
        import config
        for c in config.CITIES:
            if c["name"].lower() == city_name.lower():
                coords = (c["lat"], c["lon"])
                break
    except (ImportError, AttributeError):
        pass

    if coords is None:
        for name, latlon in BUILTIN_CITIES.items():
            if name.lower() == city_name.lower():
                coords = latlon
                break

    if coords is None:
        sys.exit(
            f"Город '{city_name}' не найден. "
            f"Укажите --bbox вручную или добавьте город в config.py.\n"
            f"Встроенные города: {', '.join(BUILTIN_CITIES)}"
        )

    lat, lon = coords
    h = DEFAULT_HALF_DEG
    return (lat - h, lon - h * 1.6, lat + h, lon + h * 1.6)


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-7s  %(message)s",
        datefmt="%H:%M:%S",
    )


def _record_from_osm(poi, cls_result: dict) -> dict:
    from poi_collector.osm_fetcher import RawPOI
    return {
        "lat": poi.lat,
        "lon": poi.lon,
        "name": poi.name,
        "source": "osm",
        "osm_id": poi.osm_id,
        "osm_type": poi.osm_type,
        "twogis_id": None,
        "amenity": poi.amenity,
        "tourism": poi.tourism,
        "shop": poi.shop,
        "leisure": poi.leisure,
        "historic": poi.historic,
        "office": poi.office,
        "phone": poi.phone,
        "website": poi.website,
        "opening_hours": poi.opening_hours,
        "address": None,
        "rubric": None,
        "audience_score": cls_result["score"],
        "audience": cls_result["audience"],
        "audience_confidence": cls_result["confidence"],
    }


def _record_from_2gis(poi, cls_result: dict) -> dict:
    return {
        "lat": poi.lat,
        "lon": poi.lon,
        "name": poi.name,
        "source": "2gis",
        "osm_id": None,
        "osm_type": None,
        "twogis_id": poi.twogis_id,
        "amenity": poi.amenity,
        "tourism": poi.tourism,
        "shop": poi.shop,
        "leisure": poi.leisure,
        "historic": None,
        "office": poi.office,
        "phone": poi.phone,
        "website": poi.website,
        "opening_hours": None,
        "address": poi.address,
        "rubric": poi.rubric,
        "audience_score": cls_result["score"],
        "audience": cls_result["audience"],
        "audience_confidence": cls_result["confidence"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Сборщик POI: OSM + 2ГИС → классификация → GPKG",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    loc = parser.add_mutually_exclusive_group(required=True)
    loc.add_argument("--city", metavar="НАЗВАНИЕ", help="Название города (из встроенного справочника или config.py)")
    loc.add_argument(
        "--bbox",
        nargs=4,
        metavar=("MIN_LAT", "MIN_LON", "MAX_LAT", "MAX_LON"),
        type=float,
        help="Bounding box в WGS-84",
    )

    parser.add_argument(
        "--out", "-o",
        default=None,
        metavar="ФАЙЛ.gpkg",
        help="Путь к выходному GeoPackage (по умолчанию: data_poi/<город>_poi.gpkg)",
    )
    parser.add_argument("--twogis-key", metavar="КЛЮЧ", help="API-ключ 2ГИС")
    parser.add_argument("--no-twogis", action="store_true", help="Не использовать 2ГИС (только OSM)")
    parser.add_argument("--no-osm", action="store_true", help="Не использовать OSM (только 2ГИС)")
    parser.add_argument("-v", "--verbose", action="store_true")

    args = parser.parse_args()
    _setup_logging(args.verbose)
    log = logging.getLogger(__name__)

    # ── bbox ────────────────────────────────────────────────────────────────
    if args.bbox:
        bbox = tuple(args.bbox)
        city_label = f"{bbox[0]:.3f},{bbox[1]:.3f}"
    else:
        bbox = _bbox_from_city(args.city)
        city_label = args.city
    log.info("Область: bbox=%s", bbox)

    # ── выходной файл ───────────────────────────────────────────────────────
    if args.out:
        output = Path(args.out)
    else:
        safe_name = city_label.replace(" ", "_").replace(",", "")
        output = Path(__file__).parent / "data_poi" / f"{safe_name}_poi.gpkg"

    # ── импорты ─────────────────────────────────────────────────────────────
    from poi_collector import osm_fetcher, twogis_fetcher, classifier, exporter

    records: list[dict] = []

    # ── OSM ─────────────────────────────────────────────────────────────────
    if not args.no_osm:
        log.info("=== OSM ===")
        osm_pois = osm_fetcher.fetch(bbox)  # type: ignore[arg-type]
        for poi in osm_pois:
            cls = classifier.classify(
                name=poi.name,
                amenity=poi.amenity,
                tourism=poi.tourism,
                shop=poi.shop,
                leisure=poi.leisure,
                historic=poi.historic,
                office=poi.office,
            )
            records.append(_record_from_osm(poi, cls))
        log.info("OSM: %d объектов классифицировано", len(osm_pois))

    # ── 2ГИС ────────────────────────────────────────────────────────────────
    if not args.no_twogis:
        log.info("=== 2ГИС ===")
        twogis_pois = twogis_fetcher.fetch(bbox, api_key=args.twogis_key)
        for poi in twogis_pois:
            cls = classifier.classify(
                name=poi.name,
                amenity=poi.amenity,
                tourism=poi.tourism,
                shop=poi.shop,
                leisure=poi.leisure,
                office=poi.office,
            )
            records.append(_record_from_2gis(poi, cls))
        log.info("2ГИС: %d объектов классифицировано", len(twogis_pois))

    if not records:
        log.error("Данные не получены. Проверьте соединение и параметры.")
        sys.exit(1)

    # ── экспорт ─────────────────────────────────────────────────────────────
    log.info("=== Экспорт ===")
    out_path = exporter.export(records, output)

    print(f"\nГотово! Файл сохранён: {out_path}")
    print(f"Всего объектов: {len(records)}")

    # Краткая статистика
    from collections import Counter
    aud_counts = Counter(r["audience"] for r in records)
    src_counts = Counter(r["source"] for r in records)
    print(f"Источники:  OSM={src_counts.get('osm', 0)}, 2ГИС={src_counts.get('2gis', 0)}")
    print(
        f"Аудитория:  туристы={aud_counts.get('tourist', 0)}, "
        f"местные={aud_counts.get('local', 0)}, "
        f"смешанная={aud_counts.get('mixed', 0)}"
    )


if __name__ == "__main__":
    main()
