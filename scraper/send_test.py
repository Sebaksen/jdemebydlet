"""Testovací WhatsApp zpráva oběma příjemcům (spouští se ručně z GitHub Actions)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import main  # noqa: E402

print(f"Příjemců s vyplněným číslem a klíčem: {len(main.RECIPIENTS)}")
if not main.RECIPIENTS:
    sys.exit("Chybí CALLMEBOT_1_* / CALLMEBOT_2_* v GitHub Secrets.")

rows = main.sb("GET", "listings?select=*&active=eq.true&dup_of=is.null"
                      f"&total=lte.{main.MAX_TOTAL}&fees_status=neq.neuvedeno&order=first_seen.desc&limit=1")
text = "✅ JDEMEBYDLET: testovací zpráva – takhle vám budou chodit nové byty.\n\n"
text += main.message_for(rows[0]) if rows else "(v databázi zatím není žádný byt na ukázku)"
main.send_whatsapp(text)
print("Odesláno.")
