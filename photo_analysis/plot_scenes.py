"""
Графики по Places365 сценам.

Использование:
    python plot_scenes.py                # все города
    python plot_scenes.py --city Плёс   # один город
"""
import argparse
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd

import config
from storage.db import get_photos_df


matplotlib.rcParams["font.family"] = "DejaVu Sans"

_SCENE_RU: dict[str, str] = {
    "mosque/outdoor":            "собор/снаружи",
    "church/outdoor":            "церковь/снаружи",
    "church/indoor":             "церковь/внутри",
    "ski_resort":                "зимний пейзаж",
    "ski_slope":                 "зимний склон",
    "oast_house":                "деревянный дом",
    "canal/natural":             "канал/природный",
    "canal/urban":               "канал/городской",
    "tower":                     "башня",
    "ice_floe":                  "льдина",
    "castle":                    "замок/крепость",
    "palace":                    "дворец",
    "museum/indoor":             "музей/внутри",
    "museum/outdoor":            "музей/снаружи",
    "igloo":                     "иглу",
    "snowfield":                 "снежное поле",
    "chalet":                    "шале",
    "art_gallery":               "художественная галерея",
    "art_school":                "художественная школа",
    "art_studio":                "художественная мастерская",
    "village":                   "деревня",
    "tree_farm":                 "древесные насаждения",
    "park":                      "парк",
    "forest/broadleaf":          "лиственный лес",
    "forest_path":               "лесная тропа",
    "forest_road":               "лесная дорога",
    "lake/natural":              "озеро",
    "river":                     "река",
    "pond":                      "пруд",
    "promenade":                 "набережная/променад",
    "boardwalk":                 "деревянный настил",
    "pier":                      "причал/пирс",
    "boathouse":                 "лодочная станция",
    "lighthouse":                "маяк",
    "ice_skating_rink/outdoor":  "каток/снаружи",
    "ice_skating_rink/indoor":   "каток/крытый",
    "ice_shelf":                 "ледяной шельф",
    "iceberg":                   "айсберг",
    "mountain":                  "гора",
    "mountain_path":             "горная тропа",
    "mountain_snowy":            "заснеженная гора",
    "valley":                    "долина",
    "cliff":                     "скала/обрыв",
    "coast":                     "побережье",
    "beach":                     "пляж",
    "ocean":                     "океан",
    "sky":                       "небо",
    "snow":                      "снег",
    "tundra":                    "тундра",
    "swamp":                     "болото",
    "marsh":                     "заболоченность",
    "rainforest":                "тропический лес",
    "bamboo_forest":             "бамбуковый лес",
    "orchard":                   "сад/огород",
    "vineyard":                  "виноградник",
    "vegetable_garden":          "огород",
    "field/cultivated":          "поле/возделанное",
    "field/wild":                "поле/дикое",
    "pasture":                   "пастбище",
    "hayfield":                  "сенокосный луг",
    "corn_field":                "кукурузное поле",
    "wheat_field":               "пшеничное поле",
    "lawn":                      "газон",
    "schoolhouse":               "школа",
    "classroom":                 "классная комната",
    "lecture_room":              "лекционный зал",
    "kindergarden_classroom":    "детский сад",
    "playground":                "детская площадка",
    "campus":                    "кампус",
    "coffee_shop":               "кофейня",
    "restaurant":                "ресторан",
    "bakery/shop":               "пекарня",
    "bar":                       "бар",
    "beer_garden":               "пивной сад",
    "picnic_area":               "зона отдыха/пикник",
    "beauty_salon":              "салон красоты",
    "jewelry_shop":              "ювелирный магазин",
    "gift_shop":                 "сувенирный магазин",
    "market/outdoor":            "рынок/снаружи",
    "market/indoor":             "рынок/внутри",
    "cemetery":                  "кладбище",
    "doorway/outdoor":           "портал/вход",
    "balcony/interior":          "балкон/внутри",
    "balcony/exterior":          "балкон/снаружи",
    "house":                     "дом",
    "cottage":                   "коттедж",
    "cabin/outdoor":             "хижина/снаружи",
    "driveway":                  "подъездная дорожка",
    "roof_garden":               "сад на крыше",
    "gazebo/exterior":           "беседка",
    "courtyard":                 "двор",
    "patio":                     "патио",
    "porch":                     "крыльцо",
    "alley":                     "переулок",
    "street":                    "улица",
    "downtown":                  "центр города",
    "building_facade":           "фасад здания",
    "parking_lot":               "парковка",
    "bridge":                    "мост",
    "fountain":                  "фонтан",
    "arch":                      "арка",
    "plaza":                     "площадь",
    "medina":                    "медина",
    "kasbah":                    "касба",
    "army_base":                 "военная база",
    "mausoleum":                 "мавзолей",
    "pagoda":                    "пагода",
    "temple/asia":               "азиатский храм",
    "synagogue/outdoor":         "синагога/снаружи",
    "booth/indoor":              "будка/кабинка",
    "ticket_booth":              "кассовая будка",
    "ruin":                      "руины",
    "aqueduct":                  "акведук",
    "amphitheater":              "амфитеатр",
    "railroad_track":            "железнодорожный путь",
    "highway":                   "шоссе",
    "wind_farm":                 "ветряная ферма",
    "windmill":                  "ветряная мельница",
    "inn/outdoor":               "гостиница/снаружи",
    "hotel/outdoor":             "отель/снаружи",
    "dorm_room":                 "общежитие",
    "atrium/public":             "атриум",
    "natural_history_museum":    "музей естественной истории",
    "science_museum":            "музей науки",
    "library/indoor":            "библиотека",
    "parking_garage/indoor":     "крытая парковка",
}


