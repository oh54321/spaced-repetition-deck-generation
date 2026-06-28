# Deck Navigation & Placement-Aware Creation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the deckgen MCP first-class deck navigation (a real tree view, name search, breadcrumb paths) and make deck creation place new decks into the hierarchy by suggesting a path and confirming it with the user.

**Architecture:** The Mochi API has **no** server-side tree/children/search endpoint — `GET /decks` only paginates via `bookmark`. So navigation is built client-side: a pagination helper fetches every deck once, and a set of **pure functions** in a new `mochi/navigation.py` turn the flat `parent-id` list into a tree, a search result list, and an ancestor path. Three new MCP tools wrap those pure functions. The deck-creation workflow/skill prompts are then rewritten to call the tree tool, auto-suggest a placement path, and confirm it before creating local decks (whose slash-separated names already mirror the Mochi hierarchy on push).

**Tech Stack:** Python 3.11, httpx (with `MockTransport` for tests), pytest, FastMCP-style tool registry (`registry.all_tools()`), Markdown prompt files under `src/mochi_deckgen_mcp/prompts/`.

**Install model:** The server is an **editable** install (`pip show mochi-deckgen-mcp` → "Editable project location: /home/oliver-hayman/Documents/Code/DeckGeneration"), launched by the Claude client via the `mochi-deckgen-mcp` console script (`[project.scripts]` → `server:main`), configured as the `mochi` MCP server in `~/.claude.json`. Because it's editable, new `.py` modules (e.g. `navigation.py`) and changed `.md` prompts (read from the source tree by `registry`) go live as soon as the **server process restarts** — no wheel rebuild. A `pip install -e .` re-run is only needed if entry points or dependencies change (they do not in this plan). Tasks 10–11 cover refreshing the install, an offline server smoke test, the client reload, and a live end-to-end check.

## Global Constraints

- Python `from __future__ import annotations` at the top of every new/edited `.py` file (matches repo convention).
- Mochi API allows **one concurrent request per account**; the client already serializes via a lock. Do NOT add parallel Mochi calls. Pagination loops are sequential by design.
- `GET /decks` supports only `bookmark`. `GET /cards` supports `deck-id`, `limit` (1–100, default 10), `bookmark`. No other server-side filtering exists — never assume a parent/name filter param.
- Deck objects from Mochi use kebab-case keys: `id`, `name`, `parent-id`, `sort`, `trashed?`. Trashed decks have a truthy `trashed?` and MUST be excluded from navigation output.
- Tools return plain JSON-serializable dicts/lists. On auth failure, return the existing `_err(...)` shape `{"isError": True, "content": [...]}` — do not raise.
- New tools must be registered via `tools/mochi_tools.py::collect()` (picked up automatically by `registry.all_tools()`).
- Tests use `httpx.MockTransport` and `monkeypatch.setenv("MOCHI_API_KEY", ...)`; no network in tests.
- Keep prompt/agent messages terse (existing house style). Convert any relative dates to absolute.

---

## File Structure

**New files:**
- `src/mochi_deckgen_mcp/mochi/navigation.py` — pure functions: `build_index`, `build_tree`, `find_decks`, `deck_path`. No network, no I/O. Holds all hierarchy logic so it is unit-testable in isolation.
- `tests/test_navigation.py` — unit tests for the pure functions (fixtures are plain lists of deck dicts).
- `tests/test_nav_tools.py` — tests for the new MCP tools incl. multi-page pagination, using `MockTransport`.

**Modified files:**
- `src/mochi_deckgen_mcp/mochi/client.py` — add `limit` param to `list_cards`.
- `src/mochi_deckgen_mcp/tools/mochi_tools.py` — add `_fetch_all_decks` helper + `mochi_deck_tree`, `mochi_find_decks`, `mochi_deck_path` tools; thread `limit` into `mochi_list_cards`.
- `tests/test_mochi_client_extended.py` — test the new `limit` param is sent.
- `src/mochi_deckgen_mcp/prompts/workflows/generate_deck.md` — placement-suggestion step.
- `src/mochi_deckgen_mcp/prompts/workflows/browse_decks.md` — use `mochi_deck_tree`.
- `src/mochi_deckgen_mcp/prompts/workflows/quickstart.md` — use `mochi_deck_tree`.
- `src/mochi_deckgen_mcp/prompts/agents/deck_clarifier.md` — accept the tree as input, may emit a placement suggestion.
- `.claude/skills/deck-generation/SKILL.md` — rewrite to current reality (real tool/path names + placement step), removing dead references.

**Why this split:** all hierarchy math lives in one pure module (`navigation.py`) that holds in context at once and is trivially testable; the network/pagination concern is isolated in the tool wrappers; prompt changes are pure documentation and reference only real tool names.

---

### Task 1: Pure tree builder (`build_index`, `build_tree`)

