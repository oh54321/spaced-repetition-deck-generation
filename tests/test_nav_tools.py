from __future__ import annotations

import httpx

from mochi_deckgen_mcp.tools import mochi_tools


def _tools_with_key(monkeypatch, handler):
    monkeypatch.setenv("MOCHI_API_KEY", "testkey")
    from mochi_deckgen_mcp.mochi.client import MochiClient

    original_init = MochiClient.__init__

    def patched_init(self, api_key, _transport=None):
        original_init(self, api_key, _transport=httpx.MockTransport(handler))

    monkeypatch.setattr(MochiClient, "__init__", patched_init)
    return {t["name"]: t["fn"] for t in mochi_tools.collect()}


def _paged_handler():
    # Page 1 returns a bookmark; page 2 returns the rest with no bookmark.
    page1 = {
        "docs": [
            {"id": "root", "name": "Flashcards"},
            {"id": "lang", "name": "Languages", "parent-id": "root"},
        ],
        "bookmark": "BM1",
    }
    page2 = {
        "docs": [{"id": "ind", "name": "Indonesian", "parent-id": "lang"}],
        "bookmark": None,
    }

    def h(r):
        if "bookmark=BM1" in str(r.url):
            return httpx.Response(200, json=page2)
        return httpx.Response(200, json=page1)

    return h


def test_deck_tree_paginates_and_nests(monkeypatch):
    tools = _tools_with_key(monkeypatch, _paged_handler())
    result = tools["mochi_deck_tree"]()
    assert result["count"] == 3
    assert len(result["tree"]) == 1
    root = result["tree"][0]
    assert root["name"] == "Flashcards"
    assert root["children"][0]["children"][0]["path"] == "Flashcards/Languages/Indonesian"


def test_find_decks_tool(monkeypatch):
    tools = _tools_with_key(monkeypatch, _paged_handler())
    hits = tools["mochi_find_decks"](query="indo")
    assert [h["id"] for h in hits] == ["ind"]


def test_deck_path_tool(monkeypatch):
    tools = _tools_with_key(monkeypatch, _paged_handler())
    r = tools["mochi_deck_path"](deck_id="ind")
    assert r["path"] == "Flashcards/Languages/Indonesian"


def test_deck_path_tool_not_found_returns_error(monkeypatch):
    tools = _tools_with_key(monkeypatch, _paged_handler())
    r = tools["mochi_deck_path"](deck_id="missing")
    assert r["isError"] is True


def test_nav_tools_registered(monkeypatch):
    tools = _tools_with_key(monkeypatch, _paged_handler())
    assert {"mochi_deck_tree", "mochi_find_decks", "mochi_deck_path"} <= set(tools)
