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
