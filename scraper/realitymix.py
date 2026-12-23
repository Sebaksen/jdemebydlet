"""Realitymix.cz – výpis z HTML stránek hledání, detail z HTML inzerátu.

Hledání: /vypis-nabidek/?form[nemovitost_typ][]=4 (byty) &form[inzerat_typ]=2 (pronájem)
         &form[adresa_kraj_id][]=19 (Praha) &form[cena_normalizovana__to]=… &form[plocha__from]=… &stranka=N
Karta má data-meta-listing s cenou; detail má „Popisek:“/hodnota, popis a poznámku k ceně.
"""
import html as htmllib
import json
import re
import time
import requests
from bs4 import BeautifulSoup

NAME = "realitymix"
LABEL = "Realitymix"
BASE = "https://realitymix.cz"
WANTED = {"2+1", "3+kk", "3+1"}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}
MAX_PAGES = 40
NEWEST_PAGES = 2   # rychlá kontrola (portál řadí od nejnovějších)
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
            print(f"  ! Realitymix HTTP {r.status_code} {r.url}")
            if r.status_code in (403, 404, 410):
                return None
        except Exception as e:
            print(f"  ! Realitymix chyba {e}")
        time.sleep(3 * (attempt + 1))
    return None


def _num(s):
    if s is None:
        return None
    d = re.sub(r"[^\d]", "", str(s))
    return int(d) if d else None


def row_price(row):
    return row.get("price")


def fetch_list(max_rent: int, min_area: int = 0, newest: bool = False):
    found, complete = {}, True
    for page in range(1, (NEWEST_PAGES if newest else MAX_PAGES) + 1):
        params = [("form[nemovitost_typ][]", 4), ("form[inzerat_typ]", 2), ("form[adresa_kraj_id][]", 19),
                  ("form[cena_normalizovana__to]", max_rent)]
        if min_area:
            params.append(("form[plocha__from]", min_area))
        if page > 1:
            params.append(("stranka", page))
        html = _get(f"{BASE}/vypis-nabidek/", params)
        if html is None:
            complete = page > 1   # 404 za poslední stránkou = konec výpisu
            break
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select(".advert-item")
        new = 0
        for c in cards:
            a = c.select_one("h2 a[href*='/detail/']") or c.select_one("a[href*='/detail/']")
            if not a:
                continue
            href = a.get("href")
            m = re.search(r"-(\d{5,})\.html", href or "")
            if not m:
                continue
            sid = m.group(1)
            if sid in found:
                continue
            title = a.get_text(" ", strip=True)            # „Pronájem bytu, 3+kk, 98 m²“
            dm = re.search(r"(\d\+(?:kk|1))", title)
            disp = dm.group(1) if dm else None
            am = re.search(r"([\d,]+)\s*m²", title)
            area = int(float(am.group(1).replace(",", "."))) if am else None
            price = None
            meta = c.select_one("[data-meta-listing]")
            if meta:
                try:
                    price = _num(json.loads(htmllib.unescape(meta["data-meta-listing"])).get("cena"))
                except Exception:
                    pass
            if price is None:
                pm = re.search(r"([\d\s]+)\s*Kč", c.get_text(" ", strip=True).replace("\xa0", " "))
                price = _num(pm.group(1)) if pm else None
            new += 1
            if disp not in WANTED or (price and price > max_rent) or (min_area and area and area < min_area):
                continue
            if price is None and re.search(r"\b(Pronajato|Rezervováno)\b", c.get_text(" ", strip=True)):
                continue   # portál nechává ve výpisu i byty, které už jsou pryč
            loc_el = a.find_parent(["h2", "h3"])
            loc = ""
            if loc_el and loc_el.find_next_sibling():
                loc = loc_el.find_next_sibling().get_text(" ", strip=True)[:120]
            img = c.select_one("img")
            thumb = (img.get("src") if img else None) or ""
            found[sid] = {"id": sid, "url": href, "title": title, "disposition": disp, "area": area,
                          "price": price, "locality": loc, "thumb": thumb if "placeholder" not in thumb else None}
        if page == 1:
            print(f"Realitymix: {len(cards)} karet na 1. stránce")
        if not cards or new == 0:
            break
        time.sleep(DELAY)
    return found, complete and not newest


def photos_replaced(row, images):
    """Hlavní fotka ve výpisu není mezi uloženými → inzerent nahrál fotky znovu a staré smazal."""
    m = re.search(r"/(nab_\d+)_", row.get("thumb") or "")
    return bool(m) and not any(f"/{m.group(1)}." in u for u in images)


def _labels(lines):
    """Z řádků „Popisek:“ + další řádek hodnota → dict."""
    out = {}
    for i, ln in enumerate(lines[:-1]):
        if ln.endswith(":") and 2 < len(ln) < 60:
            out[ln[:-1].strip()] = lines[i + 1].strip()
    return out


def fetch_detail(sid: str, row: dict):
    time.sleep(DELAY)
    html = _get(row["url"])
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["script", "style", "noscript"]):
        s.extract()
    text = soup.get_text("\n")
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    params = _labels(lines)
    t = "\n".join(lines)
    desc = ""
    # nadpis je v HTML „Popis nemovitosti“ (velká písmena dělá až vzhled stránky)
    m = re.search(r"^popis nemovitosti$", t, re.I | re.M)
    if m:
        j = t.find("\nCena:", m.end())
        desc = t[m.end(): j if j > 0 else m.end() + 6000]
        desc = re.sub(r"\nvíce$", "", desc.strip())
    else:
        print(f"  ! Realitymix {sid}: nenašel jsem popis inzerátu")
    # z celého HTML: přímo jako <img> jsou na stránce jen první tři fotky
    images = list(dict.fromkeys(
        re.findall(r"https://st\.realitymix\.cz/i/\d+/" + sid + r"/nab_\d+\.jpg", html)))
    private = "soukrom" in t.lower()[:20000] and "makléř" not in t.lower()
    d = {"params": params, "description": desc, "images": images, "private": private}
    if not _debug["detail"]:
        print("DEBUG Realitymix parametry detailu:", json.dumps(params, ensure_ascii=False)[:1200])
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

    am = re.search(r"(\d+(?:[.,]\d+)?)\s*m", str(has("podlahová plocha") or ""))
    area = row.get("area") or (int(float(am.group(1).replace(",", "."))) if am else None)
    floor = has("číslo podlaží")
    floor = f"{floor}. patro" if floor and floor.isdigit() else floor
    furnished = has("vybaven")
    balcony = any(has(k) for k in ("balkon", "balkón", "lodži", "teras")) or None
    money_lines = [f"{k}: {v}" for k, v in p.items()
                   if re.search(r"popl|kauc|jistot|proviz|náklad|cena|poznámka|služ", k.lower()) and v]
    images = d.get("images") or ([row["thumb"]] if row.get("thumb") else [])
    private = bool(d.get("private"))
    return {
        "id": f"{NAME}:{sid}",
        "source": NAME,
        "source_id": sid,
        "url": row["url"],
        "title": row.get("title") or "",
        "disposition": row.get("disposition"),
        "area_m2": area,
        "rent": row.get("price"),
        "locality": row.get("locality") or "",
        "lat": None,
        "lon": None,
        "balcony": balcony,
        "furnished": furnished if furnished and furnished != "..." else None,
        "floor": floor,
        "images": images[:15],
        "description": d.get("description") or "",
        "params": p,
        "seller_type": "soukromník" if private else "RK",
        "seller_name": "",
        "_is_private": private,
        "_texts": ["\n".join(money_lines), d.get("description") or ""],
        "_structured": {},
    }
