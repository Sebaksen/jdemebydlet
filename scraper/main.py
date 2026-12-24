"""JDEMEBYDLET.CZ – hlavní skript. Spouští ho GitHub Actions každých ~15 minut."""
import os
import sys
import time
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

import requests

sys.path.insert(0, os.path.dirname(__file__))
import math  # noqa: E402
import sreality  # noqa: E402
import bezrealitky  # noqa: E402
import ulovdomov  # noqa: E402
import idnes  # noqa: E402
import realitymix  # noqa: E402
import reality  # noqa: E402
from extract import extract, read_rent, MIN_RENT  # noqa: E402

SOURCES = [sreality, bezrealitky, ulovdomov, idnes, realitymix, reality]   # další portály se přidávají sem
HOURLY = [reality]   # odmítá část dotazů (HTTP 429) → jen jednou za hodinu a bez rychlé kontroly

PARSER_VERSION = 9   # při změně pravidel zvýšit → starší záznamy se postupně přepočítají

SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
MAX_TOTAL = int(os.environ.get("MAX_TOTAL") or 31000)
MIN_AREA = int(os.environ.get("MIN_AREA") or 60)   # menší byty vůbec neukládáme
DASHBOARD_URL = (os.environ.get("DASHBOARD_URL") or "").rstrip("/")
NOTIFY_UNKNOWN_FEES = (os.environ.get("NOTIFY_UNKNOWN_FEES") or "1") == "1"
PHOTO_REFRESH = 15   # u kolika známých inzerátů na portál a běh se znovu načtou odkazy na fotky
MAX_URGENT_PHOTOS = 60   # nejvýš tolik bytů s vyměněnými fotkami najednou
NEWEST_EVERY = 300   # po kolika sekundách se kontrolují nejnovější inzeráty
NEWEST_CHECKS = 3    # kolikrát za jeden běh (běh se spouští po 15 minutách)
RECALC_PER_RUN = 70   # kolik starších záznamů na portál a běh se přepočítá po změně pravidel
MIN_DROP = 500       # menší změna ceny není sleva, ale drobný rozdíl
MAX_DROP = 0.4       # větší pokles než 40 % je skoro jistě chyba v zadání
MAX_DETAILS_PER_RUN = 120   # ať první běh netrvá věčnost; zbytek dožene další běh

RECIPIENTS = []
for n in ("1", "2"):
    phone, key = os.environ.get(f"CALLMEBOT_{n}_PHONE"), os.environ.get(f"CALLMEBOT_{n}_KEY")
    if phone and key:
        RECIPIENTS.append((phone.strip(), key.strip()))

REST = f"{SUPABASE_URL}/rest/v1"
HDR = {"apikey": SUPABASE_KEY, "Content-Type": "application/json"}
if SUPABASE_KEY.startswith("eyJ"):  # starší typ klíče (JWT)
    HDR["Authorization"] = f"Bearer {SUPABASE_KEY}"


