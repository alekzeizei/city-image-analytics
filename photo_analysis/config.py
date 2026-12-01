"""
Центральная конфигурация фото-пайплайна.

Учётные данные НЕ хранятся в коде — они читаются из переменных окружения
(см. .env.example в корне репозитория):

    IG_ACCOUNTS       логины Instagram в формате "user1:pass1,user2:pass2"
    VK_TOKEN          сервисный токен VK API
    IG_GRAPH_TOKEN    токен Instagram Graph API (Facebook)
"""
import os
from pathlib import Path


def _parse_accounts(raw: str) -> list[dict]:
    accounts = []
    for pair in filter(None, (p.strip() for p in raw.split(","))):
        username, _, password = pair.partition(":")
        accounts.append({"username": username, "password": password})
    return accounts


# ── Credentials (из окружения) ───────────────────────────────────────────────

# Пул аккаунтов — когда один банят, скрапер переключается на следующий.
INSTAGRAM_ACCOUNTS = _parse_accounts(os.environ.get("IG_ACCOUNTS", ""))

# Пауза между сменой аккаунтов (сек)
INSTAGRAM_SWITCH_DELAY = 10

VK = {
    "token": os.environ.get("VK_TOKEN", ""),
    "api_version": "5.131",
}

# Официальный Instagram Graph API — работает только по хэштегам
INSTAGRAM_GRAPH_TOKEN = os.environ.get("IG_GRAPH_TOKEN", "")
INSTAGRAM_GRAPH_API_VERSION = "v25.0"

# ── Города исследования ──────────────────────────────────────────────────────
# Для каждого города задайте хотя бы один источник (location или hashtags)

CITIES = [
    {
        "name": "Плёс",
        "lat": 57.4586,
        "lon": 41.5133,
        "radius_km": 3,
        "ig_location_id": "111759375519749",
        "hashtags": ["плёс", "ples", "плес"],
        "ig_hashtag_ids": {"плёс": "17843844148010380"},
        "date_from": "2021-01-01",
        "date_to":   "2026-12-31",
    },
    {
        "name": "Суздаль",
        "lat": 56.419177,
        "lon": 40.448964,
        "radius_km": 3,
        "ig_location_id": "115877298426463",
        "hashtags": ["суздаль", "суздальскийкремль", "суздальгородмузей", "suzdal"],
        "ig_hashtag_ids": {"суздаль": "17842346074066314"},
        "date_from": "2021-01-01",
        "date_to":   "2026-12-31",
    },
    {
        "name": "Кимры",
        "lat": 56.8726,
        "lon": 37.3553,
        "radius_km": 3,
        "hashtags": ["кимры", "kimry"],
        "date_from": "2020-01-01",
        "date_to":   "2026-12-31",
    },
    {
        "name": "Юрьевец",
        "lat": 57.318101,
        "lon": 43.110601,
        "radius_km": 3,
        "ig_location_id": "105091339527348",
        "hashtags": ["юрьевец", "юрьевецнаволге", "yurievets"],
        "ig_hashtag_ids": {"юрьевец": "17841520834088295"},
        "date_from": "2021-01-01",
        "date_to":   "2026-12-31",
    },
]

# ── Лимиты сбора ─────────────────────────────────────────────────────────────

MAX_PHOTOS_PER_SOURCE = 5000     # лимит на хэштег / локацию
REQUEST_DELAY_SEC = 10.0         # пауза между запросами
DOWNLOAD_IMAGES = True           # скачивать ли фото (нужно для CLIP/Places365)

# ── Классификация «местный / турист» ─────────────────────────────────────────
# Турист: фото из города сделаны за короткий промежуток времени
# Местный: фото распределены по длительному периоду

TOURIST_MIN_PHOTOS = 2           # минимум фото, чтобы делать вывод
TOURIST_MAX_DAYS = 7             # все фото уложились в N дней → турист
LOCAL_MIN_SPREAD_DAYS = 60       # фото за ≥N дней → местный

# ── ML-модели ────────────────────────────────────────────────────────────────

CLIP_MODEL = "ViT-B/32"          # или ViT-L/14 (тяжелее, точнее)
CLIP_BATCH_SIZE = 32

PLACES365_ARCH = "resnet50"      # resnet50 | wideresnet18
# Скачать веса заранее: python setup_models.py
PLACES365_WEIGHTS = Path("models/resnet50_places365.pth.tar")
PLACES365_LABELS  = Path("models/categories_places365.txt")
PLACES365_BATCH_SIZE = 32

# ── UMAP + кластеризация ─────────────────────────────────────────────────────

UMAP_N_COMPONENTS = 2
UMAP_N_NEIGHBORS = 15
UMAP_MIN_DIST = 0.1
UMAP_METRIC = "cosine"

HDBSCAN_MIN_CLUSTER_SIZE = 80
HDBSCAN_MIN_SAMPLES = 10

CLUSTER_METHOD = "kmeans"        # "hdbscan" или "kmeans"
KMEANS_N_CLUSTERS = 12

# ── Хранилище ────────────────────────────────────────────────────────────────

BASE_DIR   = Path(__file__).parent
DATA_DIR   = BASE_DIR / "data"
IMAGES_DIR = DATA_DIR / "images"
DB_PATH    = DATA_DIR / "city_images.db"

DATA_DIR.mkdir(exist_ok=True)
IMAGES_DIR.mkdir(exist_ok=True)
(BASE_DIR / "models").mkdir(exist_ok=True)