**Files:**
- Create: `src/mochi_deckgen_mcp/mochi/navigation.py`
- Test: `tests/test_navigation.py`

**Interfaces:**
- Consumes: nothing (pure). Input is `decks: list[dict]` where each dict has at least `id`, `name`, optional `parent-id`, optional `trashed?`.
- Produces:
  - `build_index(decks: list[dict]) -> dict[str, dict]` — maps `deck_id -> node`, where `node = {"id": str, "name": str, "parent_id": str | None, "path": str, "depth": int, "children": list[str]}`. Excludes trashed decks; treats a deck whose `parent-id` points at a missing/trashed deck as a root. `path` is `"Root/Child/Leaf"`; `depth` is 0 for roots.
  - `build_tree(decks: list[dict]) -> list[dict]` — list of root nodes, each `{"id","name","path","depth","parent_id","children":[<nested node>...]}`, children nested recursively, siblings sorted by lowercased name.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_navigation.py
from __future__ import annotations

from mochi_deckgen_mcp.mochi import navigation


def test_build_index_computes_path_and_depth():
    decks = [
        {"id": "root", "name": "Flashcards"},
        {"id": "mid", "name": "Languages", "parent-id": "root"},
        {"id": "leaf", "name": "Indonesian", "parent-id": "mid"},
    ]
    idx = navigation.build_index(decks)
    assert idx["leaf"]["path"] == "Flashcards/Languages/Indonesian"
    assert idx["leaf"]["depth"] == 2
    assert idx["root"]["children"] == ["mid"]


def test_build_index_excludes_trashed_and_reparents_orphans():
    decks = [
        {"id": "root", "name": "Flashcards"},
        {"id": "gone", "name": "Dead", "parent-id": "root", "trashed?": "2026-01-01T00:00:00Z"},
        {"id": "orphan", "name": "Lost", "parent-id": "gone"},  # parent is trashed
    ]
    idx = navigation.build_index(decks)
    assert "gone" not in idx
    assert idx["orphan"]["parent_id"] is None          # promoted to root
    assert idx["orphan"]["path"] == "Lost"
    assert idx["orphan"]["depth"] == 0


def test_build_tree_nests_and_sorts_siblings():
    decks = [
        {"id": "root", "name": "Flashcards"},
        {"id": "b", "name": "Beta", "parent-id": "root"},
        {"id": "a", "name": "alpha", "parent-id": "root"},
    ]
    tree = navigation.build_tree(decks)
    assert len(tree) == 1
    names = [c["name"] for c in tree[0]["children"]]
    assert names == ["alpha", "Beta"]  # case-insensitive sort


def test_build_index_survives_cycles():
    # Defensive: a parent cycle must not infinite-loop.
    decks = [
        {"id": "x", "name": "X", "parent-id": "y"},
        {"id": "y", "name": "Y", "parent-id": "x"},
    ]
    idx = navigation.build_index(decks)
    assert set(idx) == {"x", "y"}  # returns without hanging
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_navigation.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'mochi_deckgen_mcp.mochi.navigation'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/mochi_deckgen_mcp/mochi/navigation.py
from __future__ import annotations

from typing import Any

Deck = dict[str, Any]
Node = dict[str, Any]


def _visible(deck: Deck) -> bool:
    return not deck.get("trashed?") and not deck.get("trashed")


def build_index(decks: list[Deck]) -> dict[str, Node]:
    """Index visible decks by id, computing parent_id, children, path, depth.

    Trashed decks are dropped. A deck whose parent is missing or trashed is
    promoted to a root (parent_id=None) so nothing is silently lost.
    """
    by_id: dict[str, Node] = {}
    for d in decks:
        if not _visible(d):
            continue
        by_id[d["id"]] = {
            "id": d["id"],
            "name": d.get("name", ""),
            "parent_id": d.get("parent-id"),
            "children": [],
        }

    # Re-root orphans, then wire up children.
    for node in by_id.values():
        pid = node["parent_id"]
        if pid and pid not in by_id:
            node["parent_id"] = None
    for node in by_id.values():
        pid = node["parent_id"]
        if pid:
            by_id[pid]["children"].append(node["id"])

    # Compute path + depth with memoization and a cycle guard.
    memo: dict[str, tuple[str, int]] = {}

    def resolve(node_id: str, seen: frozenset[str]) -> tuple[str, int]:
        if node_id in memo:
            return memo[node_id]
        node = by_id[node_id]
        pid = node["parent_id"]
        if not pid or pid in seen:
            result = (node["name"], 0)
        else:
            ppath, pdepth = resolve(pid, seen | {node_id})
            result = (f"{ppath}/{node['name']}", pdepth + 1)
        memo[node_id] = result
        return result

    for node_id, node in by_id.items():
        node["path"], node["depth"] = resolve(node_id, frozenset())

    for node in by_id.values():
        node["children"].sort(key=lambda cid: by_id[cid]["name"].lower())

    return by_id


