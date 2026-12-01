"""
UMAP + HDBSCAN кластеризация CLIP-эмбеддингов.
Сохраняет cluster_id, umap_x, umap_y в таблицу photos.
"""
import logging
from pathlib import Path

import numpy as np
import umap
import hdbscan
from sklearn.cluster import KMeans
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

import config
from storage.db import (
    load_embeddings, update_photo_fields, get_photos_df,
)

log = logging.getLogger(__name__)


def run_for_city(city_name: str, user_type: str | None = None) -> dict:
    """
    Запускает UMAP + HDBSCAN для города.
    user_type: фильтр по 'local'/'tourist'/None (все).
    Возвращает словарь {photo_id: cluster_id}.
    """
    ids, matrix = load_embeddings(city_name)
    if len(ids) == 0:
        log.warning(f"Нет эмбеддингов для {city_name}")
        return {}

    # Фильтрация по типу пользователя
    if user_type:
        df = get_photos_df(city_name)
        type_map = dict(zip(df["id"], df["user_type"]))
        mask  = np.array([type_map.get(pid) == user_type for pid in ids])
        ids   = [pid for pid, m in zip(ids, mask) if m]
        matrix = matrix[mask]
        if len(ids) == 0:
            log.warning(f"Нет фото типа {user_type} для {city_name}")
            return {}

    log.info(f"UMAP: {city_name} ({user_type or 'all'}) — {len(ids)} точек")

    reducer = umap.UMAP(
        n_components  = config.UMAP_N_COMPONENTS,
        n_neighbors   = config.UMAP_N_NEIGHBORS,
        min_dist      = config.UMAP_MIN_DIST,
        metric        = config.UMAP_METRIC,
        random_state  = 42,
    )
    embedding_2d = reducer.fit_transform(matrix)

    if config.CLUSTER_METHOD == "kmeans":
        km = KMeans(n_clusters=config.KMEANS_N_CLUSTERS, random_state=42, n_init=10)
        labels = km.fit_predict(embedding_2d)
        log.info(f"  → {config.KMEANS_N_CLUSTERS} кластеров K-Means (шумовых нет)")
    else:
        clusterer = hdbscan.HDBSCAN(
            min_cluster_size = config.HDBSCAN_MIN_CLUSTER_SIZE,
            min_samples      = config.HDBSCAN_MIN_SAMPLES,
            metric           = "euclidean",
        )
        labels = clusterer.fit_predict(embedding_2d)
        n_clusters = len(set(labels)) - (1 if -1 in labels else 0)
        n_noise    = int((labels == -1).sum())
        log.info(f"  → {n_clusters} кластеров HDBSCAN, {n_noise} шумовых точек")

    result = {}
    for photo_id, emb, cluster_id in zip(ids, embedding_2d, labels):
        update_photo_fields(
            photo_id,
            cluster_id = int(cluster_id),
            umap_x     = float(emb[0]),   # первые 2 компоненты — для визуализации
            umap_y     = float(emb[1]),
        )
        result[photo_id] = int(cluster_id)

    # Логируем автоматические ярлыки кластеров
    _log_cluster_labels(city_name, user_type)

    return result


def _log_cluster_labels(city_name: str, user_type: str | None):
    """Выводит ярлыки кластеров на основе топ-сцен Places365."""
    from collections import Counter
    df = get_photos_df(city_name)
    if user_type:
        df = df[df["user_type"] == user_type]
    df = df.dropna(subset=["cluster_id", "places365_label"])
    df = df[df["cluster_id"] >= 0]

    if df.empty:
        return

    log.info(f"  Ярлыки кластеров ({user_type or 'all'}):")
    for cid, group in sorted(df.groupby("cluster_id"), key=lambda x: -len(x[1])):
        top = Counter(group["places365_label"]).most_common(2)
        label = " / ".join(s for s, _ in top)
        utype_dist = group["user_type"].value_counts().to_dict()
        log.info(f"    #{int(cid):3d} ({len(group):4d} фото)  {label}  {utype_dist}")


# Палитра из приглушённых природных оттенков (12 кластеров)
_CLUSTER_PALETTE = [
    "#C18447",  # 0  тёплый коричневый
    "#4C85CD",  # 1  средний синий
    "#90B28E",  # 2  шалфей
    "#F1A75F",  # 3  тёплый оранжевый
    "#82AAEA",  # 4  мягкий голубой
    "#B4A641",  # 5  олива
    "#D88F5A",  # 6  песочный
    "#799566",  # 7  тёмный шалфей
    "#83B3EB",  # 8  небесно-синий
    "#DECE53",  # 9  приглушённый жёлтый
    "#BFD0F3",  # 10 бледно-голубой
    "#926233",  # 11 тёмно-коричневый
]


def plot_clusters(city_name: str, user_type: str | None = None, save_path: Path | None = None):
    """Строит scatter-plot кластеров в пространстве UMAP."""
    import matplotlib.font_manager as fm
    plt.rcParams["font.family"] = "DejaVu Sans"

    df = get_photos_df(city_name)
    df = df.dropna(subset=["umap_x", "umap_y", "cluster_id"])

    if user_type:
        df = df[df["user_type"] == user_type]
    if df.empty:
        log.warning("Нет данных для plot_clusters")
        return

    unique_clusters = sorted(c for c in df["cluster_id"].unique() if c >= 0)
    color_map = {c: _CLUSTER_PALETTE[i % len(_CLUSTER_PALETTE)]
                 for i, c in enumerate(unique_clusters)}
    color_map[-1] = "#BDBDBD"  # шум — нейтральный серый

    fig, ax = plt.subplots(figsize=(10, 8))
    fig.patch.set_facecolor("white")

    # Сначала шум (под остальными)
    noise = df[df["cluster_id"] == -1]
    if not noise.empty:
        ax.scatter(noise["umap_x"], noise["umap_y"],
                   c=color_map[-1], s=6, alpha=0.3, linewidths=0)

    for cluster_id in unique_clusters:
        subset = df[df["cluster_id"] == cluster_id]
        ax.scatter(
            subset["umap_x"], subset["umap_y"],
            c=color_map[cluster_id],
            s=12, alpha=0.75, linewidths=0,
            label=f"Кластер {cluster_id}",
        )

    title = f"{city_name}" + (f" — {user_type}" if user_type else " — все пользователи")
    ax.set_title(title, fontsize=13, fontweight="bold", color="#333333", pad=14)

    # Убираем рамку и оси
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    ax.legend(markerscale=2, fontsize=8, loc="upper right", ncol=2,
              frameon=False, labelcolor="#444444")

    plt.tight_layout()

    if save_path:
        fig.savefig(save_path, dpi=150, bbox_inches="tight", facecolor="white")
        log.info(f"График сохранён: {save_path}")
    else:
        plt.show()
    plt.close(fig)


def cluster_summary(city_name: str) -> dict:
    """Сводная таблица: для каждого кластера — топ Places365 категорий."""
    import json
    from collections import Counter

    df = get_photos_df(city_name)
    df = df.dropna(subset=["cluster_id", "places365_label"])
    df = df[df["cluster_id"] >= 0]   # без шума

    summary = {}
    for cid, group in df.groupby("cluster_id"):
        top_scenes = Counter(group["places365_label"]).most_common(5)
        summary[int(cid)] = {
            "count":      len(group),
            "top_scenes": top_scenes,
            "user_types": group["user_type"].value_counts().to_dict(),
        }
    return summary
