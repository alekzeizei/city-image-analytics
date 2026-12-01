"""
SQLite storage via SQLAlchemy Core.
All photo/user/embedding data lives here.
"""
import json
import numpy as np
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import (
    create_engine, MetaData, Table, Column,
    Integer, Float, String, DateTime, Boolean, LargeBinary, Text,
    insert, select, update, and_,
)
from config import DB_PATH

# ключ чекпоинта: (city_name, platform, source_type, source_key)
# source_type: 'hashtag' | 'location'
# oldest_taken_at: самый старый пост, который мы уже сохранили
# → при перезапуске останавливаемся, как только API отдаёт что-то старее этой даты

_engine = None
_meta   = MetaData()

photos_table = Table("photos", _meta,
    Column("id",                  Integer, primary_key=True, autoincrement=True),
    Column("city_name",           String,  nullable=False),
    Column("platform",            String,  nullable=False),   # instagram | vk
    Column("platform_id",         String,  nullable=False),   # native post id
    Column("user_platform_id",    String),
    Column("username",            String),
    Column("taken_at",            DateTime),
    Column("lat",                 Float),
    Column("lon",                 Float),
    Column("caption",             Text),
    Column("hashtags",            Text),    # JSON list
    Column("photo_url",           Text),
    Column("local_path",          Text),
    Column("user_type",           String),  # local | tourist | unknown
    Column("places365_label",     String),
    Column("places365_confidence",Float),
    Column("places365_top5",      Text),    # JSON list
    Column("cluster_id",          Integer),
    Column("umap_x",              Float),
    Column("umap_y",              Float),
    Column("tags",                Text),    # JSON list: ["храм", "вода", ...]
)

users_table = Table("users", _meta,
    Column("id",               Integer, primary_key=True, autoincrement=True),
    Column("platform",         String,  nullable=False),
    Column("platform_id",      String,  nullable=False),
    Column("username",         String),
    Column("profile_city",     String),   # город из профиля (VK)
    Column("user_type",        String),   # local | tourist | unknown
    Column("photo_count",      Integer),
    Column("first_post_at",    DateTime),
    Column("last_post_at",     DateTime),
    Column("active_days_span", Integer),
    Column("age",              Integer),   # возраст из bdate VK
)

embeddings_table = Table("embeddings", _meta,
    Column("photo_id", Integer, primary_key=True),
    Column("vector",   LargeBinary, nullable=False),  # float32 numpy array → bytes
)

checkpoints_table = Table("checkpoints", _meta,
    Column("id",             Integer, primary_key=True, autoincrement=True),
    Column("city_name",      String,  nullable=False),
    Column("platform",       String,  nullable=False),
    Column("source_type",    String,  nullable=False),  # hashtag | location
    Column("source_key",     String,  nullable=False),  # имя тега или location_id
    Column("oldest_taken_at",DateTime, nullable=False), # самый старый обработанный пост
    Column("updated_at",     DateTime),
)


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(f"sqlite:///{DB_PATH}", future=True)
        _meta.create_all(_engine)
    return _engine


def upsert_photo(row: dict) -> int:
    eng = get_engine()
    with eng.begin() as conn:
        existing = conn.execute(
            select(photos_table.c.id).where(
                and_(
                    photos_table.c.platform    == row["platform"],
                    photos_table.c.platform_id == row["platform_id"],
                )
            )
        ).first()
        if existing:
            conn.execute(
                update(photos_table)
                .where(photos_table.c.id == existing.id)
                .values(**{k: v for k, v in row.items()
                           if k not in ("platform", "platform_id")})
            )
            return existing.id
        result = conn.execute(insert(photos_table).values(**row))
        return result.inserted_primary_key[0]


def upsert_user(row: dict):
    eng = get_engine()
    with eng.begin() as conn:
        existing = conn.execute(
            select(users_table.c.id).where(
                and_(
                    users_table.c.platform    == row["platform"],
                    users_table.c.platform_id == row["platform_id"],
                )
            )
        ).first()
        if existing:
            conn.execute(
                update(users_table)
                .where(users_table.c.id == existing.id)
                .values(**{k: v for k, v in row.items()
                           if k not in ("platform", "platform_id")})
            )
        else:
            conn.execute(insert(users_table).values(**row))


