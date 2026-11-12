---
name: rueckblick
description: Wochenrückblick – räumt das Second Brain auf, aktualisiert das Projektregister und wertet das Motion Studio aus. Nutzen bei "/rueckblick", "Wochenrückblick", "räum das Gedächtnis auf".
---

# Wochenrückblick

1. **Inbox leeren.** Jede Zeile aus `agentic-os/brain/inbox.md` in die passende Datei
   einsortieren (Regeln wie im Skill `merken`), danach die Inbox bis auf die Überschrift leeren.
2. **Aufräumen.** In `agentic-os/brain/` Doppeltes zusammenführen und Überholtes ersetzen.
   Erledigte Punkte unter „Offen“ streichen. Nichts löschen, was noch gilt.
3. **Register.** `git log --since="7 days ago" --oneline` ansehen und in
   `agentic-os/projekte/REGISTER.md` Status und nächsten Schritt je Projekt aktualisieren.
4. **Studio.** Stehen neue Zahlen in `agentic-os/studio/auswertung/zahlen.md`, den Agenten
   `studio-analyst` starten.
5. **Prüfen.** `python agentic-os/tools/os_check.py`
6. **Bericht:** was diese Woche fertig wurde, was hängt, die drei wichtigsten Schritte für
   nächste Woche. Höchstens 12 Zeilen.
