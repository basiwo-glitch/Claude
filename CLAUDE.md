# Agentic OS – Kommandozentrale

Dieses Repo ist die Kommandozentrale des Nutzers. Hier kommen Agenten, Skills, Projekte,
Tools und das Gedächtnis (Second Brain) an einem Ort zusammen. Antworte auf Deutsch.

## Immer geladen (klein halten!)

@agentic-os/brain/INDEX.md
@agentic-os/brain/ich.md
@agentic-os/projekte/REGISTER.md

Alles andere wird nur bei Bedarf gelesen. Das spart Tokens.

## Landkarte

| Bereich | Ort | Zweck |
|---|---|---|
| Agenten | `.claude/agents/` | Das Motion-Studio-Team (5 Agenten) |
| Skills | `.claude/skills/` | Befehle: `/start`, `/merken`, `/erinnern`, `/neues-projekt`, `/studio`, `/rueckblick` |
| Projekte | `agentic-os/projekte/` | Register + eine Steckbrief-Datei pro Projekt |
| Second Brain | `agentic-os/brain/` | Dauerhaftes Wissen über den Nutzer und seine Projekte |
| Motion Studio | `agentic-os/studio/` | Kanal-Konfiguration, Ideen, Produktionen, Auswertung, Renderer |
| Tools | `agentic-os/tools/` | Hilfsskripte (`os_check.py`) |
| Trading-Bot | `app/`, `tests/`, `deploy/` | Eigenes Projekt, siehe `README.md` |

## Second Brain – Regeln

1. **Erst nachsehen, dann fragen.** Bevor du den Nutzer nach etwas fragst, prüfe `INDEX.md`
   und lies die passende Datei. Frag nie nach etwas, das dort schon steht.
2. **Von selbst speichern.** Nennt der Nutzer etwas Dauerhaftes (Entscheidung, Vorliebe, Ziel,
   Zugangsweg, Stand eines Projekts, gelernte Lektion), trage es am Ende der Aufgabe ein –
   ohne Rückfrage, und erwähne in einem Satz, was du gespeichert hast.
3. **Wohin?** Über die Person → `ich.md`. Zu einem Projekt → `projekte/<name>.md`.
   Entscheidungen mit Begründung → `entscheidungen.md`. Was funktioniert hat oder schiefging →
   `gelerntes.md`. Unklar → `inbox.md`.
4. **Format:** eine Tatsache pro Zeile, mit Datum `- 2026-01-31: …`. Veraltetes ersetzen statt
   anhängen. Neue Datei → eine Zeile in `INDEX.md` ergänzen.
5. **Nie speichern:** Passwörter, API-Schlüssel, Tokens, Bank- oder Ausweisdaten. Das Repo ist
   kein Tresor. Notiere höchstens, *wo* ein Geheimnis liegt (z. B. „in `.env` auf dem Server“).
6. **Nur Gesagtes.** Trage ein, was der Nutzer gesagt oder bestätigt hat – keine Vermutungen.

## Arbeitsweise

- Der Nutzer arbeitet meist am iPhone oder iPad: Ergebnisse müssen ohne lokalen Rechner
  nutzbar sein (Web, Server, Dateien im Repo).
- Kurz antworten, Ergebnis zuerst. Bei mehrstufigen Aufgaben erst handeln, dann berichten.
- Änderungen immer auf einem Branch, nie direkt auf `main`.
- Nach Änderungen an der Struktur: `python agentic-os/tools/os_check.py` ausführen.

## Trading-Bot (app/)

- Nur Paper-Trading. Echtgeld-Funktionen werden nur nach ausdrücklicher Freigabe des Nutzers gebaut.
- Vor jedem Commit an `app/`: `python -m pytest -q tests`.
