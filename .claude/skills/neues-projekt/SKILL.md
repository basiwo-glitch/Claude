---
name: neues-projekt
description: Legt ein neues Projekt in der Kommandozentrale an – Zeile im Register und Steckbrief im Second Brain. Nutzen bei "/neues-projekt", "neues Projekt", "ich starte gerade …".
---

# Neues Projekt

1. Kläre aus Argument oder Gespräch: Name, Ziel in einem Satz, wo es liegt (Ordner, Repo, Server).
   Fehlt das Ziel, frag einmal danach.
2. Lege `agentic-os/brain/projekte/<name-klein-mit-bindestrich>.md` an:

```
# <Name>

## Ziel
- JJJJ-MM-TT: <ein Satz>

## Stand
- JJJJ-MM-TT: angelegt.

## Regeln

## Offen
- <erster nächster Schritt>
```

3. Ergänze eine Zeile in `agentic-os/projekte/REGISTER.md` und eine in `agentic-os/brain/INDEX.md`.
4. Führe `python agentic-os/tools/os_check.py` aus und behebe gemeldete Fehler.
5. Bestätige in einem Satz und nenne den ersten nächsten Schritt.
