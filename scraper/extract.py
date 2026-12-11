"""Přesné čtení poplatků, kauce a provize z inzerátu.

Postup (od nejspolehlivějšího):
1. strukturovaná pole portálu (kauce, provize, „nájemník provizi neplatí“, náklady na bydlení),
2. text inzerátu rozdělený na řádky/věty: každá částka se přiřadí ke klíčovému slovu, které jí
   v téže větě nejblíž předchází („Kauce ve výši: 35 000 Kč“, „Měsíční poplatky … 5 500 Kč“),
3. když nic jistého nenajde, vrátí None („neuvedeno“) – radši nic než odhad.

U každého údaje se ukládá věta v původním znění, ze které pochází, aby šel ověřit.
"""
import re
import unicodedata

PEOPLE = 2   # kolik nás bude bydlet – pro poplatky „na osobu“


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower().replace(" ", " ").replace(" ", " ")


# ---------- slovní částky („třiceti tisíc“ → 30000 kc) ----------
_TENS = {"deset": 10, "dvacet": 20, "tricet": 30, "ctyricet": 40, "padesat": 50, "sedesat": 60,
         "sedmdesat": 70, "osmdesat": 80, "devadesat": 90}
_UNITS = {"jedn": 1, "dv": 2, "tr": 3, "ctyr": 4, "pet": 5, "sest": 6, "sedm": 7, "osm": 8, "devet": 9}
_TEENS = {"jedenact": 11, "dvanact": 12, "trinact": 13, "ctrnact": 14, "patnact": 15, "sestnact": 16,
          "sedmnact": 17, "osmnact": 18, "devatenact": 19}
WORD_THOUSANDS_RE = re.compile(
    r"\b(?:(" + "|".join(_TENS) + r")(?:i|ti)?(?:\s+(?:a\s+)?(jedn\w*|dv\w*|tr\w*|ctyr\w*|pet\w*|sest\w*|sedm\w*|osm\w*|devet\w*))?"
    r"|(" + "|".join(_TEENS) + r")\w*|(pet|sest|sedm|osm|devet)\w*)\s+tisic\w*")


def _words_to_num(m):
    if m.group(1):
        v = _TENS[m.group(1)]
        if m.group(2):
            v += next((n for k, n in _UNITS.items() if m.group(2).startswith(k)), 0)
    elif m.group(3):
        v = _TEENS[m.group(3)]
    else:
        v = _UNITS.get(m.group(4)[:4], None) or _UNITS.get(m.group(4)[:3], 0)
    return f"{v * 1000} kc"


def nnorm(s):
    return WORD_THOUSANDS_RE.sub(_words_to_num, norm(s))


# ---------- rozdělení textu na věty (původní znění + normalizované) ----------
SPLIT_RE = re.compile(r"\n+|;|(?<=[^\d\s.])\.(?=\s|$)|(?<=\d)\.(?=\s+[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])|•|\s[–—]\s(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])")


ABBR_RE = re.compile(r"\b(popl|cca|vč|vc|resp|tzv|měs|mes|ul|tel|č|min|max|tj|apod)\.", re.I)


def clauses(text: str):
    out = []
    text = ABBR_RE.sub(r"\1 ", text or "")   # tečka za zkratkou není konec věty
    for part in SPLIT_RE.split(text):
        part = (part or "").strip(" \t-–—•*:")
        if len(part) >= 3:
            out.append((part, nnorm(part)))
    return out


# ---------- klíčová slova ----------
KW = [
    # (kategorie, regex) – pořadí nehraje roli, rozhoduje vzdálenost od částky
    ("deposit", r"\bkauc\w*|\bjistot\w*|\bjistin\w*|\bdepozit\w*|\bvratn\w* zaloh\w*"),
    ("commission", r"\bproviz\w*|\bodmen\w*|\bzprostredkov\w*|\bmakler\w*|\brezervacni poplat\w*|\bservisni poplat\w*|\bpoplatek (pro |za )?(rk|realitni)\b"),
    ("fees", r"\bpopl\w*|\bzaloh\w*|\bsluzb\w*|\bnaklad\w*|\benergi\w*|\brezi\w*"),
    ("fee_part", r"\belektr\w*|\bplyn\w*|\bvod\w*|\btepl\w*|\btopen\w*|\bsvj\b|\binternet\w*|\buklid\w*|\bodpad\w*|\bvytah\w*|\bosvetl\w*|\bspolecn\w* prostor\w*"),
    ("rent", r"\bnajem\b|\bnajemne\w*|\bnajm(?:u|y|em|um|ech|a)?\b|\bcena\b|\bcenu\b|\bcelkem\b"),
    ("ignore", r"\bfond oprav\w*|\bdan\w*|\bcena za m2|\bcena/m2|\bstrhn\w*"),
]
KW_RE = [(c, re.compile(r)) for c, r in KW]

