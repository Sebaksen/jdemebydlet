"""UlovDomov.cz – výpis přes jejich API (ud.api.ulovdomov.cz/v2/offer/find), detail z dat stránky inzerátu.

Detail má strukturovaná pole: rentalPrice, monthlyFeePrice, depositPrice, isNoCommission,
priceNote a seznam parametrů (disposition, usableArea, balcony, priceCommission…).
"""
import json
import re
import time
import requests

NAME = "ulovdomov"
LABEL = "UlovDomov"
API = "https://ud.api.ulovdomov.cz/v2/offer/find"
WEB = "https://www.ulovdomov.cz/inzerat/{}/{}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Accept-Language": "cs-CZ,cs;q=0.9",
    "Origin": "https://www.ulovdomov.cz",
    "Referer": "https://www.ulovdomov.cz/",
}
DISP = {"twoPlusOne": "2+1", "threePlusKitchenette": "3+kk", "threePlusOne": "3+1"}
DISP_ID = {5: "2+1", 6: "3+kk", 7: "3+1"}   # dispositionId (záloha, ověří se v logu)
PRAHA_BOUNDS = {"northEast": {"lat": 50.1774, "lng": 14.7068}, "southWest": {"lat": 49.9419, "lng": 14.2244}}
PER_PAGE = 20
MAX_PAGES = 120
NEWEST_PAGES = 2   # rychlá kontrola (řazeno od nejnovějších)
DELAY = 1.0
_debug = {"row": False, "detail": False}

session = requests.Session()
session.headers.update(HEADERS)


def _params(obj):
    """parameters: [{name, value}] → dict."""
    out = {}
    for p in (obj or {}).get("parameters") or []:
        if isinstance(p, dict) and p.get("name"):
            out[p["name"]] = p.get("value")
    return out


def _num(v):
    if isinstance(v, dict):
        v = v.get("value")
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str):
        d = re.sub(r"[^\d]", "", v)
        return int(d) if d else None
    return None


def _find_list(obj, depth=0):
    """Najde v odpovědi seznam inzerátů (seznam slovníků s id)."""
    if depth > 5:
        return None
    if isinstance(obj, list) and obj and isinstance(obj[0], dict) and "id" in obj[0]:
        return obj
    if isinstance(obj, dict):
        for k in ("offers", "items", "data", "results", "list"):
            if k in obj:
                r = _find_list(obj[k], depth + 1)
                if r is not None:
                    return r
        for v in obj.values():
            r = _find_list(v, depth + 1)
            if r is not None:
                return r
    return None


def _post(page, body):
    for attempt in range(3):
        try:
            r = session.post(API, params={"page": page, "perPage": PER_PAGE, "sorting": "latest"},
                             data=json.dumps(body), timeout=30)
            if r.status_code == 200:
                return r.json()
            print(f"  ! UlovDomov HTTP {r.status_code}: {r.text[:300]!r}")
            if r.status_code in (400, 404, 422):
                return None
        except Exception as e:
            print(f"  ! UlovDomov chyba: {e}")
        time.sleep(3 * (attempt + 1))
    return None


def row_disp(row):
    p = _params(row)
    d = DISP.get(p.get("disposition")) if p else None
    if not d and isinstance(row.get("disposition"), str):
        d = DISP.get(row["disposition"])
    if not d:
        d = DISP_ID.get(row.get("dispositionId"))
    if not d:
        m = re.search(r"(\d\+(?:kk|1))", row.get("title") or "")
        d = m.group(1) if m and m.group(1) in ("2+1", "3+kk", "3+1") else None
    return d


def row_price(row):
    return _num(row.get("rentalPrice")) or _num(_params(row).get("price"))


def row_area(row):
    p = _params(row)
    a = _num(p.get("usableArea")) or _num(row.get("area")) or _num(p.get("floorArea"))
    if not a:
        m = re.search(r"(\d+)\s*m2", row.get("title") or "")
        a = int(m.group(1)) if m else None
    return a


