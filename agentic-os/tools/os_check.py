#!/usr/bin/env python3
"""Prüft, ob die Kommandozentrale in sich stimmig ist.

Aufruf (aus dem Wurzelverzeichnis des Repos):  python agentic-os/tools/os_check.py
Beendet sich mit Code 1, wenn Fehler gefunden wurden.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
OS = WURZEL / "agentic-os"
BRAIN = OS / "brain"
GEHEIM = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|"
    r"(?i:passwor[dt]|api[_-]?key|secret|token)\s*[:=]\s*\S{8,})"
)
PFAD_IM_TEXT = re.compile(r"`((?:agentic-os|\.claude)/[^`<>*\s]+)`")


def frontmatter(datei: Path) -> dict[str, str]:
    text = datei.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    felder = {}
    for zeile in m.group(1).splitlines():
        if ":" in zeile and not zeile.startswith(" "):
            k, v = zeile.split(":", 1)
            felder[k.strip()] = v.strip()
    return felder


def main() -> int:
    fehler: list[str] = []
    hinweise: list[str] = []

    # 1. Agenten und Skills haben gültige Kopfzeilen
    agenten = sorted((WURZEL / ".claude" / "agents").glob("*.md"))
    for a in agenten:
        fm = frontmatter(a)
        if fm.get("name") != a.stem:
            fehler.append(f"{a.relative_to(WURZEL)}: 'name' fehlt oder passt nicht zum Dateinamen")
        if not fm.get("description"):
            fehler.append(f"{a.relative_to(WURZEL)}: 'description' fehlt")
    skills = sorted((WURZEL / ".claude" / "skills").glob("*/SKILL.md"))
    for s in skills:
        fm = frontmatter(s)
        if fm.get("name") != s.parent.name:
            fehler.append(f"{s.relative_to(WURZEL)}: 'name' fehlt oder passt nicht zum Ordner")
        if not fm.get("description"):
            fehler.append(f"{s.relative_to(WURZEL)}: 'description' fehlt")

    # 2. Jede Brain-Datei steht im Index, jeder Index-Eintrag existiert
    index = (BRAIN / "INDEX.md").read_text(encoding="utf-8")
    im_index = set(re.findall(r"^- `([^`]+)`", index, re.M))
    vorhanden = {p.relative_to(BRAIN).as_posix() for p in BRAIN.rglob("*.md")} - {"INDEX.md"}
    for f in sorted(vorhanden - im_index):
        fehler.append(f"brain/{f} fehlt in INDEX.md")
    for f in sorted(im_index - vorhanden):
        fehler.append(f"INDEX.md nennt brain/{f}, die Datei gibt es nicht")

    # 3. Imports und Pfadangaben in CLAUDE.md, Agenten und Skills zeigen auf echte Dateien
    claude_md = WURZEL / "CLAUDE.md"
    for imp in re.findall(r"^@(\S+)", claude_md.read_text(encoding="utf-8"), re.M):
        if not (WURZEL / imp).exists():
            fehler.append(f"CLAUDE.md importiert {imp}, die Datei gibt es nicht")
    for datei in [claude_md, *agenten, *skills]:
        for pfad in PFAD_IM_TEXT.findall(datei.read_text(encoding="utf-8")):
            if not (WURZEL / pfad.rstrip("/")).exists():
                fehler.append(f"{datei.relative_to(WURZEL)} verweist auf {pfad}, das gibt es nicht")

    # 4. Keine Geheimnisse, immer geladene Dateien bleiben klein
    for p in OS.rglob("*.md"):
        for nr, zeile in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if GEHEIM.search(zeile):
                fehler.append(f"{p.relative_to(WURZEL)}:{nr} sieht nach einem Geheimnis aus – entfernen")
    for name, grenze in (("brain/ich.md", 40), ("brain/INDEX.md", 60), ("projekte/REGISTER.md", 40)):
        n = len((OS / name).read_text(encoding="utf-8").splitlines())
        if n > grenze:
            hinweise.append(f"{name} hat {n} Zeilen (Ziel: höchstens {grenze}) – wird in jede Sitzung geladen")

    # 5. Kanal-Konfiguration
    offen = (OS / "studio" / "kanal.md").read_text(encoding="utf-8").count("OFFEN") - 1
    if offen > 0:
        hinweise.append(f"studio/kanal.md: {offen} Felder stehen noch auf OFFEN")

    print(f"Agenten: {len(agenten)} · Skills: {len(skills)} · Brain-Dateien: {len(vorhanden)}")
    for h in hinweise:
        print("Hinweis:", h)
    for f in fehler:
        print("FEHLER:", f)
    print("Alles in Ordnung." if not fehler else f"{len(fehler)} Fehler.")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
