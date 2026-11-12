---
name: studio
description: Startet das Motion Studio – produziert mit den fünf Studio-Agenten ein Video von der Idee bis zum Posting-Paket. Nutzen bei "/studio", "mach ein Video", "neues Video für den Kanal" oder wenn Video-Zahlen ausgewertet werden sollen.
---

# Motion Studio

Argumente (optional): ein Thema, `ideen` (nur Backlog füllen) oder `auswertung` (nur Analyst).

## Ablauf für ein Video

Führe die Schritte nacheinander aus – jeder Agent braucht das Ergebnis des vorigen.

1. **Backlog prüfen.** Lies `agentic-os/studio/ideen/backlog.md`. Gibt es weniger als 5 offene
   Ideen oder wurde ein neues Thema genannt, starte den Agenten `studio-scout`.
2. **Skript.** Starte `studio-autor` mit der gewünschten Idee (ohne Wunsch: die mit den meisten Punkten).
3. **Video.** Starte `studio-motion` mit dem Produktionsordner.
4. **Posting.** Starte `studio-publisher` mit dem Produktionsordner.
5. **Abschluss.** Trage in `agentic-os/brain/projekte/motion-studio.md` unter „Stand“ eine Zeile
   mit Datum und Videotitel ein und committe den Produktionsordner auf dem aktuellen Branch.

Gib jedem Agenten den genauen Pfad mit, an dem er arbeiten soll.

## Sonderfälle

- `ideen`: nur Schritt 1.
- `auswertung`: nur `studio-analyst` starten und sein Ergebnis zusammenfassen.
- Steht in `agentic-os/studio/kanal.md` die Nische auf `OFFEN`: einmal nach Nische und
  Zielgruppe fragen, die Antwort in `kanal.md` eintragen, dann weitermachen.

## Bericht am Ende

Hook, Länge, Pfad zum Video und die Caption – mehr nicht. Wurde nicht gerendert, sag das als Erstes.
