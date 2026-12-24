# JDEMEBYDLET.CZ – handoff (stav k 11. 12. 2026)

> **Starší snímek.** Popisuje stav z 11. 12. 2026 a od té doby se hodně změnilo (záložky, fotky, slevy, řazení, notifikace). Aktuální popis je v `README.md` a v kódu.

Předávací dokument pro nový Claude účet. Do nového projektu ho vlož jako dokument a nastav **Instrukce projektu** z oddílu 1. Zbytek je kontext pro Clauda.

---

## 1) Instrukce projektu (zkopíruj do nového projektu)

```
Projekt JDEMEBYDLET.CZ – osobní nástroj pro hledání bytu k pronájmu v Praze pro mě (Sebastian) a Lucku. Komunikuj česky, stručně, píšu většinou z mobilu.

CÍL
Automaticky hlídat nové inzeráty pronájmů, třídit je podle provize RK a mít sdílený dashboard, kde je můžeme s Luckou řadit, hodnotit a komentovat.

ARCHITEKTURA (vše zdarma, žádná denní spotřeba Claude usage)
- Scraper: Python, běží na GitHub Actions cca každých 15 min, nejnovější inzeráty kontroluje zhruba po 5 min, Reality.cz jednou za hodinu (spouští ho cron-job.org)
- Zdroje: Sreality, Bezrealitky, UlovDomov, iDNES Reality, Realitymix, Reality.cz (Bazoš ne, Ceskereality.cz blokuje roboty)
- Detail inzerátu: skript otevře každý nový inzerát a stáhne popis, parametry a typ inzerenta
- Deduplikace: stejný byt na více portálech = jeden záznam
- Databáze: Supabase (inzeráty + sdílené hlasy a poznámky)
- Dashboard: statický web na GitHub Pages
- Notifikace: WhatsApp přes CallMeBot (každý z nás má vlastní API klíč)

TŘÍDĚNÍ PODLE PROVIZE (pravidla v kódu, bez AI)
- Bez provize: soukromý inzerent, nebo text výslovně říká bez provize / přímo od majitele
- S provizí: zmínka o provizi RK nebo poplatku za zprostředkování (vytáhnout částku, pokud je uvedená)
- Nejasné: inzeruje RK, ale o provizi nic nepíše

PARAMETRY HLEDÁNÍ
- Lokalita: PRAHA
- Dispozice: 2+1, 3+kk, 3+1 a od 60 m²
- Max. cena (i s poplatky: energie, voda, teplo atd.): 31 000 Kč
- Poplatky „na osobu“ počítat × 2 (jsme dva)
- Žádné spolubydlení / pronájem pokoje

PRAVIDLA
- Scraping s rozumnou frekvencí, jen pro osobní použití, data dál nešířit
- Kód piš kompletní a připravený ke spuštění, s návodem krok za krokem (nejsem programátor)
- Tajné klíče (Supabase, CallMeBot, GitHub token) jen přes GitHub Secrets / cron-job.org, nikdy do kódu ani do chatu
- Kód je v repozitáři github.com/Sebaksen/jdemebydlet, začni přečtením HANDOFF.md a README.md
```

---

## 2) Kde co běží

| Část | Kde | Poznámka |
|---|---|---|
| Kód | github.com/Sebaksen/jdemebydlet (veřejné repo, větev `main`) | |
| Dashboard | https://sebaksen.github.io/jdemebydlet | GitHub Pages z `main` / `docs` |
| Databáze | Supabase, projekt `zwffzxypfeusrhnrojpv` (JDEMEBYDLET.CZ) | přihlášení přes GitHub |
| Spouštění | cron-job.org, job „jdemebydlet scraper“, každých 15 min | POST na GitHub API `workflow_dispatch` |
| WhatsApp | CallMeBot, 2 příjemci (Sebastian, Lucka) | |

**Uživatelé dashboardu (Supabase Auth, registrace vypnuté):** sebikend@gmail.com (Sebastian), ldobsickova@gmail.com (Lucka).

**GitHub Secrets:** `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `CALLMEBOT_1_PHONE`, `CALLMEBOT_1_KEY`, `CALLMEBOT_2_PHONE`, `CALLMEBOT_2_KEY`.
**GitHub Variables:** `DASHBOARD_URL`, `MAX_TOTAL=31000` (volitelně `MIN_AREA`).
**Veřejné (smí být v kódu):** Supabase publishable key `sb_publishable__x1P7NQoXURn_8SHJVd_TQ_kAFdwPrh` v `docs/index.html`.

**cron-job.org nastavení:**
- URL `https://api.github.com/repos/Sebaksen/jdemebydlet/actions/workflows/scrape.yml/dispatches`, metoda POST, body `{"ref":"main"}`
- Hlavičky: `Accept: application/vnd.github+json`, `Authorization: Bearer <fine-grained PAT>`, `X-GitHub-Api-Version: 2022-11-28`, `Content-Type: application/json`
- Token: fine-grained PAT `jdemebydlet-cron`, jen repo jdemebydlet, Actions: Read and write. **Byl vložen do chatu → doporučuji ho na GitHubu smazat, vygenerovat nový a vyměnit v cron-job.org.**
- Důvod: plánovač GitHubu (`schedule:` ve workflow) u tohoto repa nespouštěl běhy. `schedule:` je ve workflow ponechaný jako záloha.