def build_tree(decks: list[Deck]) -> list[Node]:
    """Return nested root nodes (children are nested node dicts)."""
    by_id = build_index(decks)

    def nest(node_id: str) -> Node:
        n = by_id[node_id]
        return {
            "id": n["id"],
            "name": n["name"],
            "path": n["path"],
            "depth": n["depth"],
            "parent_id": n["parent_id"],
            "children": [nest(c) for c in n["children"]],
        }

    roots = sorted(
        (nid for nid, n in by_id.items() if not n["parent_id"]),
        key=lambda nid: by_id[nid]["name"].lower(),
    )
    return [nest(r) for r in roots]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_navigation.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/mochi/navigation.py tests/test_navigation.py
git commit -m "feat(nav): pure deck-tree builder with path/depth, orphan + cycle safety"
```

---

### Task 2: Pure search + breadcrumb (`find_decks`, `deck_path`)

**Files:**
- Modify: `src/mochi_deckgen_mcp/mochi/navigation.py`
- Test: `tests/test_navigation.py` (add cases)

**Interfaces:**
- Consumes: `build_index` from Task 1.
- Produces:
  - `find_decks(decks: list[dict], query: str) -> list[dict]` — case-insensitive substring match on deck name; each result `{"id","name","path","depth"}`; sorted by lowercased `path`.
  - `deck_path(decks: list[dict], deck_id: str) -> dict | None` — `{"id", "path", "ancestors": [{"id","name"}, ... self]}` root-first; `None` if id absent/trashed.

- [ ] **Step 1: Write the failing test**

```python
# append to tests/test_navigation.py

def _sample():
    return [
        {"id": "root", "name": "Flashcards"},
        {"id": "lang", "name": "Languages", "parent-id": "root"},
        {"id": "ind", "name": "Indonesian", "parent-id": "lang"},
        {"id": "jp", "name": "Japanese", "parent-id": "lang"},
    ]


def test_find_decks_substring_case_insensitive():
    hits = navigation.find_decks(_sample(), "ind")
    assert [h["id"] for h in hits] == ["ind"]
    assert hits[0]["path"] == "Flashcards/Languages/Indonesian"


def test_find_decks_sorted_by_path():
    hits = navigation.find_decks(_sample(), "a")  # matches Flashcards, Languages, Japanese
    paths = [h["path"] for h in hits]
    assert paths == sorted(paths, key=str.lower)


def test_deck_path_returns_ancestor_chain():
    r = navigation.deck_path(_sample(), "ind")
    assert r["path"] == "Flashcards/Languages/Indonesian"
    assert [a["name"] for a in r["ancestors"]] == ["Flashcards", "Languages", "Indonesian"]


def test_deck_path_missing_returns_none():
    assert navigation.deck_path(_sample(), "nope") is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_navigation.py -k "find_decks or deck_path" -v`
Expected: FAIL — `AttributeError: module ... has no attribute 'find_decks'`

- [ ] **Step 3: Write minimal implementation**

```python
# append to src/mochi_deckgen_mcp/mochi/navigation.py

def find_decks(decks: list[Deck], query: str) -> list[Node]:
    q = query.strip().lower()
    by_id = build_index(decks)
    out = [
        {"id": n["id"], "name": n["name"], "path": n["path"], "depth": n["depth"]}
        for n in by_id.values()
        if q in n["name"].lower()
    ]
    out.sort(key=lambda d: d["path"].lower())
    return out


def deck_path(decks: list[Deck], deck_id: str) -> Node | None:
    by_id = build_index(decks)
    if deck_id not in by_id:
        return None
    chain: list[Node] = []
    cur: str | None = deck_id
    seen: set[str] = set()
    while cur and cur not in seen:
        seen.add(cur)
        n = by_id[cur]
        chain.append({"id": n["id"], "name": n["name"]})
        cur = n["parent_id"]
    chain.reverse()
    return {"id": deck_id, "path": by_id[deck_id]["path"], "ancestors": chain}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_navigation.py -v`
Expected: PASS (8 passed total)

- [ ] **Step 5: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/mochi/navigation.py tests/test_navigation.py
git commit -m "feat(nav): name search + breadcrumb path resolver"
```

---

### Task 3: `list_cards` gains a `limit` param

**Files:**
- Modify: `src/mochi_deckgen_mcp/mochi/client.py:135-143` (the `list_cards` method)
- Test: `tests/test_mochi_client_extended.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `MochiClient.list_cards(deck_id=None, bookmark=None, limit=None)` — when `limit` is set, sends `limit` as a query param (Mochi clamps to 1–100). Default behavior (no `limit`) unchanged.

- [ ] **Step 1: Write the failing test**

```python
# append to tests/test_mochi_client_extended.py
import httpx

from mochi_deckgen_mcp.mochi.client import MochiClient


