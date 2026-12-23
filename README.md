# JDEMEBYDLET.CZ – návod ke zprovoznění

Hlídač pronájmů v Praze (2+1, 3+kk, 3+1, od 60 m², nájem + poplatky max. 31 000 Kč).
Scraper běží na GitHub Actions každých 15 min a uvnitř běhu kontroluje nejnovější inzeráty zhruba po 5 minutách, data jsou v Supabase, dashboard je na GitHub Pages a nové byty chodí na WhatsApp přes CallMeBot.

## Co je kde
| Soubor | K čemu |
|---|---|
| `supabase/schema.sql` | tabulky v databázi |
| `scraper/main.py` | hlavní skript (Sreality → Supabase → WhatsApp) |
| `scraper/sreality.py` | stahování ze Sreality (API /api/v1) |
| `scraper/bezrealitky.py` | stahování z Bezrealitky (GraphQL API + data stránky) |
| `scraper/ulovdomov.py` | stahování z UlovDomov (API + data stránky) |
| `scraper/idnes.py` | stahování z iDNES Reality (HTML) |
| `scraper/realitymix.py` | stahování z Realitymix (HTML) |
| `scraper/reality.py` | stahování z Reality.cz (HTML, po obvodech Prahy) |
| `scraper/extract.py` | přesné čtení poplatků, kauce a provize (strukturovaná pole → text po větách) |
| `tests/test_extract.py` | testy na skutečných textech inzerátů (`python tests/test_extract.py`) |
| `.github/workflows/scrape.yml` | spouštění každých 15 minut |
| `docs/index.html` | dashboard |

## 1) Supabase – databáze
1. Otevři supabase.com → tvůj projekt → **SQL Editor** → **New query**.
2. Vlož celý obsah `supabase/schema.sql` a dej **Run**. Mělo by se objevit „Success“.

## 2) Supabase – účty pro tebe a Lucku
1. **Authentication → Users → Add user → Create new user**.
2. Zadej svůj e-mail a heslo a zaškrtni **Auto Confirm User**. Totéž udělej pro Lucku.
3. **Authentication → Sign In / Providers** → vypni **Allow new users to sign up**, aby se nikdo další nemohl registrovat.

## 3) Supabase – klíče
**Project Settings → API Keys** (popř. **Data API**). Opiš si:
- **Project URL** (např. `https://abcd1234.supabase.co`)
- **Publishable key** (`sb_publishable_…`, u starších projektů „anon public“) → patří do dashboardu, smí být veřejný
- **Secret key** (`sb_secret_…`, u starších „service_role“) → **TAJNÝ**, jen do GitHub Secrets

## 4) GitHub – tajné klíče
V repozitáři **Settings → Secrets and variables → Actions**:

Záložka **Secrets** → **New repository secret**:
| Název | Hodnota |
|---|---|
| `SUPABASE_URL` | Project URL |
| `SUPABASE_SERVICE_KEY` | Secret key |
| `CALLMEBOT_1_PHONE` | tvoje číslo, např. `+420777123456` |
| `CALLMEBOT_1_KEY` | tvůj CallMeBot API klíč |
| `CALLMEBOT_2_PHONE` | Lucčino číslo (až bude mít klíč) |
| `CALLMEBOT_2_KEY` | Lucčin CallMeBot klíč |

Záložka **Variables** → **New repository variable**:
| Název | Hodnota |
|---|---|
| `DASHBOARD_URL` | `https://TVUJ-GITHUB-USERNAME.github.io/jdemebydlet` |
| `MAX_TOTAL` | `31000` |

## 5) Dashboard
1. V repozitáři otevři `docs/index.html` → ikona tužky (Edit).
2. Nahoře v bloku NASTAVENÍ vyplň `SUPABASE_URL`, `SUPABASE_KEY` (publishable key) a do `NAMES` vaše dva e-maily. → **Commit changes**.
3. **Settings → Pages** → Source: **Deploy from a branch** → Branch **main**, složka **/docs** → Save.
4. Za 1–2 minuty dashboard běží na `https://TVUJ-GITHUB-USERNAME.github.io/jdemebydlet`.

## 6) První spuštění
1. **Actions** → **Hlídač pronájmů** → **Run workflow**.
2. Klikni na běh a pak na „Spustit scraper“. V logu uvidíš, kolik inzerátů se načetlo.
3. Prvních pár běhů jen plní databázi (cca 200 nových bytů na běh) a WhatsApp zatím neposílá, jinak by vám přišly stovky zpráv. Jakmile je databáze naplněná, chodí zpráva u každého nového bytu.

## Portály a duplicity
Scraper prochází Sreality, Bezrealitky, UlovDomov, iDNES Reality, Realitymix a Reality.cz (Bazoš ne; Ceskereality.cz blokuje roboty). Stejný byt na víc portálech (stejná dispozice, plocha ±3 m², nájem ±1 500 Kč, do 300 m) se v dashboardu ukáže jako jedna karta s odkazy na všechny portály a na WhatsApp přijde jen jednou.

## Dashboard
- **📋 Seznam** – karty s velkými tlačítky ✕ (nechci) a ♥ (chci), u každé vidíš i hlas toho druhého
- **🔥 Swipe** – byty po jednom jako Tinder: doprava = chci, doleva = nechci, ťuknutí = další fotka, ↺ = vrátit
- **🗺️ Mapa**
- Záložky: Všechny / ⭐ Náš výběr (aspoň jeden ♥, nikdo ✕) / 💚 Líbí se oběma / 🆕 Nehodnocené mnou / 👎 Zamítnuté
- „Odkud jsou údaje“ u každé karty ukazuje přesnou větu z inzerátu, ze které se vzaly poplatky, kauce a provize

## Jak funguje třídění
**Poplatky** se vytahují z parametrů a popisu inzerátu (poplatky, zálohy, služby, energie, voda, teplo…):
- `znamé`: částka je v inzerátu a celková cena = nájem + poplatky
- `částečně`: částka je uvedená, ale něco se platí „dle spotřeby“ (typicky elektřina)
- `v ceně`: inzerát píše „včetně poplatků“
- `neuvedeno`: o poplatcích není nic. Takový byt se ukáže s ⚠️, protože celkovou cenu nejde ověřit (v dashboardu ho skryješ filtrem).

Byty, kde nájem + známé poplatky přesáhnou 31 000 Kč, se na WhatsApp neposílají a dashboard je ve výchozím stavu nezobrazuje.

**Provize:**
- 🟢 **bez**: soukromý inzerent, nebo text říká „bez provize“ / „od majitele“
- 🔴 **s provizí**: text zmiňuje provizi nebo zprostředkování (částka se vytáhne, pokud je uvedená)
- 🟡 **nejasné**: inzeruje RK a o provizi nic nepíše

## Když něco nejde
- **Scraper hlásí 0 inzerátů nebo HTTP chybu**: Sreality asi změnila API. Pošli log Claudovi.
- **Dashboard ukazuje „chyba“**: zkontroluj URL a klíč v `docs/index.html`.
- **Neodešla WhatsApp zpráva**: zkontroluj číslo (formát +420…) a API klíč v Secrets.
- GitHub po 60 dnech bez změn v repozitáři naplánované běhy vypne a pošle e-mail. Pak stačí v Actions kliknout **Enable workflow**.
