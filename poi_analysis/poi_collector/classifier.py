"""
Классификатор ЦА: турист vs. местный житель.

Score от -1.0 (местные) до +1.0 (туристы).
Приоритет тегов: tourism > historic > amenity > shop > leisure > office.
Итоговая метка:
  tourist  score >= 0.35
  local    score <= -0.35
  mixed    иначе
"""

from __future__ import annotations

# ── tourism=* ──────────────────────────────────────────────────────────────

TOURISM_SCORES: dict[str, float] = {
    "attraction":    0.90,
    "viewpoint":     0.95,
    "museum":        0.90,
    "gallery":       0.80,
    "zoo":           0.80,
    "theme_park":    0.85,
    "aquarium":      0.85,
    "information":   0.95,
    "hotel":         0.90,
    "hostel":        0.85,
    "motel":         0.85,
    "guest_house":   0.85,
    "apartment":     0.70,
    "camp_site":     0.75,
    "caravan_site":  0.70,
    "picnic_site":   0.45,
    "artwork":       0.65,
    "yes":           0.55,
}

# ── historic=* ────────────────────────────────────────────────────────────

HISTORIC_SCORES: dict[str, float] = {
    "castle":               0.90,
    "monastery":            0.90,
    "church":               0.80,
    "cathedral":            0.85,
    "monument":             0.85,
    "ruins":                0.80,
    "building":             0.65,
    "manor":                0.80,
    "archaeological_site":  0.85,
    "heritage":             0.80,
    "memorial":             0.80,
    "wayside_cross":        0.65,
    "wayside_shrine":       0.60,
    "yes":                  0.70,
}

# ── amenity=* ─────────────────────────────────────────────────────────────

AMENITY_SCORES: dict[str, float] = {
    # туристические
    "hotel":            0.90,
    "hostel":           0.85,
    "motel":            0.85,
    "guest_house":      0.80,
    "museum":           0.85,
    "arts_centre":      0.55,
    "theatre":          0.45,
    "nightclub":        0.30,
    "casino":           0.40,
    "bicycle_rental":   0.55,
    # питание — нейтральное, уточняется названием
    "restaurant":       0.15,
    "cafe":             0.05,
    "bar":              0.10,
    "pub":              0.10,
    "fast_food":       -0.10,
    "food_court":      -0.20,
    "ice_cream":        0.10,
    # религия: в малых туристических городах церкви посещают туристы
    "place_of_worship": 0.50,
    # досуг
    "cinema":           0.10,
    "taxi":             0.05,
    "bus_station":     -0.10,
    # местные
    "school":          -0.95,
    "kindergarten":    -0.95,
    "college":         -0.70,
    "university":      -0.60,
    "hospital":        -0.90,
    "clinic":          -0.85,
    "dentist":         -0.85,
    "pharmacy":        -0.90,
    "veterinary":      -0.85,
    "post_office":     -0.80,
    "bank":            -0.60,
    "atm":             -0.50,
    "police":          -0.75,
    "fire_station":    -0.90,
    "social_facility": -0.90,
    "community_centre":-0.65,
    "laundry":         -0.70,
    "funeral_parlour": -0.95,
    "townhall":        -0.60,
    "courthouse":      -0.70,
    "marketplace":     -0.30,
    "parking":         -0.30,
    "fuel":            -0.40,
}

# ── shop=* ────────────────────────────────────────────────────────────────

SHOP_SCORES: dict[str, float] = {
    "souvenir":      0.95,
    "gift":          0.75,
    "antiques":      0.65,
    "art":           0.55,
    "craft":         0.50,
    "books":         0.10,
    "alcohol":      -0.05,
    "bakery":       -0.35,
    "florist":      -0.35,
    "clothes":      -0.30,
    "shoes":        -0.35,
    "supermarket":  -0.90,
    "convenience":  -0.80,
    "grocery":      -0.85,
    "butcher":      -0.75,
    "farm":         -0.50,
    "hardware":     -0.85,
    "electronics":  -0.50,
    "furniture":    -0.80,
    "car_repair":   -0.90,
    "car_parts":    -0.90,
    "pharmacy":     -0.90,
    "optician":     -0.75,
    "laundry":      -0.70,
    "dry_cleaning": -0.70,
    "pet":          -0.60,
}

