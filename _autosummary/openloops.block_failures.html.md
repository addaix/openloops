# openloops.block_failures

Lines of a shell block that nothing chains: a failed one does not stop the next.

A run-plan step is one shell block, run by `bash -c` as it is written. Bash goes on to the
next line after a line that failed, so in `cd ts` / `npm publish` a failed `cd` publishes
from the wrong folder. [`goes_on_after_failure()`](#openloops.block_failures.goes_on_after_failure) says so of the plainest blocks. It is
said of the step before the yes, and a batch leaves such a task out. The block itself is
never changed: what text is safe to add depends on what its author meant.

**The mark is a help and does not see everything.** No mark does not say that a block stops
at a failure, or is safe. Two things are marked, both only when a command that does something
comes after:

- a `cd` into a folder that may not be there, on its own line or before a `;`, and
- a line made only of commands the next line rests on (`_RELIED_ON`): `git pull`,
  `npm ci`, `make`.

Any other command gets no mark: whether its failure matters, only the author knows. Nor does
a block that is more than plain command lines: one with a `set`, `||`, a `trap`, an
`if`, a loop, a group, a here-document, a `$(...)` or a `&` in it. `|| exit 1` at the
end of a line is read, and that line stops the block. Pure: no I/O.

```pycon
>>> goes_on_after_failure("cd ts && npm publish")
''
>>> goes_on_after_failure("cd ts || exit 1\nnpm publish")
''
>>> goes_on_after_failure("cd ts\nnpm publish")
'after `cd ts`: join it with `&&` to what needs it, or write `|| exit 1` at its end'
```

### Functions

| [`goes_on_after_failure`](#openloops.block_failures.goes_on_after_failure)(block)   | After which line *block* goes on though it failed, and how to write it instead; `""` when nothing was found, which does not say that it stops.   |
|---------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------|
| [`goes_on_text`](#openloops.block_failures.goes_on_text)(block)            | [`goes_on_after_failure()`](#openloops.block_failures.goes_on_after_failure) as a step is marked with it; `""` for no mark.                          |

### openloops.block_failures.goes_on_after_failure(block)

After which line *block* goes on though it failed, and how to write it instead; `""`
when nothing was found, which does not say that it stops.

```pycon
>>> goes_on_after_failure("git pull\nmake")[:17]
'after `git pull`:'
>>> goes_on_after_failure("cd a; make")[:13]
'after `cd a`:'
>>> goes_on_after_failure("echo start\nmake\necho done")
''
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.block_failures.goes_on_text(block)

[`goes_on_after_failure()`](#openloops.block_failures.goes_on_after_failure) as a step is marked with it; `""` for no mark.

```pycon
>>> goes_on_text("cd ts && npm publish")
''
>>> goes_on_text("cd ts\nnpm publish")[:43]
'goes on though a line failed, after `cd ts`'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
