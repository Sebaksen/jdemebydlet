"""iDNES Reality – výpis z HTML stránek hledání (zvlášť pro každou dispozici), detail z HTML inzerátu.

Hledání: /s/pronajem/byty/{dispozice}/praha/?s-qc[priceMax]=…&s-qc[usableAreaMin]=…&page=N
Detail: parametry v <dt>/<dd>, popis v .b-desc, GPS v mtMapOptions.center, fotky v a[data-fancybox].
"""
import json
import re
import time
import requests
from bs4 import BeautifulSoup

NAME = "idnes"
LABEL = "iDNES Reality"
BASE = "https://reality.idnes.cz"
DISPS = {"2+1": "2+1", "3+kk": "3+kk", "3+1": "3+1"}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}
MAX_PAGES = 30
NEWEST_PAGES = 1   # rychlá kontrola: první stránka od každé dispozice
DELAY = 1.2
_debug = {"detail": False}

session = requests.Session()
session.headers.update(HEADERS)


def _get(url, params=None):
    for attempt in range(3):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.text
            print(f"  ! iDNES HTTP {r.status_code} {r.url}")
            if r.status_code in (403, 404, 410):
                return None
        except Exception as e:
            print(f"  ! iDNES chyba {e}")
        time.sleep(3 * (attempt + 1))
    return None


def _num(s):
    if s is None:
        return None
    d = re.sub(r"[^\d]", "", str(s))
    return int(d) if d else None


def _area(s):
    """„104 m 2“ → 104 (ne 1042)."""
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*m", str(s or ""))
    return int(float(m.group(1).replace(",", "."))) if m else None


def row_price(row):
    return row.get("price")


def fetch_list(max_rent: int, min_area: int = 0, newest: bool = False):
    found, complete = {}, True
    for slug, disp in DISPS.items():
        for page in range(0, NEWEST_PAGES if newest else MAX_PAGES):
            params = {"s-qc[priceMax]": max_rent}
            if min_area:
                params["s-qc[usableAreaMin]"] = min_area
            if page:
                params["page"] = page
            html = _get(f"{BASE}/s/pronajem/byty/{slug}/praha/", params)
            if html is None:
                complete = False
                break
            soup = BeautifulSoup(html, "html.parser")
            items = soup.select(".c-products__item a.c-products__link")
            new = 0
            for a in items:
                href = a.get("href") or ""
                m = re.search(r"/detail/[^\"']*?/([0-9a-f]{24})/?", href)
                if not m:
                    continue
                sid = m.group(1)
                if sid in found:
                    continue
                title = (a.select_one(".c-products__title") or a).get_text(" ", strip=True)
                if "pronájem" not in title.lower() and "pronajem" not in href:
                    continue
                am = re.search(r"(\d+)\s*m²", title.replace("\xa0", " "))
                price_el = a.select_one(".c-products__price")
                img = a.select_one("img")
                found[sid] = {
                    "id": sid, "url": href if href.startswith("http") else BASE + href,
                    "title": title, "disposition": disp,
                    "area": int(am.group(1)) if am else None,
                    "price": _num(price_el.get_text() if price_el else None),
                    "locality": (a.select_one(".c-products__info").get_text(" ", strip=True) if a.select_one(".c-products__info") else ""),
                    "brand": a.get("data-brand") or "",
                    "thumb": img.get("src") if img else None,
                }
                new += 1
            if page == 0:
                print(f"iDNES {disp}: {len(items)} na 1. stránce")
            if not items or new == 0:
                break
            time.sleep(DELAY)
    # cena přes limit (někdy „cena na vyžádání“ apod.) vyřadit
    found = {k: v for k, v in found.items() if not v.get("price") or v["price"] <= max_rent}
    return found, complete and not newest


def fetch_detail(sid: str, row: dict):
    time.sleep(DELAY)
    html = _get(row["url"])
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    params = {}
    for dt in soup.select("dt"):
        dd = dt.find_next_sibling("dd")
        if not dd:
            continue
        val = dd.get_text(" ", strip=True).replace("‍", "")
        if not val and dd.select_one(".icon--check"):
            val = "ano"
        params[dt.get_text(" ", strip=True)] = val
    desc_el = soup.select_one(".b-desc")
    if desc_el:
        h = desc_el.find("h2")
        if h:
            h.extract()
        for br in desc_el.find_all("br"):
            br.replace_with("\n")
    description = desc_el.get_text("\n", strip=True) if desc_el else ""
    lat = lon = None
    m = re.search(r'"center"\s*:\s*\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]', html)
    if m:
        lon, lat = float(m.group(1)), float(m.group(2))
    images = []
    for a in soup.select("a[data-fancybox]"):
        u = a.get("href")
        if u and re.search(r"\.(jpe?g|webp|png)", u) and u not in images:
            images.append(u)
    contact = soup.select_one("[class*='contact'], [class*='broker']")
    contact_text = contact.get_text(" ", strip=True) if contact else ""
    d = {"params": params, "description": description, "lat": lat, "lon": lon,
         "images": images, "contact": contact_text}
    if not _debug["detail"]:
        print("DEBUG iDNES parametry detailu:", json.dumps(params, ensure_ascii=False)[:1200])
        _debug["detail"] = True
    return d


def parse_listing(sid: str, row: dict, detail: dict | None):
    d = detail or {}
    p = d.get("params") or {}

    def has(part):
        for k, v in p.items():
            if part in k.lower():
                return v
        return None

    area = row.get("area") or _area(has("užitná plocha"))
    balcony = any(has(k) for k in ("balkon", "balkón", "lodži", "teras")) or None
    furnished = has("vybaven")
    if furnished:
        furnished = {"ano": "Ano", "ne": "Ne"}.get(furnished.lower(), furnished.capitalize())
    floor = has("podlaží")
    brand = row.get("brand") or ""
    private = not brand and "soukrom" in (d.get("contact") or "").lower()
    # parametry s penězi jdou do textu pro extraktor (např. „Poplatky“, „Kauce“, „Provize“, „Cena“)
    money_lines = [f"{k}: {v}" for k, v in p.items()
                   if re.search(r"popl|kauc|jistot|proviz|náklad|cena|energ|služ", k.lower()) and v]
    images = d.get("images") or ([row["thumb"]] if row.get("thumb") else [])
    return {
        "id": f"{NAME}:{sid}",
        "source": NAME,
        "source_id": sid,
        "url": row["url"],
        "title": row.get("title") or "",
        "disposition": row.get("disposition"),
        "area_m2": area,
        "rent": row.get("price") or _num(has("cena")),
        "locality": row.get("locality") or "",
        "lat": d.get("lat"),
        "lon": d.get("lon"),
        "balcony": balcony,
        "furnished": furnished,
        "floor": floor,
        "images": images[:15],
        "description": d.get("description") or "",
        "params": p,
        "seller_type": "soukromník" if private else "RK",
        "seller_name": brand,
        "_is_private": private,
        "_texts": ["\n".join(money_lines), d.get("description") or ""],
        "_structured": {},
    }
