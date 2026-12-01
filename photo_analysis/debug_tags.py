"""
Показывает реальные CLIP-скоры для нескольких фото города.
Помогает подобрать правильный порог THRESHOLD.

Использование:
    python debug_tags.py --city Юрьевец --n 10
"""
import argparse
import json
import numpy as np

import config
from storage.db import get_engine, photos_table, embeddings_table
from processors.tagger import ELEMENTS, THRESHOLD
from sqlalchemy import select, and_

import torch
import clip


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", required=True)
    parser.add_argument("--n", type=int, default=10, help="Сколько фото проверить")
    args = parser.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, _ = clip.load(config.CLIP_MODEL, device=device)
    model.eval()

    # Кодируем теги
    tag_names = list(ELEMENTS.keys())
    tag_vecs  = []
    with torch.no_grad():
        for tag, prompts in ELEMENTS.items():
            tokens = clip.tokenize(prompts).to(device)
            vecs   = model.encode_text(tokens)
            vecs   = vecs / vecs.norm(dim=-1, keepdim=True)
            mean   = vecs.mean(dim=0)
            mean   = mean / mean.norm()
            tag_vecs.append(mean.cpu().numpy().astype(np.float32))
    tag_matrix = np.stack(tag_vecs)  # (T, D)

    eng = get_engine()
    with eng.connect() as conn:
        photo_ids = conn.execute(
            select(photos_table.c.id, photos_table.c.local_path)
            .where(photos_table.c.city_name == args.city)
            .limit(args.n)
        ).fetchall()

        emb_rows = conn.execute(
            select(embeddings_table.c.photo_id, embeddings_table.c.vector)
            .where(embeddings_table.c.photo_id.in_([r.id for r in photo_ids]))
        ).fetchall()

    emb_by_id = {r.photo_id: np.frombuffer(r.vector, dtype=np.float32) for r in emb_rows}

    print(f"\n{'─'*70}")
    print(f"Город: {args.city}  |  порог сейчас: {THRESHOLD}")
    print(f"{'─'*70}")

    for row in photo_ids:
        vec = emb_by_id.get(row.id)
        if vec is None:
            continue
        vec  = vec / np.linalg.norm(vec)
        sims = tag_matrix @ vec

        print(f"\nФото #{row.id}  {str(row.local_path)[-50:]}")
        # Все теги отсортированные по скору
        for tag, score in sorted(zip(tag_names, sims), key=lambda x: -x[1]):
            flag = "✓" if score >= THRESHOLD else " "
            print(f"  {flag} {tag:<30} {score:.4f}")


if __name__ == "__main__":
    main()
