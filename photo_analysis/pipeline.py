"""
Главный пайплайн. Запускает все этапы последовательно для каждого города.

Использование:
    python pipeline.py                     # все города из config.CITIES
    python pipeline.py --city Плёс         # только один город
    python pipeline.py --step scrape       # только сбор данных
    python pipeline.py --step classify     # только классификация
    python pipeline.py --step embed        # только CLIP
    python pipeline.py --step places365    # только Places365
    python pipeline.py --step cluster      # только кластеризация
    python pipeline.py --step report       # только отчёт
"""
import argparse
import json
import logging
import time
from pathlib import Path

import config
from storage.db import upsert_photo, upsert_user, get_photos_df, update_photo_fields
from scrapers import instagram as ig_scraper
from scrapers import instagram_graph as ig_graph_scraper
from scrapers import vk as vk_scraper
from classifiers.user_type import classify_users
from processors.clip_embedder import run_for_city as clip_run
from processors.places365 import run_for_city as places_run, get_scene_stats
from processors.clustering import run_for_city as cluster_run, plot_clusters, cluster_summary
from processors.tagger import run_for_city as tag_run, get_tag_stats
from geo.extractor import download_image, extract_exif_coords, make_image_path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Step 1: Scrape ────────────────────────────────────────────────────────────

def step_scrape(city_cfg: dict):
    city = city_cfg["name"]
    log.info(f"=== СБОР ДАННЫХ: {city} ===")
    total = 0

    # Instagram: по локации и хэштегам
    # Любая ошибка (бан IP, краш сессии) — логируем и сразу идём к VK
    ig_ok = True
    try:
        for row in ig_scraper.scrape_by_location(city_cfg):
            photo_id = upsert_photo(row)
            _ensure_user(row)
            if config.DOWNLOAD_IMAGES:
                _download_and_update(photo_id, row, city)
            total += 1
    except ig_scraper.AllAccountsBanned as e:
        log.error(f"Instagram: все аккаунты заблокированы — пропускаем, продолжаем VK")
        ig_ok = False
    except Exception as e:
        log.error(f"Instagram недоступен ({type(e).__name__}) — пропускаем, продолжаем VK")
        ig_ok = False

    if ig_ok:
        try:
            for row in ig_scraper.scrape_by_hashtag(city_cfg):
                photo_id = upsert_photo(row)
                _ensure_user(row)
                if config.DOWNLOAD_IMAGES:
                    _download_and_update(photo_id, row, city)
                total += 1
        except ig_scraper.AllAccountsBanned as e:
            log.error(f"Instagram: все аккаунты заблокированы — пропускаем, продолжаем VK")
        except Exception as e:
            log.error(f"Instagram недоступен ({type(e).__name__}) — пропускаем, продолжаем VK")

    # Instagram Graph API: по хэштегам (официальный API, без IP-блокировок)
    try:
        for row in ig_graph_scraper.scrape_by_hashtag(city_cfg):
            photo_id = upsert_photo(row)
            _ensure_user(row)
            if config.DOWNLOAD_IMAGES:
                _download_and_update(photo_id, row, city)
            total += 1
    except Exception as e:
        log.error(f"Instagram Graph API: {type(e).__name__}: {e}")

    # VK: по геолокации
    for row in vk_scraper.scrape_by_location(city_cfg):
        photo_id = upsert_photo(row)
        _ensure_user(row)
        if config.DOWNLOAD_IMAGES:
            _download_and_update(photo_id, row, city)
        total += 1

    # VK: по хэштегам
    for row in vk_scraper.scrape_by_hashtag(city_cfg):
        photo_id = upsert_photo(row)
        _ensure_user(row)
        if config.DOWNLOAD_IMAGES:
            _download_and_update(photo_id, row, city)
        total += 1

    log.info(f"  Итого сохранено: {total} фото")


def _ensure_user(row: dict):
    upsert_user({
        "platform":    row["platform"],
        "platform_id": row["user_platform_id"] or "",
        "username":    row.get("username"),
        "profile_city": None,
        "user_type":   "unknown",
    })


def _download_and_update(photo_id: int, row: dict, city: str):
    url = row.get("photo_url")
    if not url:
        return
    local_path = make_image_path(photo_id, city)
    downloaded = download_image(url, local_path)
    if downloaded:
        # Пробуем обогатить EXIF-координатами
        lat, lon = extract_exif_coords(downloaded)
        kwargs = {"local_path": str(downloaded)}
        if lat is not None and row.get("lat") is None:
            kwargs["lat"] = lat
            kwargs["lon"] = lon
        update_photo_fields(photo_id, **kwargs)


