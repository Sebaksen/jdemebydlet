"""Reality.cz – výpis z HTML stránek po obvodech Prahy, detail z HTML inzerátu.

Výpis: /pronajem/byty/obvod-Praha-N/  a další stránky ?g=I-0-0 (25 karet na stránku).
Po obvodech proto, že jeden výpis jde listovat jen do ~225 inzerátů.
Karta: .xvypis  → .vypisnaz a (adresa + odkaz „DMQ-003757/?c=2“), .lokalita („byt 2+1, 76 m², …“),
       .vypiscena („24.900 Kč/měs.“).
Detail: .poznamka (poznámka k ceně), #poznext (popis), table.detailbytu (parametry),
        gpsx/gpsy v JS, fotky v odkazech /photo/…
Server při rychlém dotazování vrací prázdné stránky → mezi požadavky je pauza.
"""
import re
import time
import requests
from bs4 import BeautifulSoup

NAME = "reality"
LABEL = "Reality.cz"
BASE = "https://www.reality.cz"
WANTED = {"2+1", "3+kk", "3+1"}
DISTRICTS = range(1, 11)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}
MAX_PAGES = 10
DELAY = 2.5
_debug = {"detail": False}


def _session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


session = _session()


def _get(url, sess=None):
    sess = sess or session
    for attempt in range(3):
        try:
            r = sess.get(url, timeout=30)
            if r.status_code == 200:
                return r.text
            print(f"  ! Reality.cz HTTP {r.status_code} {url}")
            if r.status_code in (403, 404, 410):
                return None
        except Exception as e:
            print(f"  ! Reality.cz chyba {e}")
        time.sleep(4 * (attempt + 1))
    return None


def _num(s):
    if s is None:
        return None
    d = re.sub(r"[^\d]", "", str(s))
    return int(d) if d else None


def row_price(row):
    return row.get("price")


def _cards(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for c in soup.select(".xvypis"):
        a = c.select_one(".vypisnaz a")
        if not a:
            continue
        m = re.match(r"/?([A-Z0-9]{3}-[A-Z0-9]{4,})", a.get("href") or "")
        if not m:
            continue
        info = c.select_one(".lokalita")
        info = info.get_text(" ", strip=True) if info else ""
        cena = c.select_one(".vypiscena")
        img = c.select_one(".thumbnail img")
        out.append({"sid": m.group(1), "addr": a.get_text(" ", strip=True), "info": info,
                    "price_txt": cena.get_text(" ", strip=True) if cena else "",
                    "thumb": img.get("src") if img else None})
    return out


def fetch_list(max_rent: int, min_area: int = 0):
    found, complete = {}, True
    for k in DISTRICTS:
        sess = _session()          # výpis si pamatuje stav v cookies → každý obvod čistě
        base = f"{BASE}/pronajem/byty/obvod-Praha-{k}/"
        seen = set()
        for page in range(MAX_PAGES):
            html = _get(base + (f"?g={page}-0-0" if page else ""), sess)
            time.sleep(DELAY)
            if html is None:
                complete = False
                break
            cards = _cards(html)
            if page == 0 and not cards:
                # každý obvod má běžně desítky nabídek → prázdná stránka = server nás přibrzdil
                print(f"  ! Reality.cz: obvod Praha {k} vrátil prázdný výpis")
                complete = False
                break
            added = 0
            for c in cards:
                if c["sid"] in seen:
                    continue
                seen.add(c["sid"])
                added += 1
                dm = re.search(r"byt\s+(\d\+(?:kk|1))", c["info"])
                disp = dm.group(1) if dm else None
                am = re.search(r"([\d.,]+)\s*m²", c["info"])
                area = int(float(am.group(1).replace(".", "").replace(",", "."))) if am else None
                price = _num(re.sub(r"Kč.*", "", c["price_txt"]))
                if disp not in WANTED or (price and price > max_rent) or (min_area and area and area < min_area):
                    continue
                thumb = c["thumb"]
                if thumb and thumb.startswith("/"):
                    thumb = BASE + thumb
                found[c["sid"]] = {"id": c["sid"], "url": f"{BASE}/{c['sid']}/",
                                   "title": f"Pronájem bytu {disp}, {area} m²" if area else f"Pronájem bytu {disp}",
                                   "disposition": disp, "area": area, "price": price,
                                   "locality": c["addr"][:120], "thumb": thumb}
            if len(cards) < 25 or added == 0:
                break
    print(f"Reality.cz: ve výpisu {len(found)} vyhovujících bytů")
    return found, complete


def fetch_detail(sid: str, row: dict):
    time.sleep(DELAY)
    html = _get(row["url"])
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    params = {}
    for tr in soup.select("table.detailbytu tr"):
        th, td = tr.select_one("th"), tr.select_one("td")
        if th and td:
            params[th.get_text(" ", strip=True).rstrip(":")] = td.get_text(" ", strip=True)
    note = soup.select_one(".poznamka")
    note = note.get_text(" ", strip=True).replace("\xa0", " ") if note else ""
    desc_el = soup.select_one("#poznext")
    desc = desc_el.get_text("\n", strip=True).replace("\xa0", " ") if desc_el else ""
    lat = lon = None
    gx = re.search(r"gpsx:\s*([\d.]+)", html)
    gy = re.search(r"gpsy:\s*([\d.]+)", html)
    if gx and gy and float(gx.group(1)) > 1:
        lat, lon = float(gx.group(1)), float(gy.group(1))
    images = []
    for a in soup.select("a[href^='/photo/']"):
        u = a.get("href").split("?")[0]
        if re.search(r"\.(jpe?g|png|webp)$", u, re.I) and "/makler/" not in u:
            u = BASE + u
            if u not in images:
                images.append(u)
    agency = bool(soup.select_one("a[href^='/katalog-makleru/']")) or "Realitní kancelář" in html
    broker = None
    b = soup.select_one("a[href^='/katalog-makleru/'] b")
    if b:
        broker = b.get_text(" ", strip=True)
    d = {"params": params, "note": note, "description": desc, "images": images,
         "lat": lat, "lon": lon, "private": not agency, "broker": broker}
    if not _debug["detail"]:
        print("DEBUG Reality.cz parametry detailu:", params, "| poznámka:", note[:200])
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

    am = re.search(r"(\d+(?:[.,]\d+)?)\s*m", str(has("plocha bytu") or ""))
    area = row.get("area") or (int(float(am.group(1).replace(",", "."))) if am else None)
    bal = has("balkon") or has("teras") or has("lodži")
    balcony = (bal.lower() not in ("ne", "")) if bal else None
    furnished = has("vybaven") or has("zaříz")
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
        "lat": d.get("lat"),
        "lon": d.get("lon"),
        "balcony": balcony,
        "furnished": furnished,
        "floor": has("patro"),
        "images": images[:15],
        "description": d.get("description") or "",
        "params": p,
        "seller_type": "soukromník" if private else "RK",
        "seller_name": d.get("broker") or "",
        "_is_private": private,
        "_texts": [d.get("note") or "", d.get("description") or ""],
        "_structured": {},
    }
