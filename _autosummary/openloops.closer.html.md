# openloops.closer

The one module that writes to GitHub: a manual task closes on its passing check.

ADR-015 §4. Everything else in openloops reads. This module may, for one issue at a
time, post **one comment**, **close** the issue, and add or remove the `attempted`
label, and only when all five conditions hold ([`refusal()`](#openloops.closer.refusal)):

1. the issue is open;
2. it carries the `manual-task` label;
3. its repository’s owner is one the person configured as trusted (`closer.owners` in
   the config file, [`close_settings()`](#openloops.closer.close_settings); `OPENLOOPS_CLOSE_OWNERS` overrides it for one
   run; neither set means the `gh` login alone);
4. it was filed under the person’s own `gh` login;
5. its repository is not shared: it has no outside collaborators (a client’s or a team’s
   repository inside a trusted organisation), unless the person listed it under
   `closer.shared_repos`. When the collaborators cannot be read, it counts as shared.
   (A close on the person’s spoken word counts everyone with access:
   [`other_readers()`](#openloops.closer.other_readers).)

A close needs a **passing check**: a read-only command (`write_effect` finds nothing)
whose exit status is 0. The check is the issue’s `**Verify:**` field, or one the owner
approved with a run plan (ADR-018). A report alone (“I ran it”) never closes; a model’s
reading of an output never closes. With no check, nothing is closed: only the person’s
own tap does that. A run with no check is still reported in one comment. A check that cannot
fail (`df -h /tmp`, `... | head`, a grep over the issue’s own text:
[`openloops.vacuous.cannot_fail()`](openloops.vacuous.html.md#openloops.vacuous.cannot_fail), #400) counts as no check: it is not run, and the
task is “left open: the check cannot fail”. So does one that reads comments, which cannot
tell the person’s answer from an agent’s (ADR-015 §1).

Every comment ends with a hidden marker carrying the attempt id, so a retry never posts
twice. Comments say what ran and what the check returned; they never carry command
output, and their text goes through [`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub) first (an issue in a
public repository is public).

Nothing in the core imports this module: `import openloops` still reaches no network
and writes nothing. Its callers are the run-plan executor ([`openloops.runbook_run`](openloops.runbook_run.html.md#module-openloops.runbook_run)),
`ol done <task>` ([`task_done()`](#openloops.closer.task_done), ADR-015 §2) and, later, `ol do`.

Two seams (ADR-015’s table): `gh=` reads, `(args, *, input=None) -> (status, stdout)`;
`deliver=` writes, a [`Deliver`](#openloops.closer.Deliver) (default [`GhDeliver`](#openloops.closer.GhDeliver), the `gh` CLI the
person already authenticated; a spool or the board store can take its place).

One more writer, for a batch of decisions (#112): [`record_decisions()`](#openloops.closer.record_decisions) posts one
comment per issue saying which option was taken and what happens next, once (a marker per
batch), under [`decision_refusal()`](#openloops.closer.decision_refusal)’s guards (open, a trusted owner, not shared). It
never closes, edits or labels, and it is not limited to manual tasks: a decision is
recorded on the issue that asked it.

A third kind of write is the body edit of [`repair_body()`](#openloops.closer.repair_body) (ADR-024): the body becomes
[`openloops.task_lint.repair_task()`](openloops.task_lint.html.md#openloops.task_lint.repair_task)’s output and nothing else (the function takes no
text from its caller), additive and idempotent, under the same five conditions.

Outcomes use the run vocabulary: `done` (it ran as expected), `failed` (it ran and
did not), `check-only` (nothing ran). ADR-015 §1’s `blocked` and `needs-owner` are
reports that close nothing; a caller maps them to `failed` with its own note.

### Functions

| [`close_settings`](#openloops.closer.close_settings)(\*[, environ, path])                | The closer's settings: the `closer` section of [`config_path()`](#openloops.closer.config_path), e.g. `{"closer": {"owners": ["me", "my-org"], "shared_repos": ["my-org/a-shared-repo"]}}`.                                                                               |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`config_path`](#openloops.closer.config_path)(\*[, environ])                         | The person's openloops settings file: `OPENLOOPS_CONFIG`, else `$XDG_CONFIG_HOME/openloops/config.json` (`~/.config/openloops/config.json`).                                                                                                                                            |
| [`read_issue`](#openloops.closer.read_issue)(ref, \*[, gh, login])                   | The issue's state, labels, author and body, plus its comments' last lines.                                                                                                                                                                                                              |
| [`record_check`](#openloops.closer.record_check)(ref, verdict, \*[, note, ...])        | Record a check of owed task *ref* (#257): one comment ending in the `openloops-check` marker ([`openloops.checks`](openloops.checks.html.md#module-openloops.checks)), and nothing else.                                                                             |
| [`record_decisions`](#openloops.closer.record_decisions)(items, \*, batch[, ...])          | Record each accepted decision on its issue: one comment, once per *batch* (#112).                                                                                                                                                                                                       |
| [`repair_body`](#openloops.closer.repair_body)(ref, \*[, gh, deliver, owners, ...])   | Repair manual task *ref*'s body in place (ADR-024; `ol task-lint REF --fix`).                                                                                                                                                                                                           |
| [`decision_refusal`](#openloops.closer.decision_refusal)(issue, \*, owners[, ...])         | Why a decision must not be recorded on *issue*, or `""`: it must be open, in a trusted owner's repository that is not shared (as [`refusal()`](#openloops.closer.refusal), without the manual-task and author conditions: a decision is recorded where it was asked). |
| [`icebox_issue`](#openloops.closer.icebox_issue)(ref, \*[, until, why, thaw, gh, ...]) | Put the open issue *ref* in the icebox until *until* (a date or a span such as `90d`, `3m`; none: 90 days), or take it out (`thaw=True`).                                                                                                                                               |
| [`other_readers`](#openloops.closer.other_readers)(repo, \*, login[, gh])               | How many people besides *login* have access to *repo* (`owner/name`).                                                                                                                                                                                                                   |
| [`refusal`](#openloops.closer.refusal)(issue, \*, owners, login[, shared_repos])  | Why this module must not write to *issue*, or `""`.                                                                                                                                                                                                                                     |
| [`report`](#openloops.closer.report)(ref, \*, attempt[, ran, ran_label, ...])    | Report an outcome for one manual task; close it only if its check passes.                                                                                                                                                                                                               |
| [`task_done`](#openloops.closer.task_done)(ref, \*[, outcome, by, note, gh, ...])   | The person says a manual task is done (`ol done <task>`): close it only if its check passes.                                                                                                                                                                                            |
| [`trusted_owners`](#openloops.closer.trusted_owners)(\*[, gh, environ, settings])        | Whose trackers this module may write to: the configured owners, else the login.                                                                                                                                                                                                         |
| [`who`](#openloops.closer.who)(\*[, gh, settings])                            | `(trusted owners, login, shared repos allowed)`, resolved once per run.                                                                                                                                                                                                                 |

### Classes

| [`CloseSettings`](#openloops.closer.CloseSettings)([owners, shared_repos, ...])   | Where the closer may write.                                                                             |
|-----------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`Deliver`](#openloops.closer.Deliver)(\*args, \*\*kwargs)                  | Where this module's writes go.                                                                          |
| [`GhDeliver`](#openloops.closer.GhDeliver)([gh])                              | The default [`Deliver`](#openloops.closer.Deliver): the `gh` CLI, one call per write. |

### *class* openloops.closer.CloseSettings(owners=(), shared_repos=(), voice_shared_repos=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Where the closer may write. `owners` empty means the `gh` login alone.

`shared_repos` (`owner/name`) are repositories with outside collaborators that
the person still lets it close issues in; every other shared repository is refused.
`voice_shared_repos` are those anybody else has access to ([`other_readers()`](#openloops.closer.other_readers))
where an issue may still close on the person’s spoken word
([`openloops.word_close`](openloops.word_close.html.md#module-openloops.word_close)): neither list opens a repository to the other kind.

### *class* openloops.closer.Deliver(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Where this module’s writes go. Each returns `(ok, detail)`.

#### close(ref)

Close the issue `ref` as completed; `(ok, detail)`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### comment(ref, body)

Add a comment to the issue `ref`; `(ok, detail)`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### edit_body(ref, body)

Replace the body of the issue `ref` ([`repair_body()`](#openloops.closer.repair_body) only); `(ok, detail)`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### label(ref, name, `*`, add)

Add (`add=True`) or remove the label `name` on `ref`; `(ok, detail)`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### *class* openloops.closer.GhDeliver(gh=<function \_gh_cli>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The default [`Deliver`](#openloops.closer.Deliver): the `gh` CLI, one call per write.

#### close(ref)

Close the issue `ref` as completed through `gh issue close`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### comment(ref, body)

Comment on the issue `ref` through `gh issue comment`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### edit_body(ref, body)

Replace the body of the issue `ref` through `gh issue edit --body-file -`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### ensure_label(ref, name, `*`, color, description)

Make the label `name` in `ref`’s repository (an existing one is left as is).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### label(ref, name, `*`, add)

Add or remove the label `name` on `ref` through `gh issue edit`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.closer.close_settings(`*`, environ=environ({'SHELL': '/bin/bash', 'SELENIUM_JAR_PATH': '/usr/share/java/selenium-server.jar', 'GITHUB_WORKSPACE': '/home/runner/work/openloops/openloops', 'JAVA_HOME_11_X64': '/usr/lib/jvm/temurin-11-jdk-amd64', 'JAVA_HOME_25_X64': '/usr/lib/jvm/temurin-25-jdk-amd64', 'PROJECT_NAME': 'openloops', 'PKG_CONFIG_PATH': '/opt/hostedtoolcache/Python/3.12.16/x64/lib/pkgconfig', 'GITHUB_PATH': '/home/runner/work/_temp/_runner_file_commands/add_path_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_ACTION': '_\_i2mint_epythet', 'JAVA_HOME': '/usr/lib/jvm/temurin-25-jdk-amd64', 'GITHUB_RUN_NUMBER': '1827', 'RUNNER_NAME': 'GitHub Actions 1000046410', 'GRADLE_HOME': '/usr/share/gradle-9.9.4', 'GITHUB_REPOSITORY_OWNER_ID': '159425785', 'ACTIONS_RUNNER_ACTION_ARCHIVE_CACHE': '/opt/actionarchivecache', 'XDG_CONFIG_HOME': '/home/runner/.config', 'Python_ROOT_DIR': '/opt/hostedtoolcache/Python/3.12.16/x64', 'MEMORY_PRESSURE_WRITE': 'c29tZSAyMDAwMDAgMjAwMDAwMAA=', 'DOTNET_SKIP_FIRST_TIME_EXPERIENCE': '1', 'ANT_HOME': '/usr/share/ant', 'GITHUB_TRIGGERING_ACTOR': 'thorwhalen', 'pythonLocation': '/opt/hostedtoolcache/Python/3.12.16/x64', 'GITHUB_REF_TYPE': 'branch', 'HOMEBREW_CLEANUP_PERIODIC_FULL_DAYS': '3650', 'ACTIONS_RUNNER_RETURN_JOB_RESULT_FOR_HOSTED': '1', 'ANDROID_NDK': '/usr/local/lib/android/sdk/ndk/27.3.13750724', 'BOOTSTRAP_HASKELL_NONINTERACTIVE': '1', 'PWD': '/home/runner/work/openloops/openloops', 'PIPX_BIN_DIR': '/opt/pipx_bin', 'LOGNAME': 'runner', 'GITHUB_ARTIFACTS_LIST': '/home/runner/work/_temp/_runner_file_commands/artifacts_list_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_REPOSITORY_ID': '1346350581', 'GITHUB_ACTIONS': 'true', 'USE_BAZEL_FALLBACK_VERSION': 'silent:', 'ANDROID_NDK_LATEST_HOME': '/usr/local/lib/android/sdk/ndk/30.0.16248370', 'SYSTEMD_EXEC_PID': '2056', 'GITHUB_SHA': '7f4ed17d7f46c53d43c4008a7c98782fab117098', 'GITHUB_WORKFLOW_REF': 'addaix/openloops/.github/workflows/ci.yml@refs/heads/main', 'POWERSHELL_DISTRIBUTION_CHANNEL': 'GitHub-Actions-Linux', 'RUNNER_ENVIRONMENT': 'github-hosted', 'DOTNET_MULTILEVEL_LOOKUP': '0', 'GOROOT_1_27_X64': '/opt/hostedtoolcache/go/1.27.5/x64', 'GITHUB_REF': 'refs/heads/main', 'RUNNER_OS': 'Linux', 'GITHUB_REF_PROTECTED': 'false', 'HOME': '/home/runner', 'GITHUB_API_URL': 'https://api.github.com', 'LANG': 'C.UTF-8', 'GOROOT_1_25_X64': '/opt/hostedtoolcache/go/1.25.14/x64', 'RUNNER_TRACKING_ID': 'github_0228ccaa-2b1a-4e0b-b278-d93792321932', 'RUNNER_ARCH': 'X64', 'MEMORY_PRESSURE_WATCH': '/sys/fs/cgroup/system.slice/hosted-compute-agent.service/memory.pressure', 'RUNNER_TEMP': '/home/runner/work/_temp', 'GITHUB_STATE': '/home/runner/work/_temp/_runner_file_commands/save_state_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'EDGEWEBDRIVER': '/usr/local/share/edge_driver', 'JAVA_HOME_21_X64': '/usr/lib/jvm/temurin-21-jdk-amd64', 'GITHUB_ENV': '/home/runner/work/_temp/_runner_file_commands/set_env_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_EVENT_PATH': '/home/runner/work/_temp/_github_workflow/event.json', 'INVOCATION_ID': '74df5cb0de2f482f806b1e113692a638', 'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ID': '53024682981', 'JAVA_HOME_17_X64': '/usr/lib/jvm/temurin-17-jdk-amd64', 'ANDROID_NDK_HOME': '/usr/local/lib/android/sdk/ndk/27.3.13750724', 'GITHUB_STEP_SUMMARY': '/home/runner/work/_temp/_runner_file_commands/step_summary_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'HOMEBREW_NO_AUTO_UPDATE': '1', 'GITHUB_ACTOR': 'thorwhalen', 'NVM_DIR': '/home/runner/.nvm', 'SGX_AESM_ADDR': '1', 'GITHUB_RUN_ATTEMPT': '1', 'ANDROID_HOME': '/usr/local/lib/android/sdk', 'GITHUB_GRAPHQL_URL': 'https://api.github.com/graphql', 'ACCEPT_EULA': 'Y', 'USER': 'runner', 'PSModulePath': '/root/.local/share/powershell/Modules:/usr/local/share/powershell/Modules:/opt/microsoft/powershell/7/Modules:/usr/share/az_15.6.1', 'GITHUB_ACTION_PATH': '/home/runner/work/_actions/i2mint/epythet/master/actions/publish-github-pages', 'GITHUB_SERVER_URL': 'https://github.com', 'PIPX_HOME': '/opt/pipx', 'GECKOWEBDRIVER': '/usr/local/share/gecko_driver', 'CHROMEWEBDRIVER': '/usr/local/share/chromedriver-linux64', 'SHLVL': '1', 'ANDROID_SDK_ROOT': '/usr/local/lib/android/sdk', 'VCPKG_INSTALLATION_ROOT': '/usr/local/share/vcpkg', 'GITHUB_ACTOR_ID': '1906276', 'ACTIONS_ORCHESTRATION_ID': '32432e8e-6ac3-83f2-b667-df1c5b5951fd.ci.github-pages._\_default', 'RUNNER_TOOL_CACHE': '/opt/hostedtoolcache', 'ImageVersion': '20261214.36.1', 'Python3_ROOT_DIR': '/opt/hostedtoolcache/Python/3.12.16/x64', 'DOTNET_NOLOGO': '1', 'GITHUB_ARTIFACTS': '/home/runner/work/_temp/_runner_file_commands/artifacts_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_WORKFLOW_SHA': '7f4ed17d7f46c53d43c4008a7c98782fab117098', 'GITHUB_REF_NAME': 'main', 'GITHUB_JOB': 'github-pages', 'LD_LIBRARY_PATH': '/opt/hostedtoolcache/Python/3.12.16/x64/lib:/opt/hostedtoolcache/Python/3.11.18/x64/lib', 'XDG_RUNTIME_DIR': '/run/user/1001', 'AZURE_EXTENSION_DIR': '/opt/az/azcliextensions', 'GOROOT_1_26_X64': '/opt/hostedtoolcache/go/1.26.12/x64', 'GITHUB_REPOSITORY': 'addaix/openloops', 'Python2_ROOT_DIR': '/opt/hostedtoolcache/Python/3.12.16/x64', 'ANDROID_NDK_ROOT': '/usr/local/lib/android/sdk/ndk/27.3.13750724', 'CHROME_BIN': '/usr/bin/google-chrome', 'GITHUB_RETENTION_DAYS': '90', 'JOURNAL_STREAM': '10:13219', 'RUNNER_WORKSPACE': '/home/runner/work/openloops', 'GITHUB_ACTION_REPOSITORY': '', 'HCA_CLOUD_PROVIDER': 'azure', 'PATH': '/opt/hostedtoolcache/Python/3.12.16/x64/bin:/opt/hostedtoolcache/Python/3.12.16/x64:/opt/hostedtoolcache/Python/3.11.18/x64/bin:/opt/hostedtoolcache/Python/3.11.18/x64:/snap/bin:/home/runner/.local/bin:/opt/pipx_bin:/home/runner/.cargo/bin:/home/runner/.config/composer/vendor/bin:/usr/local/.ghcup/bin:/home/runner/.dotnet/tools:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin', 'GITHUB_BASE_REF': '', 'GHCUP_INSTALL_BASE_PREFIX': '/usr/local', 'CI': 'true', 'SWIFT_PATH': '/usr/share/swift/usr/bin', 'ImageOS': 'ubuntu26', 'GITHUB_REPOSITORY_OWNER': 'addaix', 'GITHUB_HEAD_REF': '', 'GITHUB_ACTION_REF': '', 'ENABLE_RUNNER_TRACING': 'true', 'GITHUB_WORKFLOW': 'Continuous Integration', 'DEBIAN_FRONTEND': 'noninteractive', 'GITHUB_OUTPUT': '/home/runner/work/_temp/_runner_file_commands/set_output_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'AGENT_TOOLSDIRECTORY': '/opt/hostedtoolcache', '_': '/opt/hostedtoolcache/Python/3.12.16/x64/bin/epythet', 'EPYTHET_PROJECT_DIR': '/home/runner/work/openloops/openloops', 'EPYTHET_OVERRIDES': '{"api_generator": "autosummary", "ignore": ["tests/", "scrap/", "examples/"]}', 'EPYTHET_BUILD_INFO': '{"schema_version": 1, "built_at": "2026-12-31T19:28:38Z", "package": {"name": "openloops", "version": "0.1.340", "display_name": "openloops", "source": "pyproject.toml"}, "git": {"available": true, "commit": "7f4ed17d7f46c53d43c4008a7c98782fab117098", "short_commit": "7f4ed17", "branch": "main", "tags": [], "dirty": false, "remote_url": "https://github.com/addaix/openloops", "commit_url": "https://github.com/addaix/openloops/commit/7f4ed17d7f46c53d43c4008a7c98782fab117098", "error": null}, "ci": {"provider": "github", "repository": "addaix/openloops", "sha": "7f4ed17d7f46c53d43c4008a7c98782fab117098", "sha_in_history": true, "ref": "refs/heads/main", "ref_name": "main", "run_id": "53024682981", "run_url": "https://github.com/addaix/openloops/actions/runs/53024682981", "server_url": "https://github.com"}, "tools": {"epythet": "0.2.36", "sphinx": "9.1.1", "docutils": "0.22.4", "python": "3.12.16"}, "config": {"theme": "auto", "html_theme": "pydata_sphinx_theme", "accent": "#006d67", "mode": "auto", "api_generator": "autosummary", "ignore": ["tests/", "scrap/", "examples/"], "agent_outputs": true, "aggregates": ["md"], "ai_artifacts": true, "provenance": true, "docs_dir": "docsrc"}, "site": {"modules_documented": null, "objects_documented": null}, "pypi": {"checked": true, "latest": "0.1.341", "relation": "behind", "error": null}, "reproduce": "git clone https://github.com/addaix/openloops && cd openloops\\\\ngit checkout 7f4ed17d7f46c53d43c4008a7c98782fab117098\\\\npip install \\\\"epythet==0.2.36\\\\"\\\\nepythet quickstart . --ignore tests/ scrap/ examples/", "warnings": [], "alignment": {"aligned": false, "notes": ["The documented version (0.1.340) is behind the latest release on PyPI (0.1.341): \`pip install openloops\` gives newer code than these docs describe."]}}', 'DOCUTILSCONFIG': '/home/runner/work/openloops/openloops/docsrc/docutils.conf', 'SPHINX_LLM_SUMMARY_EXTRA_BODY': '{"reasoning_effort": "none"}'}), path=None)

The closer’s settings: the `closer` section of [`config_path()`](#openloops.closer.config_path), e.g.
`{"closer": {"owners": ["me", "my-org"], "shared_repos": ["my-org/a-shared-repo"]}}`.

`OPENLOOPS_CLOSE_OWNERS` (comma-separated), when set, replaces `owners` for one
run. A missing file means no settings; an unreadable one is an error, never a silent
default.

```pycon
>>> close_settings(environ={'OPENLOOPS_CLOSE_OWNERS': 'acme, widgets'},
...                path=Path('/nonexistent/c.json'))
CloseSettings(owners=('acme', 'widgets'), shared_repos=(), voice_shared_repos=())
```

* **Return type:**
  [`CloseSettings`](#openloops.closer.CloseSettings)

### openloops.closer.config_path(`*`, environ=None)

The person’s openloops settings file: `OPENLOOPS_CONFIG`, else
`$XDG_CONFIG_HOME/openloops/config.json` (`~/.config/openloops/config.json`).

```pycon
>>> config_path(environ={'OPENLOOPS_CONFIG': '/x/c.json'}).as_posix()
'/x/c.json'
>>> config_path(environ={'XDG_CONFIG_HOME': '/cfg'}).as_posix()
'/cfg/openloops/config.json'
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### openloops.closer.decision_refusal(issue, `*`, owners, shared_repos=())

Why a decision must not be recorded on *issue*, or `""`: it must be open, in a
trusted owner’s repository that is not shared (as [`refusal()`](#openloops.closer.refusal), without the
manual-task and author conditions: a decision is recorded where it was asked).

```pycon
>>> ok = {'ref': 'me/r#1', 'state': 'OPEN', 'outside_collaborators': 0}
>>> decision_refusal(ok, owners=('me',))
''
>>> decision_refusal({**ok, 'state': 'CLOSED'}, owners=('me',))
'the issue is not open'
>>> decision_refusal({**ok, 'outside_collaborators': None}, owners=('me',))
'me/r is shared (unknown outside collaborators): add it to closer.shared_repos to allow'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.closer.icebox_issue(ref, \*, until=None, why='', thaw=False, gh=<function \_gh_cli>, deliver=None, owners=None, login=None, shared_repos=None, now=None, dry_run=False)

Put the open issue *ref* in the icebox until *until* (a date or a span such as
`90d`, `3m`; none: 90 days), or take it out (`thaw=True`). ADR-027.

Two writes: the `icebox` label (added, or removed on a thaw; made in the repository
first when it has none), then one comment whose last line is the
`openloops-icebox` marker with the revisit date. It never closes or edits the
issue. As [`decision_refusal()`](#openloops.closer.decision_refusal): the issue must be open, in a trusted owner’s
repository that is not shared. Iceboxing again until the same date, or thawing an
issue that is not iceboxed, writes nothing.

The reason (`why`) is written only on a private repository nobody but the person
can read (no other collaborator or member); elsewhere it stays in the result row.

Returns `{ref, action, reason, title, until, was_until, why, why_shown}`: `action` is
`iceboxed`, `thawed`, `already`, `would-icebox`/`would-thaw` (dry run),
`refused` or `error`; `was_until` is the date the newest marker held.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.closer.other_readers(repo, \*, login, gh=<function \_gh_cli>)

How many people besides *login* have access to *repo* (`owner/name`).

Every kind of access counts: an organisation’s owners, its members (through a team or
the organisation’s default permission) and outside collaborators. `None` when it
cannot be read (no right to list them, no login to leave out, a list with nobody in
it, not even the person): a caller takes that as shared.

It decides where the least evidence is asked for, a close on the person’s spoken word
([`openloops.word_close`](openloops.word_close.html.md#module-openloops.word_close)), and where a comment shows the person’s own words and
commands (`_sole_reader()`). Whether the writers here may write at all
counts outside collaborators ([`refusal()`](#openloops.closer.refusal)).

```pycon
>>> other_readers('me/r', login='me', gh=lambda args: (0, '2\n1\n'))  # two pages
3
>>> other_readers('me/r', login='me', gh=lambda args: (1, 'HTTP 403')) is None
True
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.closer.read_issue(ref, \*, gh=<function \_gh_cli>, login=None)

The issue’s state, labels, author and body, plus its comments’ last lines.

Only each comment’s last line is read (where the marker lives), never whole
comments: they are other people’s text. With `login`, only that login’s comments
count: anyone who can comment could otherwise post a marker and silence a report.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.closer.record_check(ref, verdict, \*, note='', proposal='', by='', gh=<function \_gh_cli>, deliver=None, owners=None, login=None, shared_repos=None, now=None, dry_run=False)

Record a check of owed task *ref* (#257): one comment ending in the
`openloops-check` marker ([`openloops.checks`](openloops.checks.html.md#module-openloops.checks)), and nothing else.

It never closes, edits or labels: a `done`, `not-needed` or `needs-edit` verdict
is written as a proposal. Every condition of [`refusal()`](#openloops.closer.refusal) holds, as for a report.
The note and the proposal are scrubbed, capped, put in inline code, and withheld
unless the repository is private and nobody else has access to it (the result row keeps
them, for the person). `by` is a short name (letters, digits, `.@-`), shown only there.
Posting again when the newest check already says the same verdict, the same note, the
same UTC day, posts nothing (only the person’s own comments are read, so nobody else
can silence or fake one); a different verdict or note in between is a new check, and
so is one after the issue changed (edited, renamed or reopened): the last one is then
about an earlier state of it.

Returns `{ref, verdict, action, reason, title, proposal, proposal_text, commented,
note, by}` (`proposal`: whether the verdict proposes something): `action` is
`recorded`, `already-recorded`, `would-record` (dry run), `refused` or
`error` (`gh` failed: retry).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.closer.record_decisions(items, \*, batch, template_private='\*\*Decision recorded:\*\* {decision}\\n\\n\*\*Next:\*\* {next}', template_public='A decision on this issue was recorded; it is followed up elsewhere.', gh=<function \_gh_cli>, deliver=None, owners=None, login=None, shared_repos=None, dry_run=False)

Record each accepted decision on its issue: one comment, once per *batch* (#112).

*items* are `{id: "owner/repo#N", decision, next, public?}` (`decision_line` is read
as `decision`). `template_private` is for a private repository nobody else has
access to; anywhere else the text is `template_public`, or the item’s `public`. A
comment by your own login ending with this batch’s marker means it was
posted already: a retried batch posts nothing twice. Returns one row per item:
`{id, action, reason, decision?, next?, comment?}` with `action` `posted`, `would-post` (dry run,
with the text), `skipped` (closed, refused, already recorded, no decision) or
`error` (`gh` failed: retry the batch).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.closer.refusal(issue, `*`, owners, login, shared_repos=())

Why this module must not write to *issue*, or `""`. The five conditions.

```pycon
>>> ok = {'ref': 'me/r#1', 'state': 'OPEN', 'labels': [{'name': 'manual-task'}],
...       'author': {'login': 'me'}}
>>> refusal(ok, owners=('me',), login='me')
''
>>> refusal({**ok, 'state': 'CLOSED'}, owners=('me',), login='me')
'the issue is not open'
>>> refusal(ok, owners=('client',), login='me')
"owner 'me' is not one this module may write to (closer.owners)"
>>> refusal({**ok, 'author': {'login': 'someone'}}, owners=('me',), login='me')
"filed by 'someone', not by the person's own login 'me'"
>>> refusal({**ok, 'outside_collaborators': 2}, owners=('me',), login='me')
'me/r is shared (2 outside collaborators): add it to closer.shared_repos to allow'
>>> refusal({**ok, 'outside_collaborators': 2}, owners=('me',), login='me',
...         shared_repos=('me/r',))
''
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.closer.repair_body(ref, \*, gh=<function \_gh_cli>, deliver=None, owners=None, login=None, shared_repos=None, dry_run=False)

Repair manual task *ref*’s body in place (ADR-024; `ol task-lint REF --fix`).

The new body is [`openloops.task_lint.repair_task()`](openloops.task_lint.html.md#openloops.task_lint.repair_task) applied to the body read now,
and nothing else: there is no `body=` or `text=` argument, so no hook, sweep or
agent can put words into an issue through it. It is additive (`_additive()` is
checked at run time), idempotent (an unchanged body writes nothing), keeps the
`<!-- needs-human -->` marker last, posts no comment, and refuses when the added text
changes under [`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub). Every condition of [`refusal()`](#openloops.closer.refusal) holds.
The body is read again just before the write; if it changed meanwhile, nothing is written.

Then the task labels ([`openloops.task_body.LABELS`](openloops.task_body.html.md#openloops.task_body.LABELS)) the (repaired) body gives
([`openloops.task_body.labels_of()`](openloops.task_body.html.md#openloops.task_body.labels_of)) and the issue lacks are added, a missing one
made in the repository first, so GitHub, `ge` and a label search see the same kind
of task as the board. Add-only, but for `do/run`: it gives way to `do/hands`
([`openloops.task_body.GIVES_WAY_TO`](openloops.task_body.html.md#openloops.task_body.GIVES_WAY_TO)), so it is removed, and named in
`labels_swapped`, when the body gives `do/hands`, and not added beside a
`do/hands` a person gave. Any other task label the body does not give is left and
named in `labels_extra`.

Returns `{ref, action, reason, applied, left, labels_added, labels_swapped,
labels_extra}` (and `labels_error` when a label could not be moved): `action` is
`repaired`, `would-repair` (dry run), `unchanged`, `refused` or `error`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.closer.report(ref, \*, attempt, ran='', ran_label='', outcome='done', by='', note='', check=None, check_source='', gh=<function \_gh_cli>, deliver=None, run_check=<function default_run_check>, owners=None, login=None, shared_repos=None, dry_run=False)

Report an outcome for one manual task; close it only if its check passes.

`outcome` is `done`, `failed` or `check-only` (nothing ran; the check is run to
see whether it is already done), or `blocked` / `needs-owner` (one comment that
says the task could not be finished, with `note` as the reason; no check runs,
nothing closes and no label is written: action `reported`). `by` names who
reported (a person, a browser agent, a script). `ran` is a one-line description of what ran (it is
scrubbed before it is posted); `ran_label` names it without its text (`"step s3 of
run plan p (ab12cd34)"`), and is what a comment says instead of the command and the
check unless the repository is private and nobody else has access to it. `check` overrides the issue’s own `**Verify:**`
command; `check_source` says where it came from (`"run plan <hash8>"`).

`attempt` is the id the comment’s marker carries, or a function from the decided
action (`closed`, `attempted`, `no-check`) to that id.

Returns `{ref, action, reason, check, check_status, commented, title}` (`title`: the issue’s title as one scrubbed line, untrusted text; empty until the issue is read) where `action` is
one of `closed`, `attempted`, `reported` (a blocked or needs-owner report was
posted), `open` (nothing ran and the check fails: nothing written), `no-check` (reported in a comment when something ran; never closed),
`refused` (a condition failed: nothing written) or `error` (`gh` could not read
or write: retry; the same attempt id posts no second comment). `dry_run` decides as usual and
writes nothing.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.closer.task_done(ref, \*, outcome='done', by='', note='', gh=<function \_gh_cli>, deliver=None, run_check=<function default_run_check>, owners=None, login=None, shared_repos=None, now=None, dry_run=False)

The person says a manual task is done (`ol done <task>`): close it only if its check passes.

ADR-015 §1: the report is a hint and the issue’s `**Verify:**` check is the
evidence. A pass posts one comment naming the check and closes; a fail posts one
comment and marks the issue `attempted`; with no check nothing is written (only
the person’s own close ends such a task). Every condition of [`refusal()`](#openloops.closer.refusal) holds as
for any other report.

The attempt id is the UTC day and the outcome, so repeating the same report on the
same day posts nothing new, while a pass after a fail still says so. Only markers on
the person’s own comments count ([`read_issue()`](#openloops.closer.read_issue)), so nobody else can silence one.

`outcome="blocked"` or `"needs-owner"` (with `note` saying why and `by` who
reports) is the other report: “I could not finish this”, on the record. It posts one
comment, runs no check and closes nothing, so a report that something is stuck can never
end a task (and `done` still closes only on a passing check, whoever reports it). The attempt id carries the outcome, so the same report on the same
day posts once.

Returns [`report()`](#openloops.closer.report)’s record, with `kind: "task"`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.closer.trusted_owners(\*, gh=<function \_gh_cli>, environ=environ({'SHELL': '/bin/bash', 'SELENIUM_JAR_PATH': '/usr/share/java/selenium-server.jar', 'GITHUB_WORKSPACE': '/home/runner/work/openloops/openloops', 'JAVA_HOME_11_X64': '/usr/lib/jvm/temurin-11-jdk-amd64', 'JAVA_HOME_25_X64': '/usr/lib/jvm/temurin-25-jdk-amd64', 'PROJECT_NAME': 'openloops', 'PKG_CONFIG_PATH': '/opt/hostedtoolcache/Python/3.12.16/x64/lib/pkgconfig', 'GITHUB_PATH': '/home/runner/work/_temp/_runner_file_commands/add_path_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_ACTION': '_\_i2mint_epythet', 'JAVA_HOME': '/usr/lib/jvm/temurin-25-jdk-amd64', 'GITHUB_RUN_NUMBER': '1827', 'RUNNER_NAME': 'GitHub Actions 1000046410', 'GRADLE_HOME': '/usr/share/gradle-9.9.4', 'GITHUB_REPOSITORY_OWNER_ID': '159425785', 'ACTIONS_RUNNER_ACTION_ARCHIVE_CACHE': '/opt/actionarchivecache', 'XDG_CONFIG_HOME': '/home/runner/.config', 'Python_ROOT_DIR': '/opt/hostedtoolcache/Python/3.12.16/x64', 'MEMORY_PRESSURE_WRITE': 'c29tZSAyMDAwMDAgMjAwMDAwMAA=', 'DOTNET_SKIP_FIRST_TIME_EXPERIENCE': '1', 'ANT_HOME': '/usr/share/ant', 'GITHUB_TRIGGERING_ACTOR': 'thorwhalen', 'pythonLocation': '/opt/hostedtoolcache/Python/3.12.16/x64', 'GITHUB_REF_TYPE': 'branch', 'HOMEBREW_CLEANUP_PERIODIC_FULL_DAYS': '3650', 'ACTIONS_RUNNER_RETURN_JOB_RESULT_FOR_HOSTED': '1', 'ANDROID_NDK': '/usr/local/lib/android/sdk/ndk/27.3.13750724', 'BOOTSTRAP_HASKELL_NONINTERACTIVE': '1', 'PWD': '/home/runner/work/openloops/openloops', 'PIPX_BIN_DIR': '/opt/pipx_bin', 'LOGNAME': 'runner', 'GITHUB_ARTIFACTS_LIST': '/home/runner/work/_temp/_runner_file_commands/artifacts_list_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_REPOSITORY_ID': '1346350581', 'GITHUB_ACTIONS': 'true', 'USE_BAZEL_FALLBACK_VERSION': 'silent:', 'ANDROID_NDK_LATEST_HOME': '/usr/local/lib/android/sdk/ndk/30.0.16248370', 'SYSTEMD_EXEC_PID': '2056', 'GITHUB_SHA': '7f4ed17d7f46c53d43c4008a7c98782fab117098', 'GITHUB_WORKFLOW_REF': 'addaix/openloops/.github/workflows/ci.yml@refs/heads/main', 'POWERSHELL_DISTRIBUTION_CHANNEL': 'GitHub-Actions-Linux', 'RUNNER_ENVIRONMENT': 'github-hosted', 'DOTNET_MULTILEVEL_LOOKUP': '0', 'GOROOT_1_27_X64': '/opt/hostedtoolcache/go/1.27.5/x64', 'GITHUB_REF': 'refs/heads/main', 'RUNNER_OS': 'Linux', 'GITHUB_REF_PROTECTED': 'false', 'HOME': '/home/runner', 'GITHUB_API_URL': 'https://api.github.com', 'LANG': 'C.UTF-8', 'GOROOT_1_25_X64': '/opt/hostedtoolcache/go/1.25.14/x64', 'RUNNER_TRACKING_ID': 'github_0228ccaa-2b1a-4e0b-b278-d93792321932', 'RUNNER_ARCH': 'X64', 'MEMORY_PRESSURE_WATCH': '/sys/fs/cgroup/system.slice/hosted-compute-agent.service/memory.pressure', 'RUNNER_TEMP': '/home/runner/work/_temp', 'GITHUB_STATE': '/home/runner/work/_temp/_runner_file_commands/save_state_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'EDGEWEBDRIVER': '/usr/local/share/edge_driver', 'JAVA_HOME_21_X64': '/usr/lib/jvm/temurin-21-jdk-amd64', 'GITHUB_ENV': '/home/runner/work/_temp/_runner_file_commands/set_env_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_EVENT_PATH': '/home/runner/work/_temp/_github_workflow/event.json', 'INVOCATION_ID': '74df5cb0de2f482f806b1e113692a638', 'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ID': '53024682981', 'JAVA_HOME_17_X64': '/usr/lib/jvm/temurin-17-jdk-amd64', 'ANDROID_NDK_HOME': '/usr/local/lib/android/sdk/ndk/27.3.13750724', 'GITHUB_STEP_SUMMARY': '/home/runner/work/_temp/_runner_file_commands/step_summary_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'HOMEBREW_NO_AUTO_UPDATE': '1', 'GITHUB_ACTOR': 'thorwhalen', 'NVM_DIR': '/home/runner/.nvm', 'SGX_AESM_ADDR': '1', 'GITHUB_RUN_ATTEMPT': '1', 'ANDROID_HOME': '/usr/local/lib/android/sdk', 'GITHUB_GRAPHQL_URL': 'https://api.github.com/graphql', 'ACCEPT_EULA': 'Y', 'USER': 'runner', 'PSModulePath': '/root/.local/share/powershell/Modules:/usr/local/share/powershell/Modules:/opt/microsoft/powershell/7/Modules:/usr/share/az_15.6.1', 'GITHUB_ACTION_PATH': '/home/runner/work/_actions/i2mint/epythet/master/actions/publish-github-pages', 'GITHUB_SERVER_URL': 'https://github.com', 'PIPX_HOME': '/opt/pipx', 'GECKOWEBDRIVER': '/usr/local/share/gecko_driver', 'CHROMEWEBDRIVER': '/usr/local/share/chromedriver-linux64', 'SHLVL': '1', 'ANDROID_SDK_ROOT': '/usr/local/lib/android/sdk', 'VCPKG_INSTALLATION_ROOT': '/usr/local/share/vcpkg', 'GITHUB_ACTOR_ID': '1906276', 'ACTIONS_ORCHESTRATION_ID': '32432e8e-6ac3-83f2-b667-df1c5b5951fd.ci.github-pages._\_default', 'RUNNER_TOOL_CACHE': '/opt/hostedtoolcache', 'ImageVersion': '20261214.36.1', 'Python3_ROOT_DIR': '/opt/hostedtoolcache/Python/3.12.16/x64', 'DOTNET_NOLOGO': '1', 'GITHUB_ARTIFACTS': '/home/runner/work/_temp/_runner_file_commands/artifacts_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'GITHUB_WORKFLOW_SHA': '7f4ed17d7f46c53d43c4008a7c98782fab117098', 'GITHUB_REF_NAME': 'main', 'GITHUB_JOB': 'github-pages', 'LD_LIBRARY_PATH': '/opt/hostedtoolcache/Python/3.12.16/x64/lib:/opt/hostedtoolcache/Python/3.11.18/x64/lib', 'XDG_RUNTIME_DIR': '/run/user/1001', 'AZURE_EXTENSION_DIR': '/opt/az/azcliextensions', 'GOROOT_1_26_X64': '/opt/hostedtoolcache/go/1.26.12/x64', 'GITHUB_REPOSITORY': 'addaix/openloops', 'Python2_ROOT_DIR': '/opt/hostedtoolcache/Python/3.12.16/x64', 'ANDROID_NDK_ROOT': '/usr/local/lib/android/sdk/ndk/27.3.13750724', 'CHROME_BIN': '/usr/bin/google-chrome', 'GITHUB_RETENTION_DAYS': '90', 'JOURNAL_STREAM': '10:13219', 'RUNNER_WORKSPACE': '/home/runner/work/openloops', 'GITHUB_ACTION_REPOSITORY': '', 'HCA_CLOUD_PROVIDER': 'azure', 'PATH': '/opt/hostedtoolcache/Python/3.12.16/x64/bin:/opt/hostedtoolcache/Python/3.12.16/x64:/opt/hostedtoolcache/Python/3.11.18/x64/bin:/opt/hostedtoolcache/Python/3.11.18/x64:/snap/bin:/home/runner/.local/bin:/opt/pipx_bin:/home/runner/.cargo/bin:/home/runner/.config/composer/vendor/bin:/usr/local/.ghcup/bin:/home/runner/.dotnet/tools:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin', 'GITHUB_BASE_REF': '', 'GHCUP_INSTALL_BASE_PREFIX': '/usr/local', 'CI': 'true', 'SWIFT_PATH': '/usr/share/swift/usr/bin', 'ImageOS': 'ubuntu26', 'GITHUB_REPOSITORY_OWNER': 'addaix', 'GITHUB_HEAD_REF': '', 'GITHUB_ACTION_REF': '', 'ENABLE_RUNNER_TRACING': 'true', 'GITHUB_WORKFLOW': 'Continuous Integration', 'DEBIAN_FRONTEND': 'noninteractive', 'GITHUB_OUTPUT': '/home/runner/work/_temp/_runner_file_commands/set_output_3634fd98-4bbc-4962-ba86-5b5922ee6d91', 'AGENT_TOOLSDIRECTORY': '/opt/hostedtoolcache', '_': '/opt/hostedtoolcache/Python/3.12.16/x64/bin/epythet', 'EPYTHET_PROJECT_DIR': '/home/runner/work/openloops/openloops', 'EPYTHET_OVERRIDES': '{"api_generator": "autosummary", "ignore": ["tests/", "scrap/", "examples/"]}', 'EPYTHET_BUILD_INFO': '{"schema_version": 1, "built_at": "2026-12-31T19:28:38Z", "package": {"name": "openloops", "version": "0.1.340", "display_name": "openloops", "source": "pyproject.toml"}, "git": {"available": true, "commit": "7f4ed17d7f46c53d43c4008a7c98782fab117098", "short_commit": "7f4ed17", "branch": "main", "tags": [], "dirty": false, "remote_url": "https://github.com/addaix/openloops", "commit_url": "https://github.com/addaix/openloops/commit/7f4ed17d7f46c53d43c4008a7c98782fab117098", "error": null}, "ci": {"provider": "github", "repository": "addaix/openloops", "sha": "7f4ed17d7f46c53d43c4008a7c98782fab117098", "sha_in_history": true, "ref": "refs/heads/main", "ref_name": "main", "run_id": "53024682981", "run_url": "https://github.com/addaix/openloops/actions/runs/53024682981", "server_url": "https://github.com"}, "tools": {"epythet": "0.2.36", "sphinx": "9.1.1", "docutils": "0.22.4", "python": "3.12.16"}, "config": {"theme": "auto", "html_theme": "pydata_sphinx_theme", "accent": "#006d67", "mode": "auto", "api_generator": "autosummary", "ignore": ["tests/", "scrap/", "examples/"], "agent_outputs": true, "aggregates": ["md"], "ai_artifacts": true, "provenance": true, "docs_dir": "docsrc"}, "site": {"modules_documented": null, "objects_documented": null}, "pypi": {"checked": true, "latest": "0.1.341", "relation": "behind", "error": null}, "reproduce": "git clone https://github.com/addaix/openloops && cd openloops\\\\ngit checkout 7f4ed17d7f46c53d43c4008a7c98782fab117098\\\\npip install \\\\"epythet==0.2.36\\\\"\\\\nepythet quickstart . --ignore tests/ scrap/ examples/", "warnings": [], "alignment": {"aligned": false, "notes": ["The documented version (0.1.340) is behind the latest release on PyPI (0.1.341): \`pip install openloops\` gives newer code than these docs describe."]}}', 'DOCUTILSCONFIG': '/home/runner/work/openloops/openloops/docsrc/docutils.conf', 'SPHINX_LLM_SUMMARY_EXTRA_BODY': '{"reasoning_effort": "none"}'}), settings=None)

Whose trackers this module may write to: the configured owners, else the login.

```pycon
>>> trusted_owners(settings=CloseSettings(owners=('acme', 'widgets')))
('acme', 'widgets')
>>> trusted_owners(gh=lambda args, **kw: (0, 'me\n'), settings=CloseSettings())
('me',)
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.closer.who(\*, gh=<function \_gh_cli>, settings=None)

`(trusted owners, login, shared repos allowed)`, resolved once per run.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]]
