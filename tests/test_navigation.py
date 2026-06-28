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
    assert all(set(h) == {"id", "name", "path", "depth"} for h in hits)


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


def test_deck_path_excludes_trashed():
    decks = [
        {"id": "root", "name": "Flashcards"},
        {
            "id": "trashed",
            "name": "Trashed Deck",
            "parent-id": "root",
            "trashed?": "2026-01-01T00:00:00Z",
        },
    ]
    assert navigation.deck_path(decks, "trashed") is None
