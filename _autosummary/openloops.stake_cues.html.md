# openloops.stake_cues

The stakes of a plan drawn as HTML: a component any approval page can use (ADR-030).

[`openloops.stakes`](openloops.stakes.html.md#module-openloops.stakes) says what is at stake and which of three looks it gets; this
module draws it, from the words, colours and icons in `data/stakes.json`:

* [`cue_css()`](#openloops.stake_cues.cue_css): the styles, light and dark, every class starting with `cue`;
* [`cue_banner()`](#openloops.stake_cues.cue_banner): the look of a whole plan, at a glance (an icon, two words, the facts);
* [`cue_chips()`](#openloops.stake_cues.cue_chips): one step’s dimensions, at a second look (each an icon and words);
* [`cue_text()`](#openloops.stake_cues.cue_text): the same in one line of text, for a terminal;
* [`gesture_phrase()`](#openloops.stake_cues.gesture_phrase): what must be typed to approve, in the one look that asks for it.

No look is told by colour alone: each has its own words, and its own shape (none, a
triangle, an octagon). The everyday look has no colour and no icon, and never says *safe*.
The output has no script and names no resource, and every text put in it is escaped. Pure.

### Functions

| [`cue_css`](#openloops.stake_cues.cue_css)(\*[, quiet, quiet_dark])   | The component's styles.                                                                                                                                                                                   |
|-------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`cue_banner`](#openloops.stake_cues.cue_banner)(plan, \*[, says])       | The look of a whole plan ([`openloops.stakes.read_plan()`](openloops.stakes.html.md#openloops.stakes.read_plan)), at a glance: its icon, its words, and a line per step that gives it. |
| [`cue_chips`](#openloops.stake_cues.cue_chips)(read)                    | One step's dimensions ([`openloops.stakes.read_step()`](openloops.stakes.html.md#openloops.stakes.read_step)), an icon and words each.                                                 |
| [`cue_mark`](#openloops.stake_cues.cue_mark)(look)                     | A look's icon and words, inline (for one step's heading).                                                                                                                                                 |
| [`cue_text`](#openloops.stake_cues.cue_text)(read)                     | One step's stakes as a line of text, for a terminal: the look's words, then the facts that matter most.                                                                                                   |
| [`gesture_phrase`](#openloops.stake_cues.gesture_phrase)(plan)               | The words to type before Approve, for a look that asks for a gesture; else `""`.                                                                                                                          |
| [`gesture_asks`](#openloops.stake_cues.gesture_asks)()                     | The words before the phrase (`To approve, type`), from the look that asks it.                                                                                                                             |
| [`normal_phrase`](#openloops.stake_cues.normal_phrase)(text)                | *text* as a typed phrase is compared: case and spacing do not matter.                                                                                                                                     |
| [`phrase_pattern`](#openloops.stake_cues.phrase_pattern)(phrase)             | An html `pattern` that takes what [`normal_phrase()`](#openloops.stake_cues.normal_phrase) makes equal to *phrase*.                                                                               |

### openloops.stake_cues.cue_banner(plan, `*`, says=None)

The look of a whole plan ([`openloops.stakes.read_plan()`](openloops.stakes.html.md#openloops.stakes.read_plan)), at a glance: its
icon, its words, and a line per step that gives it. *says* (by step id) is plain text
in the place of a step’s facts: what it changes, for the band beside the buttons.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.cue_chips(read)

One step’s dimensions ([`openloops.stakes.read_step()`](openloops.stakes.html.md#openloops.stakes.read_step)), an icon and words each.
The facts that gave the look are bold in its colour, the others worth knowing in the
text’s colour, the mild ones muted; what is not known has a dashed frame.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.cue_css(`*`, quiet='#5f5f69', quiet_dark='#a3a3ae')

The component’s styles. *quiet* and *quiet_dark* are the page’s own muted text; its
main text is inherited, or the page’s `--cue-text`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.cue_mark(look)

A look’s icon and words, inline (for one step’s heading).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.cue_text(read)

One step’s stakes as a line of text, for a terminal: the look’s words, then the
facts that matter most.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.gesture_asks()

The words before the phrase (`To approve, type`), from the look that asks it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.gesture_phrase(plan)

The words to type before Approve, for a look that asks for a gesture; else `""`.

They are what matters in all the steps that give the plan its look: the worst undo,
then the first `HARMS_TYPED` kinds of harm (`no undo, data`): enough to stop
the hand, short enough to type. The page lists them all.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.normal_phrase(text)

*text* as a typed phrase is compared: case and spacing do not matter.

```pycon
>>> normal_phrase('  No undo,data ')
'no undo, data'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.stake_cues.phrase_pattern(phrase)

An html `pattern` that takes what [`normal_phrase()`](#openloops.stake_cues.normal_phrase) makes equal to *phrase*.

```pycon
>>> phrase_pattern('no, ok')
'\\s*[nN][oO]\\s*,\\s*[oO][kK]\\s*'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