# ── leisure=* ─────────────────────────────────────────────────────────────

LEISURE_SCORES: dict[str, float] = {
    "park":           0.25,
    "garden":         0.35,
    "nature_reserve": 0.55,
    "beach_resort":   0.75,
    "marina":         0.55,
    "spa":            0.65,
    "escape_game":    0.55,
    "miniature_golf": 0.55,
    "water_park":     0.75,
    "ski":           0.80,
    "swimming_pool":  0.15,
    "sauna":          0.45,
    "hot_tub":        0.45,
    "stadium":        0.00,
    "sports_centre":  -0.40,
    "fitness_centre": -0.50,
    "playground":     -0.45,
    "pitch":          -0.60,
    "track":          -0.50,
}

# ── office=* ──────────────────────────────────────────────────────────────

OFFICE_SCORES: dict[str, float] = {
    "travel_agent":   0.85,
    "tour_operator":  0.90,
    "government":    -0.80,
    "tax":           -0.90,
    "administrative":-0.80,
    "insurance":     -0.70,
    "real_estate":   -0.60,
    "ngo":           -0.40,
}

# ── Ключевые слова в названии ─────────────────────────────────────────────

TOURIST_KEYWORDS = [
    # размещение
    "гостиниц", "отель", "хостел", "усадьб", "санатори", "пансионат",
    "апартамент", "кемпинг",
    # достопримечательности
    "музей", "галере", "выставк", "кремл", "монасты", "собор",
    "церков", "храм", "часовн", "смотров", "панорам",
    # туризм
    "тур", "экскурс", "сувенир", "экотур", "курорт",
    # природа/отдых
    "набережн", "парк", "заповедник", "горнолыжн", "пляж",
    # художники/культура
    "левитан", "шаляп", "выставк", "галере",
    # английские
    "spa", "resort", "hotel", "tour", "heritage",
]

LOCAL_KEYWORDS = [
    "школ", "детсад", "поликлиник", "больниц", "аптек",
    "продукт", "продовольств", "хозтовар", "стройматериал",
    "рынок", "мфц", "налог", "загс", "военком",
    "сбербанк", "почта росс", "жилищ",
]


def _keyword_boost(name: str) -> float:
    nl = name.lower()
    tourist = sum(1 for kw in TOURIST_KEYWORDS if kw in nl)
    local = sum(1 for kw in LOCAL_KEYWORDS if kw in nl)
    boost = min(tourist * 0.25, 0.5) - min(local * 0.20, 0.4)
    return max(-0.5, min(0.5, boost))


# Порядок: tourism и historic перекрывают amenity
_TAG_PRIORITY = [
    ("tourism", TOURISM_SCORES),
    ("historic", HISTORIC_SCORES),
    ("amenity", AMENITY_SCORES),
    ("shop", SHOP_SCORES),
    ("leisure", LEISURE_SCORES),
    ("office", OFFICE_SCORES),
]


def classify(
    name: str,
    amenity: str | None = None,
    tourism: str | None = None,
    shop: str | None = None,
    leisure: str | None = None,
    historic: str | None = None,
    office: str | None = None,
    extra_tags: dict | None = None,
) -> dict:
    """
    Возвращает:
      score        float  -1…+1
      audience     str    'tourist' | 'local' | 'mixed'
      confidence   str    'high' | 'medium' | 'low'
    """
    tag_values = {
        "tourism": tourism,
        "historic": historic,
        "amenity": amenity,
        "shop": shop,
        "leisure": leisure,
        "office": office,
    }

    score: float | None = None
    tag_hit = False

    for tag_name, lookup in _TAG_PRIORITY:
        val = tag_values.get(tag_name)
        if val and val in lookup:
            score = lookup[val]
            tag_hit = True
            break

    if score is None:
        score = 0.0

    name_boost = _keyword_boost(name or "")
    score = max(-1.0, min(1.0, score + name_boost))

    if score >= 0.35:
        audience = "tourist"
    elif score <= -0.35:
        audience = "local"
    else:
        audience = "mixed"

    if tag_hit and abs(score) >= 0.65:
        confidence = "high"
    elif tag_hit:
        confidence = "medium"
    else:
        confidence = "low"

    return {"score": round(score, 3), "audience": audience, "confidence": confidence}
