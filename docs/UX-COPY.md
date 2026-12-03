# UX copy

## Voice

Calm, warm, direct, and a little breezy. Use short sentences and “you”. State what happened, what it means, and a next action. Avoid blame, unexplained jargon, exclamation marks, emoji, and all caps outside section headings.

## Patterns

- Error: what happened, known cause only, then a next action. Example: “Couldn't read this project: Git didn't answer within 5 seconds. Press r to try again, or check that the folder still exists.”
- Empty state: what belongs here and one best action. Example: “Nothing here yet. Press n to leave your future self a note.”
- Destructive confirmation: name what is removed, what remains safe, and the safer alternative.
- Loading: say what is loading and keep navigation available.
- Inference: label evidence honestly, for example “likely” or “while you were focused on X”.

All user-visible UI strings move to `breezy_trace/ui/copy.py` in M1. Copy tests will reject banned wording, missing next actions in errors, and sentence fragments that cannot stand alone.