# ── Step 2: Classify ──────────────────────────────────────────────────────────

def step_classify(city_cfg: dict):
    log.info(f"=== КЛАССИФИКАЦИЯ: {city_cfg['name']} ===")

    # Обогащаем профильными городами VK (один раз)
    vk_scraper.enrich_users_city(
        city_cfg["name"],
        target_city_names=[city_cfg["name"]],
    )

    classify_users(
        city_name      = city_cfg["name"],
        vk_city_aliases = [city_cfg["name"]],
    )


# ── Step 3: CLIP embeddings ───────────────────────────────────────────────────

def step_embed(city_cfg: dict):
    log.info(f"=== CLIP ЭМБЕДДИНГИ: {city_cfg['name']} ===")
    clip_run(city_cfg["name"])


# ── Step 4: Places365 ─────────────────────────────────────────────────────────

def step_places365(city_cfg: dict):
    log.info(f"=== PLACES365: {city_cfg['name']} ===")
    places_run(city_cfg["name"])


# ── Step 5: Clustering ────────────────────────────────────────────────────────

def step_cluster(city_cfg: dict):
    log.info(f"=== КЛАСТЕРИЗАЦИЯ: {city_cfg['name']} ===")
    plots_dir = config.DATA_DIR / "plots" / city_cfg["name"].replace(" ", "_")
    plots_dir.mkdir(parents=True, exist_ok=True)

    for utype in (None, "local", "tourist"):
        label = utype or "all"
        result = cluster_run(city_cfg["name"], user_type=utype)
        if result:
            plot_clusters(
                city_cfg["name"],
                user_type  = utype,
                save_path  = plots_dir / f"clusters_{label}.png",
            )


# ── Step 6: Tag ───────────────────────────────────────────────────────────────

def step_tag(city_cfg: dict):
    log.info(f"=== ТЕГИРОВАНИЕ: {city_cfg['name']} ===")
    tag_run(city_cfg["name"])


# ── Step 7: Report ────────────────────────────────────────────────────────────

def step_report(city_cfg: dict):
    city = city_cfg["name"]
    log.info(f"=== ОТЧЁТ: {city} ===")

    df = get_photos_df(city)
    report = {
        "city":             city,
        "total_photos":     len(df),
        "by_platform":      df["platform"].value_counts().to_dict(),
        "by_user_type":     df["user_type"].value_counts().to_dict(),
        "with_geo":         int(df[["lat", "lon"]].notna().all(axis=1).sum()),
        "places365_local":  get_scene_stats(city, "local"),
        "places365_tourist":get_scene_stats(city, "tourist"),
        "clusters":         cluster_summary(city),
        "tags_local":       get_tag_stats(city, "local"),
        "tags_tourist":     get_tag_stats(city, "tourist"),
    }

    out_path = config.DATA_DIR / f"report_{city.replace(' ', '_')}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    log.info(f"Отчёт сохранён: {out_path}")

    # Краткий вывод в консоль
    print(f"\n{'─'*50}")
    print(f"  {city}: {report['total_photos']} фото")
    print(f"  Платформы:    {report['by_platform']}")
    print(f"  Тип юзера:   {report['by_user_type']}")
    print(f"  С геоточкой: {report['with_geo']}")
    print(f"  Кластеров:   {len(report['clusters'])}")
    print(f"  Топ сцены (местные):  "
          f"{list(report['places365_local'].items())[:3]}")
    print(f"  Топ сцены (туристы): "
          f"{list(report['places365_tourist'].items())[:3]}")


# ── Main ──────────────────────────────────────────────────────────────────────

ALL_STEPS = ["scrape", "classify", "embed", "places365", "cluster", "tag", "report"]

STEP_FN = {
    "scrape":    step_scrape,
    "classify":  step_classify,
    "embed":     step_embed,
    "places365": step_places365,
    "cluster":   step_cluster,
    "tag":       step_tag,
    "report":    step_report,
}


def main():
    parser = argparse.ArgumentParser(description="City Image Analysis Pipeline")
    parser.add_argument("--city", help="Название города (из config.CITIES)")
    parser.add_argument("--step", choices=ALL_STEPS + ["tag"],
                        help="Запустить только один шаг (по умолчанию — все)")
    args = parser.parse_args()

    cities = config.CITIES
    if args.city:
        cities = [c for c in cities if c["name"] == args.city]
        if not cities:
            print(f"Город '{args.city}' не найден в config.CITIES")
            return

    steps = [args.step] if args.step else ALL_STEPS

    for city_cfg in cities:
        for step in steps:
            STEP_FN[step](city_cfg)


if __name__ == "__main__":
    main()
