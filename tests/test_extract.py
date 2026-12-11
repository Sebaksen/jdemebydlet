"""Testy čtení poplatků, kauce a provize. Spuštění: python tests/test_extract.py"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))
from extract import extract

CASES = [
 # (popis, texty, nájem, strukturovaná pole, soukromník, očekávání)
 ("Klírova – screenshot", ["""Pronájem bytu 75 m2 o dispozici 3+kk s lodžií v ulici Klírova, Praha 4 - Chodov. Byt se pronajímá částečně vybavený a nachází se ve 3.NP.
Měsíční nájem: pro jednu až čtyři osoby 25 000Kč
Měsíční poplatky: pro jednu až čtyři osoby 5 500Kč
Kauce ve výši: 35 000Kč
Odměna zprostředkovatele: 25 000Kč

Vybrané fotografie nemovitosti byly digitálně upraveny s využitím umělé inteligence.
Uvedená cena je bez měsíčních poplatků, kauce a provize RK.
Energetická třída E."""], 25000, {}, False,
  dict(fees=5500, deposit=35000, commission="s provizí", commission_amount=25000)),
 ("plus poplatky, kauce 2 nájmy", ["Nájem 22 000 Kč + poplatky 4 500 Kč (voda, teplo, společné prostory) + elektřina dle spotřeby. Vratná kauce ve výši 2 nájmů. Provize RK ve výši 1 měsíčního nájmu."], 22000, {}, False,
  dict(fees=4500, fees_status="částečně", deposit=44000, commission="s provizí", commission_amount=22000)),
 ("na osobu", ["Poplatky 800 Kč/os/měs (poplatky za služby spojené s užíváním nemovitosti)"], 21500, {"commission": 21500.0}, False,
  dict(fees=1600, commission_amount=21500)),
 ("zálohy rozpis z toho", ["Zálohy na služby 3 200 Kč, z toho voda 1 200 Kč a teplo 2 000 Kč. Elektřina cca 900 Kč měsíčně. Kauce 50.000,- Kč."], 20000, {}, False,
  dict(fees=4100, deposit=50000, commission="nejasné")),
 ("včetně poplatků, bez provize", ["Cena 28 000 Kč včetně všech poplatků. Bez provize, přímo od majitele. Kauce: 1 měsíční nájem."], 28000, {}, True,
  dict(fees=0, fees_status="v ceně", deposit=28000, commission="bez")),
 ("struktura má přednost", ["Kauce 2x nájem"], 25000, {"deposit": 40000, "tenant_not_pay_commission": True}, False,
  dict(deposit=40000, commission="bez")),
 ("dvouměsíční kauce, poplatky za Kč", ["Dvouměsíční kauce. 3 500 Kč poplatky za energie a služby."], 24000, {}, False,
  dict(fees=3500, deposit=48000)),
 ("bez kauce", ["Bez kauce! Poplatky 4000 Kč."], 24000, {}, False, dict(deposit=0, fees=4000)),
 ("kauce se nevyžaduje", ["Kauce se nevyžaduje. Měsíční zálohy 2 900,-"], 24000, {}, False, dict(deposit=0, fees=2900)),
 ("provize jen zmínka", ["K ceně se připočítává provize RK. Poplatky 3 000 Kč."], 24000, {}, False,
  dict(commission="s provizí", commission_amount=None, fees=3000)),
 ("fond oprav a plocha se nepočítá", ["Byt 72 m2, 5. patro. Fond oprav 1 200 Kč hradí majitel. Poplatky za služby 3 800 Kč. Tel. 777 123 456."], 26000, {}, False,
  dict(fees=3800)),
 ("rezervační poplatek", ["Rezervační poplatek 10 000 Kč. Kauce 1 nájem. Poplatky 5 000 Kč."], 25000, {}, False,
  dict(commission="s provizí", commission_amount=10000, deposit=25000, fees=5000)),
 ("nic neuvedeno", ["Krásný světlý byt s výhledem, volný ihned."], 25000, {}, False,
  dict(fees=None, fees_status="neuvedeno", deposit=None, commission="nejasné")),
 ("cena za služby + energie zvlášť", ["Cena nájmu 23 500 Kč, služby 2 500 Kč, energie (elektřina, plyn) přepis na nájemce."], 23500, {}, False,
  dict(fees=2500, fees_status="částečně")),
 ("Palackého – poznámka k ceně", ["Poznámka k ceně: + provize 25 000 Kč + vratná kauce 30 000 Kč", "Nabízíme k pronájmu byt o dispozici 2+1 a celkové podlahové ploše 70 m², situovaný ve 3. nadzemním podlaží."], 25000, {"commission": 25000.0}, False,
  dict(fees=None, fees_status="neuvedeno", deposit=30000, commission="s provizí", commission_amount=25000)),
  # --- skutečné inzeráty ze Sreality, kde starší pravidla chybovala ---
 ("třiceti tisíc", ["Byt je dobře tepelně izolovaný díky novým oknům a zateplení domu. Vratná kauce je ve výši třiceti tisíc. V případě zájmu o prohlídku bytu mně neváhejte kontaktovat. Ev. číslo: 658370."], 19900, {}, False,
  dict(deposit=30000)),
 ("kauce a provize ve výši 1 nájmu", ["Nájemné 27.000,- Kč + poplatky 4.000,- Kč a převod elektřiny na nájemce. Kauce a provize RK ve výši 1 nájmu. K nastěhování od 1.1.2027, případně dle dohody dříve."], 27000, {}, False,
  dict(fees=4000, fees_status="částečně", deposit=27000, commission="s provizí", commission_amount=27000)),
 ("odpovídá dvěma nájmům", ["Poplatky za služby jsou 6 000 Kč měsíčně. Vratná kauce odpovídá dvěma měsíčním nájmům. Zájemce bere na vědomí provizi realitní kanceláře ve výši jednoho měsíčního nájmu + DPH."], 24000, {}, False,
  dict(fees=6000, deposit=48000, commission="s provizí", commission_amount=24000)),
 ("MĚSÍČNÍ PLATBY – částka před popiskem", ["Byt je vybavený. V ceně služeb je i internet. MĚSÍČNÍ PLATBY: 22.500,- Kč nájemné 5.500,- Kč záloha na služby (vodné, stočné, výtah, společná spotřeba elektřiny, komunální odpad, úklid domu, internet ) + vlastní spotřeba elektřiny a plynu cca 1.500,- Kč/měs. převod smlouvy na nájemce KAUCE/JISTOTA: 30.000,- Kč úhrada při podpisu nájemní smlouvy nebo možnost rozdělení do 2 splátek s nájemným ODMĚNA RK za zprostředkování (hradí nájemce): 20.000,- Kč"], 22500, {}, False,
  dict(fees=7000, fees_status="částečně", deposit=30000, commission="s provizí", commission_amount=20000)),
 ("kauce v obvyklé výši = neuvedeno", ["Provize RK a kauce pro majitele jsou v obvyklé výši."], 28800, {}, False,
  dict(deposit=None, commission="s provizí", commission_amount=None)),
 ("Realitymix zkratka popl.", ["Cena: 19 900 Kč /", "Poznámka: +popl. 8100"], 19900, {}, False, dict(fees=8100)),
 ("tis. Kč", ["Kauce 40 tis. Kč, poplatky 4 tis."], 25000, {}, False, dict(deposit=40000, fees=4000)),
]

bad = 0
for name, texts, rent, st, priv, exp in CASES:
    r = extract(texts, rent, st, priv)
    errs = {k: (r.get(k), v) for k, v in exp.items() if r.get(k) != v}
    if errs:
        bad += 1
        print(f"XX {name}: {errs}\n   {r}")
    else:
        print(f"OK {name}")
print(f"\n{len(CASES) - bad}/{len(CASES)} v pořádku")
sys.exit(1 if bad else 0)
