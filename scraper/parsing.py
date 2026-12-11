"""Vytahování poplatků a provize z textu inzerátu – čistě pravidla, žádná AI."""
import re
import unicodedata

AMOUNT_RE = re.compile(
    r"(?<![\d])(\d{1,3}(?:[   .]\d{3})+|\d{3,6})(?:[,.]-{1,2}|,00)?\s*(?:,-|kč|kc|czk|korun)?",
    re.IGNORECASE,
)

FEE_TOTAL_KW = ("poplat", "zaloh", "sluzb", "naklad", "energie", "rezie", "rezij")
FEE_PART_KW = ("elektr", "plyn", "vod", "tepl", "topen", "svj", "internet", "uklid",
               "odpad", "vytah", "osvetl", "spolecn")
EXCLUDE_KW = ("kauc", "jistot", "depozit", "proviz", "odmen", "rezervac", "zprostredk",
              "m2", "m²", "metr", "patro", "podlaz")
INCLUDED_RE = re.compile(
    r"(vcetne|vc\.|vc |vcetne vsech|i s|cena zahrnuje|v cene (jsou|je))\s*(vsech\s*)?"
    r"(poplatk|energi|sluzeb|zaloh|naklad)"
)
UNKNOWN_FEE_RE = re.compile(
    r"(\+\s*(poplatky|energie|elektrina|elektrinu|sluzby|zalohy|plyn|naklady))"
    r"|(dle spotreby|podle spotreby|dle skutecne spotreby|prepis energii|prepis elektriny)"
)


