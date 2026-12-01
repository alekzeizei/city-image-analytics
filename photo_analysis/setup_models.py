"""
Скачивает файлы весов Places365 в папку models/.
Запустить один раз перед использованием: python setup_models.py
"""
import sys
import time
import requests
from pathlib import Path

MODELS_DIR = Path(__file__).parent / "models"
MODELS_DIR.mkdir(exist_ok=True)

# Основной источник — MIT CSAIL (медленно, но официально)
# Запасной — HuggingFace Hub (быстрее)
FILES = {
    "resnet50_places365.pth.tar": [
        "http://places2.csail.mit.edu/models_places365/resnet50_places365.pth.tar",
        "https://huggingface.co/lukasunt/places365-resnet50/resolve/main/resnet50_places365.pth.tar",
    ],
    "categories_places365.txt": [
        "https://raw.githubusercontent.com/CSAILVision/places365/master/categories_places365.txt",
    ],
    "IO_places365.txt": [
        "https://raw.githubusercontent.com/CSAILVision/places365/master/IO_places365.txt",
    ],
}


def download(fname: str, urls: list[str], dest: Path):
    if dest.exists() and dest.stat().st_size > 1024:
        print(f"  ✓ Уже есть: {dest.name}  ({dest.stat().st_size // 1024 // 1024} MB)")
        return True

    for url in urls:
        source = url.split("/")[2]
        print(f"  ↓ {fname}  (источник: {source})")
        try:
            with requests.get(url, stream=True, timeout=30) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0))
                downloaded = 0
                start = time.time()
                tmp = dest.with_suffix(".tmp")

                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 256):  # 256 KB
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            pct   = downloaded / total * 100
                            speed = downloaded / (time.time() - start) / 1024 / 1024
                            bar   = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
                            print(f"\r    [{bar}] {pct:5.1f}%  {speed:.1f} MB/s", end="", flush=True)

                tmp.rename(dest)
                size_mb = dest.stat().st_size // 1024 // 1024
                print(f"\r    Готово: {dest.name}  ({size_mb} MB)          ")
                return True

        except Exception as e:
            print(f"\r    Ошибка ({source}): {e}")
            if dest.with_suffix(".tmp").exists():
                dest.with_suffix(".tmp").unlink()
            continue

    print(f"  ✗ Не удалось скачать {fname} ни с одного источника")
    return False


if __name__ == "__main__":
    print("Скачиваем модели Places365...\n")
    ok = True
    for fname, urls in FILES.items():
        ok &= download(fname, urls, MODELS_DIR / fname)

    print()
    if ok:
        print("✓ Все модели готовы. Теперь можно запускать pipeline.py")
    else:
        print("✗ Часть файлов не скачалась. Проверь интернет и попробуй снова.")
        sys.exit(1)