---

## 3) Struktura kódu

| Soubor | Účel |
|---|---|
| `scraper/main.py` | hlavní běh: portály → detail → extrakce → Supabase → WhatsApp. `SOURCES` = pořadí priority pro deduplikaci. `PARSER_VERSION = 8` (zvýšení = přepočet starých záznamů, max 120 na portál a běh). |
| `scraper/extract.py` | pravidlové čtení poplatků, kauce a provize z textu (po větách, nejbližší klíčové slovo, „/os“ × 2, rozpisy „z toho“ se nesčítají, strukturovaná pole portálu mají přednost) |
| `scraper/sreality.py` | API `/api/v1/estates/search` a `/api/v1/estates/{id}`; fotky potřebují `?fl=res,749,562,3\|shr,,20\|jpg,90` |
| `scraper/bezrealitky.py` | GraphQL `api.bezrealitky.cz/graphql/`, detail z `__NEXT_DATA__`; pole `roommate` = spolubydlení |
| `scraper/ulovdomov.py` | POST `ud.api.ulovdomov.cz/v2/offer/find`, detail `__NEXT_DATA__` → `offer.data` |
| `scraper/idnes.py` | HTML výpisy po dispozicích, detail dt/dd + GPS |
| `scraper/realitymix.py` | HTML výpis `/vypis-nabidek/`, karty `.advert-item` s `data-meta-listing` |
| `scraper/reality.py` | **nové (11. 12.), ještě neověřené naostro.** HTML po obvodech Praha 1–10, stránky `?g=N-0-0`, pauza 2,5 s (server při rychlých dotazech vrací prázdno) |
| `scraper/send_test.py` | testovací WhatsApp (workflow s inputem `test_message`) |
| `supabase/schema.sql` | tabulky `listings` (generovaný sloupec `total`, `dup_of`, `parser_version`…) a `reactions` (hlasy + poznámky), RLS + granty |
| `docs/index.html` | dashboard: seznam / swipe / mapa, záložky (Všechny, ⭐ Náš výběr, 💚 Líbí se oběma, 👍 Líbí se mně, 🆕 Nehodnocené mnou, 👎 Zamítnuté), posuvníky cena 15–31 tis. a plocha 60–120 m², 👍/👎 emoji, panel „Odkud jsou údaje“ |
| `tests/test_extract.py` | 33 testů na reálných textech inzerátů, `python tests/test_extract.py` |
| `.github/workflows/scrape.yml` | workflow, timeout 30 min, concurrency group `scraper` |

**Logika běhu:** první běh portálu (nebo víc než 40 nových) je tichý = bez WhatsApp. Inzerát nevidaný přes 2 h → `active=false` (jen když byl výpis kompletní). Spolubydlení se vyřazuje (`is_roommate`), ale „vhodné i pro spolubydlení“ zůstává. Duplicita: stejná dispozice, plocha ±3 m², nájem ±1 500 Kč, do 300 m (bez GPS stejná ulice a přísnější tolerance).

---

## 4) Stav dat (11. 12. 15:25)

757 unikátních aktivních bytů + 405 duplicit. Do 31 000 Kč s jistě spočítanými poplatky: 443.
Na přepočet na verzi 8 čekalo 234 starších (Sreality 171, iDNES 61), dopočítávají je běžící běhy.

---

## 5) Otevřené body / další kroky

1. **Ověřit Reality.cz** po prvních bězích: log „Reality.cz: ve výpisu N vyhovujících bytů“, jestli se zobrazují fotky (možná blokují hotlinking), jestli sedí soukromník/RK.
2. **Vyměnit GitHub token** v cron-job.org (starý byl v chatu).
3. Zkontrolovat, že běhy v Actions naskakují každých 15 min a po dopočítání trvají jen pár minut.
4. Nové pravidlo kauce „2násobek nájmu s poplatky“ se uplatní jen u nových inzerátů. U starších až při dalším zvýšení `PARSER_VERSION`.
5. GitHub po 60 dnech bez commitu vypíná workflow → v Actions dát **Enable workflow**.

## 6) Jak pracovat s novým Claudem
- Kód: požádej Clauda, ať si přidá repo `Sebaksen/jdemebydlet` (nebo mu pošli odkaz) a přečte `HANDOFF.md` + `README.md`.
- Push z Claude Code session vyžaduje propojení GitHubu na novém účtu (claude.ai → Settings → Connectors / GitHub).
- Do Supabase SQL editoru a do GitHub/cron-job.org formulářů tajné klíče zadávej vždy sám.
