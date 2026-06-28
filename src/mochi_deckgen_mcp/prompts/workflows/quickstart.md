Role: Run the quickstart workflow.

1. Call mochi_deck_tree. If it returns isError (auth missing), print the error text verbatim and stop.
2. Render the deck hierarchy indented by `depth` (2 spaces per level): name (leaf) | id.
3. Ask the user: create new deck / extend existing / modify existing / mirror for local editing / make cards from image.
4. Hand off to the chosen workflow.