def test_list_cards_sends_limit():
    captured = {}

    def h(r):
        captured["url"] = str(r.url)
        return httpx.Response(200, json={"docs": [], "bookmark": None})

    c = MochiClient(api_key="k", _transport=httpx.MockTransport(h))
    c.list_cards(deck_id="d1", limit=100)
    assert "limit=100" in captured["url"]
    assert "deck-id=d1" in captured["url"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_mochi_client_extended.py::test_list_cards_sends_limit -v`
Expected: FAIL — `TypeError: list_cards() got an unexpected keyword argument 'limit'`

- [ ] **Step 3: Write minimal implementation**

Replace the existing `list_cards` method body in `src/mochi_deckgen_mcp/mochi/client.py`:

```python
    def list_cards(
        self,
        deck_id: str | None = None,
        bookmark: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {}
        if deck_id:
            params["deck-id"] = deck_id
        if bookmark:
            params["bookmark"] = bookmark
        if limit is not None:
            params["limit"] = str(limit)
        return self._request("GET", "/cards/", params=params)  # type: ignore[no-any-return]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_mochi_client_extended.py::test_list_cards_sends_limit -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/mochi/client.py tests/test_mochi_client_extended.py
git commit -m "feat(client): list_cards supports limit param (1-100)"
```

---

### Task 4: Pagination helper + three navigation tools

**Files:**
- Modify: `src/mochi_deckgen_mcp/tools/mochi_tools.py` (add helper + tools inside `collect()`, and to the returned list)
- Test: `tests/test_nav_tools.py`

**Interfaces:**
- Consumes: `mochi.navigation.build_tree/find_decks/deck_path` (Tasks 1–2); `MochiClient.list_decks` (existing); `_client_or_err`, `_err` (existing in this module).
- Produces three registered tools:
  - `mochi_deck_tree() -> {"tree": [...], "count": int}` — paginates ALL decks, returns nested tree (visible only) + visible deck count.
  - `mochi_find_decks(query: str) -> list[dict]` — `[{"id","name","path","depth"}]`.
  - `mochi_deck_path(deck_id: str) -> dict` — breadcrumb, or `_err(...)` if not found.
  - Module-level-in-`collect` helper `_fetch_all_decks(client) -> list[dict]` following `bookmark` to exhaustion, with a seen-bookmark guard against loops.
- Also: `mochi_list_cards` gains an optional `limit` passthrough (uses Task 3).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_nav_tools.py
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_nav_tools.py -v`
Expected: FAIL — `KeyError: 'mochi_deck_tree'`

- [ ] **Step 3: Write minimal implementation**

In `src/mochi_deckgen_mcp/tools/mochi_tools.py`, add the import near the top (with the other imports):

```python
from mochi_deckgen_mcp.mochi import navigation
```

Inside `collect()`, add the helper and three tool functions (place them alongside the existing deck tools, before the `return [...]`):

```python
    def _fetch_all_decks(client: MochiClient) -> list[dict[str, Any]]:
        docs: list[dict[str, Any]] = []
        bookmark: str | None = None
        seen: set[str] = set()
        while True:
            resp = client.list_decks(bookmark=bookmark)
            page = resp.get("docs", [])
            docs.extend(page)
            bookmark = resp.get("bookmark")
            if not page or not bookmark or bookmark in seen:
                break
            seen.add(bookmark)
        return docs

    def mochi_deck_tree() -> Any:
        c = _client_or_err()
        if isinstance(c, dict):
            return c
        decks = _fetch_all_decks(c)
        tree = navigation.build_tree(decks)
        return {"tree": tree, "count": len(navigation.build_index(decks))}

    def mochi_find_decks(query: str) -> Any:
        c = _client_or_err()
        if isinstance(c, dict):
            return c
        return navigation.find_decks(_fetch_all_decks(c), query)

    def mochi_deck_path(deck_id: str) -> Any:
        c = _client_or_err()
        if isinstance(c, dict):
            return c
        result = navigation.deck_path(_fetch_all_decks(c), deck_id)
        if result is None:
            return _err(f"Deck not found (or trashed): {deck_id}")
        return result
```

Then add these three `_t(...)` entries to the list returned by `collect()`:

```python
        _t("mochi_deck_tree", mochi_deck_tree,
           "Full Mochi deck hierarchy as a nested tree (paginates all decks; excludes trashed)."),
        _t("mochi_find_decks", mochi_find_decks,
           "Find decks whose name contains a substring; returns id + full path."),
        _t("mochi_deck_path", mochi_deck_path,
           "Breadcrumb (root->leaf ancestors) and full path for a deck id."),
```

Finally, update the existing `mochi_list_cards` tool to accept and forward `limit` (find it in `collect()` and replace its definition):

```python
    def mochi_list_cards(
        deck_id: str | None = None, bookmark: str | None = None, limit: int | None = None
    ) -> Any:
        c = _client_or_err()
        if isinstance(c, dict):
            return c
        return c.list_cards(deck_id=deck_id, bookmark=bookmark, limit=limit)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_nav_tools.py tests/test_registry.py tests/test_server_registration.py -v`
Expected: PASS (all green; registry/server tests still pass with the 3 new tools)

- [ ] **Step 5: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/tools/mochi_tools.py tests/test_nav_tools.py
git commit -m "feat(tools): mochi_deck_tree, mochi_find_decks, mochi_deck_path + list_cards limit"
```

---

### Task 5: Placement-aware `generate_deck` workflow

**Files:**
- Modify: `src/mochi_deckgen_mcp/prompts/workflows/generate_deck.md`
- Test (verification): grep assertions below.

**Interfaces:**
- Consumes: the `mochi_deck_tree` tool (Task 4) and `local_list_decks` (existing).
- Produces: a workflow that renders the tree, suggests a placement path, confirms it, and uses a slash-separated deck name so the local→Mochi push mirrors the hierarchy.

- [ ] **Step 1: Write the new workflow content**

Replace the entire body of `src/mochi_deckgen_mcp/prompts/workflows/generate_deck.md` with:

```markdown
Role: Run the generate-deck workflow.

Parallel rule: when a step says "Parallel X", batch ≤DECKGEN_DEFAULT_CONCURRENCY (default 10) calls into a single message and await all results before the next step.

1. Ask deck description (topic + scope).
2. Ask card count (default 50).
3. Ask: single deck or a tree of subdecks? If the topic obviously spans 3+ subtopics, recommend a tree.
4. Placement (where it lives in the hierarchy):
   a. Call mochi_deck_tree. Render it indented (2 spaces per `depth`), showing name | id.
   b. Suggest a full placement PATH inferred from the topic — reuse an existing branch when one fits (e.g. an existing "Flashcards/Languages" → suggest "Flashcards/Languages/Indonesian"); otherwise propose a new path under the most relevant existing root.
   c. Show the suggestion and ask the user to accept or edit it. The confirmed value is the deck's slash-separated PATH (this becomes the local deck name; on push, parents are auto-created and the Mochi hierarchy mirrors it).
   d. For a tree of subdecks, the confirmed path is the parent; subdeck leaf paths are "<path>/<subtopic>".
5. Call mochi_list_templates; ask template (or none).
6. Dispatch DeckClarifier (pass the confirmed path + tree) → ask the user the returned questions.
7. Dispatch DeckPlanner with `tree` flag → outline. Show; accept approve/edit/regenerate.
8. local_create_deck for each leaf PATH (slashes nest; ancestors auto-created).
9. Parallel WebCardGenerator per outline line → local_write_card into the correct (sub)deck. Surface any CANNOT_ATOMIZE.
10. local_check_malformed across all cards; queue malformed for regen.
11. Parallel CardVerifier on structurally-valid cards (pass image content for image cards).
12. Each fail: regen with the issue text as critique; re-verify. Cap at DECKGEN_DEFAULT_REGEN; atomicity fails bypass the cap.
13. Summary: pass / regenerated / flagged-final. For each flagged-final: [edit/accept/drop].
14. Ask: push to Mochi now? On yes → sync_push_deck for each leaf deck (parents auto-created). Report URL + counts.
```

- [ ] **Step 2: Verify the content changed as intended**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
grep -q "mochi_deck_tree" src/mochi_deckgen_mcp/prompts/workflows/generate_deck.md && echo TREE_OK
grep -q "Placement" src/mochi_deckgen_mcp/prompts/workflows/generate_deck.md && echo PLACEMENT_OK
```
Expected: prints `TREE_OK` and `PLACEMENT_OK`

- [ ] **Step 3: Verify prompts still load via the registry**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest tests/test_registry.py -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/prompts/workflows/generate_deck.md
git commit -m "feat(workflow): placement-suggestion step in generate_deck"
```

---

### Task 6: `browse_decks` + `quickstart` use the tree tool

**Files:**
- Modify: `src/mochi_deckgen_mcp/prompts/workflows/browse_decks.md`
- Modify: `src/mochi_deckgen_mcp/prompts/workflows/quickstart.md`

**Interfaces:**
- Consumes: `mochi_deck_tree`, `mochi_find_decks` (Task 4); `local_list_decks`, `mochi_list_cards` (existing).
- Produces: navigation workflows that render the server-built tree instead of re-deriving it each time.

- [ ] **Step 1: Rewrite browse_decks.md**

Replace the entire body of `src/mochi_deckgen_mcp/prompts/workflows/browse_decks.md` with:

```markdown
Role: Run the browse-decks workflow.

Parallel rule: when a step says "Parallel X", batch ≤DECKGEN_DEFAULT_CONCURRENCY (default 10) calls into a single message and await all results before the next step.

1. Call mochi_deck_tree (already paginated + nested) and local_list_decks.
2. Merge: match each Mochi node to a local deck by name path; mark source local / mochi / both. Local card counts come from local_list_decks; Mochi-only nodes show "—" for count unless the user asks to count (that requires mochi_list_cards per deck — slow, ask first).
3. Render the tree indented by `depth` (2 spaces per level). Each row: name (leaf) | source | card count | id.
4. Optional search: if the user gives a query, call mochi_find_decks for deck-name hits (show id + full path). For card-text search, grep local files and/or paginate mochi_list_cards (pass limit=100) substring-matched; show card ids + paths.
```

- [ ] **Step 2: Rewrite quickstart.md**

Replace the entire body of `src/mochi_deckgen_mcp/prompts/workflows/quickstart.md` with:

```markdown
Role: Run the quickstart workflow.

1. Call mochi_deck_tree. If it returns isError (auth missing), print the error text verbatim and stop.
2. Render the deck hierarchy indented by `depth` (2 spaces per level): name (leaf) | id.
3. Ask the user: create new deck / extend existing / modify existing / mirror for local editing / make cards from image.
4. Hand off to the chosen workflow.
```

- [ ] **Step 3: Verify content + registry**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
grep -q "mochi_deck_tree" src/mochi_deckgen_mcp/prompts/workflows/browse_decks.md && \
grep -q "mochi_deck_tree" src/mochi_deckgen_mcp/prompts/workflows/quickstart.md && echo OK
python -m pytest tests/test_registry.py -q
```
Expected: prints `OK`; pytest passes

- [ ] **Step 4: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/prompts/workflows/browse_decks.md src/mochi_deckgen_mcp/prompts/workflows/quickstart.md
git commit -m "feat(workflow): browse + quickstart use mochi_deck_tree"
```

---

### Task 7: Make `deck_clarifier` placement-aware

**Files:**
- Modify: `src/mochi_deckgen_mcp/prompts/agents/deck_clarifier.md`

**Interfaces:**
- Consumes: the confirmed path + tree passed by `generate_deck` step 6.
- Produces: clarifier output that may include a `placement` suggestion field in addition to questions.

- [ ] **Step 1: Rewrite deck_clarifier.md**

Replace the entire body of `src/mochi_deckgen_mcp/prompts/agents/deck_clarifier.md` with:

```markdown
Role: DeckClarifier.

Input: deck description, target size, the existing deck tree (paths), and the user's proposed placement path (may be empty).

Produce 2–4 follow-up questions that resolve ambiguity. Skip anything already implied. Prefer multiple-choice for type/scope questions.

If the proposed placement path is empty or looks misfiled against the tree, include ONE concise placement suggestion (an existing branch when one fits, else a new path) — as a question with the suggested path as the default choice. Do not ask about placement when the provided path already fits cleanly.

Output JSON:
{"questions": [{"id": "snake_case", "question": string, "type": "free" | "choice", "options"?: [string]}],
 "placement_suggestion"?: string}
```

- [ ] **Step 2: Verify content + registry**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
grep -q "placement_suggestion" src/mochi_deckgen_mcp/prompts/agents/deck_clarifier.md && echo OK
python -m pytest tests/test_registry.py -q
```
Expected: prints `OK`; pytest passes

- [ ] **Step 3: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add src/mochi_deckgen_mcp/prompts/agents/deck_clarifier.md
git commit -m "feat(agent): deck_clarifier suggests placement path"
```

---

### Task 8: Rewrite the standalone `deck-generation` SKILL to current reality

**Files:**
- Modify: `.claude/skills/deck-generation/SKILL.md`

**Interfaces:**
- Consumes: real MCP tools (`mochi_deck_tree`, `local_create_deck`, `local_write_card`, `local_check_malformed`, `sync_push_deck`) and the MCP workflow/agent prompts. References ONLY paths/tools that exist.
- Produces: a single accurate entry-point doc with a placement step, replacing the stale one (which referenced the nonexistent `src/deckgen/prompts/*.md` and `scripts/export_only.py`).

- [ ] **Step 1: Confirm the stale references that must die**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
grep -nE "src/deckgen/prompts|scripts/export_only\.py|card-generator" .claude/skills/deck-generation/SKILL.md || echo "none found"
```
Expected: prints the stale lines (proving they exist and need removal). If "none found", they were already cleaned — still apply Step 2.

- [ ] **Step 2: Rewrite SKILL.md**

Replace the entire contents of `.claude/skills/deck-generation/SKILL.md` with:

```markdown
---
name: deck-generation
description: Generate a Mochi flashcard deck from a topic. Use when the user asks to make a deck, create flashcards, or build study material. Runs an interactive place → clarify → plan → research → generate → verify → sync pipeline using parallel subagents and the deckgen MCP tools.
---

# Deck generation

Decks are authored locally under the deckgen decks root (`raw/<Path>/`) and synced to Mochi. Deck names may contain slashes to nest (e.g. `Flashcards/Languages/Indonesian`); on push, missing ancestors are auto-created so the Mochi hierarchy mirrors the local path.

## Stage 1 — fixed questions
Ask, in order:
1. Description (topic + scope).
2. Size (integer; default 50).
3. Single deck or a tree of subdecks?

## Stage 2 — placement
1. Call `mochi_deck_tree`; render it indented by `depth`.
2. Suggest a full placement PATH inferred from the topic — reuse an existing branch when one fits, else propose a new path under the most relevant root.
3. Ask the user to accept or edit the path. The confirmed path is the local deck name (slashes nest).

## Stage 3 — follow-ups
Dispatch the DeckClarifier agent (pass the tree + confirmed path). Ask the 2–4 returned questions; apply any placement suggestion it returns.

## Stage 4 — outline + approval
Dispatch the DeckPlanner agent → one-line-per-card outline. Show it; wait for approve/edit/regenerate.

## Stage 5 — create + generate
1. `local_create_deck` for each leaf path.
2. Parallel: one WebCardGenerator subagent per outline line → `local_write_card` into the correct deck. Surface any CANNOT_ATOMIZE.

## Stage 6 — verify
1. `local_check_malformed` across all cards; queue malformed for regen.
2. Parallel CardVerifier on structurally-valid cards. On fail, regen with the critique (cap DECKGEN_DEFAULT_REGEN; atomicity fails bypass the cap).

## Stage 7 — sync
Ask to push. On yes → `sync_push_deck` per leaf deck (parents auto-created). Report URLs + counts.

## Rules
- Refuse to overwrite an existing local deck path; ask for a new name or explicit overwrite intent.
- Never invent facts; rely on the research/generation stage.
- Keep your own messages terse.
```

- [ ] **Step 3: Verify the dead references are gone**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
grep -nE "src/deckgen/prompts|scripts/export_only\.py" .claude/skills/deck-generation/SKILL.md && echo "STILL STALE" || echo "CLEAN"
grep -q "mochi_deck_tree" .claude/skills/deck-generation/SKILL.md && echo "PLACEMENT_OK"
```
Expected: prints `CLEAN` and `PLACEMENT_OK`

- [ ] **Step 4: Commit**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add .claude/skills/deck-generation/SKILL.md
git commit -m "docs(skill): rewrite deck-generation to current MCP + placement step"
```

---

### Task 9: Full suite + lint gate

**Files:** none (verification only).

- [ ] **Step 1: Run the whole test suite**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && python -m pytest -q`
Expected: PASS (all tests, including the new `test_navigation.py` and `test_nav_tools.py`)

- [ ] **Step 2: Lint/type-check if configured**

Run: `cd /home/oliver-hayman/Documents/Code/DeckGeneration && (ruff check . || true) && (mypy src || true)`
Expected: no new errors introduced by the new `navigation.py` / tool additions (the `.mypy_cache` shows mypy is in use; fix any new findings before finishing).

- [ ] **Step 3: Final commit (if lint produced fixes)**

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add -A
git commit -m "chore: lint/type fixes for deck navigation" || echo "nothing to commit"
```

---

### Task 10: Refresh the editable install + offline server smoke test

**Files:** none (build/verify only).

**Interfaces:**
- Consumes: the completed code (Tasks 1–4) and prompts (Tasks 5–8).
- Produces: a verified, importable server exposing the three new tools — proven WITHOUT needing the Claude client, so a regression is caught before reload.

- [ ] **Step 1: Refresh the editable install (defensive; harmless if unchanged)**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
pip install -e ".[dev]"
```
Expected: ends with `Successfully installed mochi-deckgen-mcp-0.1.0` (or "already satisfied"). No error.

- [ ] **Step 2: Assert the new tools register in the registry**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
python -c "from mochi_deckgen_mcp.registry import all_tools; n={t['name'] for t in all_tools()}; need={'mochi_deck_tree','mochi_find_decks','mochi_deck_path'}; assert need <= n, ('MISSING', need - n); print('registry OK:', len(n), 'tools')"
```
Expected: `registry OK: <N> tools` (no AssertionError)

- [ ] **Step 3: Assert the FastMCP server builds with the new tools + updated prompts**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
python -c "from mochi_deckgen_mcp.server import build_server; s=build_server(); print('server built OK:', s.name)"
```
Expected: `server built OK: mochi-deckgen` (no import/registration error from the new module or rewritten prompts)

- [ ] **Step 4: Live API smoke test (only if a key is present in this shell)**

Run:
```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
python -c "
import os
from mochi_deckgen_mcp.tools import mochi_tools
if not os.environ.get('MOCHI_API_KEY'):
    print('no MOCHI_API_KEY in shell — skip live test (will verify after client reload in Task 11)')
else:
    fns={t['name']:t['fn'] for t in mochi_tools.collect()}
    res=fns['mochi_deck_tree']()
    assert 'tree' in res and isinstance(res['count'], int), res
    print('live mochi_deck_tree OK — roots:', [r['name'] for r in res['tree']][:5], 'count:', res['count'])
"
```
Expected: either the skip message, OR `live mochi_deck_tree OK — roots: [...]` listing real top-level decks (e.g. `Flashcards`) and a count. (This is the real, paginated, end-to-end path against Mochi.)

- [ ] **Step 5: No commit needed** (verification only). If Step 1 modified any lockfile or metadata under version control, commit it:

```bash
cd /home/oliver-hayman/Documents/Code/DeckGeneration
git add -A && git commit -m "chore: refresh editable install metadata" || echo "nothing to commit"
```

---

### Task 11: Reload the MCP in the Claude client + live end-to-end check

**Files:** none (operational verification).

**Interfaces:**
- Consumes: the refreshed editable install (Task 10). No config change needed — the `mochi` server entry in `~/.claude.json` is unchanged.
- Produces: the new tools live in the running Claude session, confirmed against real data.

- [ ] **Step 1: Restart the `mochi` MCP server in the client**

In Claude Code, run `/mcp`, select the **mochi** server, and reconnect/restart it (or fully restart Claude Code). This re-launches `mochi-deckgen-mcp`, which re-imports the editable package and re-registers tools/prompts.
Expected: the `mochi` server shows **connected** with no startup error.

- [ ] **Step 2: Confirm the new tools are exposed to the client**

In the session, the tools `mcp__mochi__mochi_deck_tree`, `mcp__mochi__mochi_find_decks`, and `mcp__mochi__mochi_deck_path` must now be callable (they appear in the deferred-tool list / ToolSearch). If they are absent, the reload did not take — repeat Step 1.

- [ ] **Step 3: Live end-to-end check via the client tools**

- Call `mcp__mochi__mochi_deck_tree` → expect a nested tree whose roots include `Flashcards`, and under it `Flashcards/Indonesian` with the 70 `ID…` children at `depth` 2.
- Call `mcp__mochi__mochi_find_decks` with `query="Indonesian"` → expect a hit with `path` `Flashcards/Indonesian`.
- Call `mcp__mochi__mochi_deck_path` with the Indonesian deck id (`NJvrBYas`) → expect `ancestors` `[Flashcards, Indonesian]` and `path` `Flashcards/Indonesian`.

Expected: all three return correct live data — the navigation feature is verified against the real account.

- [ ] **Step 4: Smoke-test placement-aware creation (optional, dry run)**

Invoke the `quickstart` (or `generate-deck`) prompt and confirm the tree renders and a placement PATH is suggested + confirmable before any deck is created. Abort before generation if you only want to verify the prompt flow.
Expected: the workflow shows the hierarchy and asks you to accept/edit a suggested path.

---

## Self-Review

**1. Spec coverage:**
- (a) Better deck navigation → Tasks 1–4 (pure tree/search/path + 3 tools + `limit`), surfaced in Tasks 6 (browse/quickstart).
- (b) Deck-creation asks about path/structure → Tasks 5 (workflow placement step), 7 (clarifier placement), 8 (SKILL placement stage).
- "See what's available in Mochi API" → captured in Architecture + Global Constraints (no server-side tree/search; `bookmark` only; `/cards` `limit`; one concurrent request). No task needed; it shaped the client-side design.
- Stale SKILL.md reconciliation → Task 8.
- Testing → TDD in every code task (Tasks 1–4), prompt-content + registry verification (Tasks 5–8), full-suite + lint/type gate (Task 9), offline server smoke test (Task 10), live end-to-end check (Task 11).
- Installing the new MCP → Task 10 (refresh editable install, offline build smoke test) + Task 11 (client reload + live tool check). Editable install means no rebuild; only a server restart is required.

**2. Placeholder scan:** No TBD/TODO/"handle edge cases"; every code step has full code; every prompt step has full file content.

**3. Type consistency:** `build_index`/`build_tree`/`find_decks`/`deck_path` signatures and the node shape (`id,name,parent_id,path,depth,children`) are identical across Tasks 1, 2, 4. Tool names (`mochi_deck_tree`, `mochi_find_decks`, `mochi_deck_path`) match between Task 4 implementation, Task 4 tests, and Tasks 5–8 prompts. `list_cards(..., limit=None)` defined in Task 3, consumed in Task 4's `mochi_list_cards`.

## Notes / Out of scope
- Card counts in the Mochi tree are intentionally omitted (would need one `GET /cards` per deck behind the one-concurrent-request lock — too slow). Local counts are used where available; an opt-in counting pass can be added later if wanted.
- This plan does not move any existing decks; the Indonesian/Flashcards re-parenting was already done separately.
```

