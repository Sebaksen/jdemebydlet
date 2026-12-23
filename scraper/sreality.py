"""Stahování inzerátů ze Sreality (nové API /api/v1, které používá jejich web).

Výpis:  GET /api/v1/estates/search?category_main_cb=1&category_type_cb=2&locality_district_id=47&limit=..&offset=..
        → {"pagination": {"total": ..}, "results": [ {hash_id, advert_name, price_czk, locality{..}, category_sub_cb{name,value}, ...} ]}
Detail: GET /api/v1/estates/{id} → {"result": {...}}

Struktura detailu není veřejně popsaná, proto je čtení obranné (hledá víc možných klíčů)
a při prvním běhu vypíše do logu názvy klíčů, aby šlo parser zpřesnit.
"""
import re
import time
import json
import requests

NAME = "sreality"
LABEL = "Sreality"
SEARCH = "https://www.sreality.cz/api/v1/estates/search"
DETAIL = "https://www.sreality.cz/api/v1/estates/{}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "cs-CZ,cs;q=0.9",
}
# category_sub_cb: 5 = 2+1, 6 = 3+kk, 7 = 3+1
DISPOSITIONS = {5: "2+1", 6: "3+kk", 7: "3+1"}
LIMIT = 100
MAX_PAGES = 100
NEWEST_PAGES = 10   # pojistka rychlé kontroly, kdyby filtry v API přestaly platit (s nimi je to asi 5 stránek)
DELAY = 1.0  # sekundy mezi požadavky – šetrně
_debug_printed = {"row": False, "detail": False}

session = requests.Session()
session.headers.update(HEADERS)


def _get(url, params=None, quiet=False):
    for attempt in range(3):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if not quiet:
                print(f"  ! HTTP {r.status_code} pro {r.url}  {r.text[:200]!r}")
            if r.status_code in (400, 404, 422):
                return None
        except Exception as e:
            print(f"  ! chyba {e} pro {url}")
        time.sleep(3 * (attempt + 1))
    return None


def _val(x):
    """Enum objekty mají tvar {"name":..,"value":..}."""
    if isinstance(x, dict):
        return x.get("value")
    return x


def _num(x):
    x = _val(x)
    if isinstance(x, (int, float)):
        return int(x)
    if isinstance(x, str):
        d = re.sub(r"[^\d]", "", x)
        return int(d) if d else None
    return None


def row_price(row):
    for k in ("price_czk", "price_summary_czk", "price"):
        n = _num(row.get(k))
        if n:
            return n
    return None


def row_sub(row):
    v = _val(row.get("category_sub_cb"))
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _keys_tree(obj, depth=0, max_depth=2):
    if depth > max_depth:
        return "…"
    if isinstance(obj, dict):
        return {k: _keys_tree(v, depth + 1, max_depth) for k, v in list(obj.items())[:60]}
    if isinstance(obj, list):
        return [_keys_tree(obj[0], depth + 1, max_depth)] if obj else []
    return type(obj).__name__


def row_area(row):
    m = re.search(r"(\d+)\s*m²", str(row.get("advert_name") or ""))
    return int(m.group(1)) if m else None


def fetch_list(max_rent: int, min_area: int = 0, newest: bool = False):
    """Vrátí (dict hash_id -> řádek výpisu, kompletní_sweep: bool). Filtruje Praha, 2+1/3+kk/3+1, nájem ≤ max.

    newest=True: rychlá kontrola. Pořadí ve výpisu neodpovídá stáří (parametr sort API ignoruje), proto i ona
    čte celý vyfiltrovaný výpis; výsledek ale nikdy nevydává za kompletní.
    """
    base = {
        "category_main_cb": 1,         # byty
        "category_type_cb": 2,         # pronájem
        "locality_district_id": 47,    # Praha
        "limit": LIMIT,
    }
    # filtry dispozice a ceny: 5 stránek místo 37 – když je API přestane brát, filtruje se až u nás
    extra = {"category_sub_cb": ",".join(map(str, DISPOSITIONS)), "price_to": max_rent}
    use_extra = True
    found, complete, offset, total = {}, True, 0, None
    for page in range(NEWEST_PAGES if newest else MAX_PAGES):
        params = {**base, **(extra if use_extra else {}), "offset": offset}
        data = _get(SEARCH, params, quiet=use_extra and page == 0)
        if data is None and use_extra and page == 0:
            print("  API nebere filtry dispozice/ceny – filtruju až u sebe")
            use_extra = False
            data = _get(SEARCH, {**base, "offset": 0})
        if data is None:
            complete = False
            break
        rows = data.get("results") or []
        total = (data.get("pagination") or {}).get("total", total)
        if page == 0:
            print(f"Sreality hlásí celkem {total} inzerátů (filtry v API: {use_extra})")
            if rows and not _debug_printed["row"]:
                print("DEBUG klíče řádku výpisu:", json.dumps(_keys_tree(rows[0]), ensure_ascii=False)[:2500])
                _debug_printed["row"] = True
        if not rows:
            break
        for row in rows:
            sid = str(row.get("hash_id") or "")
            if not sid:
                continue
            sub = row_sub(row)
            price = row_price(row)
            if sub not in DISPOSITIONS:
                continue
            if price and price > max_rent:
                continue
            area = row_area(row)
            if min_area and area and area < min_area:
                continue
            found[sid] = row
        offset += len(rows)
        if (total is not None and offset >= total) or len(rows) < LIMIT or offset + LIMIT > 10000:
            break
        time.sleep(DELAY)
    return found, complete and not newest


