# Agentic OS

Deine Kommandozentrale für Claude: Agenten, Skills, Projekte, Tools und Gedächtnis an einem Ort.
Öffne dieses Repo in Claude Code (auch im Browser am iPad) – `CLAUDE.md` und der Ordner
`.claude/` im Wurzelverzeichnis werden von selbst geladen.

## Die drei Bausteine

**1. Agentic OS** – `CLAUDE.md` legt Regeln und Landkarte fest, `projekte/REGISTER.md` führt alle
Projekte, die Skills sind deine Befehle.

**2. Motion Studio** – fünf Agenten, die einen Faceless-Kanal mit animierten Hochkant-Videos
betreiben, samt eigenem Renderer. Details: `studio/README.md`.

**3. Second Brain** – `brain/` speichert, was Claude über dich und deine Projekte wissen muss.
Nur drei kleine Dateien werden immer geladen, der Rest bei Bedarf. So musst du nichts doppelt
erklären und verbrauchst wenig Tokens.

## Befehle

| Befehl | Was passiert |
|---|---|
| `/start` | Überblick: Stand aller Projekte, offene Punkte, Vorschlag für heute |
| `/merken <text>` | Speichert etwas dauerhaft im Second Brain |
| `/erinnern <frage>` | Sucht im Second Brain |
| `/neues-projekt <name>` | Legt Register-Zeile und Steckbrief an |
| `/studio` | Produziert ein Video von der Idee bis zum Posting-Paket |
| `/studio ideen` · `/studio auswertung` | Nur Backlog füllen · nur Zahlen auswerten |
| `/rueckblick` | Wochenrückblick: aufräumen, Register aktualisieren, Studio auswerten |

## Erste Schritte

1. `agentic-os/studio/kanal.md` ausfüllen (Name, Nische, Zielgruppe) – oder `/studio` starten
   und die Rückfrage beantworten.
2. `agentic-os/brain/ich.md` um Vorlieben und Ziele ergänzen, oder einfach `/merken …` nutzen.
3. `/start` ausführen.

## Aufbau

```
CLAUDE.md                  Regeln + Landkarte (immer geladen)
.claude/agents/            studio-scout, -autor, -motion, -publisher, -analyst
.claude/skills/            start, merken, erinnern, neues-projekt, studio, rueckblick
agentic-os/
  brain/                   INDEX.md, ich.md, entscheidungen.md, gelerntes.md, inbox.md, projekte/
  projekte/REGISTER.md     alle Projekte auf einen Blick
  studio/                  kanal.md, ideen/, produktion/, auswertung/, vorlagen/, render/
  tools/os_check.py        prüft, ob alles zusammenpasst
```

## Wichtig

- Keine Passwörter oder API-Schlüssel im Second Brain ablegen – `os_check.py` warnt, wenn etwas danach aussieht.
- Das Second Brain ist nur so gut wie seine Einträge: Was nicht drinsteht, weiß Claude in der nächsten Sitzung nicht.
