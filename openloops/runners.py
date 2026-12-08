"""Environment and tool runners for the write guard (#283): pyenv and its clones, asdf, mise,
conda, mamba, micromamba, pixi, hatch, pipenv, rye, direnv, nix, bundle, rustup, tox, nox...;
and database clients (#282: psql, mysql, duckdb, sqlite3, mongosh, redis-cli...), which read
only their version and help.

Each runner here is default-deny: a use is a read only when it is one of the runner's
:attr:`Runner.reads` (a subcommand, with any arguments after it) or :attr:`Runner.sole`
(read only as the whole argument list: ``mise -v`` prints the version, but ``mise -v run
x`` is the verbose flag on a task; ``pipenv --venv`` reads, ``pipenv --venv run x`` runs).
The other uses install, switch versions, run a project's tasks (``pixi run TASK``, ``hatch
run``), or evaluate a project's code (``direnv exec`` loads ``.envrc``, ``nix-shell``
evaluates ``shell.nix``, ``bundle exec`` the ``Gemfile``). The exception is a runner that
only hands a command to an environment (``pyenv exec CMD``, ``asdf exec CMD``, ``conda run
-n ENV CMD``): there CMD is returned to be judged like any command. The variables that
point these runners at other code (``PYENV_ROOT``, ``CONDA_EXE``, ``CONDARC``...) are
refused by :data:`~openloops.predicate_safety.RUNS_PROGRAM_ENV`. Pure: no I/O.

>>> judge('pyenv', ['exec', 'rm', 'x']), judge('pyenv', ['versions'])
(['rm', 'x'], '')
>>> judge('pixi', ['run', 'test'])
'pixi run (runs a task or code the guard cannot read)'
>>> judge('psql', ['-c', 'select 1']), judge('psql', ['--version'])
('psql (a database client: it runs SQL or client commands the guard cannot read)', '')
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["DB_CLIENTS", "DB_TOOLS", "MODULE_PROGRAMS", "RUNNERS", "Runner", "judge"]

#: Version and help: reads only as the whole argument list.
_SOLE = frozenset(
    {"--version", "-V", "--help", "-h"}
)  # a bare `help` is a file to nix-build


@dataclass(frozen=True)
class Runner:
    """What one runner does that reads, and how it hands a command over.

    *reads*: subcommands that only read, as one or two words (``"env list"``), with any
    arguments after them. *sole*: argument lists of one word that read only on their own.
    *run*: subcommands whose remaining words (after the options in *run_values* /
    *run_flags*) are a command to judge; any other run option is refused. *refusal*: why
    any other use is refused, when one reason fits them all. *writing_options* and
    *bare_reads*: see each field.
    """

    reads: frozenset[str] = frozenset()
    sole: frozenset[str] = _SOLE
    run: frozenset[str] = frozenset()
    run_values: frozenset[str] = frozenset()
    run_flags: frozenset[str] = frozenset()
    refusal: str = ""
    every: bool = False  # it runs every task it is given: each word must be a read
    #: Options that write wherever they stand (``bq ls --apilog=F``: bq takes its global
    #: flags after the command too; #295).
    writing_options: frozenset[str] = frozenset()
    #: Reads that take no operand: a bare word after one may be a subcommand
    #: (``heroku apps destroy x``, if topics may be split by a space; #295).
    bare_reads: frozenset[str] = frozenset()
    #: The options of a bare read that take the next word as their value (``-a APP``).
    option_values: frozenset[str] = frozenset()
    #: When set, the only options (by name, dashes and value dropped) a read may carry;
    #: any other is refused (bq's absl flags, wherever they stand; #322).
    allowed_options: frozenset[str] | None = None


#: pyenv and the tools cloned from it: their ``exec`` runs the command with the selected
#: version's ``bin`` first on PATH.
_PYENV = Runner(
    reads=frozenset(
        "versions version version-name version-file version-origin which whence root "
        "prefix commands shims completions virtualenvs latest".split()
    ),
    run=frozenset({"exec"}),
)
_CONDA = Runner(
    reads=frozenset({"info", "list", "search", "env list"}),
    run=frozenset({"run"}),
    # `--cwd` moves to a folder the guard does not follow; `-p` / `--prefix` runs whatever
    # a folder holds (its activation scripts and its `bin`), so both are left out
    run_values=frozenset({"-n", "--name", "-a", "--attach", "--label"}),
    run_flags=frozenset(
        {"-v", "--verbose", "-q", "--quiet", "--dev", "--debug-wrapper-scripts"}
        | {"--no-capture-output", "--live-stream", "--clean-env", "-d", "--detach"}
    ),
)
#: Runners with no read beyond their version and help: each other use installs, updates,
#: deletes, builds, or runs a project's code or tasks.
_ONLY_VERSION = (
    "nix nix-shell nix-build nix-env nix-store nix-collect-garbage nix-channel "
    "nix-instantiate bundle rustup tox nox devbox devenv flox spack volta fnm sdk "
    "conda-env"
).split()

#: The runners, by program name.
RUNNERS: dict[str, Runner] = {
    **dict.fromkeys(("pyenv", "rbenv", "nodenv", "goenv", "jenv"), _PYENV),
    "asdf": Runner(
        reads=frozenset(
            {"version", "current", "list", "where", "which", "info", "plugin list"}
        ),
        run=frozenset({"exec"}),
    ),
    # mise exec installs a missing tool first, and mise config can run code
    **dict.fromkeys(("mise", "rtx"), Runner(sole=_SOLE | {"-v", "version"})),
    **dict.fromkeys(("conda", "mamba", "micromamba"), _CONDA),
    # pixi list and most other pixi commands may update the lock file and install
    "pixi": Runner(reads=frozenset({"info", "task list", "search"})),
    # hatch env show/find install the project's environment plugins; hatch version can
    # run its build hooks
    "hatch": Runner(reads=frozenset({"status"})),
    # pipenv reads its root flags only when there is no subcommand
    "pipenv": Runner(
        reads=frozenset({"graph"}), sole=_SOLE | {"--where", "--venv", "--py"}
    ),
    "rye": Runner(reads=frozenset({"show", "list", "toolchain list"})),
    "direnv": Runner(reads=frozenset({"status", "version"})),
    **dict.fromkeys(_ONLY_VERSION, Runner()),
}
#: Database clients (#282): they run SQL or client commands from their options, operands or
#: input, and both can write (``DROP TABLE``, ``SELECT lo_export(...)``, a function with
#: side effects, ``\\!`` / ``system`` / ``.shell``, ``.output FILE``, a dump to a file). Which
#: SQL only reads cannot be shown from its text, so only the version and help read.
DB_CLIENTS = (
    "psql pg_dump pg_dumpall pg_restore pgcli mysql mariadb mysqldump mariadb-dump mycli "
    "duckdb sqlite3 sqlite litecli sqlite-utils mongosh mongo mongodump mongorestore "
    "mongoexport mongoimport redis-cli valkey-cli clickhouse clickhouse-client sqlcmd "
    "cqlsh snowsql usql influx "
    # single-purpose database tools: create, drop, vacuum, start or stop, back up, restore
    "dropdb createdb dropuser createuser vacuumdb reindexdb clusterdb pg_ctl pg_ctlcluster "
    "pg_dropcluster pg_createcluster initdb postgres pg_basebackup pgbench pg_upgrade "
    "pg_receivewal pg_recvlogical mysqladmin mariadb-admin mysqlsh mysqlimport mysqlcheck "
    "mysqlpump mysqlbinlog mariadb-backup mongofiles mongod redis-server keydb-cli ysqlsh "
    "ycqlsh sqlcipher spatialite sqlite3_rsync isql sqlplus db2 hdbsql trino presto "
    "beeline hive spark-sql impala-shell cypher-shell arangosh mssql-cli csvsql sql2csv "
    "datasette harlequin"
).split()
#: What reads, alone, for a database client: only the long version and help. A short form
#: is a read only where it is that client's own flag: to psql ``-version`` is ``-v ersion``
#: (set a variable, then run SQL from the input) and ``-help`` is ``-h elp`` (a host).
_DB_SOLE = frozenset({"--version", "--help"})
_DB_SHORT = {
    **dict.fromkeys(("sqlite3", "sqlite", "duckdb"), frozenset({"-version", "-help"})),
    "psql": frozenset({"-V", "-?"}),
    **dict.fromkeys(
        ("pg_dump", "pg_dumpall", "pg_restore", "mysql", "mariadb", "mysqldump"),
        frozenset({"-V"}),
    ),
}
RUNNERS.update(
    {
        client: Runner(
            sole=_DB_SOLE | _DB_SHORT.get(client, frozenset()),
            refusal="a database client: it runs SQL or client commands the guard cannot read",
        )
        for client in DB_CLIENTS
    }
)
#: Tools that do other things too, with database subcommands among them (#286): default-deny,
#: only the listed subcommands read (``bq ls``, ``heroku logs``); the rest may drop, reset,
#: migrate or open a SQL shell (``bq rm``, ``supabase db reset``, ``rails db:drop``).
DB_TOOLS: dict[str, frozenset[str]] = {
    "cockroach": frozenset({"version"}),
    "bq": frozenset({"ls", "show", "head", "version", "help"}),
    "supabase": frozenset(
        {"status", "projects list", "functions list", "migration list"}
    ),
    "prisma": frozenset({"version", "validate", "migrate status"}),
    "sqlx": frozenset({"migrate info"}),
    "dbmate": frozenset({"status"}),
    "flyway": frozenset({"info", "validate", "version"}),
    "liquibase": frozenset({"status", "history", "validate"}),
    "alembic": frozenset({"current", "history", "heads", "branches", "show", "check"}),
    "manage.py": frozenset(
        {"check", "showmigrations", "diffsettings", "help", "version"}
    ),
    "rails": frozenset(
        {"routes", "about", "version", "stats", "notes", "db:version", "-v"}
    )
    | {"db:migrate:status"},
    "rake": frozenset(
        {"-T", "--tasks", "-W", "-P", "-A", "--all", "about", "db:version"}
    )
    | {"db:migrate:status"},
    "turso": frozenset(
        {"db list", "db show", "db locations", "auth whoami", "org list"}
    ),
    "pscale": frozenset({"database list", "branch list", "org list", "version"}),
    "neonctl": frozenset({"projects list", "branches list", "databases list", "me"})
    | {"roles list"},
    "heroku": frozenset(
        {"logs", "ps", "apps", "apps:info", "info", "releases", "status"}
    )
    | {"addons", "pg:info", "whoami", "domains", "access", "config", "config:get"},
}
#: Of these, the ones that run every task or command they are given: every word must be
#: a read, options included.
_RUNS_EVERY = frozenset({"rake", "rails", "flyway", "liquibase"})
#: Per tool, what more its reads must respect (#295).
_DB_TOOL_LIMITS: dict[str, dict[str, frozenset[str]]] = {
    # absl flags: `-apilog=F` is `--apilog=F`; a bigqueryrc can set any of them, and
    # `--api` sends the OAuth token to the host it names
    # absl flags (`-apilog=F` is `--apilog=F`), taken before or after the command: only
    # these are known to change nothing outside the listing (#322); `--apilog`,
    # `--flagfile`, `--bigqueryrc`, `--api`, `--credential_file` and the like are refused
    "bq": {
        "allowed_options": frozenset(
            {"format", "project_id", "location", "dataset_id", "max_results", "n"}
            | {"a", "all", "d", "datasets", "j", "jobs", "p", "projects", "m", "models"}
            | {"r", "routines", "t", "transfer_config", "filter", "page_token"}
            | {
                "max_rows",
                "s",
                "start_row",
                "selected_fields",
                "headless",
                "quiet",
                "q",
            }
            | {"nouse_legacy_sql", "use_legacy_sql", "schema", "connection"}
        )
    },
    "heroku": {
        "bare_reads": DB_TOOLS["heroku"] - {"config:get", "apps:info", "pg:info"},
        "option_values": frozenset(
            {"-a", "--app", "-r", "--remote", "-n", "--num", "-s", "--source", "-t"}
            | {"-d", "--dyno", "--team", "--space", "-p", "--ps", "--process-type"}
        ),
    },
}
RUNNERS.update(
    {
        tool: Runner(
            reads=reads, every=tool in _RUNS_EVERY, **_DB_TOOL_LIMITS.get(tool, {})
        )
        for tool, reads in DB_TOOLS.items()
    }
)
RUNNERS["django-admin"] = RUNNERS["manage.py"]
#: Programs that run the command lines they are given through a shell (#289): what they
#: run is built from quoted text and input, so only their version and help read.
RUNNERS.update(
    dict.fromkeys(
        ("parallel", "sem", "env_parallel", "parset", "hyperfine"),
        Runner(refusal="runs the command lines it is given through a shell"),
    )
)
#: Python modules that are one of the runners (``python -m sqlite3 DB SQL``), by the
#: program they are judged as.
MODULE_PROGRAMS = {
    "sqlite3": "sqlite3",
    "sqlite_utils": "sqlite-utils",
    "pgcli": "pgcli",
    "mycli": "mycli",
    "litecli": "litecli",
    "django": "manage.py",  # `python -m django flush` (#286)
}
#: Subcommands that run a project's task or code: named in the refusal.
_RUNS = frozenset({"run", "exec", "x", "shell", "develop", "activate", "up"})


def judge(name: str, args: Sequence[str]) -> list[str] | str:
    """For runner *name* with *args*: the command it hands over (a list of words) to be
    judged, ``""`` when it only reads, or the reason it is refused (a string).

    >>> judge('conda', ['run', '-n', 'e', 'python', '--version'])
    ['python', '--version']
    >>> judge('conda', ['run', '--cwd', '/tmp', 'ls'])
    'conda run --cwd (an option this guard does not know)'
    >>> judge('conda', ['env', 'list']), judge('conda', ['install', 'x'])
    ('', 'conda install (not known to only read)')
    >>> judge('mise', ['-v']), judge('mise', ['-v', 'run', 'x'])
    ('', 'mise -v (not known to only read)')
    """
    runner = RUNNERS[name]
    words = list(args)
    if len(words) == 1 and words[0] in runner.sole:
        return ""
    if runner.refusal:
        return f"{name} ({runner.refusal})"
    if runner.every:  # `rake about db:drop` runs both; `rake -e` is Ruby
        if bad := [word for word in words if word not in runner.reads]:
            return (
                f"{name} {bad[0]} (it runs every task it is given; not known to read)"
            )
        return "" if words else f"{name} with no task (runs the default task)"
    if words and words[0] in runner.run:
        return _handed_over(name, runner, words[0], words[1:])
    if runner.allowed_options is not None and (
        other := [
            w
            for w in words
            if _flag_name(w) and _flag_name(w) not in runner.allowed_options
        ]
    ):
        return f"{name} --{_flag_name(other[0])} (an option this guard does not know to only read)"
    if (
        runner.allowed_options is not None
    ):  # `bq --format=json ls`: flags before the verb
        while words and (
            "=" in words[0] or words[0] in ("-q", "--quiet", "--headless")
        ):
            words = words[1:]
    if wrote := [w for w in words if _flag_name(w) in runner.writing_options]:
        return (
            f"{name} --{_flag_name(wrote[0])} (writes a file, reads options or sends)"
        )
    for size in (2, 1):
        if len(words) >= size and " ".join(words[:size]) in runner.reads:
            verb = " ".join(words[:size])
            if verb in runner.bare_reads and (
                bare := _operands(words[size:], runner.option_values)
            ):
                return (
                    f"{name} {verb} {bare[0]} (may be a subcommand; not known to read)"
                )
            return ""
    if not words:
        return f"{name} with no subcommand (not known to only read)"
    if words[0] in _RUNS:
        return f"{name} {words[0]} (runs a task or code the guard cannot read)"
    return f"{name} {words[0]} (not known to only read)"


def _flag_name(word: str) -> str:
    """An option's name without its dashes or value (``-apilog=F`` and ``--apilog F`` are
    both ``apilog``); ``""`` for a word that is not an option.

    >>> _flag_name("-apilog=F"), _flag_name("--api"), _flag_name("ls")
    ('apilog', 'api', '')
    """
    return word.lstrip("-").split("=", 1)[0] if word.startswith("-") else ""


def _operands(words: Sequence[str], option_values: frozenset[str]) -> list[str]:
    """The words that are neither an option nor the value of one in *option_values*.

    >>> _operands(["-a", "x", "--tail", "destroy"], frozenset({"-a"}))
    ['destroy']
    """
    out, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = word in option_values
        else:
            out.append(word)
    return out


def _handed_over(
    name: str, runner: Runner, verb: str, rest: list[str]
) -> list[str] | str:
    """The command after ``NAME VERB OPTIONS``, or why it is refused."""
    if any("\n" in word or "\r" in word for word in rest):
        # conda writes an argument holding a newline into a script and runs it
        return f"{name} {verb} with a line break in an argument (it becomes a script)"
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        if rest[i] == "--":
            return rest[i + 1 :]
        option = rest[i].split("=", 1)[0]
        if option in runner.run_values:
            i += 1 if "=" in rest[i] else 2
        elif option in runner.run_flags:
            i += 1
        else:
            return f"{name} {verb} {option} (an option this guard does not know)"
    return rest[i:]
