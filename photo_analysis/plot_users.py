"""
Графики по пользователям: возраст, города, активность.

Использование:
    python plot_users.py                # все города
    python plot_users.py --city Плёс   # один город
"""
import argparse
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
matplotlib.rcParams["font.family"] = "DejaVu Sans"
import matplotlib.ticker as mticker
import pandas as pd
import numpy as np

import config
from storage.db import get_engine, users_table, photos_table
from sqlalchemy import select, and_


_EN_TO_RU: dict[str, str] = {
    "Moscow": "Москва",
    "Saint Petersburg": "Санкт-Петербург",
    "Ivanovo": "Иваново",
    "Vladimir": "Владимир",
    "Nizhny Novgorod": "Нижний Новгород",
    "Yaroslavl": "Ярославль",
    "Kostroma": "Кострома",
    "Suzdal": "Суздаль",
    "Dzerzhinsk": "Дзержинск",
    "Vologda": "Вологда",
    "Kineshma": "Кинешма",
    "Voronezh": "Воронеж",
    "Cherepovets": "Череповец",
    "Kovrov": "Ковров",
    "Kirov": "Киров",
    "Privolzhsk": "Приволжск",
    "Samara": "Самара",
    "Tambov": "Тамбов",
    "Sergiev Posad": "Сергиев Посад",
    "Yuryevets": "Юрьевец",
    "Rybinsk": "Рыбинск",
    "Yekaterinburg": "Екатеринбург",
    "Novosibirsk": "Новосибирск",
    "Kolomna": "Коломна",
    "Balashikha": "Балашиха",
    "Furmanov": "Фурманов",
    "Smolensk": "Смоленск",
    "Kokhma": "Кохма",
    "Shuya": "Шуя",
    "Volgorechensk": "Волгореченск",
    "Kaluga": "Калуга",
    "Tver": "Тверь",
    "Rodniki": "Родники",
    "Plyos": "Плёс",
    "Oryol": "Орёл",
    "Rostov-on-Don": "Ростов-на-Дону",
    "Krasnodar": "Краснодар",
    "Chelyabinsk": "Челябинск",
    "Bryansk": "Брянск",
    "Tula": "Тула",
    "Lukhovitsy": "Луховицы",
    "Gus-Khrustalny": "Гусь-Хрустальный",
    "Egoryevsk": "Егорьевск",
    "Khimki": "Химки",
    "Elektrostal": "Электросталь",
    "Mytischi": "Мытищи",
    "Serpukhov": "Серпухов",
    "Tyumen": "Тюмень",
    "Zelenograd": "Зеленоград",
    "Penza": "Пенза",
    "Kazan": "Казань",
    "Murmansk": "Мурманск",
    "Saratov": "Саратов",
    "Tolyatti": "Тольятти",
    "Noginsk": "Ногинск",
    "Usinsk": "Усинск",
    "Teykovo": "Тейково",
    "Ramenskoe": "Раменское",
    "Kursk": "Курск",
    "Orekhovo-Zuevo": "Орехово-Зуево",
}


def _translate_city(name: str) -> str:
    return _EN_TO_RU.get(name, name)

TOP_N = 15


def _load_users_df(city_name: str) -> pd.DataFrame:
    """Загружает пользователей с фотографиями из указанного города."""
    eng = get_engine()
    with eng.connect() as conn:
        # Все user_platform_id + platform для данного города
        photo_rows = conn.execute(
            select(
                photos_table.c.platform,
                photos_table.c.user_platform_id,
            ).where(photos_table.c.city_name == city_name)
            .distinct()
        ).fetchall()

        user_rows = conn.execute(select(users_table)).fetchall()

    # Множество (platform, platform_id) из фото города
    city_users = {(r.platform, r.user_platform_id) for r in photo_rows}

    records = []
    for u in user_rows:
        if (u.platform, u.platform_id) in city_users:
            records.append({
                "platform":    u.platform,
                "platform_id": u.platform_id,
                "user_type":   u.user_type,
                "profile_city": _translate_city(u.profile_city) if u.profile_city else u.profile_city,
                "age":         u.age,
            })

    return pd.DataFrame(records)


