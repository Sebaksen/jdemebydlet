"""Testy čtení poplatků, kauce a provize. Spuštění: python tests/test_extract.py"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))
from extract import extract, read_rent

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
 # --- poplatky podle počtu osob (skutečné inzeráty) ---
 ("tiery pro 1/2/3 osoby", ["pro 1 osobu: 27 000,- Kč + 5 900,-Kč pro 2 osoby: 27 000,- Kč + 6 800,-Kč pro 3 osoby: 27 000,- Kč + 7 700,-Kč Měsíční poplatky rozpis = 5 900,-Kč/osoba (nepřevádí se na nájemce): Elektřina: 2 000,- Kč / byt, 2 000,- Kč topení / byt, 900,- Kč voda / osoba Paušál - nezúčtovatelné poplatky 1 000,- Kč/byt"], 27000, {}, False,
  dict(fees=6800)),
 ("služby /os + elektřina za byt", ["Poplatky: 800 Kč/os/měs", "# 28.000 Kč nájem # 800 Kč služby:/os # 5.000 elektřina (převod na nájemníka) # 30.400 Kč kauce # 30.400 Kč provize RK"], 28000, {}, False,
  dict(fees=6600, deposit=30400, commission_amount=30400)),
 ("za dvě osoby či za tři", ["Poplatky za služby včetně teplé vody a vytápění jsou 6.000 Kč za dvě osoby či 7.000 Kč za osoby tři."], 30000, {}, False,
  dict(fees=6000)),
 ("6030 + 230/osoba", ["Měsíční náklady činí 6.030 Kč + 230 Kč/osoba + elektřina, která se přepisuje na podnájemce. Před nastěhováním se hradí provize RK 34.000 Kč."], 30000, {}, False,
  dict(fees=6490, fees_status="částečně")),
 ("stejná poznámka dvakrát", ["Poznámka k ceně: vratná jistota Kč, služby včetně elektřiny,plynu pro 3 osoby činí 6 000 Kč, poplatek za podnájem", "Poznámka k ceně: vratná jistota Kč, služby včetně elektřiny,plynu pro 3 osoby činí 6 000 Kč, poplatek za podnájem"], 25000, {}, False,
  dict(fees=6000)),
 ("SVJ /3 osoby + elektřina", ["Poznámka k ceně: nájemné 28 500,- Kč + zálohy SVJ cca 5 000,- Kč / 3 osoby + vratná kauce (jistota) 40 000,- Kč, nájemce nehradí provizi RK", "Zálohy na služby SVJ: pro 3 osoby cca 5 000,- Kč. Záloha na elektřinu: 1 950,- Kč / měsíc (převádí se na nájemce)"], 28500, {}, False,
  dict(fees=6950, deposit=40000, commission="bez")),
 ("energie = plyn + elektřina", ["Měsíční cena energií: 4 000 Kč\nPlyn: cca 3 tis\nElektřina: 1 tis\nSlužby (voda, elektřina, úklid domu...): 2 615 Kč / 3 osoby"], 25000, {}, False,
  dict(fees=6615)),
 ("1200/osoba/měsíc + elektřina", ["Poznámka k ceně: Záloha na společné služby a spotřebu vody: 1 200 Kč/osoba/měsíc. Elektřina: 4 000 Kč měsíčně"], 26000, {}, False,
  dict(fees=6400)),
 ("zálohy 2 osoby + elektřina, opakovaně", ["Poznámka k ceně: + 5165,- Kč zálohy 2 osoby + 2000,- Kč elektřina", "Nájemné činí 28.000,- Kč + zálohy na služby 5.165,- Kč/2 osoby (další os. + 1.200,- Kč) + 2.000,- Kč elektřina"], 28000, {}, False,
  dict(fees=7165)),
 ("cca 1500/os", ["Nájem 24 000 Kč + poplatky cca 1500/os."], 24000, {}, False, dict(fees=3000)),
 ("tis. Kč", ["Kauce 40 tis. Kč, poplatky 4 tis."], 25000, {}, False, dict(deposit=40000, fees=4000)),
 ("Reality.cz – 2násobek nájmu s poplatky", ["+ poplatky 700/osobu + el. a plyn dle spotřeby + vratná kauce + odměna RK",
  "Nájemné: 24.900,- Kč / 1 měsíc\nZúčtovatelná záloha na domovní poplatky a služby: 700,- Kč za osobu a měsíc\nElektřina a plyn se přepisuji na nájemce.\nVratná jistota (kauce): 2násobek výše nájmu s poplatky (možno rozložit na dvě splátky).\nOdměna RK: 32.370,- Kč (konečná částka)"],
  24900, {}, False, dict(fees=1400, deposit=52600, commission="s provizí", commission_amount=32370)),
 # --- skutečné texty z Realitymixu, kde starší pravidla chybovala ---
 ("číslo domu není poplatek", ["byt o dispozici 3+kk ve 7. patře domu s výtahem, na adrese Pod sychrovem I 1192. Poplatky za služby: 8 000 Kč/měsíc\nElektřina: cca 1 000 Kč/měsíc\nCelkové měsíční náklady: cca 35 500 Kč"], 26500, {}, False,
  dict(fees=9000)),
 ("elektřina 220 V není poplatek", ["K dispozici je vodovod a elektřina 220 V. zálohy na služby a poplatky jsou 6 000 Kč měsíčně\nProvize 31.000\nKauce 50.000"], 25000, {}, False,
  dict(fees=6000, deposit=50000, commission_amount=31000)),
 ("překlep 3. 337", ["+ poplatky 3. 337 Kč měsíčně / 2 os + elektřina se přepisuje na podnájemce"], 25490, {}, False,
  dict(fees=3337, fees_status="částečně")),
 ("rozsah od–do = horní mez", ["+ poplatky 4 000 Kč - 5 000 Kč podle počtu osob a elektřina"], 28500, {}, False, dict(fees=5000)),
 ("náklady na bydlení nejsou kauce", ["vratná jistota, náklady na bydlení 7.200 Kč, poplatek za podnájem"], 27800, {}, False,
  dict(fees=7200, deposit=None)),
 ("částka před náklady na bydlení", ["vratná jistota, 6.400Kč náklady na bydlení, poplatek za podnájem"], 30990, {}, False,
  dict(fees=6400, deposit=None)),
 ("nájem + poplatky + kauce + provize, popisek za částkou", ["25.000Kč nájemné + 6.500Kč poplatky+ 50.000Kč vratná kauce + 25.000Kč provize pro RK"], 25000, {}, False,
  dict(fees=6500, deposit=50000, commission_amount=25000)),
 ("režie a kauce za sebou", ["Podnájem je 26.000,- režie 2.750,- vratná kauce je 52.000,- odměna RK 31.460,- vč. DPH"], 26000, {}, False,
  dict(fees=2750, deposit=52000, commission_amount=31460)),
 ("garáž jen jako možnost", ["+ poplatky 7000 Kč/měsíc s elektřinou, možnost garážového stání 2 000 Kč/měsíc"], 30000, {}, False, dict(fees=7000)),
 ("sazba na jednu osobu", ["Nájemné 30.000 Kč\nPoplatky na jednu osobu 754 Kč"], 30000, {}, False, dict(fees=1508)),
 ("celkem pro jednoho není sazba", ["+ poplatky 4.393 Kč měsíčně / 1 os + elektřina a plyn se přepisuje na podnájemníka"], 17990, {}, False, dict(fees=4393)),
 ("pro jednu / pro dvě osoby", ["Pro jednu osobu: služby přibližně 2 500 Kč + energie 1 200 Kč\nPro dvě osoby: služby přibližně 3 300 Kč + energie 1 800 Kč"], 22000, {}, False, dict(fees=5100)),
 ("celková částka včetně poplatků", ["Celkové měsíční nájemné: 30 500 Kč včetně poplatků za služby a záloh na energie"], 26000, {}, False, dict(fees=4500)),
 ("kauce dva nájmy s částkou", ["Vratná kauce ve výši dvou měsíčních nájmů (54.000 Kč)"], 21000, {}, False, dict(deposit=54000)),
 ("60 000 (kauce 40 000 + provize 20 000)", ["Při podpisu: 60 000 Kč (kauce 40 000 Kč + provize RK 20 000 Kč)"], 25000, {}, False,
  dict(deposit=40000, commission_amount=20000)),
]

# (popis, texty, cena na portálu, očekávaný nájem)
RENTS = [
 ("Nepelova – portál uvádí 2 817 Kč", ["Cena: 2 817 Kč/měsíc\nVratná kauce: 65 000 Kč\nProvize: 33 800 Kč", "Měsíční nájemné: 33 800 Kč\nZálohy na energie a služby: 5 131 Kč za měsíc"], 2817, 33800),
 ("nesmyslná cena a v textu nic", ["Krásný byt u parku."], 2500, None),
 ("cena na vyžádání, nájem v textu", ["Nájemné činí 27.000 Kč + poplatky za služby 5.045 Kč"], None, 27000),
 ("text uvádí vyšší nájem", ["Měsíční náklady na bydlení:\nNájemné: 28 850 Kč\nVratná kauce: 28 850 Kč"], 28000, 28850),
 ("portál má nájem už s poplatky", ["Nájem 24 000 Kč + poplatky 4 000 Kč"], 28000, 24000),
 ("kauce ve výši nájmu není nájem", ["Kauce ve výši 2 nájmů 60 000 Kč, provize 1 nájem 30 000 Kč"], 28000, 28000),
 ("nájem včetně poplatků", ["Celkové měsíční nájemné: 30 500 Kč včetně poplatků za služby"], 26000, 26000),
 ("nájem garáže", ["Měsíční nájemné bytu: 27.900,- Kč\nMěsíční nájemné garážové stání: 2.000,- Kč"], 27900, 27900),
 ("víc nájmů podle délky", ["Nájemné 25 000 Kč při smlouvě na 2 roky, nájemné 27 000 Kč na rok"], 25000, 25000),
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
# majitel zlevnil jen v poli s cenou, v popisu zůstala původní částka → platí portál
assert read_rent(["Nájemné 30 000 Kč"], 25000, 30000)[0] == 25000
assert read_rent(["Nájem za první měsíc 30 000 Kč"], 25000, None, 5000) == (25000, "")
assert read_rent(["Nájemné 29 999 Kč"], 29900) == (29900, "")
for name, texts, portal, exp in RENTS:
    r = read_rent(texts, portal)
    if r[0] != exp or bool(r[1]) != (portal != exp):
        bad += 1
        print(f"XX nájem – {name}: {r}, čekám {exp}")
    else:
        print(f"OK nájem – {name}")
total = len(CASES) + len(RENTS)
print(f"\n{total - bad}/{total} v pořádku")
sys.exit(1 if bad else 0)
