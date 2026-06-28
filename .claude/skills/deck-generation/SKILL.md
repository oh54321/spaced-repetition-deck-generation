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