def plot_users_for_city(city_name: str, out_dir: Path):
    df = _load_users_df(city_name)
    if df.empty:
        print(f"{city_name}: нет данных о пользователях")
        return

    out_dir.mkdir(parents=True, exist_ok=True)

    # ── 1. Local vs Tourist ───────────────────────────────────────────────────
    _pie_chart(
        counts   = df["user_type"].value_counts(),
        title    = f"{city_name} — типы пользователей",
        out_path = out_dir / "users_types.png",
    )

    # ── 2. Топ городов происхождения (только VK, где есть profile_city) ───────
    city_df = df[df["profile_city"].notna() & (df["profile_city"] != "")]
    if not city_df.empty:
        _bar_chart(
            counter  = Counter(city_df["profile_city"]),
            title    = f"{city_name} — топ городов пользователей (VK)",
            out_path = out_dir / "users_cities.png",
            color    = "#4C72B0",
        )

        # Города local vs tourist отдельно
        for utype, color in [("local", "#2ca02c"), ("tourist", "#d62728")]:
            sub = city_df[city_df["user_type"] == utype]
            if not sub.empty:
                _bar_chart(
                    counter  = Counter(sub["profile_city"]),
                    title    = f"{city_name} — города {utype} (VK)",
                    out_path = out_dir / f"users_cities_{utype}.png",
                    color    = color,
                )

    # ── 3. Возраст ────────────────────────────────────────────────────────────
    age_df = df[df["age"].notna() & (df["age"] > 10) & (df["age"] < 90)]
    if not age_df.empty:
        _age_histogram(
            df       = age_df,
            title    = f"{city_name} — возраст пользователей",
            out_path = out_dir / "users_age.png",
        )

        # Возраст local vs tourist
        local_ages   = age_df[age_df["user_type"] == "local"]["age"]
        tourist_ages = age_df[age_df["user_type"] == "tourist"]["age"]
        if not local_ages.empty and not tourist_ages.empty:
            _age_compare(
                ages_a   = local_ages,
                ages_b   = tourist_ages,
                label_a  = "Местные",
                label_b  = "Туристы",
                title    = f"{city_name} — возраст: местные vs туристы",
                out_path = out_dir / "users_age_compare.png",
            )

    print(f"{city_name}: графики сохранены → {out_dir}")
    _print_stats(city_name, df, age_df if not age_df.empty else pd.DataFrame())


def _print_stats(city_name: str, df: pd.DataFrame, age_df: pd.DataFrame):
    print(f"\n{'─'*50}")
    print(f"  {city_name}: {len(df)} уникальных пользователей")
    print(f"  local:   {(df['user_type']=='local').sum()}")
    print(f"  tourist: {(df['user_type']=='tourist').sum()}")
    if not age_df.empty:
        print(f"  Возраст (медиана): {age_df['age'].median():.0f} лет")
        local_age   = age_df[age_df["user_type"]=="local"]["age"]
        tourist_age = age_df[age_df["user_type"]=="tourist"]["age"]
        if not local_age.empty:
            print(f"  Возраст local   (медиана): {local_age.median():.0f}")
        if not tourist_age.empty:
            print(f"  Возраст tourist (медиана): {tourist_age.median():.0f}")


def _pie_chart(counts: pd.Series, title: str, out_path: Path):
    colors = {"local": "#2ca02c", "tourist": "#d62728", "unknown": "#aaaaaa"}
    c = [colors.get(k, "#888888") for k in counts.index]
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.pie(counts.values, labels=counts.index, colors=c,
           autopct="%1.1f%%", startangle=140)
    ax.set_title(title, fontsize=11, fontweight="bold")
    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _bar_chart(counter: Counter, title: str, out_path: Path, color: str = "#4C72B0"):
    top = counter.most_common(TOP_N)
    if not top:
        return
    labels, values = zip(*top)
    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.barh(range(len(labels)), values, color=color, alpha=0.85)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlabel("Количество пользователей")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    for bar, val in zip(bars, values):
        ax.text(bar.get_width() + max(values) * 0.01,
                bar.get_y() + bar.get_height() / 2,
                str(val), va="center", fontsize=8)
    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _age_histogram(df: pd.DataFrame, title: str, out_path: Path):
    fig, ax = plt.subplots(figsize=(9, 4))
    bins = range(10, 80, 5)
    ax.hist(df["age"], bins=bins, color="#4C72B0", alpha=0.85, edgecolor="white")
    ax.set_xlabel("Возраст")
    ax.set_ylabel("Количество пользователей")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.axvline(df["age"].median(), color="red", linestyle="--",
               linewidth=1.5, label=f"Медиана: {df['age'].median():.0f}")
    ax.legend(fontsize=9)
    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _age_compare(ages_a: pd.Series, ages_b: pd.Series,
                 label_a: str, label_b: str, title: str, out_path: Path):
    fig, ax = plt.subplots(figsize=(9, 4))
    bins = range(10, 80, 5)
    ax.hist(ages_a, bins=bins, alpha=0.65, color="#2ca02c",
            label=f"{label_a} (медиана {ages_a.median():.0f})", edgecolor="white")
    ax.hist(ages_b, bins=bins, alpha=0.65, color="#d62728",
            label=f"{label_b} (медиана {ages_b.median():.0f})", edgecolor="white")
    ax.set_xlabel("Возраст")
    ax.set_ylabel("Количество пользователей")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.legend(fontsize=9)
    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)