def norm(text: str) -> str:
    """Malá písmena, bez diakritiky – kvůli jednoduchým regexům."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def to_int(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s))


def amounts_in(clause: str):
    out = []
    for m in AMOUNT_RE.finditer(clause):
        raw = m.group(0)
        val = to_int(m.group(1))
        has_money_marker = bool(re.search(r"kc|czk|korun|,-", raw, re.I)) or val >= 1000
        if has_money_marker:
            out.append(val)
    return out


def split_clauses(text: str):
    # rozdělit na kousky podle řádků, středníků, teček mezi větami, plusů a pomlček
    parts = re.split(r"\n|;|(?<!\d)\.(?!\d)|\+|\s[-–]\s|,\s(?=[a-z])", text)
    return [p.strip() for p in parts if p and p.strip()]


def parse_fees(text: str, rent: int | None):
    """Vrátí (fees, status, note).

    status: 'znamé' | 'v ceně' | 'částečně' | 'neuvedeno'
    """
    t = norm(text)
    # obsah závorek za celkovou částkou je obvykle rozpis → nepočítat dvakrát
    t_noparen = re.sub(r"\([^)]*\)", " ", t)

    totals, parts, notes = [], [], []
    for clause in split_clauses(t_noparen):
        if any(k in clause for k in EXCLUDE_KW):
            continue
        vals = [v for v in amounts_in(clause) if 150 <= v <= 15000 and v != rent]
        if not vals:
            continue
        if any(k in clause for k in FEE_TOTAL_KW):
            totals.append(max(vals))
            notes.append(clause[:80])
        elif any(k in clause for k in FEE_PART_KW):
            parts.append(sum(vals) if len(vals) <= 3 else max(vals))
            notes.append(clause[:80])

    included = bool(INCLUDED_RE.search(t))
    unknown_bits = bool(UNKNOWN_FEE_RE.search(t))

    if totals or parts:
        fees = (max(totals) if totals else 0) + sum(parts)
        partial = bool(re.search(r"dle (skutecne )?spotreby|podle spotreby|\+\s*(elektr|plyn|energie)", t))
        status = "částečně" if partial else "znamé"
        return fees, status, " | ".join(notes)[:300]
    if included:
        return 0, "v ceně", "text uvádí cenu včetně poplatků"
    return None, "neuvedeno", "+ poplatky bez částky" if unknown_bits else ""


NO_COMMISSION_RE = re.compile(
    r"bez provize|bez rk|bez realitk|bez zprostredkov|primo od majitel|od majitele|"
    r"primo od vlastnik|od vlastnika|nejsem rk|nejsem realitn|neni rk|soukrom[ay] inzer|"
    r"rk nevolat|realitkam nevolat|realitni kancelare nevolat|provize 0|provize: 0|provize zadna|zadna provize"
)
COMMISSION_RE = re.compile(
    r"provize|odmen[auy] (rk|realitn|kancelar)|poplatek za zprostredkov|zprostredkovatel(sky|ska) (poplatek|odmena)|"
    r"poplatek (rk|realitni)|smluvni odmena|odmena za zprostredkov|rezervacni poplatek|servisni poplatek"
)
ONE_RENT_RE = re.compile(r"(ve vysi|vyse|ve vysi jednoho|odpovida|=)?\s*(1|jeden|jednoho|jedno)\s*(x\s*)?(mesicni(ho)?\s*)?(najm|najem))")


def parse_commission(text: str, is_private: bool, rent: int | None):
    """Vrátí (commission, amount, note)."""
    t = norm(text)
    if NO_COMMISSION_RE.search(t):
        return "bez", None, "text uvádí bez provize / od majitele"
    m = COMMISSION_RE.search(t)
    if m:
        window = t[max(0, m.start() - 60): m.end() + 120]
        amount, note = None, window.strip()[:160]
        after = t[m.start(): m.end() + 100]
        vals = [v for v in amounts_in(after) if 1000 <= v <= 200000]
        if vals:
            amount = vals[0]
        elif ONE_RENT_RE.search(after):
            amount = rent
            note = "provize = 1 měsíční nájem"
        return "s provizí", amount, note
    if is_private:
        return "bez", None, "soukromý inzerent"
    return "nejasné", None, "inzeruje RK, o provizi nic"


DEPOSIT_KW = re.compile(r"kauc\w*|jistot\w*|jistin\w*|vratn\w* (zaloh\w*|depozit\w*)|depozit\w*|zabezpecovac\w*")
NO_DEPOSIT = re.compile(r"\b(bez|zadn[aey]|nepozadujeme|nevyzadujeme)\W{0,3}(vratn\w* )?(kauc|jistot)|(kauc\w*|jistot\w*)[^.\n\d]{0,15}\b(neni|nepozad\w*|nevyzad\w*|nebude|neplati se|zadn\w*)\b|(kauc\w*|jistot\w*)\W{0,3}\b0\b\s*(kc|,-)")
WORDNUM = {"jeden": 1, "jednoho": 1, "jedne": 1, "jedno": 1, "jedna": 1, "jednomesicni": 1,
           "dva": 2, "dve": 2, "dvou": 2, "dvoj": 2, "dvoumesicni": 2, "dvojnasob": 2, "dvojnasobek": 2, "dvojnasobku": 2,
           "tri": 3, "trech": 3, "troj": 3, "trimesicni": 3, "trojnasobek": 3, "trojnasobku": 3,
           "ctyr": 4, "ctyri": 4, "pul": 0.5, "pulmesicni": 0.5}
NUM = r"(\d+(?:[,.]5)?|jeden|jednoho|jedne|jedno|jedna|dva|dve|dvou|dvoj|tri|trech|troj|ctyri|ctyr|pul)"
MULT_PATTERNS = [
    # „2 nájmy“, „1 měsíční nájem“, „2x nájem“, „dvou měsíčních nájmů“, „2 měsíce“, „1 nájemné“
    re.compile(NUM + r"\s*(?:x|×|krat|nasob\w*)?\s*(?:-\s*)?(?:mesicni\w*\s*)?(?:najm\w*|najem\w*|mesic\w*|mes\.)"),
    # „jednoměsíční / dvouměsíční nájem“, „dvojnásobek nájmu“
    re.compile(r"(jednomesicni|dvoumesicni|trimesicni|pulmesicni|dvojnasob\w*|trojnasob\w*)"),
]
ONE_RENT = re.compile(r"(ve vysi|vyse|odpovida|=|:)\s*(mesicniho\s*|jednoho\s*)?(najm\w*|najem\w*)")


def _mult_value(tok):
    tok = tok.strip()
    if re.match(r"^\d", tok):
        return float(tok.replace(",", "."))
    for k, v in WORDNUM.items():
        if tok.startswith(k):
            return v
    return None


def _segment_after(t, start):
    """Text za klíčovým slovem do konce věty (max ~140 znaků)."""
    seg = t[start:start + 140]
    lead = re.match(r"[\s:=\-–—]*", seg).end()   # oddělovač hned za slovem „kauce“ nevadí
    seg = " " + seg[lead:]
    m = re.search(r"\n|;|(?<!\d)\.(?!\d)|\s[-–]\s(?=[a-z])", seg)
    return seg[:m.start()] if m else seg


def parse_deposit(text: str, rent: int | None):
    """Kauce z textu inzerátu.

    Umí: „kauce 50 000 Kč“, „kauce 1 měsíční nájem“, „kauce ve výši 2 nájmů“, „2x nájem“,
    „dvouměsíční kauce“, „kauce ve výši nájmu“, „jistota dvojnásobek nájemného“, „kauce 2 měsíce“,
    „bez kauce“ (→ 0). Vrací částku v Kč, nebo None když nic nenajde.
    """
    t = norm(text)
    if NO_DEPOSIT.search(t):
        return 0
    best = None
    for m in DEPOSIT_KW.finditer(t):
        # kontext: kousek před klíčovým slovem (např. „dvouměsíční kauce“) + věta za ním
        before = t[max(0, m.start() - 30): m.start()]
        after = _segment_after(t, m.end())
        cands = []  # (pozice, hodnota)
        for am in AMOUNT_RE.finditer(after):
            v = to_int(am.group(1))
            if 3000 <= v <= 300000:
                cands.append((am.start(), v))
        if rent:
            for pat in MULT_PATTERNS:
                for mm in pat.finditer(after):
                    k = _mult_value(mm.group(1))
                    if k and 0.5 <= k <= 4:
                        cands.append((mm.start(), int(round(k * rent))))
            om = ONE_RENT.search(after)
            if om:
                cands.append((om.start() + 1, rent))
            # „dvouměsíční kauce“ – násobek těsně před slovem kauce
            for pat in MULT_PATTERNS:
                bm = None
                for bm in pat.finditer(before):
                    pass
                if bm and len(before) - bm.end() < 6:
                    k = _mult_value(bm.group(1))
                    if k and 0.5 <= k <= 4:
                        cands.append((-1, int(round(k * rent))))
        if cands:
            cands.sort()
            best = cands[0][1]
            break
    return best
