# Motion Studio

Ein Team aus fünf Agenten, das einen Faceless-Kanal mit animierten Hochkant-Videos betreibt.
Gestartet wird alles mit `/studio`.

## Das Team

| # | Agent | Aufgabe | Schreibt nach |
|---|---|---|---|
| 1 | `studio-scout` | Themen finden und bewerten | `ideen/backlog.md` |
| 2 | `studio-autor` | Hook und Skript schreiben | `produktion/<datum>-<slug>/skript.md` |
| 3 | `studio-motion` | Storyboard bauen, Video rendern | `…/storyboard.json`, `…/video.mp4` |
| 4 | `studio-publisher` | Caption, Hashtags, Posting-Zeit | `…/posting.md` |
| 5 | `studio-analyst` | Zahlen auswerten, Regeln ableiten | `auswertung/lernlog.md` |

## Ablauf eines Videos

1. Scout füllt den Backlog (mindestens 5 offene Ideen).
2. Autor nimmt die beste offene Idee und schreibt das Skript.
3. Motion baut daraus das Storyboard und rendert das Video.
4. Publisher schreibt das Posting-Paket.
5. Du postest das Video und trägst später die Zahlen in `auswertung/zahlen.md` ein.
6. Analyst wertet aus; seine Regeln im Lernlog lesen Scout und Autor beim nächsten Mal.

## Video von Hand rendern

```
python agentic-os/studio/render/render.py agentic-os/studio/vorlagen/storyboard.beispiel.json
```

Braucht das Python-Paket `playwright` mit Chromium und `ffmpeg`. Ergebnis: MP4 in 1080×1920
mit stummer Tonspur – Sound oder Voiceover fügst du beim Posten hinzu.

## Storyboard-Format

Szenentypen: `hook` (text), `punkt` (nummer, titel, text), `zahl` (wert, label, praefix, suffix),
`outro` (text, handle). Jede Szene hat eine `dauer` in Sekunden. `*Wort*` färbt ein Wort in der
Akzentfarbe. Vorlage: `vorlagen/storyboard.beispiel.json`.

## Grenzen

- Das Posten selbst passiert von Hand; hier ist keine Plattform-Anbindung eingebaut.
- Der Scout kann Trends nur recherchieren, wenn die Sitzung Websuche hat.