def sb(method, path, **kw):
    r = requests.request(method, f"{REST}/{path}", headers={**HDR, **kw.pop("headers", {})}, timeout=60, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase {method} {path}: {r.status_code} {r.text[:300]}")
    return r.json() if r.text else None


def existing_rows(source):
    """Uložené byty portálu: id → {rent, portal_rent, rent_note}. portal_rent je vyplněný jen tam,
    kde portál uvádí jiný nájem než text inzerátu a platí ten z textu."""
    out, offset = {}, 0
    while True:
        rows = sb("GET", "listings?select=id,rent,portal_rent:params->>portal_rent,rent_note:params->>rent_note"
                         f"&source=eq.{source}&order=id&limit=1000&offset={offset}")
        out.update((r["id"], r) for r in rows)
        if len(rows) < 1000:
            return out
        offset += 1000


def seen_rent(old, price):
    """Nájem známého inzerátu podle nové ceny z výpisu → (nájem, změnila se cena?).
    Opravený nájem se nesmí přepsat zpátky chybnou cenou z portálu."""
    was = int(old["portal_rent"]) if old.get("portal_rent") else old.get("rent")
    if was == price:
        return old.get("rent"), False
    return (old.get("rent") if price < MIN_RENT else price), True


def portal_price(old):
    """Poslední cena, kterou uváděl sám portál. None, když cenu neuváděl a nájem máme jen z textu."""
    if old.get("portal_rent"):
        return int(old["portal_rent"])
    note = old.get("rent_note") or ""
    if note and not note.startswith(("zlevněno na portálu", "stejnou cenu má")):
        return None
    return old.get("rent")


def log_price(row, was, price, now):
    """Zapíše do params změnu ceny na portálu → nové params.

    prices = ceny portálu, jak šly za sebou; before = co jsme o bytu věděli, než začal zlevňovat.
    Klíč drop (sleva pro web) se maže, znovu ho určí až check_drop() podle čerstvě načteného inzerátu.
    """
    params = dict(row.get("params") or {})
    params.pop("drop", None)
    if not was or was < MIN_RENT or price < MIN_RENT:   # nesmyslná nebo neznámá cena není s čím srovnat
        params.pop("prices", None)
        params.pop("before", None)
        return params
    prices = params.get("prices") or []
    if not prices or prices[-1][1] != was:
        prices = [[None, was]]
    falling = len(prices) > 1 and prices[-1][1] < prices[-2][1]
    if not (falling and price < was and params.get("before")):
        params["before"] = {k: row.get(k) for k in ("rent", "fees", "fees_status")}
    params["prices"] = (prices + [[now, price]])[-20:]
    return params


def check_drop(params, l):
    """Skutečná sleva → {from, by, at}, jinak None.

    Počítá se jen z cen, které uváděl portál, takže oprava našeho čtení slevu nevyrobí. Sleva to není ani tehdy,
    když se nájem reálně nezměnil, když se o stejnou částku zvedly poplatky, nebo když se cena jen vrátila po zdražení.
    """
    prices, before = [p for _, p in params["prices"]], params["before"]
    i = len(prices) - 1
    while i and prices[i - 1] > prices[i]:
        i -= 1
    start = min(prices[:i + 1])
    if not before.get("rent") or not l.get("rent"):
        return None
    if l["fees_status"] == "neuvedeno" and before.get("fees_status") != "neuvedeno":
        return None   # poplatky z inzerátu zmizely, možná jen přestaly být v ceně
    by = min(start - prices[-1], before["rent"] - l["rent"]) - max(0, (l.get("fees") or 0) - (before.get("fees") or 0))
    if not MIN_DROP <= by <= start * MAX_DROP:
        return None
    return {"from": before["rent"], "by": by, "at": params["prices"][-1][0]}


def rows_by_id(ids, cols):
    out = {}
    for i in range(0, len(ids), 80):
        part = ",".join(f'"{x}"' for x in ids[i:i + 80])
        out.update((r["id"], r) for r in sb("GET", f"listings?select=id,{cols}&id=in.({quote(part)})"))
    return out


def active_rows():
    """Aktivní byty všech portálů – pro hledání duplicit."""
    out, offset = [], 0
    while True:
        rows = sb("GET", "listings?select=id,source,disposition,area_m2,rent,lat,lon,locality,dup_of"
                         f"&active=eq.true&limit=1000&offset={offset}")
        out += rows
        if len(rows) < 1000:
            return out
        offset += 1000


def _dist_m(a, b):
    if not (a.get("lat") and a.get("lon") and b.get("lat") and b.get("lon")):
        return None
    dx = (a["lon"] - b["lon"]) * 111320 * math.cos(math.radians(a["lat"]))
    dy = (a["lat"] - b["lat"]) * 110540
    return math.hypot(dx, dy)


def _rank(l):
    """Pořadí portálu v SOURCES – hlavní karta je z toho, který je dřív (Sreality > Bezrealitky > …)."""
    return next((i for i, s in enumerate(SOURCES) if s.NAME == l["source"]), 99)


def same_flat(o, l):
    """Stejná dispozice, plocha ±3 m², nájem ±1 500 Kč, do 300 m."""
    if o.get("disposition") != l.get("disposition"):
        return False
    if not (o.get("area_m2") and l.get("area_m2") and abs(float(o["area_m2"]) - float(l["area_m2"])) <= 3):
        return False
    if not (o.get("rent") and l.get("rent") and abs(o["rent"] - l["rent"]) <= 1500):
        return False
    d = _dist_m(o, l)
    if d is not None:
        return d <= 300
    # bez souřadnic (Realitymix): přísnější shoda – stejná ulice, plocha ±2 m², nájem ±500 Kč
    return bool(_street(o) and _street(o) == _street(l) and abs(float(o["area_m2"]) - float(l["area_m2"])) <= 2
                and abs(o["rent"] - l["rent"]) <= 500)


def find_duplicate(l, pool):
    """Stejný byt na portálu, který je v SOURCES dřív → id hlavní karty."""
    for o in pool:
        if not o.get("dup_of") and _rank(o) < _rank(l) and same_flat(o, l):
            return o["id"]
    return None


def adopt_duplicates(l, pool):
    """Byt se nejdřív objevil na portálu, který je v SOURCES později → schovat tu kartu pod novou hlavní.

    Karty, u kterých už je hlas nebo poznámka, nechává být, ať se neztratí. Vrací True, když nějakou schoval.
    """
    adopted = False
    for o in pool:
        if o.get("dup_of") or _rank(o) <= _rank(l) or not same_flat(o, l):
            continue
        oid = quote(o["id"])
        if sb("GET", f"reactions?select=listing_id&listing_id=eq.{oid}&limit=1"):
            continue
        for column in ("id", "dup_of"):
            sb("PATCH", f"listings?{column}=eq.{oid}", json={"dup_of": l["id"]}, headers={"Prefer": "return=minimal"})
        for x in pool:
            if x["id"] == o["id"] or x.get("dup_of") == o["id"]:
                x["dup_of"] = l["id"]
        adopted = True
        print(f"  = {o['id']} je stejný byt jako {l['id']}")
    return adopted


def _street(x):
    import unicodedata
    s = (x.get("locality") or "").split(",")[0]
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().strip()
    return s if s and not s.startswith("praha") else ""


def upsert(rows):
    for i in range(0, len(rows), 500):
        sb("POST", "listings?on_conflict=id", json=rows[i:i + 500],
           headers={"Prefer": "resolution=merge-duplicates,return=minimal"})


def fingerprint(l):
    lat = round(l["lat"], 4) if l.get("lat") else ""
    lon = round(l["lon"], 4) if l.get("lon") else ""
    raw = f"{l.get('disposition')}|{l.get('area_m2')}|{lat}|{lon}"
    return hashlib.md5(raw.encode()).hexdigest()[:16]


def fmt(n):
    return f"{n:,}".replace(",", " ") if isinstance(n, int) else "?"


def send_whatsapp(text):
    for phone, key in RECIPIENTS:
        try:
            r = requests.get(
                f"https://api.callmebot.com/whatsapp.php?phone={quote(phone)}&text={quote(text)}&apikey={quote(key)}",
                timeout=30,
            )
            body = re.sub(r"<[^>]+>", " ", r.text)
            print(f"  WhatsApp → …{phone[-3:]}: HTTP {r.status_code} {' '.join(body.split())[:160]}")
        except Exception as e:
            print(f"  ! WhatsApp chyba: {e}")
        time.sleep(3)


def message_for(l):
    icon = {"bez": "🟢 bez provize", "s provizí": "🔴 s provizí", "nejasné": "🟡 provize nejasná"}[l["commission"]]
    if l["commission"] == "s provizí" and l.get("commission_amount"):
        icon = f"🔴 provize {fmt(l['commission_amount'])} Kč"
    fees = {
        "znamé": f"+ {fmt(l['fees'])} poplatky",
        "částečně": f"+ {fmt(l['fees'])} poplatky (+ něco dle spotřeby)",
        "v ceně": "vč. poplatků",
        "neuvedeno": "⚠️ poplatky neuvedeny",
    }[l["fees_status"]]
    total = (l["rent"] or 0) + (l["fees"] or 0)
    link = f"{DASHBOARD_URL}/#l={quote(l['id'])}" if DASHBOARD_URL else l["url"]
    return (f"🏠 {l.get('disposition') or ''} {l.get('area_m2') or '?'} m² · {l.get('locality')}\n"
            f"💰 {fmt(total)} Kč celkem ({fmt(l['rent'])} {fees})\n"
            f"🔐 kauce {fmt(l.get('deposit')) + ' Kč' if l.get('deposit') else 'neuvedena'}\n"
            f"{icon}\n{link}")


# skutečný pronájem pokoje / spolubydlení (ne „byt vhodný i pro spolubydlení“)
ROOMMATE_TITLE_RE = re.compile(r"spolubydl|pokoj[ue]?\b|\broommate|co-?living|flatshar", re.I)
ROOMMATE_DESC_RE = re.compile(
    r"pronaj\w*\s+(\d\s+)?(\w+\s+)?pokoj\w*\s+se\s+sdílen|pronájem\s+(\d\s+)?(\w+\s+)?pokoj[eů]\b|co-?living|flat-?sharing|"
    r"hled[áa]m[e]?\s+(nov\w+\s+)?spolubydl|do\s+spolubydlení\s+hled|volný\s+pokoj|privátní\s+část|sdílen\w+\s+(kuchyň|koupeln|prostor)",
    re.I)


def is_roommate(l, detail):
    """Spolubydlení / pronájem pokoje – nechceme. Byty „vhodné i pro spolubydlení“ necháváme."""
    if isinstance(detail, dict) and (detail.get("roommate") is True or detail.get("offerType") == "coliving"):
        return True
    title = (l.get("title") or "").lower()
    if "bytu" not in title and ROOMMATE_TITLE_RE.search(title):
        return True
    return bool(ROOMMATE_DESC_RE.search((l.get("description") or "")[:400]))


def build_listing(src, sid, basic, detail, pool=(), saved=None):
    """saved = dosavadní params známého inzerátu, ať se při novém načtení neztratí historie ceny."""
    saved = saved or {}
    l = src.parse_listing(sid, basic, detail)
    if l.get("area_m2") and l["area_m2"] < MIN_AREA:
        return None
    if is_roommate(l, detail):
        print(f"  - {sid} přeskočeno: spolubydlení / pokoj")
        return None
    l.pop("_fee_text", None)
    l.pop("_commission_raw", None)
    l.pop("_tenant_no_commission", None)
    texts = l.pop("_texts")
    structured = l.pop("_structured")
    is_private = l.pop("_is_private")
    portal = l["rent"]
    l["rent"], note = read_rent(
        texts, portal, [structured.get("old_rent"), *(p for _, p in (saved.get("prices") or [])[:-1])], structured.get("fees"))
    # stejný byt na důležitějším portálu má cenu shodnou s tímhle portálem → text je nejspíš zastaralý (sleva)
    if note and portal and portal >= MIN_RENT and l["rent"] != portal and any(
            _rank(o) < _rank(l) and o.get("rent") and abs(o["rent"] - portal) <= portal * 0.01
            and same_flat(o, {**l, "rent": portal}) for o in pool):
        l["rent"], note = portal, f"stejnou cenu má i další portál, v textu zůstala jiná: {note}"
    l["params"] = dict(l.get("params") or {})
    if note:   # nájem z portálu nesedí → uložit, co portál uvádí a z jaké věty je správná částka
        l["params"]["rent_note"] = note
        if l["rent"] != portal:
            l["params"]["portal_rent"] = portal
        print(f"  ~ {src.NAME}:{sid} nájem podle portálu {portal}, podle textu {l['rent']}: {note[:90]}")
    l.update(extract(texts, l["rent"], structured, is_private))
    if saved.get("prices"):
        l["params"].update(prices=saved["prices"], before=saved["before"])
        # jednou určená sleva se při přepočtu pravidel už nemění
        l["params"]["drop"] = saved["drop"] if "drop" in saved else check_drop(saved, l)
        if l["params"]["drop"] and "drop" not in saved:
            print(f"  ↓ {src.NAME}:{sid} zlevněno o {l['params']['drop']['by']} Kč, nájem {l['rent']}")
    l["fingerprint"] = fingerprint(l)
    # detail se nenačetl → verze 0, ať se příště zkusí znovu
    l["parser_version"] = PARSER_VERSION if detail else 0
    return l


def liked_ids():
    """Byty, kterým někdo z nás dal 👍 – u nich na fotkách záleží nejvíc."""
    out, offset = set(), 0
    while True:   # Supabase vrací nejvýš 1 000 řádků na dotaz
        rows = sb("GET", f"reactions?select=listing_id&vote=eq.1&order=listing_id,user_email&limit=1000&offset={offset}")
        out.update(r["listing_id"] for r in rows)
        if len(rows) < 1000:
            return out
        offset += 1000


def photo_gone(url):
    """True, jen když server jasně řekne, že fotka neexistuje (výpadek sítě se nepočítá)."""
    try:
        return requests.head("https:" + url if url.startswith("//") else url, timeout=10).status_code in (404, 410)
    except Exception:
        return False


def refresh_photos(src, basics, known, liked):
    """Inzerenti fotky nahrávají znovu a staré odkazy přestanou platit → obnovit je.

    Přednost mají byty, kde je výměna vidět už z výpisu, a olajkované s nefunkční fotkou.
    K tomu každý běh zkontroluje další kousek seznamu, ať se časem dostane na všechny.
    """
    name = src.NAME
    if name == "reality":   # Reality.cz už tak odmítá část dotazů (HTTP 429), nepřidávat další
        return
    ids = sorted(sid for sid in basics if f"{name}:{sid}" in known)
    if not ids:
        return
    old, offset = {}, 0
    while True:
        page = sb("GET", f"listings?select=source_id,images,dup_of&source=eq.{name}&active=eq.true"
                         f"&order=id&limit=1000&offset={offset}")
        old.update((r["source_id"], r) for r in page)
        if len(page) < 1000:
            break
        offset += 1000
    images = {sid: old[sid].get("images") or [] for sid in ids if sid in old}

    replaced = getattr(src, "photos_replaced", lambda basic, imgs: False)
    urgent = [sid for sid in images if replaced(basics[sid], images[sid])]
    urgent += [sid for sid in images if sid not in urgent and images[sid]
               and (f"{name}:{sid}" in liked or old[sid].get("dup_of") in liked)
               and photo_gone(images[sid][0])]
    count = min(PHOTO_REFRESH, len(ids))
    start = int(time.time() // 900) * count % len(ids)   # každý běh další kousek seznamu
    batch = list(dict.fromkeys(urgent[:MAX_URGENT_PHOTOS] + (ids + ids)[start:start + count]))

    rows = []
    for sid in batch:
        if sid not in images:
            continue
        detail = src.fetch_detail(sid, basics[sid])
        if not detail:
            continue
        new = src.parse_listing(sid, basics[sid], detail).get("images") or []
        # jediná fotka bývá jen náhled z výpisu → nepřepisovat jí plnou galerii
        if new and new != images[sid] and (len(new) > 1 or len(images[sid]) <= 1):
            rows.append({"id": f"{name}:{sid}", "source": name, "source_id": sid, "images": new})
    if rows:
        upsert(rows)
    print(f"[{name}] fotky: vyměněné {len(urgent)}, zkontrolováno {len(batch)}, změněno {len(rows)} "
          + " ".join(r["source_id"] for r in rows))


def recalc(src, basics, pool, first=(), limit=1000, stale=True, fixed=False):
    """Znovu načte a přepočítá inzeráty `first` a (když stale) záznamy ze starší verze pravidel.
    fixed: i ty, kde nájem opravil text (ruční přepočet je ověří znovu)."""
    name = src.NAME
    old = [] if not stale else sb(
        "GET", f"listings?select=source_id&source=eq.{name}&active=eq.true"
               + (f"&or=(parser_version.lt.{PARSER_VERSION},params->>portal_rent.not.is.null)" if fixed
                  else f"&parser_version=lt.{PARSER_VERSION}") + "&order=rent.asc.nullsfirst&limit=1000")
    todo = [sid for sid in dict.fromkeys([*first, *(r["source_id"] for r in old)]) if sid in basics][:limit]
    saved = rows_by_id([f"{name}:{sid}" for sid in todo], "params")
    changed = set(first)
    done, redo = 0, []
    for i, sid in enumerate(todo, 1):
        detail = src.fetch_detail(sid, basics[sid])
        l = build_listing(src, sid, basics[sid], detail, pool,
                          (saved.get(f"{name}:{sid}") or {}).get("params")) if detail else None   # nenačtený detail nesmí smazat, co už víme
        if l:
            l["dup_of"] = find_duplicate(l, pool)
            for o in pool:   # další portály v tomhle běhu už srovnávat s novou cenou
                if o["id"] == l["id"]:
                    o.update(rent=l["rent"], dup_of=l["dup_of"])
            if sid in changed and not l["dup_of"]:
                adopt_duplicates(l, pool)   # stejný byt jinde zlevnil dřív a mezitím dostal vlastní kartu
            redo.append(l)
        if redo and (len(redo) == 25 or i == len(todo)):   # ukládat průběžně
            upsert(redo)
            done += len(redo)
            redo = []
    if todo:
        print(f"[{name}] přepočítáno starších záznamů: {done} z {len(todo)}")


def recalc_all():
    """Jednorázový přepočet všeho: portály jedou vedle sebe, každý se svými pauzami mezi požadavky."""
    pool = active_rows()

    def one(src):
        try:
            recalc(src, src.fetch_list(MAX_TOTAL, MIN_AREA)[0], pool, fixed=True)
        except Exception as e:
            print(f"!! [{src.NAME}] přepočet selhal: {e!r}")
            return 1
        return 0

    with ThreadPoolExecutor(len(SOURCES)) as ex:
        if sum(ex.map(one, SOURCES)):
            sys.exit(1)


def run_source(src, pool, liked=frozenset(), newest=False):
    """Zpracuje jeden portál. Vrací seznam bytů k odeslání na WhatsApp.

    newest=True: rychlá kontrola – jen nejnovější inzeráty, bez obnovy fotek, přepočtu starších záznamů a označování zmizelých.
    """
    name = src.NAME
    now = datetime.now(timezone.utc).isoformat()   # web z něj ukazuje „naposledy zkontrolováno“
    if newest:
        basics, complete = src.fetch_list(MAX_TOTAL, MIN_AREA, newest=True)
    else:
        basics, complete = src.fetch_list(MAX_TOTAL, MIN_AREA)
    print(f"[{name}] načteno {len(basics)} inzerátů z výpisu ({'rychlá kontrola' if newest else f'kompletní: {complete}'})")
    if not basics:
        print(f"[{name}] žádné inzeráty – portál asi změnil formát nebo blokuje")
        return []

    known = existing_rows(name)
    all_new = [sid for sid in basics if f"{name}:{sid}" not in known]
    # první běhy (plnění databáze) jsou tiché – jinak by přišly stovky zpráv
    first_run = len(known) == 0 or len(all_new) > 40

    # 1) už známé inzeráty – jen obnovit cenu a čas „naposledy viděn“
    seen_rows, changed, moves = [], [], {}
    for sid, b in basics.items():
        lid = f"{name}:{sid}"
        price = src.row_price(b)
        if lid in known:
            # bez ceny ve výpisu (cena na vyžádání) zůstává poslední známý nájem
            rent, moved = seen_rent(known[lid], int(price)) if price else (known[lid].get("rent"), False)
            if moved:
                changed.append(sid)
                moves[lid] = (portal_price(known[lid]), int(price), rent)
            seen_rows.append({"id": lid, "source": name, "source_id": sid,
                              "last_seen": now, "active": True, "rent": rent})
    if moves:   # verze 0 = když se inzerát teď nepodaří načíst, zkusí to další běh
        old = rows_by_id(list(moves), "source_id,rent,fees,fees_status,params")
        upsert([{"id": lid, "source": name, "source_id": o["source_id"], "rent": moves[lid][2], "parser_version": 0,
                 "params": log_price(o, moves[lid][0], moves[lid][1], now)} for lid, o in old.items()])
    if seen_rows:
        upsert(seen_rows)

    # 2) nové inzeráty – otevřít detail a vytáhnout poplatky, kauci a provizi
    new_ids = all_new[:MAX_DETAILS_PER_RUN]
    print(f"[{name}] nových inzerátů: {len(new_ids)}")
    new_rows, to_notify = [], []
    for sid in new_ids:
        detail = src.fetch_detail(sid, basics[sid])
        l = build_listing(src, sid, basics[sid], detail, pool)
        if l is None:
            continue
        l["first_seen"] = now
        l["last_seen"] = now
        l["active"] = True
        l["dup_of"] = find_duplicate(l, pool)
        pool.append(l)
        total = (l["rent"] or 0) + (l["fees"] or 0)
        fits = bool(l["rent"]) and total <= MAX_TOTAL and (l["fees_status"] != "neuvedeno" or NOTIFY_UNKNOWN_FEES)
        l["notified"] = first_run or not fits or not detail or bool(l["dup_of"])
        if not l["notified"]:
            to_notify.append(l)
        new_rows.append(l)
        print(f"  + {sid} {l['disposition']} {l['area_m2']} m² nájem {l['rent']} poplatky {l['fees']} "
              f"({l['fees_status']}) kauce {l['deposit']} provize: {l['commission']}"
              + (f" | duplicita {l['dup_of']}" if l["dup_of"] else ""))
    if new_rows:
        upsert(new_rows)
        for l in new_rows:
            if not l["dup_of"] and adopt_duplicates(l, pool):
                to_notify = [x for x in to_notify if x is not l]   # o tomhle bytu už zpráva šla

    # 2b) změněná cena → načíst znovu; starší záznamy z dřívější verze pravidel → přepočítat
    #     (stav, hlasy a poznámky zůstanou). Podezřele levné byty mají přednost.
    #     Rychlá kontrola načte znovu jen ty se změněnou cenou.
    budget = min(RECALC_PER_RUN, MAX_DETAILS_PER_RUN - len(new_ids))
    if budget > 0:
        recalc(src, basics, pool, changed, budget, stale=not newest)
    if newest:
        return to_notify

    # 2c) obnovit odkazy na fotky (chyba tady nesmí zastavit zbytek)
    try:
        refresh_photos(src, basics, known, liked)
    except Exception as e:
        print(f"  ! [{name}] obnova fotek selhala: {e!r}")

    # 3) inzeráty, které z portálu zmizely
    if complete:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        sb("PATCH", f"listings?source=eq.{name}&active=eq.true&last_seen=lt.{quote(cutoff)}",
           json={"active": False}, headers={"Prefer": "return=minimal"})

    if first_run:
        print(f"[{name}] plním databázi – WhatsApp za tento portál zatím neposílám")
    return to_notify


def notify(rows):
    if not rows or not RECIPIENTS:
        return
    if len(rows) > 6:
        send_whatsapp(f"🏠 {len(rows)} nových bytů do {fmt(MAX_TOTAL)} Kč – mrkni: {DASHBOARD_URL or 'dashboard'}")
    else:
        for l in rows:
            send_whatsapp(message_for(l))
    ids = ",".join(f'"{l["id"]}"' for l in rows)
    sb("PATCH", f"listings?id=in.({quote(ids)})", json={"notified": True},
       headers={"Prefer": "return=minimal"})


def main():
    """Každých 5 minut rychle zkontroluje nejnovější inzeráty, mezi tím projde celé portály jeden po druhém."""
    t0 = time.time()
    pool = active_rows()
    try:
        liked = liked_ids()
    except Exception as e:
        print(f"! hlasy se nenačetly: {e!r}")
        liked = set()

    def run(sources, newest=False):
        """Vrací, kolik portálů selhalo."""
        found, failed = [], 0
        for src in sources:
            try:
                found += run_source(src, pool, liked, newest)
            except Exception as e:   # jeden rozbitý portál nesmí shodit ostatní
                failed += 1
                print(f"!! [{src.NAME}] selhal: {e!r}")
        notify(found)
        return failed

    first_quarter = datetime.now(timezone.utc).minute < 15
    full = [s for s in SOURCES if s not in HOURLY or first_quarter]
    todo, checks, failures = list(full), 0, 0
    while todo or checks < NEWEST_CHECKS:
        wait = checks * NEWEST_EVERY - (time.time() - t0)
        if checks < NEWEST_CHECKS and wait <= 0:
            checks += 1
            print(f"--- rychlá kontrola {checks}/{NEWEST_CHECKS} ({time.time() - t0:.0f} s)")
            run([s for s in SOURCES if s not in HOURLY], newest=True)
        elif todo:
            failures += run([todo.pop(0)])
        else:
            time.sleep(wait)

    print(f"Hotovo za {time.time() - t0:.0f} s")
    if failures == len(full):
        sys.exit(1)


if __name__ == "__main__":
    recalc_all() if os.environ.get("RECALC_ALL") == "true" else main()