def _tr(label: str) -> str:
    """Переводит метку Places365 на русский, если есть в словаре."""
    return _SCENE_RU.get(label, label)


TOP_N = 15   # сколько сцен показывать


def plot_scenes_for_city(city_name: str, out_dir: Path):
    df = get_photos_df(city_name)
    df = df[df["places365_label"].notna()]

    if df.empty:
        print(f"{city_name}: нет данных Places365")
        return

    out_dir.mkdir(parents=True, exist_ok=True)

    # ── 1. Общий топ сцен ─────────────────────────────────────────────────────
    _bar_chart(
        counter    = Counter(df["places365_label"]),
        title      = f"{city_name} — топ сцен (все пользователи)",
        out_path   = out_dir / "scenes_all.png",
        color      = "#4C72B0",
    )

    # ── 2. Местные vs Туристы — side-by-side ──────────────────────────────────
    local_df   = df[df["user_type"] == "local"]
    tourist_df = df[df["user_type"] == "tourist"]

    if not local_df.empty and not tourist_df.empty:
        _compare_chart(
            counter_a  = Counter(local_df["places365_label"]),
            counter_b  = Counter(tourist_df["places365_label"]),
            label_a    = "Местные",
            label_b    = "Туристы",
            title      = f"{city_name} — сцены: местные vs туристы",
            out_path   = out_dir / "scenes_local_vs_tourist.png",
        )

    # ── 3. Отдельные графики для каждой группы ────────────────────────────────
    for utype, subset, color in [
        ("local",   local_df,   "#2ca02c"),
        ("tourist", tourist_df, "#d62728"),
    ]:
        if not subset.empty:
            _bar_chart(
                counter  = Counter(subset["places365_label"]),
                title    = f"{city_name} — {utype} (топ сцен)",
                out_path = out_dir / f"scenes_{utype}.png",
                color    = color,
            )

    print(f"{city_name}: графики сохранены → {out_dir}")


def _bar_chart(counter: Counter, title: str, out_path: Path, color: str = "#4C72B0"):
    top = counter.most_common(TOP_N)
    if not top:
        return
    labels, values = zip(*top)
    labels = [_tr(l) for l in labels]

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.barh(range(len(labels)), values, color=color, alpha=0.85)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("Количество фото")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))

    # подписи значений
    for bar, val in zip(bars, values):
        ax.text(bar.get_width() + max(values) * 0.01, bar.get_y() + bar.get_height() / 2,
                str(val), va="center", fontsize=8)

    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _compare_chart(counter_a: Counter, counter_b: Counter,
                   label_a: str, label_b: str,
                   title: str, out_path: Path):
    """Горизонтальные бары рядом — local слева, tourist справа."""
    # Топ сцен по объединённому счётчику
    combined = counter_a + counter_b
    top_scenes = [s for s, _ in combined.most_common(TOP_N)]

    total_a = sum(counter_a.values()) or 1
    total_b = sum(counter_b.values()) or 1

    vals_a = [counter_a.get(s, 0) / total_a * 100 for s in top_scenes]
    vals_b = [counter_b.get(s, 0) / total_b * 100 for s in top_scenes]

    y = range(len(top_scenes))
    height = 0.35

    fig, ax = plt.subplots(figsize=(11, 6))
    ax.barh([i - height/2 for i in y], vals_a, height, label=label_a, color="#2ca02c", alpha=0.85)
    ax.barh([i + height/2 for i in y], vals_b, height, label=label_b, color="#d62728", alpha=0.85)

    ax.set_yticks(list(y))
    ax.set_yticklabels([_tr(s) for s in top_scenes], fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("% от фото группы")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.legend(fontsize=9)
    ax.xaxis.set_major_formatter(mticker.PercentFormatter())

    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", help="Один город (по умолчанию — все из config)")
    args = parser.parse_args()

    cities = [args.city] if args.city else [c["name"] for c in config.CITIES]
    plots_dir = config.DATA_DIR / "plots"

    for city in cities:
        out_dir = plots_dir / city.replace(" ", "_")
        plot_scenes_for_city(city, out_dir)


if __name__ == "__main__":
    main()
