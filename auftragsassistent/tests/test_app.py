import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PFAD", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("ADMIN_TOKEN", "geheim-geheim-geheim")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("KI_AKTIV", raising=False)
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    import auftragsassistent.app as modul
    modul = importlib.reload(modul)
    return TestClient(modul.app)


def test_seiten(client):
    for pfad in ["/", "/demo", "/impressum", "/datenschutz", "/formular/demo", "/health"]:
        assert client.get(pfad).status_code == 200, pfad
    assert "Muster Haustechnik" in client.get("/formular/demo").text
    assert client.get("/formular/gibtsnicht").status_code == 404
    assert client.get("/formular/..%2Fapp").status_code == 404


def test_notfall_wird_erkannt(client):
    r = client.post("/api/anfrage/demo", json={"name": "Frau Meier", "kontakt": "040 999", "plz": "20095", "text": "Rohrbruch im Keller, das Wasser läuft!"})
    assert r.status_code == 200
    a = r.json()
    assert a["dringlichkeit"] == "notfall"
    assert a["gewerk"] == "Sanitär"
    assert a["im_einzugsgebiet"] is True
    assert "040 123456" in a["antwort_entwurf"]
    assert a["quelle"] == "regeln"


def test_heizung_ausserhalb_gebiet(client):
    a = client.post("/api/anfrage/demo", json={"name": "Herr K", "kontakt": "k@example.de", "plz": "80331", "text": "Unsere Gastherme ist alt, lohnt sich eine Wärmepumpe?"}).json()
    assert a["gewerk"] == "Heizung"
    assert a["dringlichkeit"] == "normal"
    assert a["im_einzugsgebiet"] is False
    assert "außerhalb" in a["antwort_entwurf"]


def test_validierung(client):
    assert client.post("/api/anfrage/demo", json={"name": "", "kontakt": "x", "text": "a"}).status_code == 422
    assert client.post("/api/anfrage/unbekannt", json={"name": "A", "kontakt": "abc", "text": "Hallo Welt"}).status_code == 404


def test_kontakt_und_liste(client):
    assert client.post("/api/kontakt", json={"name": "Max", "email": "max@example.de"}).json() == {"ok": True}
    client.post("/api/anfrage/demo", json={"name": "A", "kontakt": "abc", "text": "Bad sanieren bitte"})
    assert client.get("/api/anfragen/demo").status_code == 401
    assert client.get("/api/anfragen/demo?token=falsch").status_code == 401
    liste = client.get("/api/anfragen/demo?token=geheim-geheim-geheim").json()
    assert len(liste) == 1 and liste[0]["auswertung"]["gewerk"] == "Sanitär"


def test_drosselung(client, monkeypatch):
    import auftragsassistent.app as modul
    monkeypatch.setattr(modul, "LIMIT_PRO_STUNDE", 2)
    modul._aufrufe.clear()
    daten = {"name": "A", "kontakt": "abc", "text": "Bad sanieren bitte"}
    assert client.post("/api/anfrage/demo", json=daten).status_code == 200
    assert client.post("/api/anfrage/demo", json=daten).status_code == 200
    assert client.post("/api/anfrage/demo", json=daten).status_code == 429


def test_ki_pfad_mit_attrappe(monkeypatch):
    """Prüft den Claude-Aufruf ohne echtes Netz: Ergebnis wird übernommen, Gebiet selbst geprüft."""
    import types
    import anthropic
    from auftragsassistent import assistent

    aufrufe = {}

    class Attrappe:
        def __init__(self, **kw):
            self.messages = self

        def parse(self, **kw):
            aufrufe.update(kw)
            out = kw["output_format"](gewerk="Heizung", dringlichkeit="hoch", im_einzugsgebiet=True,
                                      zusammenfassung="Heizung defekt", fehlende_infos=["Baujahr"], antwort_entwurf="Hallo")
            return types.SimpleNamespace(stop_reason="end_turn", parsed_output=out)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(anthropic, "Anthropic", Attrappe)
    betrieb = __import__("json").load(open("auftragsassistent/betriebe/demo.json", encoding="utf-8"))
    a = assistent.auswerten(betrieb, assistent.Anfrage(name="A", kontakt="abc", plz="80331", text="Heizung kaputt"))
    assert a.quelle == "ki" and a.gewerk == "Heizung"
    assert a.im_einzugsgebiet is False
    assert aufrufe["model"] == assistent.MODEL
    assert "Muster Haustechnik" in aufrufe["system"][0]["text"]


def test_rechtstexte_aus_umgebung(client, monkeypatch):
    assert "[nicht eingetragen]" in client.get("/impressum").text
    monkeypatch.setenv("IMPRESSUM_NAME", "Erika <Muster>")
    monkeypatch.setenv("IMPRESSUM_ANSCHRIFT", "Musterweg 1|12345 Musterstadt")
    monkeypatch.setenv("IMPRESSUM_EMAIL", "kontakt@example.de")
    monkeypatch.setenv("IMPRESSUM_TELEFON", "0123 456")
    monkeypatch.setenv("IMPRESSUM_KLEINUNTERNEHMER", "ja")
    t = client.get("/impressum").text
    assert "Erika &lt;Muster&gt;" in t and "Musterweg 1<br>12345 Musterstadt" in t
    assert "§ 19 UStG" in t and "{{" not in t and "nicht eingetragen" not in t
    d = client.get("/datenschutz").text
    assert "Musterweg 1, 12345 Musterstadt" in d and "{{" not in d


def test_admin_seite_und_betriebs_token(client, tmp_path, monkeypatch):
    import json, shutil
    import auftragsassistent.app as modul
    shutil.copy(modul.BETRIEBE / "demo.json", tmp_path / "demo.json")
    b = json.loads((tmp_path / "demo.json").read_text(encoding="utf-8"))
    b["token"] = "kunde-token-1234567890"
    (tmp_path / "kunde.json").write_text(json.dumps(b), encoding="utf-8")
    monkeypatch.setattr(modul, "BETRIEBE", tmp_path)
    assert client.get("/admin/kunde").status_code == 200
    assert client.get("/admin/fehlt").status_code == 404
    assert client.get("/api/anfragen/kunde?token=kunde-token-1234567890").status_code == 200
    assert client.get("/api/anfragen/demo?token=kunde-token-1234567890").status_code == 401
    assert client.get("/api/anfragen/kunde?token=geheim-geheim-geheim").status_code == 200
