"""
Интерактивная визуализация данных через FiftyOne.

Использование:
    python explore.py                    # все города
    python explore.py --city Плёс        # один город
    python explore.py --city Плёс --type tourist   # фильтр по типу
"""
import argparse
import os
import sys
import logging

import numpy as np
import fiftyone as fo
import fiftyone.brain as fob
import pandas as pd

import config
from storage.db import get_photos_df, load_embeddings

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-8s  %(message)s")


def build_dataset(city_name: str | None = None,
                  user_type: str | None = None,
                  dataset_name: str = "city_images") -> fo.Dataset:
    """Загружает фото из БД в FiftyOne датасет."""

    # Удаляем старый датасет с таким именем
    if fo.dataset_exists(dataset_name):
        fo.delete_dataset(dataset_name)

    dataset = fo.Dataset(dataset_name)
    dataset.persistent = True

    df = get_photos_df(city_name)

    # Фильтры
    if user_type:
        df = df[df["user_type"] == user_type]

    # Только фото с локальным файлом
    df_with_file = df[df["local_path"].notna()].copy()
    df_no_file   = df[df["local_path"].isna()]

    log.info(f"Всего: {len(df)} фото | с файлом: {len(df_with_file)} | без файла: {len(df_no_file)}")

    samples = []
    for _, row in df_with_file.iterrows():
        path = str(row["local_path"])
        if not os.path.exists(path):
            continue

        sample = fo.Sample(filepath=path)

        # Основные поля
        sample["city"]             = str(row["city_name"]) if pd.notna(row["city_name"]) else None
        sample["platform"]         = str(row["platform"]) if pd.notna(row["platform"]) else None
        sample["user_type"]        = str(row["user_type"]) if pd.notna(row["user_type"]) else None
        sample["username"]         = str(row["username"]) if pd.notna(row["username"]) else None
        sample["taken_at"]         = str(row["taken_at"]) if pd.notna(row["taken_at"]) else None

        # Places365
        if pd.notna(row.get("places365_label")):
            sample["scene"]        = str(row["places365_label"])
            sample["scene_conf"]   = float(row["places365_confidence"]) if pd.notna(row.get("places365_confidence")) else None

        # Кластер
        if pd.notna(row.get("cluster_id")):
            cid = int(row["cluster_id"])
            sample["cluster_id"]   = cid
            sample["cluster_label"] = f"шум" if cid == -1 else f"кластер_{cid}"

        # Гео
        if pd.notna(row.get("lat")) and pd.notna(row.get("lon")):
            sample["location"] = fo.GeoLocation(
                point=[float(row["lon"]), float(row["lat"])]
            )

        samples.append(sample)

    dataset.add_samples(samples)
    log.info(f"Добавлено {len(samples)} фото в FiftyOne датасет '{dataset_name}'")

    # ── UMAP-визуализация через CLIP-эмбеддинги ──────────────────────────────
    _add_umap_visualization(dataset, city_name)

    return dataset


def _add_umap_visualization(dataset: fo.Dataset, city_name: str | None):
    """Считает 2D UMAP от сырых CLIP-эмбеддингов через FiftyOne Brain."""
    emb_ids, emb_matrix = load_embeddings(city_name)
    if len(emb_ids) == 0:
        log.warning("Нет эмбеддингов — UMAP-визуализация пропущена")
        return

    from storage.db import get_engine, photos_table
    from sqlalchemy import select as sa_select
    eng = get_engine()
    with eng.connect() as conn:
        q = sa_select(photos_table.c.id, photos_table.c.local_path)
        if city_name:
            q = q.where(photos_table.c.city_name == city_name)
        rows = conn.execute(q).fetchall()
    path_by_id = {r.id: r.local_path for r in rows if r.local_path}

    vec_by_path = {path_by_id[pid]: vec
                   for pid, vec in zip(emb_ids, emb_matrix)
                   if pid in path_by_id}

    aligned_vectors = []
    aligned_fo_ids  = []
    for sample in dataset.iter_samples():
        vec = vec_by_path.get(sample.filepath)
        if vec is not None:
            aligned_vectors.append(vec)
            aligned_fo_ids.append(sample.id)

    if not aligned_fo_ids:
        log.warning("Не удалось сопоставить эмбеддинги с семплами FiftyOne")
        return

    aligned_matrix = np.stack(aligned_vectors)
    log.info(f"UMAP: вычисляем визуализацию для {len(aligned_fo_ids)} фото...")

    import umap as umap_lib
    reducer = umap_lib.UMAP(n_components=2, n_neighbors=30, min_dist=0.1,
                            metric="cosine", random_state=42)
    points_2d = reducer.fit_transform(aligned_matrix).astype(np.float32)

    view = dataset.select(aligned_fo_ids)
    fob.compute_visualization(
        view,
        points    = points_2d,
        brain_key = "clip_umap",
        verbose   = False,
    )
    log.info("UMAP-визуализация готова → открой панель 'Embeddings' в браузере")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", help="Фильтр по городу")
    parser.add_argument("--type", dest="user_type",
                        choices=["local", "tourist", "unknown"],
                        help="Фильтр по типу пользователя")
    parser.add_argument("--port", type=int, default=5151)
    args = parser.parse_args()

    _TR = {"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"yo","ж":"zh",
           "з":"z","и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o",
           "п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts",
           "ч":"ch","ш":"sh","щ":"sch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu",
           "я":"ya"," ":"_"}
    def _ascii(s: str) -> str:
        return "".join(_TR.get(c.lower(), c) for c in s)

    name_parts = ["ci"]
    if args.city:
        name_parts.append(_ascii(args.city))
    if args.user_type:
        name_parts.append(args.user_type)
    dataset_name = "_".join(name_parts)

    dataset = build_dataset(
        city_name  = args.city,
        user_type  = args.user_type,
        dataset_name = dataset_name,
    )

    print(f"\n{'─'*50}")
    print(f"  Открой браузер: http://localhost:{args.port}")
    print(f"  Ctrl+C — выход")
    print(f"{'─'*50}\n")

    session = fo.launch_app(dataset, port=args.port)
    session.wait()


if __name__ == "__main__":
    main()
