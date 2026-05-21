"""
LeadHunter Pro — Backend (OpenStreetMap / Overpass API)
Без регистрации, без карты, без ключей. Полностью бесплатно.
"""

import httpx
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="LeadHunter API", version="3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

OVERPASS = "https://overpass-api.de/api/interpreter"

# Маппинг ниш → OSM теги
NICHE_TAGS = {
    "medical":  [('amenity','clinic'), ('amenity','doctors'), ('healthcare','clinic')],
    "dental":   [('amenity','dentist'), ('healthcare','dentist')],
    "auto":     [('shop','car_repair'), ('amenity','car_repair')],
    "beauty":   [('shop','hairdresser'), ('shop','beauty'), ('shop','nail_salon')],
    "fitness":  [('leisure','fitness_centre'), ('leisure','sports_centre')],
    "legal":    [('office','lawyer'), ('office','legal')],
    "vet":      [('amenity','veterinary'), ('healthcare','veterinary')],
    "massage":  [('shop','massage'), ('leisure','spa')],
}

async def get_city_bbox(city: str) -> tuple:
    """Получаем координаты города через Nominatim."""
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": city + ", Россия", "format": "json", "limit": 1},
            headers={"User-Agent": "LeadHunterPro/1.0"}
        )
    data = r.json()
    if not data:
        raise HTTPException(404, f"Город '{city}' не найден")
    d = data[0]
    bb = d.get("boundingbox", [])
    if len(bb) == 4:
        return float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3])
    lat, lon = float(d["lat"]), float(d["lon"])
    delta = 0.15
    return lat - delta, lat + delta, lon - delta, lon + delta


@app.get("/health")
async def health():
    return {"status": "ok", "source": "OpenStreetMap (бесплатно, без ключей)"}


@app.get("/search")
async def search(
    city:  str = Query(...),
    niche: str = Query("auto"),
):
    tags = NICHE_TAGS.get(niche, NICHE_TAGS["auto"])
    s, n, w, e = await get_city_bbox(city)

    # Строим Overpass запрос
    tag_queries = ""
    for k, v in tags:
        tag_queries += f'  node["{k}"="{v}"]({s},{w},{n},{e});\n'
        tag_queries += f'  way["{k}"="{v}"]({s},{w},{n},{e});\n'

    query = f"""
[out:json][timeout:30];
(
{tag_queries}
);
out center tags 50;
"""

    async with httpx.AsyncClient(timeout=35) as client:
        r = await client.post(OVERPASS, data={"data": query})

    if r.status_code != 200:
        raise HTTPException(502, f"Overpass API error: {r.status_code}")

    elements = r.json().get("elements", [])
    leads = []

    for el in elements:
        tags_el = el.get("tags", {})
        name = tags_el.get("name")
        if not name:
            continue

        # Координаты
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")

        # Адрес
        street  = tags_el.get("addr:street", "")
        housen  = tags_el.get("addr:housenumber", "")
        address = f"{street}, {housen}, {city}".strip(", ") if street else city

        # Телефон
        phone = tags_el.get("phone") or tags_el.get("contact:phone")

        # Сайт
        website = tags_el.get("website") or tags_el.get("contact:website")
        if website:
            continue  # пропускаем — у них уже есть сайт

        # Часы
        hours = tags_el.get("opening_hours")

        # Ссылка на карту
        osm_id   = el.get("id")
        osm_type = "node" if el.get("type") == "node" else "way"
        map_url  = f"https://www.openstreetmap.org/{osm_type}/{osm_id}"
        dgis_url = f"https://2gis.ru/{city.lower()}/search/{name}"

        leads.append({
            "name":        name,
            "address":     address,
            "phone":       phone,
            "rating":      None,
            "reviewCount": 0,
            "workHours":   hours,
            "description": tags_el.get("description"),
            "categories":  [tags_el.get("amenity") or tags_el.get("shop") or tags_el.get("leisure") or niche],
            "photos":      [],
            "reviews":     [],
            "mapUrl":      dgis_url,
            "osmUrl":      map_url,
            "lat":         lat,
            "lon":         lon,
        })

    return {
        "total":    len(elements),
        "filtered": len(leads),
        "city":     city,
        "niche":    niche,
        "leads":    leads,
    }