def fetch_detail(sid: str, row=None):
    time.sleep(DELAY)
    data = _get(DETAIL.format(sid))
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        data = data["result"]
    if data and not _debug_printed["detail"]:
        print("DEBUG všechny klíče detailu:", ", ".join(sorted(data.keys())))
        interesting = {k: v for k, v in data.items()
                       if re.search(r"cost|commission|price|note|fee|seller|premise|user|furnish|floor|usable|charge|broker|contact|company", k, re.I)}
        print("DEBUG ukázka hodnot:", json.dumps(interesting, ensure_ascii=False, default=str)[:3000])
        _debug_printed["detail"] = True
    return data


IMG_PARAMS = "?fl=res,749,562,3|shr,,20|jpg,90"  # jiné rozměry server odmítá (400)


def img_url(u):
    """Obrázky ze sdn.cz se bez parametru velikosti nezobrazí."""
    if u.startswith("//"):
        u = "https:" + u
    if "sdn.cz" in u:
        u = u.split("?")[0] + IMG_PARAMS
    return u


def _first(d, *keys):
    for k in keys:
        v = d.get(k) if isinstance(d, dict) else None
        if v not in (None, "", [], {}):
            return v
    return None


def _find_images(obj, out, depth=0):
    if depth > 6 or len(out) >= 30:
        return
    if isinstance(obj, str):
        if re.match(r"^(https?:)?//[^\s]+", obj) and re.search(r"sdn\.cz|img|image|foto|photo", obj, re.I) \
                and not re.search(r"logo|avatar|icon", obj, re.I):
            url = "https:" + obj if obj.startswith("//") else obj
            if url not in out:
                out.append(url)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if re.search(r"logo|premise|seller|user|broker|agent|company", str(k), re.I):
                continue
            _find_images(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _find_images(v, out, depth + 1)


def _params_from(d):
    """Vrátí dict název -> text z různých možných tvarů parametrů."""
    params = {}
    for key in ("params", "items", "parameters", "attributes"):
        p = d.get(key) if isinstance(d, dict) else None
        if isinstance(p, list):
            for it in p:
                if isinstance(it, dict):
                    name = it.get("name") or it.get("label") or it.get("key")
                    val = it.get("value")
                    if isinstance(val, list):
                        val = ", ".join(str(_val(x)) for x in val)
                    elif isinstance(val, dict):
                        val = val.get("name") or val.get("value")
                    if name:
                        params[str(name)] = "" if val is None else str(val)
        elif isinstance(p, dict):
            for k, v in p.items():
                if isinstance(v, dict):
                    v = v.get("name") if v.get("name") is not None else v.get("value")
                params[str(k)] = "" if v is None else str(v)
    return params


def _seller(d):
    for key in ("premise", "premise_info", "company"):
        p = d.get(key)
        if isinstance(p, dict) and (p.get("name") or p.get("company_name") or p.get("id")):
            return False, p.get("name") or p.get("company_name") or ""
    for key in ("seller", "user", "broker", "contact"):
        s = d.get(key)
        if isinstance(s, dict):
            prem = s.get("premise") or (s.get("_embedded") or {}).get("premise")
            if isinstance(prem, dict) and prem:
                return False, prem.get("name") or ""
            if s.get("company_name") or s.get("company_id") or s.get("premise_id"):
                return False, s.get("company_name") or ""
            return True, s.get("user_name") or s.get("name") or ""
    if d.get("premise_id") or d.get("company_id"):
        return False, ""
    is_private = d.get("is_private") or d.get("private_seller")
    if is_private is not None:
        return bool(is_private), ""
    return False, ""  # nevíme → bereme jako RK (provize pak vyjde „nejasné“)


def _slug(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def parse_listing(sid: str, row: dict, detail: dict | None):
    d = detail or {}
    loc = row.get("locality") if isinstance(row.get("locality"), dict) else {}
    dloc = d.get("locality") if isinstance(d.get("locality"), dict) else {}
    loc = {**dloc, **loc}

    name = _first(row, "advert_name", "name") or _first(d, "advert_name", "name") or ""
    if isinstance(name, dict):
        name = name.get("value") or ""
    sub = row_sub(row) or row_sub(d)
    disp = DISPOSITIONS.get(sub)
    if not disp:
        m = re.search(r"(\d\+(?:kk|1))", name)
        disp = m.group(1) if m else None

    area = _num(_first(d, "usable_area", "floor_area")) or _num(_first(row, "usable_area"))
    if not area:
        m = re.search(r"(\d+)\s*m²", name)
        area = int(m.group(1)) if m else None

    rent = row_price(row) or row_price(d)

    lat = _first(loc, "gps_lat", "lat") or _first(row, "gps_lat")
    lon = _first(loc, "gps_lon", "lon") or _first(row, "gps_lon")

    parts = [loc.get("city"), loc.get("citypart"), loc.get("street")]
    locality = ", ".join(p for p in parts if isinstance(p, str) and p) or \
        " ".join(p for p in [loc.get("city_seo_name"), loc.get("citypart_seo_name")] if p) or ""

    params = _params_from(d)
    description = _first(d, "advert_description", "description", "text") or row.get("advert_description") or ""
    if isinstance(description, dict):
        description = description.get("value") or ""
    description = str(description).strip()

    images = []
    adv = d.get("advert_images")
    if isinstance(adv, list):
        for im in sorted((x for x in adv if isinstance(x, dict)), key=lambda x: x.get("order") or 0):
            if im.get("url"):
                images.append(im["url"])
    if not images:
        _find_images(row.get("advert_images") or row, images)
    images = [img_url(u) for u in images]

    is_private, seller_name = _seller(d)

    def has(key_part):
        for k, v in params.items():
            if key_part in k.lower():
                return v
        return None

    balcony_val = has("balk") or has("lodž") or has("lodz") or has("teras")
    if balcony_val is None and any(k in d for k in ("balcony", "loggia", "terrace")):
        balcony_val = "ne"
        for k in ("balcony", "loggia", "terrace"):
            if d.get(k) not in (None, 0, False, ""):
                balcony_val = "ano"
    balcony = None if balcony_val is None else str(balcony_val).lower() not in ("false", "ne", "0", "", "none")
    furnished = None
    f = d.get("furnished")
    if isinstance(f, dict) and f.get("value"):
        furnished = f.get("name")
    elif f is True:
        furnished = "Ano"
    elif has("vybaven"):
        furnished = has("vybaven")
    deposit = _num(d.get("refundable_deposit")) or None
    floor = has("podlaž") or (str(_num(row.get("floor_number"))) + ". patro" if _num(row.get("floor_number")) is not None else None)

    city = loc.get("city_seo_name") or "praha"
    part = "-".join(p for p in [city, loc.get("citypart_seo_name"), loc.get("street_seo_name")] if p)
    url = f"https://www.sreality.cz/detail/pronajem/byt/{disp or 'byt'}/{part or _slug(locality) or 'praha'}/{sid}"

    col = d.get("cost_of_living")
    fee_text = "\n".join(
        ([f"Poplatky (náklady na bydlení): {col}"] if isinstance(col, str) and col.strip() else [])
        + [f"{k}: {v}" for k, v in params.items()
         if any(x in k.lower() for x in ("cen", "popl", "nákl", "nakl", "energ", "provize", "pozn", "služ", "sluz"))]
        + [f"{k}: {d.get(k)}" for k in d if re.search(r"price_note|note|fee|charges|commission", k, re.I)
           and isinstance(d.get(k), (str, int))]
        + [description]
    )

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
        "floor": floor,
        "images": images[:15],
        "description": description,
        "params": params,
        "_is_private": is_private,
        "seller_type": "soukromník" if is_private else "RK",
        "seller_name": seller_name,
        "_texts": [t for t in [
            f"Poplatky: {col}" if isinstance(col, str) and col.strip() else None,
            f"Poznámka k ceně: {d.get('price_note')}" if isinstance(d.get("price_note"), str) and d.get("price_note").strip() else None,
            description] if t],
        "_structured": {"deposit": deposit, "old_rent": _num(d.get("price_summary_old_czk") or d.get("price_summary_old")), "commission": d.get("commission"),
                        "tenant_not_pay_commission": d.get("tenant_not_pay_commission")},
    }
