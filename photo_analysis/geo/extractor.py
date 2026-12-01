"""
Геоданные: скачивание фото + извлечение координат из EXIF.
"""
import io
import logging
import time
from pathlib import Path

import piexif
import requests
from PIL import Image

import config

log = logging.getLogger(__name__)

_session = requests.Session()
_session.headers.update({"User-Agent": "Mozilla/5.0 (research bot)"})


def download_image(url: str, dest_path: Path) -> Path | None:
    """Скачивает фото по URL в файл. Возвращает путь или None."""
    if not url:
        return None
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.exists():
        return dest_path
    try:
        resp = _session.get(url, timeout=15)
        resp.raise_for_status()
        dest_path.write_bytes(resp.content)
        return dest_path
    except Exception as e:
        log.warning(f"Не удалось скачать {url}: {e}")
        return None


def extract_exif_coords(image_path: Path) -> tuple[float, float] | tuple[None, None]:
    """
    Извлекает GPS координаты из EXIF.
    Возвращает (lat, lon) или (None, None).
    """
    try:
        exif = piexif.load(str(image_path))
        gps  = exif.get("GPS", {})
        if not gps:
            return None, None

        def _dms_to_dd(vals, ref):
            d = vals[0][0] / vals[0][1]
            m = vals[1][0] / vals[1][1] / 60
            s = vals[2][0] / vals[2][1] / 3600
            dd = d + m + s
            if ref in (b"S", b"W"):
                dd = -dd
            return dd

        lat_raw = gps.get(piexif.GPSIFD.GPSLatitude)
        lat_ref = gps.get(piexif.GPSIFD.GPSLatitudeRef)
        lon_raw = gps.get(piexif.GPSIFD.GPSLongitude)
        lon_ref = gps.get(piexif.GPSIFD.GPSLongitudeRef)

        if lat_raw and lon_raw:
            return _dms_to_dd(lat_raw, lat_ref), _dms_to_dd(lon_raw, lon_ref)
    except Exception:
        pass
    return None, None


def make_image_path(photo_id: int, city_name: str, ext: str = "jpg") -> Path:
    safe_city = city_name.replace(" ", "_").lower()
    return config.IMAGES_DIR / safe_city / f"{photo_id}.{ext}"


def open_pil(path: Path | None, url: str | None = None) -> Image.Image | None:
    """Открывает PIL Image — из файла или напрямую с URL (если файл не скачан)."""
    if path and path.exists():
        try:
            return Image.open(path).convert("RGB")
        except Exception:
            pass
    if url:
        try:
            resp = _session.get(url, timeout=10)
            return Image.open(io.BytesIO(resp.content)).convert("RGB")
        except Exception:
            pass
    return None