def fetch_list(max_rent: int, min_area: int = 0, newest: bool = False):
    base = [{"name": "offerType", "value": "rent"}, {"name": "propertyType", "value": "flat"}]
    with_disp = base + [{"name": "disposition", "value": list(DISP)}]
    found, complete = {}, True
    body = {"bounds": PRAHA_BOUNDS, "parameters": with_disp, "isComfort": False}
    for page in range(1, (NEWEST_PAGES if newest else MAX_PAGES) + 1):
        data = _post(page, body)
        if data is None and page == 1 and body["parameters"] is with_disp:
            print("  UlovDomov nebere filtr dispozice – filtruju až u sebe")
            body = {"bounds": PRAHA_BOUNDS, "parameters": base, "isComfort": False}
            data = _post(page, body)
        if data is None:
            complete = False
            break
        rows = _find_list(data) or []
        if page == 1:
            total = data.get("count") if isinstance(data, dict) else None
            print(f"UlovDomov hlásí {total if total is not None else '?'} inzerátů, na stránce {len(rows)}")
            if rows and not _debug["row"]:
                print("DEBUG UlovDomov klíče řádku:", ", ".join(sorted(rows[0].keys()))[:1500])
                _debug["row"] = True
        for row in rows:
            sid = str(row.get("id") or "")
            if not sid:
                continue
            gps = row.get("geoCoordinates") or {}
            if gps and not (49.94 <= (gps.get("lat") or 0) <= 50.18 and 14.22 <= (gps.get("lng") or 0) <= 14.71):
                continue
            if row_disp(row) is None:
                continue
            price = row_price(row)
            if price and price > max_rent:
                continue
            area = row_area(row)
            if min_area and area and area < min_area:
                continue
            found[sid] = row
        if len(rows) < PER_PAGE:
            break
        time.sleep(DELAY)
    return found, complete and not newest


def fetch_detail(sid: str, row: dict):
    time.sleep(DELAY)
    url = WEB.format(row.get("seo") or "inzerat", sid)
    try:
        r = session.get(url, headers={"Accept": "text/html"}, timeout=30)
        if r.status_code != 200:
            print(f"  ! UlovDomov detail HTTP {r.status_code} {url}")
            return None
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
        if not m:
            return row   # stránka data neobsahuje, ale výpis má popis, poplatky i kauci taky
        nd = json.loads(m.group(1))
        offer = ((nd.get("props") or {}).get("pageProps") or {}).get("offer")
        if isinstance(offer, dict) and isinstance(offer.get("data"), dict):   # {"data": {...}, "success": true}
            offer = offer["data"]
        if offer and not _debug["detail"]:
            print("DEBUG UlovDomov klíče detailu:", ", ".join(sorted(offer.keys()))[:1500])
            _debug["detail"] = True
        return offer or row
    except Exception as e:
        print(f"  ! UlovDomov detail chyba {e}")
        return None


def parse_listing(sid: str, row: dict, detail: dict | None):
    d = detail or {}
    src = {**row, **d}
    p = {**_params(row), **_params(d)}
    disp = row_disp(src)
    area = row_area(src)
    rent = row_price(src)
    gps = src.get("geoCoordinates") or {}
    fees = (_num(src.get("monthlyFeesPrice")) or _num(src.get("monthlyFeePrice"))
            or _num(p.get("priceMonthlyFee")) or None)
    deposit = _num(src.get("depositPrice")) or _num(p.get("priceDeposit")) or None
    comm_value = _num(p.get("priceCommissionValue"))
    no_comm = src.get("isNoCommission") is True or p.get("priceCommission") is False
    owner = src.get("owner") or {}
    company = p.get("contactCompany") or (owner.get("type") if owner.get("type") not in (None, "", "private", "owner") else None)
    is_private = not company
    images = [ph.get("path") for ph in (src.get("photos") or []) if isinstance(ph, dict) and ph.get("path")]
    if len(images) < 2 and isinstance(p.get("imagesUrl"), list):
        images = [u for u in p["imagesUrl"] if isinstance(u, str)]
    furnished = {"furnished": "Ano", "partially": "Částečně", "partiallyFurnished": "Částečně",
                 "unfurnished": "Ne", "notFurnished": "Ne"}.get(str(p.get("furnished")), None)
    balcony = any(p.get(k) is True for k in ("balcony", "loggia", "terrace")) if any(k in p for k in ("balcony", "loggia", "terrace")) else None
    floor = f"{p['floorNumber']}. patro" if isinstance(p.get("floorNumber"), int) else None
    loc = ", ".join(x.get("name") for x in (src.get("street"), src.get("villagePart"), src.get("village"))
                    if isinstance(x, dict) and x.get("name"))
    note = src.get("priceNote") or p.get("priceTextNote") or ""
    description = (src.get("description") or "").strip()
    return {
        "id": f"{NAME}:{sid}",
        "source": NAME,
        "source_id": sid,
        "url": src.get("absoluteUrl") or WEB.format(src.get("seo") or "inzerat", sid),
        "title": src.get("title") or "",
        "disposition": disp,
        "area_m2": area,
        "rent": rent,
        "locality": loc,
        "lat": gps.get("lat"),
        "lon": gps.get("lng"),
        "balcony": balcony,
        "furnished": furnished,
        "floor": floor,
        "images": images[:15],
        "description": description,
        "params": {},
        "seller_type": "soukromník" if is_private else "RK",
        "seller_name": company or "",
        "_is_private": is_private,
        "_texts": [f"Poznámka k ceně: {note}" if note else None, description],
        "_structured": {"deposit": deposit, "fees": fees,
                        "commission": comm_value if (comm_value or 0) > 0 else None,
                        "tenant_not_pay_commission": True if no_comm else None},
    }
