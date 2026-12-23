"""Slevy: co se počítá jako zlevnění a co ne. Do databáze nesahá."""
import copy
import os
import sys
from urllib.parse import unquote

os.environ.update(SUPABASE_URL="http://test", SUPABASE_SERVICE_KEY="test")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))
import main as m  # noqa: E402

DB = {}


def fake_sb(method, path, **kw):
    if method == "POST":
        assert len({tuple(sorted(r)) for r in kw["json"]}) == 1, "řádky v jedné dávce musí mít stejná pole"
        for r in kw["json"]:
            DB.setdefault(r["id"], {}).update(copy.deepcopy(r))
        return None
    if method == "PATCH" or path.startswith("reactions"):
        return []
    q = unquote(path)
    rows = [copy.deepcopy(r) for i, r in DB.items() if "id=in." not in q or f'"{i}"' in q]
    if "parser_version=lt" in q:
        rows = [r for r in rows if r["parser_version"] < m.PARSER_VERSION]
    for r in rows:
        r["portal_rent"], r["rent_note"] = (r["params"].get(k) for k in ("portal_rent", "rent_note"))
    return rows


m.sb = fake_sb
m.refresh_photos = lambda *a: None


class Portal:
    NAME = "sreality"
    price, text, fees, broken = 28000, "Pěkný byt.", 3000, False

    def fetch_list(self, *a, **kw):
        return {"1": {}}, True

    def row_price(self, b):
        return self.price

    def fetch_detail(self, sid, b):
        return None if self.broken else {"ok": 1}

    def parse_listing(self, sid, b, d):
        return dict(id="sreality:1", source="sreality", source_id="1", title="Pronájem bytu 3+kk", disposition="3+kk",
                    area_m2=70, rent=self.price, locality="Test, Praha", lat=50.0, lon=14.0, description=self.text, params={},
                    _texts=[self.text], _structured={"fees": self.fees}, _is_private=False)


def play(*steps):
    """Každý krok = jeden běh se změněnými údaji portálu. Vrací uložený byt."""
    DB.clear()
    p = Portal()
    for st in ({}, *steps):
        vars(p).update(st)
        m.run_source(p, [])
    return DB["sreality:1"]


def by(row):
    return (row["params"].get("drop") or {}).get("by")


C = [
    ("sleva 28 000 → 25 000", [{"price": 25000}], 3000, 25000),
    ("beze změny", [{}], None, 28000),
    ("drobný rozdíl", [{"price": 27700}], None, 27700),
    ("zdražení", [{"price": 29000}], None, 29000),
    ("dvě slevy po sobě se sečtou", [{"price": 27000}, {"price": 25000}], 3000, 25000),
    ("zdražení a návrat na původní cenu", [{"price": 30000}, {"price": 28000}], None, 28000),
    ("po slevě zase zdražili", [{"price": 25000}, {"price": 28000}], None, 28000),
    ("nájem dolů, poplatky o stejně nahoru", [{"price": 25000, "fees": 6000}], None, 25000),
    ("poplatky z inzerátu zmizely", [{"price": 25000, "fees": None}], None, 25000),
    ("nesmyslná cena", [{"price": 2800}, {"price": 28000}], None, 28000),
    ("překlep o polovinu", [{"price": 14000}], None, 14000),
    ("v popisu zůstala stará cena", [{"text": "Nájemné 28 000 Kč"}, {"price": 25000}], 3000, 25000),
    ("v popisu zůstala cena z první slevy", [{"price": 27000, "text": "Nájemné 27 000 Kč"}, {"price": 25000}], 3000, 25000),
    ("inzerát se napoprvé nenačetl", [{"price": 25000, "broken": True}, {"broken": False}], 3000, 25000),
    ("nenačtený inzerát = zatím bez slevy", [{"price": 25000, "broken": True}], None, 25000),
    ("sleva vydrží další běhy", [{"price": 25000}, {}, {}], 3000, 25000),
]
bad = 0
for name, steps, drop, rent in C:
    row = play(*steps)
    ok = (by(row), row["rent"]) == (drop, rent)
    bad += not ok
    print("OK" if ok else f"XX {by(row)} {row['rent']} {row['params']}", name)

# portál měl v ceně i poplatky, my jsme nájem četli správně z textu → oprava na portálu není sleva
DB.clear()
p = Portal()
p.price, p.text, p.fees = 28000, "Nájem 24 000 Kč + poplatky 4 000 Kč", None
m.run_source(p, [])
assert DB["sreality:1"]["rent"] == 24000
p.price = 24000
m.run_source(p, [])
assert by(DB["sreality:1"]) is None, DB

# změna pravidel čtení: jiný nájem při stejné ceně portálu nesmí vyrobit ani změnit slevu
for steps, exp in (([], None), ([{"price": 25000}], 3000)):
    play(*steps)
    p = Portal()
    p.price, p.fees = DB["sreality:1"]["rent"], 5000
    DB["sreality:1"]["parser_version"] = 1
    m.run_source(p, [])
    assert DB["sreality:1"]["fees"] == 5000 and by(DB["sreality:1"]) == exp, DB
print(f"{len(C) - bad}/{len(C)} v pořádku")
sys.exit(1 if bad else 0)
