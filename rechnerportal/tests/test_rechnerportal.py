import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from rechnerportal import bauen as b

HIER = Path(__file__).resolve().parent


def cfg(**extra):
    c = json.loads((b.HIER / "einstellungen.json").read_text(encoding="utf-8"))
    c["betreiber"] = {"name": "Test GmbH", "strasse": "Weg 1", "ort": "12345 Ort", "email": "a@b.de"}
    c.update(extra)
    return c


def test_bauen_erzeugt_alle_seiten(tmp_path):
    alle, warnungen = b.bauen(cfg(), tmp_path, dt.date(2026, 12, 9))
    assert len(alle) >= 30
    for s in alle:
        assert (tmp_path / f"{s['slug']}.html").exists()
    for f in ("index.html", "impressum.html", "datenschutz.html", "sitemap.xml", "robots.txt", "rechner.js", "style.css"):
        assert (tmp_path / f).exists(), f
    assert not any(w.startswith("Impressum") for w in warnungen)
    sitemap = (tmp_path / "sitemap.xml").read_text()
    assert sitemap.count("<url>") == len(alle) + 1


def test_titel_und_beschreibungen_eindeutig(tmp_path):
    b.bauen(cfg(), tmp_path, dt.date(2026, 12, 9))
    titel, beschr = set(), set()
    for p in tmp_path.glob("*.html"):
        t = p.read_text(encoding="utf-8")
        titel.add(re.search(r"<title>(.*?)</title>", t).group(1))
        beschr.add(re.search(r'name="description" content="(.*?)"', t).group(1))
    seiten = len(list(tmp_path.glob("*.html")))
    assert len(titel) == seiten
    assert len(beschr) == seiten


def test_interne_links_gueltig(tmp_path):
    b.bauen(cfg(), tmp_path, dt.date(2026, 12, 9))
    for p in tmp_path.glob("*.html"):
        for ziel in re.findall(r'href="([^"#:]+\.html)', p.read_text(encoding="utf-8")):
            assert (tmp_path / ziel).exists(), f"{p.name} -> {ziel}"


def test_werbung_nur_wenn_konfiguriert(tmp_path):
    b.bauen(cfg(), tmp_path, dt.date(2026, 12, 9))
    seite = (tmp_path / "stundensatz-maler.html").read_text(encoding="utf-8")
    assert "Büro-Kit" not in seite and "Anzeige" not in seite
    c = cfg(buerokit={"url": "https://example.com/kaufen", "preis": "39 €"}, auftragsassistent_url="https://example.com/a")
    c["partnerlinks"][0]["url"] = "https://example.com/partner"
    b.bauen(c, tmp_path, dt.date(2026, 12, 9))
    seite = (tmp_path / "stundensatz-maler.html").read_text(encoding="utf-8")
    assert "https://example.com/kaufen" in seite and "Auftragsassistent" in seite
    assert 'rel="sponsored nofollow noopener"' in seite and "Anzeige" in seite
    farbe = (tmp_path / "farbbedarf-rechner.html").read_text(encoding="utf-8")
    assert "example.com/partner" not in farbe  # Partnerlink nur in passenden Kategorien


def test_warnungen(tmp_path):
    c = cfg()
    c["betreiber"]["email"] = ""
    _, w = b.bauen(c, tmp_path, dt.date(2027, 1, 2))
    assert any(x.startswith("Impressum") for x in w)
    assert any("Basiszinssatz ab 2027-01-01" in x for x in w)


@pytest.mark.skipif(shutil.which("node") is None, reason="node nicht installiert")
def test_rechenlogik_js():
    subprocess.run(["node", str(HIER / "rechner_test.js")], check=True)
