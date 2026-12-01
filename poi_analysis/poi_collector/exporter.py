"""
Экспорт обогащённых POI в GeoPackage (.gpkg).

Каждая строка содержит:
  - геометрия (точка WGS-84, EPSG:4326)
  - идентификатор источника
  - категориальные теги
  - результат классификации (score, audience, confidence)
  - атрибуты организации
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

log = logging.getLogger(__name__)


def _deduplicate(records: list[dict], dist_m: float = 30.0) -> list[dict]:
    """
    Убирает дубликаты от разных источников.
    Если два объекта ближе dist_m метров и название совпадает — оставляем OSM.
    """
    if not records:
        return records

    gdf = gpd.GeoDataFrame(
        records,
        geometry=[Point(r["lon"], r["lat"]) for r in records],
        crs="EPSG:4326",
    ).to_crs("EPSG:3857")  # метрическая проекция для расстояний

    keep = [True] * len(gdf)
    names = [str(r.get("name", "")).lower().strip() for r in records]
    sources = [r.get("source", "") for r in records]

    for i in range(len(gdf)):
        if not keep[i]:
            continue
        for j in range(i + 1, len(gdf)):
            if not keep[j]:
                continue
            dist = gdf.geometry.iloc[i].distance(gdf.geometry.iloc[j])
            if dist <= dist_m:
                # совпадение по имени или оба безымянные
                ni, nj = names[i], names[j]
                if ni == nj or (not ni and not nj):
                    # оставляем OSM
                    if sources[j] == "osm":
                        keep[i] = False
                    else:
                        keep[j] = False

    return [r for r, k in zip(records, keep) if k]


def export(records: list[dict], output_path: str | Path) -> Path:
    """
    Принимает список dict с полями:
      lat, lon, name, source, amenity, tourism, shop, leisure, historic, office,
      phone, website, opening_hours, address, rubric,
      audience_score, audience, audience_confidence
    Сохраняет GeoPackage и возвращает Path к файлу.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    log.info("Экспорт: дедупликация %d записей...", len(records))
    records = _deduplicate(records)
    log.info("Экспорт: после дедупликации %d записей", len(records))

    if not records:
        log.warning("Нет данных для экспорта.")
        return output_path

    df = pd.DataFrame(records)

    # Гарантируем нужные колонки
    for col in [
        "name", "source", "amenity", "tourism", "shop", "leisure",
        "historic", "office", "phone", "website", "opening_hours",
        "address", "rubric", "audience_score", "audience", "audience_confidence",
        "osm_id", "osm_type", "twogis_id",
    ]:
        if col not in df.columns:
            df[col] = None

    # Основная категория (для удобства в QGIS)
    def primary_category(row):
        for tag in ("amenity", "tourism", "shop", "leisure", "historic", "office"):
            val = row.get(tag)
            if val:
                return f"{tag}={val}"
        return row.get("rubric") or "unknown"

    df["category"] = df.apply(primary_category, axis=1)

    # Порядок колонок
    columns = [
        "name", "category", "audience", "audience_score", "audience_confidence",
        "source", "amenity", "tourism", "shop", "leisure", "historic", "office",
        "rubric", "phone", "website", "opening_hours", "address",
        "osm_id", "osm_type", "twogis_id",
    ]
    df = df[[c for c in columns if c in df.columns]]

    gdf = gpd.GeoDataFrame(
        df,
        geometry=[Point(r["lon"], r["lat"]) for r in records],
        crs="EPSG:4326",
    )

    gdf.to_file(output_path, driver="GPKG", layer="poi")
    log.info("Сохранено: %s (%d объектов)", output_path, len(gdf))

    # Сводка по аудиториям
    summary = gdf["audience"].value_counts()
    log.info("Аудитория:\n%s", summary.to_string())

    return output_path
