"""
CLIP zero-shot multi-label тегирование фотографий.

Для каждого фото вычисляет схожесть с набором текстовых меток
и назначает все метки выше порога. Результат сохраняется в photos.tags (JSON).

Использование:
    python pipeline.py --step tag
"""
import json
import logging
from pathlib import Path

import numpy as np
import torch
import clip
from tqdm import tqdm

import config
from storage.db import get_engine, photos_table, embeddings_table, update_photo_fields
from sqlalchemy import select, and_

log = logging.getLogger(__name__)

# ── Элементы для тегирования ──────────────────────────────────────────────────
# Адаптированы под специфику малых российских городов.
# Ключ — итоговый тег, значение — список CLIP-запросов (усредняем схожесть).

ELEMENTS: dict[str, list[str]] = {
    # ── Архитектура ───────────────────────────────────────────────────────────
    "церковь/монастырь":      ["православная церковь", "храм", "колокольня",
                               "монастырь", "купола", "золотые купола"],
    "деревянная архитектура": ["деревянный дом", "деревянная изба",
                               "деревянное зодчество", "бревенчатый дом"],
    "историческое здание":    ["старинное здание", "купеческий дом",
                               "историческая архитектура", "дворянская усадьба",
                               "торговые ряды"],
    "современное здание":     ["современный дом", "многоэтажка",
                               "панельный дом", "новостройка"],
    "крепость/кремль":        ["кремль", "крепостная стена", "башня крепости",
                               "вал", "укрепление"],
    "музей":                  ["музей", "выставка", "экспозиция",
                               "музейный зал", "арт-галерея"],
    "интерьер":               ["интерьер", "внутри здания", "комната",
                               "гостиная", "декор помещения"],

    # ── Природа и пейзаж ──────────────────────────────────────────────────────
    "река/водоём":            ["река", "вода", "берег реки", "водоём",
                               "отражение в воде", "Волга"],
    "лес/деревья":            ["деревья", "лес", "роща", "зелень", "парк"],
    "луг/поле":               ["луг", "поле", "трава", "открытое пространство"],
    "холм/рельеф":            ["холм", "возвышенность", "обрыв", "панорама с горы"],
    "небо/облака":            ["небо", "облака", "ясное небо", "пасмурное небо"],
    "закат/рассвет":          ["закат", "рассвет", "золотой час",
                               "вечернее небо", "солнце на горизонте"],

    # ── Сезоны ────────────────────────────────────────────────────────────────
    "зима/снег":              ["снег", "зима", "лёд", "заснеженный пейзаж",
                               "мороз", "сугробы"],
    "осень":                  ["осень", "жёлтые листья", "осенний парк",
                               "опавшие листья", "рыжий лес"],
    "весна/лето":             ["весна", "лето", "цветы", "цветущие деревья",
                               "зелёная трава", "яркое солнце"],

    # ── Люди и активности ─────────────────────────────────────────────────────
    "люди/портрет":           ["люди", "человек", "портрет", "лицо", "семья"],
    "туристы":                ["туристы", "экскурсия", "группа туристов",
                               "фотографируют достопримечательности"],
    "дети":                   ["дети", "ребёнок", "игра детей", "школьники"],
    "спорт/активность":       ["спорт", "бег", "велосипед", "лыжи",
                               "рыбалка", "активный отдых"],

    # ── Транспорт и инфраструктура ────────────────────────────────────────────
    "лодки/суда":             ["лодка", "теплоход", "речное судно",
                               "причал", "пристань", "паром"],
    "дорога/транспорт":       ["дорога", "улица", "автомобиль", "мост",
                               "пешеходная дорожка"],

    # ── Еда и быт ─────────────────────────────────────────────────────────────
    "еда/кафе":               ["еда", "блюдо", "ресторан", "кафе",
                               "стол с едой", "угощение"],
    "рынок/ярмарка":          ["рынок", "ярмарка", "торговля", "прилавок",
                               "сувениры", "народный промысел"],

    # ── События ───────────────────────────────────────────────────────────────
    "праздник/фестиваль":     ["праздник", "фестиваль", "концерт",
                               "народные гуляния", "салют", "хоровод"],
    "религиозное событие":    ["крестный ход", "церковная служба",
                               "религиозный праздник", "Пасха", "Рождество"],

    # ── Животные ──────────────────────────────────────────────────────────────
    "животные/птицы":         ["животное", "кошка", "собака", "птица",
                               "лошадь", "утки на реке", "чайки"],
}

TOP_K = 4   # сколько тегов назначать каждому фото (топ по схожести)


def _encode_elements(model, device) -> dict[str, np.ndarray]:
    """Кодирует все текстовые запросы, усредняет по синонимам."""
    encoded = {}
    with torch.no_grad():
        for tag, prompts in ELEMENTS.items():
            tokens = clip.tokenize(prompts).to(device)
            vecs   = model.encode_text(tokens)
            vecs   = vecs / vecs.norm(dim=-1, keepdim=True)
            encoded[tag] = vecs.mean(dim=0).cpu().numpy().astype(np.float32)
    # финальная L2-нормировка после усреднения
    for tag in encoded:
        v = encoded[tag]
        encoded[tag] = v / np.linalg.norm(v)
    return encoded


def run_for_city(city_name: str):
    """Тегирует все фото города у которых нет тегов."""
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, _ = clip.load(config.CLIP_MODEL, device=device)
    model.eval()
    log.info(f"CLIP загружен ({config.CLIP_MODEL}), device={device}")

    tag_vectors = _encode_elements(model, device)   # tag → (D,) ndarray
    tag_names   = list(tag_vectors.keys())
    tag_matrix  = np.stack([tag_vectors[t] for t in tag_names])  # (T, D)

    eng = get_engine()
    with eng.connect() as conn:
        # Все фото города (перезаписываем теги)
        rows = conn.execute(
            select(photos_table.c.id)
            .where(photos_table.c.city_name == city_name)
        ).fetchall()
        photo_ids_todo = {r.id for r in rows}

        # Эмбеддинги
        emb_rows = conn.execute(
            select(embeddings_table.c.photo_id, embeddings_table.c.vector)
            .where(embeddings_table.c.photo_id.in_(photo_ids_todo))
        ).fetchall()

    log.info(f"Тегирование: {city_name} — {len(emb_rows)} фото")

    for row in tqdm(emb_rows, desc=f"Tag {city_name}"):
        vec = np.frombuffer(row.vector, dtype=np.float32)
        vec = vec / np.linalg.norm(vec)                   # (D,)
        sims = tag_matrix @ vec                            # (T,)

        top_indices = np.argsort(sims)[::-1][:TOP_K]
        tags = [tag_names[i] for i in top_indices]
        update_photo_fields(row.photo_id, tags=json.dumps(tags, ensure_ascii=False))

    log.info(f"  Готово: {city_name}")


def get_tag_stats(city_name: str, user_type: str | None = None) -> dict:
    """Статистика по тегам: сколько фото содержат каждый элемент."""
    from collections import Counter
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
    total   = 0
    for row in rows:
        tags = json.loads(row.tags or "[]")
        counter.update(tags)
        total += 1

    return {"total_photos": total, "tag_counts": dict(counter.most_common())}
