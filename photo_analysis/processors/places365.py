"""
Разметка фото по Places365 (сцены/пространственные категории).

Веса и метки скачиваются скриптом setup_models.py.
Модель: ResNet50 обученная на Places365.
"""
import json
import logging
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torchvision.models as tv_models
from torchvision import transforms
from PIL import Image
from tqdm import tqdm

import config
from geo.extractor import open_pil
from storage.db import get_engine, photos_table, update_photo_fields
from sqlalchemy import select, and_

log = logging.getLogger(__name__)

_model    = None
_labels   = None
_device   = None
_transform = transforms.Compose([
    transforms.Resize((256, 256)),
    transforms.CenterCrop(224),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406],
                         std=[0.229, 0.224, 0.225]),
])


def _load_model():
    global _model, _labels, _device
    if _model is None:
        _device = "cuda" if torch.cuda.is_available() else "cpu"

        weights_path = config.PLACES365_WEIGHTS
        labels_path  = config.PLACES365_LABELS

        if not weights_path.exists():
            raise FileNotFoundError(
                f"Веса Places365 не найдены: {weights_path}\n"
                "Запустите: python setup_models.py"
            )

        # Строим архитектуру
        if config.PLACES365_ARCH == "resnet50":
            model = tv_models.resnet50(weights=None)
            model.fc = nn.Linear(model.fc.in_features, 365)
        else:
            raise ValueError(f"Неизвестная архитектура: {config.PLACES365_ARCH}")

        # Загружаем веса Places365 (формат .pth.tar от авторов датасета)
        checkpoint = torch.load(weights_path, map_location=_device)
        state_dict = checkpoint.get("state_dict", checkpoint)
        # Убираем префикс 'module.' если модель была DataParallel
        state_dict = {k.replace("module.", ""): v for k, v in state_dict.items()}
        model.load_state_dict(state_dict)
        model.eval()
        model.to(_device)
        _model = model

        # Метки категорий
        with open(labels_path) as f:
            _labels = [line.strip().split(" ")[0][3:] for line in f]   # убираем '/a/' и т.д.

        log.info(f"Places365 загружен ({config.PLACES365_ARCH}), device={_device}")

    return _model, _labels, _device


def predict_batch(images: list[Image.Image]) -> list[dict]:
    """
    Принимает список PIL Image.
    Возвращает список dict: {label, confidence, top5: [{label, score}]}
    """
    model, labels, device = _load_model()
    tensors = torch.stack([_transform(img) for img in images]).to(device)

    with torch.no_grad():
        logits = model(tensors)
        probs  = torch.softmax(logits, dim=1)

    results = []
    for prob_row in probs.cpu().numpy():
        top5_idx   = prob_row.argsort()[::-1][:5]
        top_label  = labels[top5_idx[0]]
        top_conf   = float(prob_row[top5_idx[0]])
        top5 = [{"label": labels[i], "score": float(prob_row[i])} for i in top5_idx]
        results.append({"label": top_label, "confidence": top_conf, "top5": top5})
    return results


def run_for_city(city_name: str):
    """Размечает все фото города без places365_label."""
    eng = get_engine()

    with eng.connect() as conn:
        rows = conn.execute(
            select(
                photos_table.c.id,
                photos_table.c.local_path,
                photos_table.c.photo_url,
                photos_table.c.places365_label,
            ).where(
                and_(
                    photos_table.c.city_name == city_name,
                    photos_table.c.places365_label.is_(None),
                )
            )
        ).fetchall()

    log.info(f"Places365: {city_name} — {len(rows)} фото без разметки")

    batch_size = config.PLACES365_BATCH_SIZE
    for i in tqdm(range(0, len(rows), batch_size), desc=f"Places365 {city_name}"):
        batch = rows[i : i + batch_size]
        images, ids = [], []
        for row in batch:
            path = Path(row.local_path) if row.local_path else None
            img  = open_pil(path, row.photo_url)
            if img is None:
                continue
            images.append(img)
            ids.append(row.id)

        if not images:
            continue

        preds = predict_batch(images)
        for photo_id, pred in zip(ids, preds):
            update_photo_fields(
                photo_id,
                places365_label      = pred["label"],
                places365_confidence = pred["confidence"],
                places365_top5       = json.dumps(pred["top5"]),
            )


def get_scene_stats(city_name: str, user_type: str | None = None) -> dict:
    """
    Возвращает частотное распределение по категориям Places365 для города.
    user_type: 'local' | 'tourist' | None (все)
    """
    from storage.db import get_photos_df
    df = get_photos_df(city_name)
    if user_type:
        df = df[df["user_type"] == user_type]
    df = df.dropna(subset=["places365_label"])
    return df["places365_label"].value_counts().to_dict()
