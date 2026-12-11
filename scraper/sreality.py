"""Stahování inzerátů ze Sreality (interní JSON API, které používá jejich web)."""
import re
import time
import requests

BASE = "https://www.sreality.cz/api/cs/v2/estates"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}
# category_sub_cb: 4 = 2+kk, 5 = 2+1, 6 = 3+kk
DISPOSITIONS = {4: "2+kk", 5: "2+1", 6: "3+kk"}
PER_PAGE = 60
MAX_PAGES = 40
DELAY = 1.0  # sekundy mezi požadavky – šetrně

session = requests.Session()
session.headers.update(HEADERS)


def _get(url, params=None):
    for attempt in range(3):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            print(f"  ! HTTP {r.status_code} pro {r.url}")
        except Exception as e:  # síť, JSON…
            print(f"  ! chyba {e} pro {url}")
        time.sleep(3 * (attempt + 1))
    return None


def fetch_list(max_rent: int):
    """Vrátí (dict source_id -> základní údaje, kompletní_sweep: bool)."""
    found, complete = {}, True
    for page in range(1, MAX_PAGES + 1):
        params = {
            "category_main_cb": 1,           # byty
            "category_type_cb": 2,           # pronájem
            "locality_region_id": 10,        # Praha
            "category_sub_cb": "|".join(str(k) for k in DISPOSITIONS),
            "czk_price_summary_order2": f"0|{max_rent}",
            "per_page": PER_PAGE,
            "page": page,
            "tms": int(time.time() * 1000),
        }
        data = _get(BASE, params)
        if data is None:
            complete = False
            break
        estates = (data.get("_embedded") or {}).get("estates") or []
        if page == 1:
            print(f"Sreality hlásí celkem {data.get('result_size')} inzerátů")
        if not estates:
            break
        new_on_page = 0
        for e in estates:
            sid = str(e.get("hash_id") or "")
            if not sid or sid in found:
                continue
            new_on_page += 1
            found[sid] = e
        if new_on_page == 0 or len(estates) < PER_PAGE:
            break
        time.sleep(DELAY)
    return found, complete


def _item_text(item):
    v = item.get("value")
    if isinstance(v, list):
        return ", ".join(str(x.get("value", x)) if isinstance(x, dict) else str(x) for x in v)
    return str(v) if v is not None else ""


def fetch_detail(sid: str):
    time.sleep(DELAY)
    return _get(f"{BASE}/{sid}")


def parse_listing(sid: str, basic: dict, detail: dict | None):
    d = detail or {}
    name = (d.get("name") or {}).get("value") if isinstance(d.get("name"), dict) else None
    name = name or basic.get("name") or ""
    seo = basic.get("seo") or d.get("seo") or {}
    sub = seo.get("category_sub_cb")
    disp = DISPOSITIONS.get(sub)
    if not disp:
        m = re.search(r"(\d\+(?:kk|1))", name)
        disp = m.group(1) if m else None
    area = None
    m = re.search(r"(\d+)\s*m²", name)
    if m:
        area = int(m.group(1))

    price = (d.get("price_czk") or basic.get("price_czk") or {}).get("value_raw") or basic.get("price")
    try:
        rent = int(price) if price else None
    except (TypeError, ValueError):
        rent = None

    gps = basic.get("gps") or d.get("map") or {}
    lat, lon = gps.get("lat"), gps.get("lon")

    items = d.get("items") or []
    params = {}
    for it in items:
        if it.get("name"):
            params[it["name"]] = _item_text(it)

    description = ((d.get("text") or {}).get("value") or "").strip()

    # obrázky – nejdřív z detailu, jinak z výpisu
    images = []
    for img in (d.get("_embedded") or {}).get("images") or []:
        links = img.get("_links") or {}
        href = (links.get("view") or links.get("gallery") or links.get("self") or {}).get("href")
        if href:
            images.append(href)
    if not images:
        images = [i.get("href") for i in (basic.get("_links") or {}).get("images") or [] if i.get("href")]

    seller = (d.get("_embedded") or {}).get("seller") or {}
    premise = ((seller.get("_embedded") or {}).get("premise") or {})
    is_private = not premise
    seller_name = premise.get("name") or seller.get("user_name") or ""

    def has(key_part):
        for k, v in params.items():
            if key_part in k.lower():
                return v
        return None

    balcony_val = has("balk") or has("lodži") or has("teras")
    balcony = None if balcony_val is None else balcony_val.lower() not in ("false", "ne", "0", "")
    furnished = has("vybaven")
    if furnished in ("True", "true"):
        furnished = "Ano"
    elif furnished in ("False", "false"):
        furnished = "Ne"

    locality = basic.get("locality") or (d.get("locality") or {}).get("value") or ""
    url = f"https://www.sreality.cz/detail/pronajem/byt/{disp or 'byt'}/{seo.get('locality', 'praha')}/{sid}"

    return {
        "id": f"sreality:{sid}",
        "source": "sreality",
        "source_id": sid,
        "url": url,
        "title": name,
        "disposition": disp,
        "area_m2": area,
        "rent": rent,
        "locality": locality,
        "lat": lat,
        "lon": lon,
        "balcony": balcony,
        "furnished": furnished,
        "floor": has("podlaží"),
        "images": images[:15],
        "description": description,
        "params": params,
        "_is_private": is_private,
        "seller_type": "soukromník" if is_private else "RK",
        "seller_name": seller_name,
        # text, ze kterého se tahají poplatky a provize
        "_fee_text": "\n".join(
            [f"{k}: {v}" for k, v in params.items()
             if any(x in k.lower() for x in ("cen", "popl", "nákl", "energ", "provize", "pozn"))]
            + [description]
        ),
    }
