Role: Run the browse-decks workflow.

Parallel rule: when a step says "Parallel X", batch ≤DECKGEN_DEFAULT_CONCURRENCY (default 10) calls into a single message and await all results before the next step.

1. Call mochi_deck_tree (already paginated + nested) and local_list_decks.
2. Merge: match each Mochi node to a local deck by name path; mark source local / mochi / both. Local card counts come from local_list_decks; Mochi-only nodes show "—" for count unless the user asks to count (that requires mochi_list_cards per deck — slow, ask first).
3. Render the tree indented by `depth` (2 spaces per level). Each row: name (leaf) | source | card count | id.
4. Optional search: if the user gives a query, call mochi_find_decks for deck-name hits (show id + full path). For card-text search, grep local files and/or paginate mochi_list_cards (pass limit=100) substring-matched; show card ids + paths.
