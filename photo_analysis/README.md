# Photo Analysis — визуальный воркфлоу

Пайплайн сбора и анализа геотегированных фотографий из соцсетей (VK, Instagram) для
сравнения **визуального образа города у местных жителей и туристов**.

## Этапы (`pipeline.py`)

| шаг | модуль | что делает |
|---|---|---|
| `scrape` | `scrapers/vk.py`, `scrapers/instagram.py`, `scrapers/instagram_graph.py` | Сбор постов по геолокации (радиус вокруг центра) и хэштегам с чекпоинтами для возобновления; скачивание изображений, извлечение EXIF-координат |
| `classify` | `classifiers/user_type.py` | Разделение авторов на местных и туристов: (1) город в профиле VK совпадает с исследуемым → местный; (2) все фото уложились в ≤7 дней → турист; (3) фото распределены на ≥60 дней → местный |
| `embed` | `processors/clip_embedder.py` | CLIP ViT-B/32 эмбеддинги изображений → SQLite |
| `places365` | `processors/places365.py` | Распознавание сцены (ResNet50, 365 классов: «собор/снаружи», «набережная» …) |
| `tag` | `processors/tagger.py` | Zero-shot multi-label тегирование CLIP по ~30 элементам, адаптированным под малые российские города (купола, деревянная архитектура, кремль, река, ярмарка, праздник …); каждый тег — усреднение нескольких русскоязычных промптов |
| `cluster` | `processors/clustering.py` | UMAP (cosine) → K-Means (k=12) или HDBSCAN; графики для всех / местных / туристов |
| `report` | `pipeline.py` | JSON-отчёт по городу: доли сцен, тегов, кластеров по группам |

Визуализации для текста работы: `plot_scenes.py`, `plot_tags.py`, `plot_users.py`
(возраст и города происхождения авторов). `utils/export_geojson.py` выгружает точки
фото в GeoJSON для совмещения с POI-слоем в QGIS. `explore.py` открывает датасет в
FiftyOne с UMAP-проекцией для ручного просмотра кластеров.

## Установка

```bash
cd photo_analysis
pip install -r requirements.txt
python setup_models.py           # веса Places365 (~100 МБ) → models/
```

Учётные данные задаются переменными окружения (см. `../.env.example`):
`IG_ACCOUNTS`, `VK_TOKEN`, `IG_GRAPH_TOKEN`. Загрузить их из файла можно так:
`set -a; source ../.env; set +a`. Города и параметры моделей — в `config.py`.

## Запуск

```bash
python pipeline.py                         # все этапы, все города из config.CITIES
python pipeline.py --city Суздаль           # один город
python pipeline.py --city Плёс --step tag   # один этап

python plot_scenes.py && python plot_tags.py && python plot_users.py
python utils/export_geojson.py --city Плёс
```

Результаты пишутся в `photo_analysis/data/` (база SQLite, изображения, графики) —
эта папка исключена из git.

## Ограничения

- Классификация «местный / турист» эвристическая и зависит от порогов в `config.py`.
- Выборка соцсетей смещена в сторону активных пользователей и «фотогеничных» мест.
- Instagram-скрапинг через неофициальный API нестабилен; Graph API работает только по хэштегам.