AMOUNT_RE = re.compile(
    r"(?<![\d+])(\d{1,3}(?:[ .,']\d{3})+|\d+)(?:[,.]-{1,2}|,00)?\s*(kc|czk|korun|,-|tis\.?|tisic)?(?!\s*(?:m2|m²|m\b|%|let|rok|min|km|osob|np\b|\.\s*np|patr|podlaz|kw|mb|gb|x\b|×|krat|nasob|mesic|najm|najem))")
NUM = r"(\d+(?:[,.]5)?|jeden|jednoho|jednomu|jedne|jedno|jedna|dva|dve|dvou|dvema|tri|trech|trem|ctyri|ctyr|ctyrem|pul)"
MULT_RE = [
    re.compile(NUM + r"\s*(?:x|×|krat|nasob\w*)?\s*(?:-\s*)?(?:mesicni\w*\s*)?(?:najm\w*|najem\w*|mesic\w*|mes\b\.?)"),
    re.compile(r"(jednomesicni|dvoumesicni|trimesicni|pulmesicni|dvojnasob\w*|trojnasob\w*)"),
]
ONE_RENT_RE = re.compile(r"(ve vysi|vyse|odpovida|odpovidajici|=)\s*(jednoho\s*)?(mesicniho\s*)?(najm\w*|najem\w*)")
WORDNUM = {"jednomesicni": 1, "jednomu": 1, "jednoho": 1, "jeden": 1, "jedne": 1, "jedno": 1, "jedna": 1,
           "dvoumesicni": 2, "dvojnasob": 2, "dvema": 2, "dvou": 2, "dva": 2, "dve": 2,
           "trimesicni": 3, "trojnasob": 3, "trech": 3, "trem": 3, "tri": 3, "ctyrem": 4, "ctyri": 4, "ctyr": 4,
           "pul": 0.5, "pulmesicni": 0.5}

PER_PERSON_RE = re.compile(r"/\s*os\b|/\s*osob[ua]\b|\bna osobu\b|\bza osobu\b|\bna 1 osobu\b|\bkazdou osobu\b|\bosoba/")
INCLUDED_RE = re.compile(r"(vcetne|vc\.|v cene (je|jsou)|cena zahrnuje|i s)\s*(vsech\s*)?(poplatk|energi|sluzeb|zaloh|naklad)")
UNQUANT_RE = re.compile(r"\+\s*(poplatky|energie|elektrina|elektrinu|sluzby|zalohy|plyn|naklady|el\.)\b|dle (skutecne )?spotreby|podle spotreby|prepis (odbern\w* mist\w*|energi\w*|elektr\w*)|prevod energi\w*|vlastni smlouv\w*|prepis\w* na (najemce|najemnika|noveho|vas)|prevod\w* (smluv\w*|smlouv\w*|elektr\w*|energi\w*|plyn\w*)\b")

NO_COMMISSION_RE = re.compile(
    r"bez (rk |realitni (kancelare|kancelar) )?provize|bez provize|bez rk\b|bez realitk\w*|bez zprostredkov\w*|nejsem rk|nejsem realitn\w*|neni rk\b|"
    r"primo od (majitel|vlastnik)\w*|soukrom\w* inzer\w*|rk nevolat|realitkam nevolat|realitni kancelare nevolat|"
    r"provize\W{0,3}(0\b|zadna|neni|neplati)|zadna provize|provizi (neplatite|neuctujeme|nepozadujeme)|neplatite (zadnou )?provizi")
NO_DEPOSIT_RE = re.compile(
    r"\bbez\W{1,3}(vratn\w* )?(kauc|jistot)|\b(zadn[aey]|nepozadujeme|nevyzadujeme)\W{1,3}(vratn\w* )?(kauc|jistot)|"
    r"\b(kauc\w*|jistot\w*)[^.\n\d]{0,15}\b(neni|nepozad\w*|nevyzad\w*|nebude|zadn\w*)\b|\b(kauc\w*|jistot\w*)\W{0,3}0\s*(kc|,-)")
# zmínka o provizi bez částky – jen silná slova
COMMISSION_MENTION_RE = re.compile(
    r"\bprovize\b|\bprovizi\b|\bprovizi rk\b|\bodmen\w* (rk|realitn\w*|zprostredkov\w*|makler\w*|kancelar\w*)|\bpoplatek za zprostredkov\w*|\brezervacni poplat\w*|\bzprostredkovatelsk\w* (poplat|odmen)\w*")


def _mult(tok):
    tok = tok.strip()
    if re.match(r"^\d", tok):
        return float(tok.replace(",", "."))
    for k, v in WORDNUM.items():
        if tok.startswith(k):
            return v
    return None


