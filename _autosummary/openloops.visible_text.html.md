# openloops.visible_text

Text shown to a person with nothing hidden in it: control and format characters spelled out.

A leaf: it imports nothing of openloops, so anything that draws text can use it.

### Functions

| [`visible`](#openloops.visible_text.visible)(text)   | *text* with every control and format character shown as `⟨U+XXXX⟩`, newlines and tabs kept: what a person reads before saying yes is what runs.   |
|------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|

### openloops.visible_text.visible(text)

*text* with every control and format character shown as `⟨U+XXXX⟩`, newlines and
tabs kept: what a person reads before saying yes is what runs. A bidi override
(Trojan Source) or a terminal escape would otherwise reorder or hide part of a
command on the screen while the shell runs all of it (#254). Half of a character (a
lone surrogate) could not be written to a file at all.

```pycon
>>> visible("echo ok \u202e;x\x1b[8m")
'echo ok ⟨U+202E⟩;x⟨U+001B⟩[8m'
>>> visible("a\tb\nc")
'a\tb\nc'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
