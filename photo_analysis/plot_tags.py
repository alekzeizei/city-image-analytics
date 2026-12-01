"""
Графики по элементам фотографий (CLIP zero-shot теги).

Использование:
    python plot_tags.py                # все города
    python plot_tags.py --city Плёс   # один город
"""
import argparse
import json
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

import config
from storage.db import get_engine, photos_table
from sqlalchemy import select, and_


def _load_tags(city_name: str, user_type: str | None = None) -> Counter:
    eng = get_engine()
    with eng.connect() as conn:
        q = select(photos_table.c.tags, photos_table.c.user_type).where(
            and_(
                photos_table.c.city_name == city_name,
                photos_table.c.tags.isnot(None),
            )
        )
        if user_type:
            q = q.where(photos_table.c.user_type == user_type)
        rows = conn.execute(q).fetchall()

    counter = Counter()
    total = 0
    for row in rows:
        tags = json.loads(row.tags or "[]")
        counter.update(tags)
        total += 1
    return counter, total


def plot_tags_for_city(city_name: str, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)

    counter_all, total_all = _load_tags(city_name)
    if not counter_all:
        print(f"{city_name}: нет тегов")
        return

    # ── 1. Общий топ тегов ────────────────────────────────────────────────────
    _bar_chart(
        counter  = counter_all,
        total    = total_all,
        title    = f"{city_name} — элементы на фото (все пользователи)",
        out_path = out_dir / "tags_all.png",
        color    = "#4C72B0",
    )

    # ── 2. Отдельно local и tourist ───────────────────────────────────────────
    counter_local,   total_local   = _load_tags(city_name, "local")
    counter_tourist, total_tourist = _load_tags(city_name, "tourist")

    for utype, counter, total, color in [
        ("local",   counter_local,   total_local,   "#2ca02c"),
        ("tourist", counter_tourist, total_tourist, "#d62728"),
    ]:
        if counter:
            _bar_chart(
                counter  = counter,
                total    = total,
                title    = f"{city_name} — элементы ({utype})",
                out_path = out_dir / f"tags_{utype}.png",
                color    = color,
            )

    # ── 3. Сравнение local vs tourist ─────────────────────────────────────────
    if counter_local and counter_tourist:
        _compare_chart(
            counter_a = counter_local,
            counter_b = counter_tourist,
            total_a   = total_local,
            total_b   = total_tourist,
            label_a   = "Местные",
            label_b   = "Туристы",
            title     = f"{city_name} — элементы: местные vs туристы",
            out_path  = out_dir / "tags_local_vs_tourist.png",
        )

    print(f"{city_name}: графики тегов сохранены → {out_dir}")
    _print_stats(city_name, counter_local, counter_tourist, total_local, total_tourist)


def _print_stats(city_name, cl, ct, tl, tt):
    print(f"\n{'─'*50}  {city_name}")
    all_tags = set(cl) | set(ct)
    print(f"  {'Тег':<28} {'Местные':>10} {'Туристы':>10}  {'Разница':>8}")
    for tag in sorted(all_tags, key=lambda t: -(cl.get(t, 0)/max(tl,1))):
        pct_l = cl.get(tag, 0) / max(tl, 1) * 100
        pct_t = ct.get(tag, 0) / max(tt, 1) * 100
        diff  = pct_l - pct_t
        sign  = "▲" if diff > 2 else ("▼" if diff < -2 else " ")
        print(f"  {tag:<28} {pct_l:>9.1f}% {pct_t:>9.1f}%  {sign}{abs(diff):>5.1f}%")


def _bar_chart(counter: Counter, total: int, title: str,
               out_path: Path, color: str = "#4C72B0"):
    top = counter.most_common(15)
    if not top:
        return
    labels, values = zip(*top)
    pcts = [v / max(total, 1) * 100 for v in values]

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.barh(range(len(labels)), pcts, color=color, alpha=0.85)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel("% фото с этим элементом")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.xaxis.set_major_formatter(mticker.PercentFormatter())

    for bar, pct, val in zip(bars, pcts, values):
        ax.text(bar.get_width() + 0.5,
                bar.get_y() + bar.get_height() / 2,
                f"{pct:.1f}% ({val})", va="center", fontsize=8)

    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _compare_chart(counter_a: Counter, counter_b: Counter,
                   total_a: int, total_b: int,
                   label_a: str, label_b: str,
                   title: str, out_path: Path):
    combined = counter_a + counter_b
    top_tags = [t for t, _ in combined.most_common(15)]

    pcts_a = [counter_a.get(t, 0) / max(total_a, 1) * 100 for t in top_tags]
    pcts_b = [counter_b.get(t, 0) / max(total_b, 1) * 100 for t in top_tags]

    y      = range(len(top_tags))
    height = 0.35

    fig, ax = plt.subplots(figsize=(11, 6))
    ax.barh([i - height/2 for i in y], pcts_a, height,
            label=label_a, color="#2ca02c", alpha=0.85)
    ax.barh([i + height/2 for i in y], pcts_b, height,
            label=label_b, color="#d62728", alpha=0.85)

    ax.set_yticks(list(y))
    ax.set_yticklabels(top_tags, fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel("% фото с этим элементом")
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

    cities    = [args.city] if args.city else [c["name"] for c in config.CITIES]
    plots_dir = config.DATA_DIR / "plots"

    for city in cities:
        out_dir = plots_dir / city.replace(" ", "_")
        plot_tags_for_city(city, out_dir)


if __name__ == "__main__":
    main()
