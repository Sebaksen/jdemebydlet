"""JDEMEBYDLET.CZ – hlavní skript. Spouští ho GitHub Actions každých ~15 minut."""
import os
import sys
import time
import hashlib
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

import requests

sys.path.insert(0, os.path.dirname(__file__))
import sreality  # noqa: E402
from parsing import parse_fees, parse_commission, parse_deposit  # noqa: E402

PARSER_VERSION = 3   # při změně pravidel zvýšit → starší záznamy se postupně přepočítají

SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
MAX_TOTAL = int(os.environ.get("MAX_TOTAL") or 31000)
MIN_AREA = int(os.environ.get("MIN_AREA") or 60)   # menší byty vůbec neukládáme
DASHBOARD_URL = (os.environ.get("DASHBOARD_URL") or "").rstrip("/")
NOTIFY_UNKNOWN_FEES = (os.environ.get("NOTIFY_UNKNOWN_FEES") or "1") == "1"
MAX_DETAILS_PER_RUN = 200   # ať první běh netrvá věčnost; zbytek dožene další běh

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


def existing_ids():
    ids, offset = set(), 0
    while True:
        rows = sb("GET", f"listings?select=id&source=eq.sreality&limit=1000&offset={offset}")
        ids.update(r["id"] for r in rows)
        if len(rows) < 1000:
            return ids
        offset += 1000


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
            print(f"  WhatsApp → …{phone[-3:]}: HTTP {r.status_code}")
        except Exception as e:
            print(f"  ! WhatsApp chyba: {e}")
        time.sleep(3)


def message_for(l):
    icon = {"bez": "🟢 bez provize", "s provizí": "🔴 s provizí", "nejasné": "🟡 provize nejasná"}[l["commission"]]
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


def build_listing(sid, basic, detail):
    l = sreality.parse_listing(sid, basic, detail)
    if l.get("area_m2") and l["area_m2"] < MIN_AREA:
        return None
    fee_text = l.pop("_fee_text")
    is_private = l.pop("_is_private")
    commission_raw = l.pop("_commission_raw", None)
    tenant_no_comm = l.pop("_tenant_no_commission", False)
    l["fees"], l["fees_status"], l["fees_note"] = parse_fees(fee_text, l["rent"])
    l["commission"], l["commission_amount"], l["commission_note"] = parse_commission(
        fee_text, is_private, l["rent"])
    if tenant_no_comm:
        l["commission"], l["commission_amount"], l["commission_note"] = "bez", None, "dle Sreality nájemník provizi neplatí"
    elif isinstance(commission_raw, (int, float)) and commission_raw > 0 and l["commission"] != "bez":
        l["commission"] = "s provizí"
        l["commission_amount"] = int(commission_raw)
        l["commission_note"] = f"provize dle Sreality: {int(commission_raw)} Kč"
    if not l.get("deposit"):
        l["deposit"] = parse_deposit(fee_text, l["rent"])   # popis + poznámka k ceně
    l["fingerprint"] = fingerprint(l)
    l["parser_version"] = PARSER_VERSION
    return l


def main():
    t0 = time.time()
    basics, complete = sreality.fetch_list(MAX_TOTAL, MIN_AREA)
    print(f"Načteno {len(basics)} inzerátů z výpisu (kompletní: {complete})")
    if not basics:
        print("Žádné inzeráty – API asi změnilo formát nebo blokuje. Končím.")
        sys.exit(1)

    known = existing_ids()
    all_new = [sid for sid in basics if f"sreality:{sid}" not in known]
    # první běhy (plnění databáze) jsou tiché – jinak by přišly stovky zpráv
    first_run = len(known) == 0 or len(all_new) > 40
    now = datetime.now(timezone.utc).isoformat()

    # 1) už známé inzeráty – jen obnovit cenu a čas „naposledy viděn“
    seen_rows = []
    for sid, b in basics.items():
        lid = f"sreality:{sid}"
        if lid in known:
            price = sreality.row_price(b)
            if not price:
                continue
            seen_rows.append({"id": lid, "source": "sreality", "source_id": sid,
                              "last_seen": now, "active": True, "rent": int(price)})
    if seen_rows:
        upsert(seen_rows)

    # 2) nové inzeráty – otevřít detail a vytáhnout poplatky + provizi
    new_ids = all_new[:MAX_DETAILS_PER_RUN]
    print(f"Nových inzerátů: {len(new_ids)}")
    new_rows, to_notify = [], []
    for sid in new_ids:
        detail = sreality.fetch_detail(sid)
        l = build_listing(sid, basics[sid], detail)
        if l is None:
            continue
        l["first_seen"] = now
        l["last_seen"] = now
        l["active"] = True
        total = (l["rent"] or 0) + (l["fees"] or 0)
        fits = total <= MAX_TOTAL and (l["fees_status"] != "neuvedeno" or NOTIFY_UNKNOWN_FEES)
        l["notified"] = first_run or not fits or not detail
        if fits and not first_run and detail:
            to_notify.append(l)
        new_rows.append(l)
        print(f"  + {sid} {l['disposition']} {l['area_m2']} m² nájem {l['rent']} "
              f"poplatky {l['fees']} ({l['fees_status']}) kauce {l['deposit']} provize: {l['commission']}")
    if new_rows:
        upsert(new_rows)

    # 2b) starší záznamy zpracované dřívější verzí pravidel → přepočítat (stav, hlasy a poznámky zůstanou)
    budget = MAX_DETAILS_PER_RUN - len(new_ids)
    if budget > 0:
        old = sb("GET", f"listings?select=id,source_id&source=eq.sreality&active=eq.true"
                        f"&parser_version=lt.{PARSER_VERSION}&limit={budget}")
        redo = []
        for r in old:
            sid = r["source_id"]
            if sid not in basics:
                continue
            l = build_listing(sid, basics[sid], sreality.fetch_detail(sid))
            if l:
                redo.append(l)
        if redo:
            upsert(redo)
            print(f"Přepočítáno starších záznamů: {len(redo)}")

    # 3) staré inzeráty, které už ze Sreality zmizely
    if complete:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        sb("PATCH", f"listings?source=eq.sreality&active=eq.true&last_seen=lt.{quote(cutoff)}",
           json={"active": False}, headers={"Prefer": "return=minimal"})

    # 4) WhatsApp
    if first_run:
        print("Plním databázi (zbývá dohnat dalšími běhy) – WhatsApp zatím neposílám.")
    elif to_notify and RECIPIENTS:
        if len(to_notify) > 6:
            link = DASHBOARD_URL or "dashboard"
            send_whatsapp(f"🏠 {len(to_notify)} nových bytů do {fmt(MAX_TOTAL)} Kč – mrkni: {link}")
        else:
            for l in to_notify:
                send_whatsapp(message_for(l))
        ids = ",".join(f'"{l["id"]}"' for l in to_notify)
        sb("PATCH", f"listings?id=in.({quote(ids)})", json={"notified": True},
           headers={"Prefer": "return=minimal"})

    print(f"Hotovo za {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