def save_embedding(photo_id: int, vector: np.ndarray):
    eng = get_engine()
    blob = vector.astype(np.float32).tobytes()
    with eng.begin() as conn:
        existing = conn.execute(
            select(embeddings_table).where(embeddings_table.c.photo_id == photo_id)
        ).first()
        if existing:
            conn.execute(
                update(embeddings_table)
                .where(embeddings_table.c.photo_id == photo_id)
                .values(vector=blob)
            )
        else:
            conn.execute(insert(embeddings_table).values(photo_id=photo_id, vector=blob))


def load_embeddings(city_name: str | None = None) -> tuple[list[int], np.ndarray]:
    """Return (photo_ids, embeddings_matrix) filtered by city if given."""
    eng = get_engine()
    with eng.connect() as conn:
        if city_name:
            photo_ids_rows = conn.execute(
                select(photos_table.c.id).where(photos_table.c.city_name == city_name)
            ).fetchall()
            ids_set = {r.id for r in photo_ids_rows}
        rows = conn.execute(select(embeddings_table)).fetchall()

    filtered = [(r.photo_id, r.vector) for r in rows
                if city_name is None or r.photo_id in ids_set]
    if not filtered:
        return [], np.array([])
    ids, blobs = zip(*filtered)
    matrix = np.stack([np.frombuffer(b, dtype=np.float32) for b in blobs])
    return list(ids), matrix


def update_photo_fields(photo_id: int, **kwargs):
    eng = get_engine()
    with eng.begin() as conn:
        conn.execute(
            update(photos_table).where(photos_table.c.id == photo_id).values(**kwargs)
        )


def get_checkpoint(city_name: str, platform: str,
                   source_type: str, source_key: str) -> datetime | None:
    """Возвращает oldest_taken_at для источника или None если чекпоинта нет."""
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            select(checkpoints_table.c.oldest_taken_at).where(
                and_(
                    checkpoints_table.c.city_name   == city_name,
                    checkpoints_table.c.platform    == platform,
                    checkpoints_table.c.source_type == source_type,
                    checkpoints_table.c.source_key  == str(source_key),
                )
            )
        ).first()
    return row.oldest_taken_at if row else None


def update_checkpoint(city_name: str, platform: str,
                      source_type: str, source_key: str,
                      taken_at: datetime):
    """
    Обновляет чекпоинт, только если taken_at СТАРШЕ текущего
    (нас интересует самый старый обработанный пост).
    """
    eng = get_engine()
    now = datetime.utcnow()
    with eng.begin() as conn:
        existing = conn.execute(
            select(checkpoints_table).where(
                and_(
                    checkpoints_table.c.city_name   == city_name,
                    checkpoints_table.c.platform    == platform,
                    checkpoints_table.c.source_type == source_type,
                    checkpoints_table.c.source_key  == str(source_key),
                )
            )
        ).first()

        # SQLite возвращает naive datetime — нормализуем оба к UTC перед сравнением
        def _utc(dt):
            if dt is None:
                return None
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

        taken_at_utc = _utc(taken_at)

        if existing is None:
            conn.execute(insert(checkpoints_table).values(
                city_name       = city_name,
                platform        = platform,
                source_type     = source_type,
                source_key      = str(source_key),
                oldest_taken_at = taken_at_utc.replace(tzinfo=None),  # храним naive UTC
                updated_at      = now,
            ))
        elif taken_at_utc < _utc(existing.oldest_taken_at):
            conn.execute(
                update(checkpoints_table)
                .where(checkpoints_table.c.id == existing.id)
                .values(oldest_taken_at=taken_at_utc.replace(tzinfo=None), updated_at=now)
            )


def get_photos_df(city_name: str | None = None):
    import pandas as pd
    eng = get_engine()
    query = select(photos_table)
    if city_name:
        query = query.where(photos_table.c.city_name == city_name)
    with eng.connect() as conn:
        return pd.read_sql(query, conn)
