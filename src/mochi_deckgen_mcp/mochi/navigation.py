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
