---
name: merken
description: Speichert etwas dauerhaft im Second Brain. Nutzen bei "/merken", "merk dir", "speicher das", "notier" – und von selbst, wenn der Nutzer eine Entscheidung, Vorliebe, ein Ziel oder einen Projektstand nennt.
---

# Merken

Das zu Merkende steht im Argument oder ergibt sich aus dem Gespräch.

1. **Einordnen** (Pfade unter `agentic-os/brain/`):
   - über die Person, Vorlieben, Ziele → `ich.md`
   - zu einem Projekt → `projekte/<name>.md` (Abschnitt Stand, Regeln oder Offen)
   - Entscheidung mit Begründung → `entscheidungen.md`
   - Lektion → `gelerntes.md`
   - passt nirgends → `inbox.md`
2. **Zieldatei lesen.** Steht es schon da: nichts tun. Widerspricht es einem Eintrag:
   den alten ersetzen, nicht beide stehen lassen.
3. **Eintragen:** eine Zeile `- JJJJ-MM-TT: <Tatsache in einem Satz>`, in den Worten des Nutzers.
4. **Neue Datei?** Dann eine Zeile in `INDEX.md` ergänzen. Neues Projekt → Skill `neues-projekt`.
5. **Bestätigen** in einem Satz: was und wohin.

## Nicht speichern

Passwörter, API-Schlüssel, Tokens, Bank- und Ausweisdaten. Sag stattdessen in einem Satz,
dass das nicht ins Repo gehört, und notiere höchstens, wo es liegt.
`ich.md` bleibt unter 40 Zeilen – Längeres gehört in eine eigene Datei.