def plot_origin_cities_unified(cities: list[str], out_path: Path, top_n: int = 10):
    """Единый лейаут: 3 графика рядом — откуда пользователи (VK profile_city)."""
    fig, axes = plt.subplots(1, len(cities), figsize=(6 * len(cities), 6),
                             sharey=False)
    if len(cities) == 1:
        axes = [axes]

    for ax, city_name in zip(axes, cities):
        df = _load_users_df(city_name)
        city_df = df[df["profile_city"].notna() & (df["profile_city"] != "")]

        if city_df.empty:
            ax.set_title(city_name, fontsize=12, fontweight="bold")
            ax.text(0.5, 0.5, "нет данных", ha="center", va="center",
                    transform=ax.transAxes, fontsize=10, color="gray")
            ax.axis("off")
            continue

        counter = Counter(city_df["profile_city"])
        top = counter.most_common(top_n)
        labels, values = zip(*top)
        total = sum(counter.values())

        colors = []
        for lbl in labels:
            lbl_l = lbl.lower()
            if any(alias in lbl_l for alias in [city_name.lower(),
                   city_name.replace("ё", "е").lower()]):
                colors.append("#2ca02c")
            else:
                colors.append("#4C72B0")

        y = range(len(labels))
        bars = ax.barh(list(y), list(values), color=colors, alpha=0.85)
        ax.set_yticks(list(y))
        ax.set_yticklabels(labels, fontsize=9)
        ax.invert_yaxis()
        ax.set_xlabel("Пользователей", fontsize=9)
        ax.set_title(city_name, fontsize=12, fontweight="bold")
        ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))

        max_val = max(values)
        for bar, val in zip(bars, values):
            pct = val / total * 100
            ax.text(bar.get_width() + max_val * 0.02,
                    bar.get_y() + bar.get_height() / 2,
                    f"{val} ({pct:.0f}%)", va="center", fontsize=7.5)

    fig.suptitle("Города происхождения пользователей (VK)",
                 fontsize=13, fontweight="bold", y=1.01)

    # Легенда
    from matplotlib.patches import Patch
    legend_elements = [
        Patch(facecolor="#2ca02c", alpha=0.85, label="город съёмки"),
        Patch(facecolor="#4C72B0", alpha=0.85, label="другой город"),
    ]
    fig.legend(handles=legend_elements, loc="lower center",
               ncol=2, fontsize=9, bbox_to_anchor=(0.5, -0.04))

    plt.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Сохранено: {out_path}")


def plot_age_unified(cities: list[str], out_path: Path):
    """Единый лейаут: 3 графика рядом — возраст всех пользователей."""
    CLR_BAR    = "#90B28E"   # шалфей
    CLR_MEDIAN = "#926233"   # тёплый коричневый

    fig, axes = plt.subplots(1, len(cities), figsize=(6 * len(cities), 5), sharey=False)
    if len(cities) == 1:
        axes = [axes]

    bins = list(range(15, 75, 5))

    for ax, city_name in zip(axes, cities):
        df = _load_users_df(city_name)
        age_df = df[df["age"].notna() & (df["age"] > 10) & (df["age"] < 90)]

        if age_df.empty:
            ax.set_title(city_name, fontsize=12, fontweight="bold", pad=12)
            ax.text(0.5, 0.5, "нет данных", ha="center", va="center",
                    transform=ax.transAxes, fontsize=10, color="#9e9e9e")
            ax.axis("off")
            continue

        ages = age_df["age"]
        ax.hist(ages, bins=bins, color=CLR_BAR, edgecolor="white", linewidth=0.6)
        ax.axvline(ages.median(), color=CLR_MEDIAN, linestyle="--", linewidth=1.8,
                   label=f"медиана: {ages.median():.0f} лет")

        # Убираем рамку и оси
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.tick_params(left=False, bottom=False)
        ax.set_yticks([])
        ax.xaxis.set_tick_params(labelsize=8, colors="#666666")

        ax.set_title(city_name, fontsize=12, fontweight="bold", pad=12, color="#333333")
        ax.set_xlabel("Возраст", fontsize=8, color="#666666")
        ax.set_xlim(15, 70)
        ax.legend(fontsize=8, frameon=False, labelcolor="#555555")
        ax.annotate(f"n = {len(ages)}", xy=(0.97, 0.97), xycoords="axes fraction",
                    ha="right", va="top", fontsize=8, color="#aaaaaa")

    fig.suptitle("Возрастное распределение пользователей",
                 fontsize=13, fontweight="bold", y=1.02, color="#333333")
    fig.patch.set_facecolor("white")
    plt.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Сохранено: {out_path}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", help="Один город (по умолчанию — все из config)")
    args = parser.parse_args()

    cities    = [args.city] if args.city else [c["name"] for c in config.CITIES]
    plots_dir = config.DATA_DIR / "plots"

    for city in cities:
        out_dir = plots_dir / city.replace(" ", "_")
        plot_users_for_city(city, out_dir)

    # Единый лейаут с городами происхождения для всех городов
    all_cities = [c["name"] for c in config.CITIES]
    plot_origin_cities_unified(
        cities   = all_cities,
        out_path = plots_dir / "users_origin_unified.png",
    )

    plot_age_unified(
        cities   = all_cities,
        out_path = plots_dir / "users_age_unified.png",
    )


if __name__ == "__main__":
    main()
