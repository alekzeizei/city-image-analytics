"""
Экспортирует фото с геоточками в GeoJSON для визуализации в QGIS / kepler.gl.

    python utils/export_geojson.py --city Плёс --output data/ples.geojson
"""
import argparse
import json
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from storage.db import get_photos_df


def to_geojson(city_name: str) -> dict:
    df = get_photos_df(city_name)
    df = df.dropna(subset=["lat", "lon"])

    features = []
    for _, row in df.iterrows():
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [row["lon"], row["lat"]],
            },
            "properties": {
                "id":             row["id"],
                "platform":       row["platform"],
                "user_type":      row["user_type"],
                "taken_at":       str(row["taken_at"]),
                "cluster_id":     row.get("cluster_id"),
                "places365":      row.get("places365_label"),
                "username":       row.get("username"),
                "photo_url":      row.get("photo_url"),
            },
        })

    return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--city",   required=True)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    gj = to_geojson(args.city)
    out_path = args.output or f"data/{args.city.replace(' ', '_')}.geojson"

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(gj, f, ensure_ascii=False, indent=2)

    print(f"Экспортировано {len(gj['features'])} точек → {out_path}")
