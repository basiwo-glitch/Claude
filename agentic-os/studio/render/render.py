#!/usr/bin/env python3
"""Motion Studio Renderer: Storyboard (JSON) -> Hochkant-Video (1080x1920, MP4).

Aufruf:
    python agentic-os/studio/render/render.py <storyboard.json> [ausgabe.mp4]
    python agentic-os/studio/render/render.py <storyboard.json> --pruefen   # nur validieren

Braucht: Python-Paket "playwright" mit Chromium sowie "ffmpeg" im PATH.
Das Video hat eine stumme Tonspur; Sound oder Voiceover kommt beim Posten dazu.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
TYPEN = {
    "hook": {"text"},
    "punkt": {"titel"},
    "zahl": {"wert", "label"},
    "outro": {"text"},
}
MAX_ZEICHEN = {"hook": 70, "titel": 48, "text": 130, "label": 40, "outro": 60}


def pruefe(sb: dict) -> list[str]:
    """Gibt eine Liste von Problemen zurück (leer = alles in Ordnung)."""
    fehler: list[str] = []
    szenen = sb.get("szenen")
    if not isinstance(szenen, list) or not szenen:
        return ["'szenen' fehlt oder ist leer"]
    for i, s in enumerate(szenen, 1):
        typ = s.get("typ")
        if typ not in TYPEN:
            fehler.append(f"Szene {i}: unbekannter typ {typ!r} (erlaubt: {', '.join(TYPEN)})")
            continue
        for feld in TYPEN[typ] - s.keys():
            fehler.append(f"Szene {i} ({typ}): Feld '{feld}' fehlt")
        try:
            d = float(s.get("dauer", 0))
            if not 0.8 <= d <= 12:
                fehler.append(f"Szene {i}: dauer {d}s liegt außerhalb 0.8–12s")
        except (TypeError, ValueError):
            fehler.append(f"Szene {i}: dauer ist keine Zahl")
        if typ == "zahl":
            try:
                float(s.get("wert"))
            except (TypeError, ValueError):
                fehler.append(f"Szene {i}: wert ist keine Zahl")
        for feld, grenze in MAX_ZEICHEN.items():
            schluessel = "text" if feld in ("hook", "outro") else feld
            if feld in ("hook", "outro") and typ != feld:
                continue
            if feld == "text" and typ in ("hook", "outro"):
                continue
            wert = s.get(schluessel)
            if isinstance(wert, str) and len(wert.replace("*", "")) > grenze:
                fehler.append(f"Szene {i}: '{schluessel}' hat {len(wert)} Zeichen (max. {grenze}) – läuft sonst aus dem Bild")
    if szenen and szenen[0].get("typ") != "hook":
        fehler.append("Die erste Szene sollte vom typ 'hook' sein")
    gesamt = sum(float(s.get("dauer", 0) or 0) for s in szenen if isinstance(s.get("dauer", 0), (int, float)))
    if gesamt > 90:
        fehler.append(f"Gesamtlänge {gesamt:.1f}s ist länger als 90s")
    return fehler


def rendere(sb: dict, ziel: Path) -> float:
    from playwright.sync_api import sync_playwright

    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg wurde nicht gefunden.")
    fps = int(sb.get("fps", 30))
    ziel.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        seite = browser.new_page(viewport={"width": 540, "height": 960}, device_scale_factor=2)
        seite.goto((HIER / "template.html").as_uri())
        dauer = seite.evaluate("sb => loadStoryboard(sb)", sb)
        bilder = round(dauer * fps)
        ff = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y",
             "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
             "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
             "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", str(ziel)],
            stdin=subprocess.PIPE,
        )
        try:
            for n in range(bilder):
                seite.evaluate("t => renderAt(t)", n / fps)
                ff.stdin.write(seite.screenshot(type="jpeg", quality=92))
        finally:
            ff.stdin.close()
            code = ff.wait()
            browser.close()
    if code != 0:
        raise SystemExit(f"ffmpeg ist mit Code {code} abgebrochen.")
    return dauer


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    quelle = Path(args[0])
    sb = json.loads(quelle.read_text(encoding="utf-8"))
    fehler = pruefe(sb)
    if fehler:
        print("Storyboard hat Probleme:")
        for f in fehler:
            print("  -", f)
        return 1
    if "--pruefen" in argv:
        print("Storyboard ist in Ordnung.")
        return 0
    ziel = Path(args[1]) if len(args) > 1 else quelle.with_suffix(".mp4")
    dauer = rendere(sb, ziel)
    print(f"Fertig: {ziel} ({dauer:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
