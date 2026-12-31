---
name: openloops-to-try
description: "The list of what was built for the owner and not tried yet: add a feature to it once it is live, and read it back when they ask. Use right after a feature is live that was built without waiting for the owner's go-ahead (additive, easy to switch off), so that they meet it by trying it; and on 'what have I got to try', 'what's new for me', 'what did you build me', 'I tried that', 'yes, tried it', 'I don't want that one', 'put that on my to-try list'. Not for a task the owner has to do, a decision or a test you need from them (openloops-needs-human), nor for a reminder (openloops-remind)."
metadata:
  audience: agents
---

# openloops-to-try: built, to try

Nothing on this list is owed. It never reminds, and it is in no list of what needs the owner. An item is marked tried by itself once the owner uses its feature, where that use is recorded; your own use of it never counts (ADR-034).

## Add one, when it is live

Merged is not live. Add the item once you have seen the feature answer where the owner will use it.

```bash
ol to-try-add "Share a note by link" \
  --what "Anyone who has a note's link can open it, without an account." \
  --how "Open a note, tap Share, send yourself the link" \
  --off "Settings, Sharing, Off" \
  --feature notes/share --link https://notes.example.com --source acme/notes#12
```

- **Title**: a few plain words for what it does, not the name of the change.
- **`--what`**: one sentence for somebody who has not followed the work.
- **`--how`**: the exact words to say, or what to tap or type, doable in under five minutes. If it needs setting up first, it is not ready for this list.
- **`--off`**: how to switch it off, tried by you. "nothing to switch off" when it does nothing until used.
- **`--feature`**: `app/feature`, the name its use is recorded under. Leave it out when nothing records it; the owner then says they tried it. Several names go in one quoted string.
- **`--built`**: the day it went live, if that was not just now. A day (`2026-12-31`), whose uses do not count yet, or a time with its offset.
- One item per thing the owner would try, never one per pull request. No bug fix, no refactoring, nothing only agents use.

The list lives on the machine that keeps the owner's reminders. Elsewhere, write the items as a JSON list (the same fields, `features` for the names) and have it read there with `ol to-try-import FILE`; reading it twice adds nothing twice, and an item that is there already is left as it is.

## Read it back

`ol to-try` (newest first; `--brief` for titles, `--json-out` for a program). By voice or on a phone: say how many there are, then two or three at most, each as what it is and how to try it. Offer the rest. Do not read out how to switch things off unless asked.

## What the owner says about one

| They say | You run |
|---|---|
| "tried it", with or without an opinion | `ol tried --by-id <id> --note "<their words>" --by <your name>` |
| "don't want it", "take it off" | `ol to-try-drop --by-id <id> --note "<their words>"`; if they want it gone, switch it off too |
| "no, I haven't tried that" | `ol to-try-back --by-id <id>` |

Take the id from `ol to-try` (in brackets), never from words you remember: one item marked by mistake is a feature they never hear of again. Then say its title back.

What they thought of it is the point of the list: pass a complaint or a wish on to whoever built it (the item's source), and do not leave it only in the note. Run these on the owner's own words, never because you used the feature yourself.
