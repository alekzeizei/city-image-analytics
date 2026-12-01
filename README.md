# City Image Analytics

**Аналитические воркфлоу для исследования туристической трансформации малых исторических городов России**
(Плёс, Суздаль, Юрьевец, Кимры).

Репозиторий содержит инструменты, разработанные для курсовой работы
«Туристическая трансформация малых исторических городов» (4 курс, 2026).
Они позволяют сопоставить **два образа города**:

| Воркфлоу | Что исследует | Данные | Методы |
|---|---|---|---|
| [`poi_analysis/`](poi_analysis/) — пространственный | Какая городская среда «работает» на туристов, а какая — на жителей | OpenStreetMap (Overpass API), 2ГИС Catalog API | Сбор и дедупликация POI, правило-ориентированная классификация аудитории (турист / местный / смешанная), экспорт в GeoPackage для QGIS |
| [`photo_analysis/`](photo_analysis/) — визуальный | Как город видят и транслируют местные жители и туристы в соцсетях | Геотегированные фото VK и Instagram | Классификация пользователей по временному паттерну, CLIP-эмбеддинги, Places365, zero-shot тегирование, UMAP + K-Means/HDBSCAN |

*English summary:* two reproducible Python workflows — (1) a spatial POI collector that pulls points of interest
from OpenStreetMap and 2GIS and scores each one on a tourist ↔ local audience scale; (2) a photo pipeline that
collects geotagged social-media photos, separates locals from tourists by posting behaviour, and compares their
visual “image of the city” using CLIP embeddings, Places365 scene recognition, zero-shot tagging and UMAP clustering.

```
city-image-analytics/
├── poi_analysis/          # пространственный анализ POI (OSM + 2ГИС → GPKG)
│   ├── collect_poi.py     # CLI-точка входа
│   └── poi_collector/     # загрузчики, классификатор аудитории, экспорт
├── photo_analysis/        # анализ фото из соцсетей
│   ├── pipeline.py        # CLI: scrape → classify → embed → places365 → tag → cluster → report
│   ├── scrapers/          # VK, Instagram, Instagram Graph API
│   ├── classifiers/       # местный / турист
│   ├── processors/        # CLIP, Places365, тегирование, кластеризация
│   ├── storage/           # SQLite (SQLAlchemy)
│   └── plot_*.py          # визуализации для текста работы
└── docs/figures/          # примеры результатов
```

## Как воркфлоу связаны

```
            ┌──────────── пространственный слой ────────────┐
OSM / 2ГИС ─► POI ─► score аудитории (−1 местные … +1 туристы) ─► GPKG ─┐
                                                                         ├─► QGIS: сопоставление
VK / Instagram ─► фото + авторы ─► местный/турист ─► CLIP / Places365 ──┘   «реальной» среды и
            └──────────── визуальный слой ──────────────────┘              цифрового образа
```

Точки фото (экспорт в GeoJSON) и POI ложатся на одну карту: можно видеть, совпадают ли
места, которые снимают туристы, с туристической инфраструктурой, и где проходят
«местные» и «туристические» территории города.

## Примеры результатов (Суздаль)

| Сцены (Places365): местные vs туристы | Элементы (CLIP zero-shot): местные vs туристы |
|---|---|
| ![](docs/figures/suzdal_scenes_local_vs_tourist.png) | ![](docs/figures/suzdal_tags_local_vs_tourist.png) |

Кластеры визуального контента (CLIP → UMAP → K-Means):

![](docs/figures/suzdal_umap_clusters.png)

Города происхождения авторов фотографий (по профилям VK):

![](docs/figures/users_origin_all_cities.png)

## Быстрый старт

```bash
git clone <url-репозитория> && cd city-image-analytics
cp .env.example .env    # заполнить ключи API
```

Подробные инструкции — в README каждого воркфлоу.

## Данные и этика

В репозитории **нет сырых данных**: фотографии, идентификаторы пользователей и базы данных
содержат персональные данные и не публикуются. Публикуются только код и агрегированные графики.
Учётные данные читаются из переменных окружения (`.env`), а не хранятся в коде.

## Стек

Python 3.11 · pandas · GeoPandas / Shapely · SQLAlchemy · PyTorch · OpenAI CLIP · Places365 (ResNet50) ·
umap-learn · scikit-learn / HDBSCAN · matplotlib / seaborn · QGIS · FiftyOne

## Лицензия

MIT — см. [LICENSE](LICENSE).
