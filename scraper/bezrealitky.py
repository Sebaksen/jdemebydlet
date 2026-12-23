"""Bezrealitky.cz – výpis přes jejich GraphQL API, detail z dat stránky inzerátu (__NEXT_DATA__).

Bezrealitky je portál pro inzerci bez realitky → inzerent je obvykle majitel (bez provize),
ale provizi stejně kontrolujeme v textu.
"""
import json
import re
import time
import requests

NAME = "bezrealitky"
LABEL = "Bezrealitky"
API = "https://api.bezrealitky.cz/graphql/"
WEB = "https://www.bezrealitky.cz/nemovitosti-byty-domy/{}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}
DISP = {"DISP_2_1": "2+1", "DISP_3_KK": "3+kk", "DISP_3_1": "3+1"}
PRAHA_OSM = ["R435514", "R435541"]   # Praha (OpenStreetMap relace); druhá jako záloha
LIMIT = 100
DELAY = 1.0
_debug = {"detail": False}

session = requests.Session()
session.headers.update(HEADERS)

QUERY = """
query AdvertList($locale: Locale!, $offerType: [OfferType], $estateType: [EstateType], $disposition: [Disposition],
  $regionOsmIds: [ID], $limit: Int = 15, $offset: Int = 0, $order: ResultOrder = TIMEORDER_DESC,
  $priceTo: Int, $surfaceFrom: Int, $roommate: Boolean, $includeImports: Boolean) {
  listAdverts(offerType: $offerType, estateType: $estateType, disposition: $disposition, regionOsmIds: $regionOsmIds,
    limit: $limit, offset: $offset, order: $order, priceTo: $priceTo, surfaceFrom: $surfaceFrom,
    roommate: $roommate, includeImports: $includeImports) {
    list { id uri disposition address(locale: $locale) surface price charges currency roommate gps { lat lng } }
    totalCount
  }
}
"""


def _gql(variables):
    for attempt in range(3):
        try:
            r = session.post(API, data=json.dumps({"operationName": "AdvertList", "query": QUERY, "variables": variables}), timeout=30)
            if r.status_code == 200:
                data = r.json()
                if data.get("errors"):
                    print(f"  ! Bezrealitky GraphQL chyba: {json.dumps(data['errors'], ensure_ascii=False)[:500]}")
                    return None
                return data.get("data", {}).get("listAdverts")
            print(f"  ! Bezrealitky HTTP {r.status_code}: {r.text[:200]!r}")
        except Exception as e:
            print(f"  ! Bezrealitky chyba: {e}")
        time.sleep(3 * (attempt + 1))
    return None


def row_price(row):
    try:
        return int(row.get("price")) if row.get("price") else None
    except (TypeError, ValueError):
        return None


def fetch_list(max_rent: int, min_area: int = 0, newest: bool = False):
    found, complete = {}, True
    for region in PRAHA_OSM:
        offset, total = 0, None
        while True:
            res = _gql({
                "locale": "CS", "offerType": ["PRONAJEM"], "estateType": ["BYT"],
                "disposition": list(DISP), "regionOsmIds": [region],
                "limit": LIMIT, "offset": offset, "order": "TIMEORDER_DESC",
                "priceTo": max_rent, "surfaceFrom": min_area or None,
                "roommate": False, "includeImports": False,
            })
            if res is None:
                complete = False
                break
            rows = res.get("list") or []
            total = res.get("totalCount", total)
            if offset == 0:
                print(f"Bezrealitky ({region}) hlásí {total} inzerátů")
            for row in rows:
                sid = str(row.get("id") or "")
                if not sid or DISP.get(row.get("disposition")) is None:
                    continue
                if min_area and row.get("surface") and row["surface"] < min_area:
                    continue
                if "praha" not in (row.get("address") or "").lower():
                    continue
                if row.get("roommate"):   # spolubydlení nechceme
                    continue
                found[sid] = row
            offset += len(rows)
            if newest:   # řazeno od nejnovějších → rychlé kontrole stačí první stránka
                complete = False
                break
            if not rows or (total is not None and offset >= total) or len(rows) < LIMIT:
                break
            time.sleep(DELAY)
        if found or not complete:
            break   # první ID regionu fungovalo
    return found, complete


