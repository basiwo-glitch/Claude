import re
import zipfile
from pathlib import Path

from docx import Document
from openpyxl import load_workbook

from vorlagenshop import produkt

SITE = Path(produkt.__file__).parent / "site"


def test_zip_enthaelt_alle_dateien(tmp_path):
    z = produkt.baue(tmp_path)
    namen = zipfile.ZipFile(z).namelist()
    assert len([n for n in namen if n.endswith(".docx")]) == 12
    assert any(n.endswith("Kalkulation.xlsx") for n in namen)
    assert any(n.endswith("LIES_MICH.txt") for n in namen)


def test_vierzig_prompts():
    assert sum(len(p) for p in produkt.PROMPTS.values()) == 40


def test_word_dateien_lesbar_und_mit_platzhaltern(tmp_path):
    produkt.baue(tmp_path)
    for f in (tmp_path / "_inhalt").glob("*.docx"):
        text = "\n".join(p.text for p in Document(f).paragraphs)
        assert len(text) > 200, f.name
    rechnung = Document(tmp_path / "_inhalt" / "04_Rechnung_Kleinunternehmer.docx")
    assert any("§ 19 UStG" in p.text for p in rechnung.paragraphs)


def test_excel_formeln(tmp_path):
    produkt.baue(tmp_path)
    wb = load_workbook(tmp_path / "_inhalt" / "Kalkulation.xlsx")
    assert wb.sheetnames == ["Stundensatz", "Angebotskalkulation", "Offene Posten"]
    assert wb["Stundensatz"]["B21"].value == "=B20*(1+B16/100)"
    assert wb["Angebotskalkulation"]["H2"].value == "=Stundensatz!$B$21"
    assert "9,5" in wb["Offene Posten"]["I5"].value


def test_website_links_existieren():
    for html in SITE.glob("*.html"):
        for ziel in re.findall(r'href="([^"#:]+\.(?:html|css))"', html.read_text(encoding="utf-8")):
            assert (SITE / ziel).exists(), f"{html.name} -> {ziel}"


def test_rechner_formel_wie_excel():
    js = (SITE / "stundensatz-rechner.html").read_text(encoding="utf-8")
    assert 'wert("quote") / 100' in js and "1 + wert(\"gewinn\") / 100" in js
