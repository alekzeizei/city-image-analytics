"""
Утилита: найти Instagram location_id по координатам города из config.

    python utils/ig_find_location.py Плёс
    python utils/ig_find_location.py Суздаль
    python utils/ig_find_location.py Юрьевец

    # или напрямую координатами:
    python utils/ig_find_location.py 57.4586 41.5133

Вставь нужный pk в config.py → ig_location_id
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import config
from scrapers.instagram import find_location_id


def find_city_coords(name: str) -> tuple[float, float] | None:
    for c in config.CITIES:
        if c["name"].lower() == name.lower():
            return c["lat"], c["lon"]
    return None


if __name__ == "__main__":
    args = sys.argv[1:]

    if not args:
        print("Использование:")
        print("  python utils/ig_find_location.py Плёс")
        print("  python utils/ig_find_location.py 57.4586 41.5133")
        sys.exit(1)

    if len(args) == 2:
        # переданы координаты напрямую
        try:
            lat, lng = float(args[0]), float(args[1])
        except ValueError:
            print("Ошибка: координаты должны быть числами")
            sys.exit(1)
    else:
        # название города из config
        city_name = " ".join(args)
        coords = find_city_coords(city_name)
        if coords is None:
            print(f"Город '{city_name}' не найден в config.CITIES")
            print(f"Доступные города: {[c['name'] for c in config.CITIES]}")
            sys.exit(1)
        lat, lng = coords
        print(f"Ищем локации рядом с {city_name} ({lat}, {lng})...\n")

    results = find_location_id(lat, lng)

    if not results:
        print("Ничего не найдено")
        sys.exit(0)

    print(f"{'pk':>15}  {'lat':>9}  {'lng':>9}  название")
    print("─" * 65)
    for r in results:
        print(f"  {r['pk']:>13}  {r['lat']:>9.4f}  {r['lng']:>9.4f}  {r['name']}")

    print(f"\nСкопируй нужный pk в config.py → ig_location_id")