def _next_data(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def _find_advert(obj, sid, cache=None, depth=0):
    """Najde v datech stránky objekt inzerátu (má id == sid a popis)."""
    if depth > 14:
        return None
    if isinstance(obj, dict):
        if str(obj.get("id")) == sid and ("description" in obj or "price" in obj):
            return obj
        for v in obj.values():
            r = _find_advert(v, sid, cache, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_advert(v, sid, cache, depth + 1)
            if r is not None:
                return r
    return None


def _resolve(v, cache):
    """Apollo cache odkazuje na objekty přes {"__ref": "Image:123"}."""
    if isinstance(v, dict) and "__ref" in v and cache:
        return cache.get(v["__ref"], v)
    return v


def fetch_detail(sid: str, row: dict):
    time.sleep(DELAY)
    url = WEB.format(row.get("uri") or sid)
    try:
        r = session.get(url, headers={"Accept": "text/html"}, timeout=30)
        if r.status_code != 200:
            print(f"  ! Bezrealitky detail HTTP {r.status_code} {url}")
            return None
        nd = _next_data(r.text)
        if not nd:
            return None
        cache = None
        props = (nd.get("props") or {}).get("pageProps") or {}
        for k in ("apolloCache", "__APOLLO_STATE__", "apolloState", "initialApolloState"):
            if isinstance(props.get(k), dict):
                cache = props[k]
        adv = _find_advert(nd, sid)
        if adv is None and cache:
            adv = cache.get(f"Advert:{sid}")
        if adv and cache:
            adv = {k: _resolve(v, cache) for k, v in adv.items()}
            for k, v in list(adv.items()):
                if isinstance(v, list):
                    adv[k] = [_resolve(x, cache) for x in v]
        if adv and not _debug["detail"]:
            print("DEBUG Bezrealitky klíče detailu:", ", ".join(sorted(adv.keys()))[:2500])
            _debug["detail"] = True
        return adv
    except Exception as e:
        print(f"  ! Bezrealitky detail chyba {e}")
        return None


def _num(v):
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str):
        d = re.sub(r"[^\d]", "", v)
        return int(d) if d else None
    return None


def _images(d, row):
    out = []
    for key in ("publicImages", "images", "mainImage"):
        v = d.get(key)
        items = v if isinstance(v, list) else [v] if v else []
        for im in items:
            if isinstance(im, dict):
                u = im.get("url") or im.get("originalUrl") or im.get("src")
                if isinstance(u, str) and u not in out:
                    out.append(u)
    if not out:   # obecné hledání URL obrázků
        for m in re.finditer(r'https://api\.bezrealitky\.cz/media/[^"\s]+?\.(?:jpe?g|png|webp)', json.dumps(d)):
            if m.group(0) not in out:
                out.append(m.group(0))
    return out[:15]


def parse_listing(sid: str, row: dict, detail: dict | None):
    d = detail or {}
    disp = DISP.get(row.get("disposition") or d.get("disposition"))
    area = _num(row.get("surface") or d.get("surface"))
    rent = row_price(row) or _num(d.get("price"))
    gps = row.get("gps") or d.get("gps") or {}
    charges = _num(d.get("charges") if d.get("charges") is not None else row.get("charges"))
    service, utility = _num(d.get("serviceCharges")), _num(d.get("utilityCharges"))
    fees_struct = charges if charges else ((service or 0) + (utility or 0)) or None
    description = d.get("description") or ""
    if isinstance(description, dict):
        description = description.get("cs") or description.get("value") or ""
    equipped = d.get("equipped")
    furnished = {"VYBAVENY": "Ano", "CASTECNE": "Částečně", "NEVYBAVENY": "Ne"}.get(str(equipped), None)
    balcony = any(bool(d.get(k)) for k in ("balcony", "loggia", "terrace")) if any(k in d for k in ("balcony", "loggia", "terrace")) else None
    floor = d.get("etage")
    floor = f"{floor}. patro" if isinstance(floor, int) else None
    uri = row.get("uri") or d.get("uri") or sid
    return {
        "id": f"{NAME}:{sid}",
        "source": NAME,
        "source_id": sid,
        "url": WEB.format(uri),
        "title": f"Pronájem bytu {disp or ''} {area or ''} m²",
        "disposition": disp,
        "area_m2": area,
        "rent": rent,
        "locality": row.get("address") or "",
        "lat": gps.get("lat"),
        "lon": gps.get("lng"),
        "balcony": balcony,
        "furnished": furnished,
        "floor": floor,
        "images": _images(d, row),
        "description": str(description).strip(),
        "params": {},
        "seller_type": "soukromník",
        "seller_name": "",
        "_is_private": True,
        "_texts": [description],
        "_structured": {"deposit": _num(d.get("deposit")), "fees": fees_struct, "old_rent": _num(d.get("originalPrice"))},
    }
