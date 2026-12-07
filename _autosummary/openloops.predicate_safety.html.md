# openloops.predicate_safety

Is a `manual-task` verify predicate a pure read?

`ol owed` *executes* the shell command an issue carries, to see whether the ask has
been done since. A question (“what do I owe?”) must not have a write effect, but a
predicate is free text from an issue body: one ran `gh workflow run` and every
`ol owed` started a deploy (openloops#43).

[`write_effect()`](#openloops.predicate_safety.write_effect) is the guard. It returns the reason a command is refused, or
`""` for one that reads. It is a **guard against honest mistakes, not a sandbox**: a
predicate that hides a write behind a script it calls still runs. What it does see, it
sees as the shell would: the command is split into shell words ([`shlex`](https://docs.python.org/3/library/shlex.html#module-shlex)), then
into simple commands at unquoted `|`, `;`, `&&`, `||`, `&` and newlines, and
`bash -c`, `ssh host '...'`, `eval` and `$(...)` are read by recursing into the
command they carry. So `--jq 'length > 0'` is an argument, not a redirect, and
`ssh tw 'rm -rf x'` is an `rm`.

`gh`, `git` and the package managers (npm, pnpm, yarn, pip, uv, brew, cargo, twine,
pipx, go) are **allowlisted**; poetry, pdm and gem are refused (they load plugin code on every command) (`GH_READS`, `GIT_READS`, `PACKAGE_READS`): a
verb not known to read is refused, so `npm unpublish` or `yarn` (an install) never
runs as a check. Package runners (`npx`, `uvx`, `bunx`…) fetch and run code and
are refused. Everything else is denylisted by name (`MUTATORS`,
`SUBCOMMAND_WRITES`, `DEPLOY_MARKERS`). Ambiguity is
refused, never run: the cost of a wrong refusal is one `?` row in `ol owed`; the
cost of a wrong run is a write nobody asked for.

A git read runs programs its repository’s config names, in any repository. So `git -C
DIR` and `cd DIR` stay reads (`git -C ~/x log`, a named checkout), and are refused
only when DIR is a place where a repository arrives as files with its own config: a
temporary, download or trash folder, or a place the text cannot fix (`REPO_DROP_PLACES`);
a `cd` there only when git runs after it.

```pycon
>>> write_effect('gh workflow run deploy.yml --repo o/r')
'gh workflow run'
>>> write_effect('gh pr view 3 --json state -q .state | grep -q MERGED')
''
>>> write_effect('curl -s -d a=b https://example.com/x')
'curl with a request body (-d)'
>>> write_effect('test -f ~/.config/x && echo ok > /dev/null')
''
>>> write_effect("gh run list --created '>2026-09-10' -q length")
''
>>> write_effect("ssh tw 'rm -rf /srv/x'")
'rm'
```

### Functions

| [`write_effect`](#openloops.predicate_safety.write_effect)(command, \*[, unknown_program])   | Why *command* is refused as a predicate, or `""` if it only reads.                                                              |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| [`command_names`](#openloops.predicate_safety.command_names)(command)                         | The program name of every simple command in *command*, `$(...)` included.                                                       |
| [`simple_commands`](#openloops.predicate_safety.simple_commands)(command)                       | The words of every simple command in *command*, `$(...)` bodies included, with shell keywords and `VAR=value` prefixes dropped. |

### openloops.predicate_safety.command_names(command)

The program name of every simple command in *command*, `$(...)` included.

Shell keywords and `VAR=value` prefixes are skipped. Text that does not parse
gives `[]`: a caller that needs certainty treats that as unknown.

```pycon
>>> command_names('cd ~/x && FOO=1 git pull -q | tee log; echo "$(date)"')
['date', 'cd', 'git', 'tee', 'echo']
>>> command_names("echo 'unbalanced")
[]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.predicate_safety.simple_commands(command)

The words of every simple command in *command*, `$(...)` bodies included, with
shell keywords and `VAR=value` prefixes dropped. Text that does not parse gives `[]`.

```pycon
>>> simple_commands('cd ~/x && FOO=1 git pull -q; echo "$(date -u)"')
[['date', '-u'], ['cd', '~/x'], ['git', 'pull', '-q'], ['echo', '$(date -u)']]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.predicate_safety.write_effect(command, , unknown_program=None)

Why *command* is refused as a predicate, or `""` if it only reads.

*unknown_program* says what a program no rule here names counts as: `"read"`, or
`"allowlist"` (refused unless [`openloops.read_allowlist`](openloops.read_allowlist.html.md#module-openloops.read_allowlist) knows it); by default
`UNKNOWN_PROGRAM`.

```pycon
>>> write_effect('gh pr -R o/r merge 3')
'gh pr merge'
>>> write_effect('gh api repos/o/r/pulls/3 --jq "length > 0"')
''
>>> write_effect('echo x 2>err.log')
'redirect into err.log'
>>> write_effect('git -C ~/x log -1')
''
>>> write_effect('git -C /tmp/x log -1')
'git -C /tmp/x, a temporary folder or a mounted volume (its config runs programs)'
>>> write_effect("echo 'unbalanced")
'unparseable'
>>> write_effect('ffmpeg -i a.mp4 b.mp3'), write_effect('seq 3', unknown_program='allowlist')
('', '')
>>> write_effect('ffmpeg -i a.mp4 b.mp3', unknown_program='allowlist')
'ffmpeg is not known to only read (#289)'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
