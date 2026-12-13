"""LIFE//OS live connector: protocol handling and the trader_live_status tool."""
import json

from app.lifeos_mcp import Tool, handle, handle_body


def _tools():
    return [Tool("t", "T", "test", lambda a: {"ok": True, "n": 1})]


def test_initialize_and_list():
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, _tools())
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in r["result"]["capabilities"]
    r = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, _tools())
    assert r["result"]["tools"][0]["annotations"]["readOnlyHint"] is True


def test_notification_gets_202():
    assert handle_body({"jsonrpc": "2.0", "method": "notifications/initialized"}, _tools()) == (202, None)


def test_call_and_errors():
    r = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "t"}}, _tools())
    assert r["result"]["structuredContent"] == {"ok": True, "n": 1}
    assert json.loads(r["result"]["content"][0]["text"])["n"] == 1
    r = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope"}}, _tools())
    assert r["error"]["code"] == -32602
    bad = [Tool("b", "B", "boom", lambda a: 1 / 0)]
    r = handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "b"}}, bad)
    assert r["result"]["isError"] is True
    assert handle({"jsonrpc": "2.0", "id": 6, "method": "foo"}, _tools())["error"]["code"] == -32601


def test_endpoint_requires_token(monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.main import app
    c = TestClient(app)
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
    assert c.post("/mcp/whatever", json=init).status_code == 404          # disabled without token
    monkeypatch.setenv("LIFEOS_MCP_TOKEN", "x" * 30)
    assert c.post("/mcp/wrong-token-wrong-token-xx", json=init).status_code == 404
    r = c.post("/mcp/" + "x" * 30, json=init)
    assert r.status_code == 200 and r.json()["result"]["serverInfo"]["name"] == "lifeos-live"
    r = c.post("/mcp/" + "x" * 30, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                          "params": {"name": "trader_live_status", "arguments": {}}})
    res = r.json()["result"]
    assert res["isError"] is False, res
    data = res["structuredContent"]
    assert data["paper_only"] is True and data["live_trading"] is False
    assert data["accounts"][0]["main"] is True
    assert "equity" in data["accounts"][0] and isinstance(data["equity_curve"], list)


def test_quoten_summary(monkeypatch):
    import time

    from app.api import mcp_live
    now = time.time()
    fake = {
        "/api/stats": {"total": {"n": 10, "won": 7, "expected": 7.4, "priced": 5, "profit": 0.5}, "open": 3,
                       "picks": {"safe": {"name": "Sicherste Tipps", "n": 4, "won": 3, "expected": 3.1, "profit": 5.0, "open": 1}},
                       "recent": []},
        "/api/data": {"generated": "x", "games": [{"home": "A", "away": "B", "t": now + 3600, "tips": [
            {"label": "Über 1,5 Tore", "p": 0.8, "price": 1.3, "ev": 0.03, "chk": False}]}],
            "today": {"day": "2026-12-12", "picks": [{"pf": "kombi", "p": 0.5, "status": "open", "legs": [1, 2, 3]}]}},
    }
    monkeypatch.setattr(mcp_live, "_qr_get", lambda p: fake[p])
    r = mcp_live.quoten_live({})
    assert r["balance"]["hit_pct"] == 70.0 and r["value_tips_now"] == 1
    assert r["virtual_book"]["safe"]["profit_eur"] == 5.0 and r["today"]["picks"][0]["pf"] == "kombi"
    monkeypatch.setenv("QUOTEN_URL", "http://127.0.0.1:1")
    assert any(t.name == "quoten_live_status" for t in mcp_live._tools())


def test_lifeos_overview_tool_only_with_token(monkeypatch):
    from app.api import mcp_live
    monkeypatch.delenv("LIFEOS_INTERNAL_TOKEN", raising=False)
    assert not any(t.name == "lifeos_overview" for t in mcp_live._tools())
    monkeypatch.setenv("LIFEOS_INTERNAL_TOKEN", "x" * 48)
    assert any(t.name == "lifeos_overview" for t in mcp_live._tools())


def test_tool_can_attach_image_content():
    from app.lifeos_mcp import Tool, handle
    t = Tool("pics", "Pics", "d", lambda a: {"n": 1, "_content": [{"type": "image", "data": "AAAA", "mimeType": "image/jpeg"}]})
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "pics"}}, [t])["result"]
    assert r["content"][0]["type"] == "text" and r["content"][1]["type"] == "image"
    assert "_content" not in r["structuredContent"] and r["structuredContent"]["n"] == 1


def test_notes_tools_only_with_token(monkeypatch):
    from app.api import mcp_live
    monkeypatch.delenv("LIFEOS_INTERNAL_TOKEN", raising=False)
    assert not any(t.name.startswith("lifeos_note") for t in mcp_live._tools())
    monkeypatch.setenv("LIFEOS_INTERNAL_TOKEN", "x" * 48)
    names = {t.name for t in mcp_live._tools()}
    assert {"lifeos_notes", "lifeos_note_pages"} <= names


def test_write_tools_registered_and_marked(monkeypatch):
    from app.api import mcp_live
    monkeypatch.setenv("LIFEOS_INTERNAL_TOKEN", "x" * 48)
    tools = {t.name: t for t in mcp_live._tools()}
    for n in ("lifeos_add_exam", "lifeos_add_homework", "lifeos_add_grade", "lifeos_add_flashcards", "lifeos_complete_task",
              "lifeos_add_project", "lifeos_project_log", "lifeos_add_milestone"):
        assert n in tools and tools[n].spec()["annotations"]["readOnlyHint"] is False
    assert tools["lifeos_notes"].spec()["annotations"]["readOnlyHint"] is True