def _keywords(n):
    out = []
    for cat, rx in KW_RE:
        for m in rx.finditer(n):
            out.append((m.start(), m.end(), cat))
    out.sort(key=lambda k: (k[0], -(k[1] - k[0])))
    kept = []
    for k in out:   # slovo uvnitř delšího (např. „poplatek“ v „rezervační poplatek“) zahodit
        if any(o[0] <= k[0] and k[1] <= o[1] and o != k for o in kept):
            continue
        kept.append(k)
    return kept


def _values(n, rent):
    """Najde hodnoty ve větě: (start, konec, typ, číslo, je_to_peníze)."""
    vals = []
    for m in AMOUNT_RE.finditer(n):
        raw, unit = m.group(1), m.group(2) or ""
        digits = re.sub(r"[^\d]", "", raw)
        if not digits:
            continue
        v = int(digits)
        if unit.startswith("tis"):
            v *= 1000
        before = n[max(0, m.start() - 6): m.start()]
        if re.search(r"(\+420|tel|\d{3} )\s*$", before) or len(digits) >= 7:
            continue   # telefon, kód
        if re.match(r"\d{1,2}\.\d{1,2}\.", n[m.start():m.start() + 8]):
            continue   # datum 1.1.2027
        money = bool(unit) or v >= 1000 or re.search(r"[,.]-", m.group(0))
        vals.append((m.start(), m.end(), "amount", v, bool(money)))
    if rent:
        for rx in MULT_RE:
            for m in rx.finditer(n):
                k = _mult(m.group(1))
                if k and 0.5 <= k <= 4:
                    vals.append((m.start(), m.end(), "mult", int(round(k * rent)), True))
        for m in ONE_RENT_RE.finditer(n):
            vals.append((m.start() + 1, m.end(), "mult", rent, True))
    return sorted(vals)


JOIN_RE = re.compile(r"^\s*(?:a|i|,|/|\+|a\s+take)\s*$")


def _assign(n, rent):
    """Každé hodnotě přiřadí kategorii (případně víc, „kauce a provize ve výši 1 nájmu“)."""
    kws = _keywords(n)
    vals = _values(n, rent)
    out = []
    for vs, ve, typ, v, money in vals:
        prev = [k for k in kws if k[1] <= vs + 1]
        nxt = [k for k in kws if k[0] >= ve - 1]
        pk = prev[-1] if prev and vs - prev[-1][1] <= 70 else None
        nk = nxt[0] if nxt and nxt[0][0] - ve <= 25 else None
        g_prev = vs - pk[1] if pk else 999
        g_next = nk[0] - ve if nk else 999
        chosen = pk
        if nk and g_next <= 4:
            # rozvržení „5 500 Kč záloha“: popisek hned za částkou; předchozí popisek už má
            # svou částku těsně před sebou → tahle patří k následujícímu
            prev_has_value = pk is not None and any(0 <= pk[0] - e <= 6 for s0, e, *_ in vals if e <= pk[0])
            if pk is None or prev_has_value or g_prev > 40:
                chosen = nk
        if chosen is None and nk:
            chosen = nk
        # „dvouměsíční kauce“: násobek těsně před slovem kauce
        if typ == "mult" and (chosen is None or chosen[2] != "deposit"):
            dk = [k for k in kws if k[0] >= vs and k[0] - vs <= 22 and k[2] == "deposit"]
            if dk:
                chosen = dk[0]
        if not chosen:
            continue
        cats = [chosen[2]]
        # sdílená hodnota: „kauce a provize RK ve výši 1 nájmu“, „kauce/jistota“
        i = kws.index(chosen)
        while i > 0 and JOIN_RE.match(n[kws[i - 1][1]:kws[i][0]]):
            i -= 1
            if kws[i][2] not in cats:
                cats.append(kws[i][2])
        for c in cats:
            out.append((c, typ, v, money, vs))
    return out


def _snip_at(orig, pos):
    """Krátký výřez původního textu kolem nalezené hodnoty."""
    orig = orig.replace("\n", " ")
    if len(orig) <= 170:
        return re.sub(r"\s+", " ", orig).strip()
    a = max(0, pos - 70)
    b = min(len(orig), pos + 70)
    while a > 0 and orig[a - 1] not in " ,.;:(":
        a -= 1
    while b < len(orig) and orig[b] not in " ,.;)":
        b += 1
    return ("…" if a > 0 else "") + re.sub(r"\s+", " ", orig[a:b]).strip() + ("…" if b < len(orig) else "")


def _snip(orig):
    orig = re.sub(r"\s+", " ", orig).strip()
    return orig if len(orig) <= 170 else orig[:167] + "…"


