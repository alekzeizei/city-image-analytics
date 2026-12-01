"""
Генерирует CLIP-эмбеддинги для всех фото в БД (у которых нет эмбеддинга).
"""
import logging
from pathlib import Path

import numpy as np
import torch
import clip
from PIL import Image
from tqdm import tqdm

import config
from geo.extractor import open_pil
from storage.db import (
    get_engine, photos_table, embeddings_table,
    save_embedding, load_embeddings,
)
from sqlalchemy import select, and_

log = logging.getLogger(__name__)

_model     = None
_preprocess = None
_device    = None


def _load_model():
    global _model, _preprocess, _device
    if _model is None:
        _device = "cuda" if torch.cuda.is_available() else "cpu"
        _model, _preprocess = clip.load(config.CLIP_MODEL, device=_device)
        _model.eval()
        log.info(f"CLIP загружен ({config.CLIP_MODEL}), device={_device}")
    return _model, _preprocess, _device


def embed_images_batch(images: list[Image.Image]) -> np.ndarray:
    """Принимает список PIL Image, возвращает матрицу эмбеддингов (N, D)."""
    model, preprocess, device = _load_model()
    tensors = torch.stack([preprocess(img) for img in images]).to(device)
    with torch.no_grad():
        features = model.encode_image(tensors)
        features = features / features.norm(dim=-1, keepdim=True)   # L2 нормировка
    return features.cpu().numpy().astype(np.float32)


def run_for_city(city_name: str):
    """Считает и сохраняет эмбеддинги для всех фото города без эмбеддинга."""
    eng = get_engine()

    # Фото с уже сохранёнными эмбеддингами
    existing_ids, _ = load_embeddings(city_name)
    existing_set = set(existing_ids)

    with eng.connect() as conn:
        rows = conn.execute(
            select(
                photos_table.c.id,
                photos_table.c.local_path,
                photos_table.c.photo_url,
            ).where(photos_table.c.city_name == city_name)
        ).fetchall()

    todo = [r for r in rows if r.id not in existing_set]
    log.info(f"CLIP: {city_name} — обрабатываем {len(todo)} фото (из {len(rows)})")

    batch_size = config.CLIP_BATCH_SIZE
    for i in tqdm(range(0, len(todo), batch_size), desc=f"CLIP {city_name}"):
        batch_rows = todo[i : i + batch_size]
        images, ids = [], []
        for row in batch_rows:
            path = Path(row.local_path) if row.local_path else None
            img  = open_pil(path, row.photo_url)
            if img is None:
                continue
            images.append(img)
            ids.append(row.id)

        if not images:
            continue

        vectors = embed_images_batch(images)
        for photo_id, vec in zip(ids, vectors):
            save_embedding(photo_id, vec)