def extract(texts, rent, structured=None, is_private=False):
    """texts: seznam textů (poznámka k ceně, náklady, popis…), structured: dict s poli portálu."""
    st = structured or {}
    full = "\n".join(t for t in texts if t)
    nfull = nnorm(full)
    cls = clauses(full)

    res = {"fees": None, "fees_status": "neuvedeno", "fees_note": "",
           "deposit": None, "deposit_note": "",
           "commission": "nejasné", "commission_amount": None, "commission_note": ""}

    # ---------- poplatky ----------
    totals, parts, notes, per_person = [], [], [], False
    for orig, n in cls:
        in_paren = re.sub(r"\([^)]*\)", lambda m: " " * len(m.group(0)), n)   # rozpis v závorce nepočítat
        breakdown_from = None
        mz = re.search(r"\bz toho\b|\bv tom\b", in_paren)
        if mz:
            breakdown_from = mz.start()
        found, fpos = False, 0
        for cat, typ, v, money, pos in _assign(in_paren, rent):
            if typ != "amount" or not (100 <= v <= 20000) or v == rent:
                continue
            if breakdown_from is not None and pos > breakdown_from:
                continue
            if cat == "fees":
                totals.append(v); found = True; fpos = fpos or pos
            elif cat == "fee_part":
                parts.append(v); found = True; fpos = fpos or pos
        if found:
            notes.append(_snip_at(orig, fpos))
            if PER_PERSON_RE.search(n):
                per_person = True
    fs = st.get("fees")
    if isinstance(fs, (int, float)) and fs > 0:
        partial = bool(UNQUANT_RE.search(nfull))
        res.update(fees=int(fs), fees_status="částečně" if partial else "znamé",
                   fees_note="údaj portálu (pole Poplatky)" + (" | " + " | ".join(notes) if notes else ""))
    elif totals or parts:
        fees = (max(totals) if totals else 0) + sum(parts)
        if per_person:
            fees *= PEOPLE
            notes.append(f"(částka je na osobu → × {PEOPLE})")
        partial = bool(UNQUANT_RE.search(nfull))
        res.update(fees=fees, fees_status="částečně" if partial else "znamé", fees_note=" | ".join(notes)[:400])
    elif INCLUDED_RE.search(nfull):
        m = INCLUDED_RE.search(nfull)
        res.update(fees=0, fees_status="v ceně", fees_note=_snip(next((o for o, n in cls if INCLUDED_RE.search(n)), m.group(0))))
    elif UNQUANT_RE.search(nfull):
        res.update(fees_note=_snip(next((o for o, n in cls if UNQUANT_RE.search(n)), "")))

    # ---------- kauce ----------
    dep = st.get("deposit")
    if isinstance(dep, (int, float)) and dep > 0:
        res.update(deposit=int(dep), deposit_note="údaj portálu (pole Kauce)")
    else:
        for orig, n in cls:
            if NO_DEPOSIT_RE.search(n):
                res.update(deposit=0, deposit_note=_snip(orig)); break
            hit = [(pos, v) for cat, typ, v, money, pos in _assign(n, rent)
                   if cat == "deposit" and money and 3000 <= v <= 300000]
            if hit:
                res.update(deposit=hit[0][1], deposit_note=_snip_at(orig, hit[0][0])); break

    # ---------- provize ----------
    comm_struct = st.get("commission")
    no_comm_clause = next((o for o, n in cls if NO_COMMISSION_RE.search(n)), None)
    if st.get("tenant_not_pay_commission") is True:
        res.update(commission="bez", commission_note="údaj portálu: nájemník provizi neplatí")
    elif no_comm_clause:
        res.update(commission="bez", commission_note=_snip(no_comm_clause))
    else:
        amount, note = None, ""
        for orig, n in cls:
            hit = [(pos, v) for cat, typ, v, money, pos in _assign(n, rent)
                   if cat == "commission" and money and 1000 <= v <= 200000]
            if hit:
                amount, note = hit[0][1], _snip_at(orig, hit[0][0]); break
        if amount is None and isinstance(comm_struct, (int, float)) and comm_struct > 0:
            amount, note = int(comm_struct), "údaj portálu (pole Provize)"
        if amount is not None:
            res.update(commission="s provizí", commission_amount=amount, commission_note=note)
        else:
            mention = next((o for o, n in cls if COMMISSION_MENTION_RE.search(n)), None)
            if mention:
                res.update(commission="s provizí", commission_note=_snip(mention) + " (částka neuvedena)")
            elif is_private:
                res.update(commission="bez", commission_note="soukromý inzerent")
            else:
                res.update(commission="nejasné", commission_note="inzeruje RK, o provizi nic neuvádí")
    return res
