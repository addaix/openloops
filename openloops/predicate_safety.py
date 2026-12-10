"""Is a ``manual-task`` verify predicate a pure read?

``ol owed`` *executes* the shell command an issue carries, to see whether the ask has
been done since. A question ("what do I owe?") must not have a write effect, but a
predicate is free text from an issue body: one ran ``gh workflow run`` and every
``ol owed`` started a deploy (openloops#43).

:func:`write_effect` is the guard. It returns the reason a command is refused, or
``""`` for one that reads. It is a **guard against honest mistakes, not a sandbox**: a
predicate that hides a write behind a script it calls still runs. What it does see, it
sees as the shell would: the command is split into shell words (:mod:`shlex`), then
into simple commands at unquoted ``|``, ``;``, ``&&``, ``||``, ``&`` and newlines, and
``bash -c``, ``ssh host '...'``, ``eval`` and ``$(...)`` are read by recursing into the
command they carry. So ``--jq 'length > 0'`` is an argument, not a redirect, and
``ssh tw 'rm -rf x'`` is an ``rm``.

``gh``, ``git`` and the package managers (npm, pnpm, yarn, pip, uv, brew, cargo, twine,
pipx, go) are **allowlisted**; poetry, pdm and gem are refused (they load plugin code on every command) (:data:`GH_READS`, :data:`GIT_READS`, :data:`PACKAGE_READS`): a
verb not known to read is refused, so ``npm unpublish`` or ``yarn`` (an install) never
runs as a check. Package runners (``npx``, ``uvx``, ``bunx``...) fetch and run code and
are refused. Everything else is denylisted by name (:data:`MUTATORS`,
:data:`SUBCOMMAND_WRITES`, :data:`DEPLOY_MARKERS`). Ambiguity is
refused, never run: the cost of a wrong refusal is one ``?`` row in ``ol owed``; the
cost of a wrong run is a write nobody asked for.

A git read runs programs its repository's config names, in any repository. So ``git -C
DIR`` and ``cd DIR`` stay reads (``git -C ~/x log``, a named checkout), and are refused
only when DIR is a place where a repository arrives as files with its own config: a
temporary, download or trash folder, or a place the text cannot fix (:data:`REPO_DROP_PLACES`);
a ``cd`` there only when git runs after it.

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
"""

from __future__ import annotations

import functools
import os
import posixpath
import re
import urllib.parse
import sys
import shlex
import shutil
from collections.abc import Iterator, Sequence
from contextvars import ContextVar

import openloops.inline_code as inline_code
import openloops.runners as runners
from openloops.read_allowlist import reads_by_allowlist

__all__ = ["write_effect", "command_names", "simple_commands"]

# --------------------------------------------------------------------------------
# The data: what reads, what writes.

#: ``gh <noun> <verb>`` forms that only read. A noun mapped to ``None`` takes no verb
#: (``gh status``). Any other noun or verb is refused. ``gh api`` is judged on its
#: method and fields instead (:func:`_gh_api_effect`).
GH_READS: dict[str, frozenset[str] | None] = {
    "pr": frozenset({"view", "list", "status", "checks", "diff"}),
    "issue": frozenset({"view", "list", "status"}),
    "run": frozenset({"view", "list", "watch"}),  # `watch` waits and prints
    "workflow": frozenset({"view", "list"}),
    "release": frozenset({"view", "list"}),
    "repo": frozenset({"view", "list"}),
    "search": frozenset({"issues", "prs", "repos", "code", "commits"}),
    "auth": frozenset({"status"}),
    "label": frozenset({"list"}),
    "cache": frozenset({"list"}),
    "secret": frozenset({"list"}),
    "variable": frozenset({"list", "get"}),
    "gist": frozenset({"view", "list"}),
    "ruleset": frozenset({"view", "list", "check"}),
    "status": None,
}
#: Options that may sit between ``gh <noun>`` and its verb, with the value they take.
GH_OPTIONS_WITH_VALUE = frozenset({"-R", "--repo", "--hostname"})
#: ``gh api`` short options taking a value, and long ones (``--x value`` form).
GH_API_SHORT_VALUES = "XfFHqtp"
GH_API_LONG_VALUES = frozenset(
    {"--method", "--field", "--raw-field", "--input", "--header", "--jq"}
    | {"--template", "--preview", "--hostname", "--cache"}
)
GH_API_FIELDS = frozenset({"-f", "-F", "--field", "--raw-field"})
#: HTTP methods that read.
READ_METHODS = frozenset({"GET", "HEAD"})

#: ``git`` verbs that read (``fetch`` writes only refs, and is how a check gets fresh).
GIT_READS = frozenset(
    {"status", "log", "diff", "show", "rev-parse", "ls-remote", "describe", "fetch"}
    | {"ls-files", "cat-file", "merge-base", "rev-list", "show-ref", "for-each-ref"}
)
#: ``git branch`` reads only in these forms; a name after them needs ``--list``.
GIT_BRANCH_LISTS = frozenset(
    {"--list", "-l", "-a", "--all", "-r", "--remotes", "--show-current"}
)
#: ``git remote`` reads with no operand, ``-v``, or one of these subcommands.
GIT_REMOTE_READS = frozenset({"get-url", "show"})
#: ``git tag`` lists with these options (and patterns); any other option writes.
GIT_TAG_LISTS = frozenset({"-l", "--list", "-n", "-i", "--ignore-case", "--column"})
GIT_TAG_LIST_PREFIXES = ("--sort", "--contains", "--merged", "--points-at", "--format")
GIT_TAG_LIST_PREFIXES += ("--no-contains", "--no-merged", "--no-column")
#: ``git config`` reads with one of these.
GIT_CONFIG_READS = frozenset(
    {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"}
)
#: A ``git -c key=...`` whose key holds one of these runs a program or rewrites a command.
GIT_CONFIG_RUNS = (
    "command",
    "protocol",
    "clean",
    "smudge",
    "process",
    "uploadpack",
    "receivepack",
    "pager",
    "editor",
    "external",
    "helper",
    "alias.",
    "fsmonitor",
    "hookspath",
    "program",
    "askpass",
    "textconv",
    "proxy",
    "include",  # `include.path`, `includeIf.*.path`: a config file that sets any of these (#246)
)
#: Options that make ``git`` write the named file (``git diff --output=F`` or ``--output F``).
GIT_WRITES_FILE = ("--output", "--output-directory")
#: ``git`` options that name a program to run on the remote end or locally.
GIT_RUNS_PROGRAM = ("--upload-pack", "--receive-pack", "--exec")
#: Options of ``git stash`` that may precede ``list`` or ``show`` and still read.
GIT_STASH_READ_OPTIONS = frozenset({"-p", "--patch", "--stat"})
#: ``git config`` options that write.
GIT_CONFIG_WRITES = frozenset(
    {"--add", "--unset", "--unset-all", "--replace-all", "-e", "--edit"}
)
#: An environment assignment before a command that makes it run something else.
RUNS_PROGRAM_ENV = re.compile(
    r"^(GIT_(SSH|CONFIG|EXTERNAL_DIFF|PAGER|EDITOR|ASKPASS|PROXY_COMMAND|EXEC_PATH"
    r"|SEQUENCE_EDITOR)\w*|LD_\w*|DYLD_\w*|BASH_ENV|ENV|PAGER|EDITOR"
    r"|VISUAL|NODE_OPTIONS|PYTHON(PATH|STARTUP|HOME|USERBASE)|RUBY(OPT|LIB)|GOFLAGS"
    r"|GEM_(HOME|PATH)|GEMRC|RUBYGEMS_\w*|CC|CXX|GCCGO|GOENV|GOROOT|GOTOOLCHAIN|PKG_CONFIG"
    r"|CGO_\w*|PDM_PYTHON|VIRTUAL_ENV"
    # where a program or its config is looked up (#230): a planted one runs
    r"|PATH|path|HOME|XDG_CONFIG_HOME|GIT_DIR|GIT_COMMON_DIR|LESSOPEN|LESSCLOSE|BROWSER"
    r"|GH_(PAGER|BROWSER|CONFIG_DIR)"
    # more ways to run a planted program or config, or to make a read write a file (#232)
    r"|EXECIGNORE|SSH_ASKPASS\w*|ZDOTDIR|LESSKEY\w*|MANPAGER|SYSTEMD_PAGER|JAVA_TOOL_OPTIONS"
    r"|_JAVA_OPTIONS|GIT_TRACE\w*|LESSHISTFILE|SSLKEYLOGFILE|PYTHONPYCACHEPREFIX"
    # a rule, not a list (#234): by its name a variable says it is a search path, a
    # library or option list, a home, a preload or a warning filter (which imports a
    # module), and those decide what the next command loads; and the other loaders
    r"|\w*(PATH|LIB|LIBS|LIBRARY|OPT|OPTS|OPTIONS|HOME|PRELOAD|WARNINGS)|PERL5\w*"
    r"|PROMPT_COMMAND|PS[0-4]|BASH_FUNC_\S*|BASH_CMDS|BASH_ALIASES"
    # the same by suffix: an interpreter, a pager/editor/askpass program, a hook or module
    # list, a config file that can name a program to run, a tool's option variables
    r"|\w*(_PYTHON|PAGER|EDITOR|ASKPASS|HOOKS|MODULES|CONF|CONFIG|CONFIG_FILE|GEMFILE|_RC|_DEFAULTS)"
    r"|PSQLRC|BIGQUERYRC|GIT_ALLOW_PROTOCOL|GIT_PROTOCOL_FROM_USER|PIP_\w*|UV_\w*|npm_config_\w*"
    # an environment runner's own variables: where it finds versions, plugins, its config
    # and the program it wraps (#283)
    r"|(PYENV|RBENV|NODENV|GOENV|JENV|ASDF|MISE|RTX|PIXI|HATCH|PIPENV|RYE|DIRENV|NIX"
    r"|BUNDLE|RUSTUP|VOLTA|FNM|SDKMAN|DEVBOX|FLOX|SPACK|TOX|NOX)_\w*|CONDA\w*|MAMBA\w*"
    # a database client's own variables: its host, service and option files, startup
    # scripts (#282)
    r"|(PG|MYSQL|MARIADB|MONGOSH|REDISCLI|SQLCMD|CQLSH|LITECLI|MYCLI|PGCLI|DUCKDB|SQLITE"
    r"|CLICKHOUSE|USQL|INFLUX)\w*"
    # argcomplete's variables make any argcomplete CLI write its completions over a file
    # (_ARGCOMPLETE_STDOUT_FILENAME); perf support writes a map file on Linux
    r"|_ARGCOMPLETE\w*|_ARC_\w*|COMP_(LINE|POINT|TYPE|KEY|WORDBREAKS|CWORD)"
    r"|PYTHONPERFSUPPORT)\+?="
)
#: ``ssh -o`` options that run a local program.
SSH_RUNS_PROGRAM = ("proxycommand", "localcommand", "permitlocalcommand")
#: Places where a repository arrives as files (an unpacked archive, a download, a mounted
#: disk image) rather than being made by git on this machine, so its ``.git/config`` came
#: with it and names programs a git read runs (``gpg.program``, ``core.fsmonitor``,
#: ``diff.external``...). ``git -C`` into one, or ``cd`` into one followed by git, is
#: refused (#234); any other place stays a read, as a plain ``git log`` in the working
#: directory is. Compared ignoring case (macOS file names do). Absolute folders:
REPO_DROP_PLACES = (
    "/tmp",
    "/private/tmp",
    "/var/tmp",
    "/private/var/tmp",
    "/var/folders",
    "/private/var/folders",
    "/dev/shm",
    "/Volumes",
    "/media",
    "/run/media",  # where Linux mounts a removable disk (`/mnt` is a server's own disk)
    "/run/user",  # a per-user tmpfs, as /dev/shm
)
#: Variables that name a temporary folder.
REPO_DROP_VARIABLES = frozenset({"TMPDIR", "TMP", "TEMP"})
#: Folders under a home (``~``, ``$HOME`` or an absolute home path) where files arrive.
REPO_DROP_UNDER_HOME = ("Downloads", ".Trash", ".local/share/Trash")
#: Commands that change the directory every later command, git included, runs in.
DIRECTORY_CHANGERS = frozenset({"cd", "chdir", "pushd", "popd"})
#: Commands that run the command they carry in another directory, with the options
#: naming it: ``env -C DIR git log``, ``sudo -D DIR git log``.
CARRIED_CHDIR = {"env": ("-C", "--chdir"), "sudo": ("-D", "--chdir")}
#: Their options that take the next word as a value.
CARRIED_OPTIONS_WITH_VALUE = {
    "env": frozenset({"-C", "--chdir", "-u", "--unset", "-S", "--split-string"}),
    "sudo": frozenset(
        {"-D", "--chdir", "-u", "--user", "-g", "--group", "-C", "--close-from"}
        | {"-h", "--host", "-p", "--prompt", "-r", "--role", "-t", "--type"}
        | {"-U", "--other-user", "-T", "--command-timeout", "-R", "--chroot"}
    ),
}
#: Programs that run git without being called git (a ``git-*`` program counts too).
GIT_RUNNERS = frozenset(
    {
        "gh",
        "hub",
        "tig",
        "lazygit",
        "pre-commit",
        "hatch",
        "setuptools_scm",
        "versioningit",
    }
)
#: Home roots spelled in split literals, as in :mod:`openloops.egress`: a home-rooted path
#: in a tracked file is what that module's scan refuses.
_HOME_ROOTS = ("Users/[^/]+", "home/[^/]+", "root")
_HOME_PREFIX = re.compile(
    r"(~[^/]*|\$HOME|\$\{HOME\}|"
    + "|".join("/" + r for r in _HOME_ROOTS)
    + r")(?=/|$)",
    re.IGNORECASE,
)
#: Places only the run knows: positional and special parameters, the previous and the
#: current folder (``$1``, ``"$@"``, ``$_``, ``$OLDPWD``, ``~-``, ``~+``).
_RUN_TIME_PLACE = re.compile(r"(\$\{?([0-9@*_?#!$-]|OLDPWD\b|PWD\b)|~[-+](/|$))")
#: The folder later commands start in, while :func:`_check` judges one command of a
#: sequence (``cd / && sudo git -C tmp/x log``): nested commands start there too.
_HERE: ContextVar[str] = ContextVar("_HERE", default="")
_GIT_NAME = re.compile(r"git(-[\w-]+)?")
_GIT_IN_SCRIPT = re.compile(
    r"(^|[\s;&|(`]|\$\()(\S*/)?(git(-[\w-]+)?|"
    + "|".join(map(re.escape, sorted(GIT_RUNNERS)))
    + r")(?=\s|$|[;&|)])"
)
_VARIABLE_PREFIX = re.compile(r"\$\{?(\w+)")
#: The whole command being judged: a place named by a variable the command itself sets
#: (``D=/tmp/x; git -C $D log``) cannot be fixed from the text.
_JUDGED: ContextVar[str] = ContextVar("_JUDGED", default="")
#: The raw text of the level :func:`_check` is reading, so a word's quoting can be told
#: (shell words lose their quotes), and whether that text was itself expanded by an
#: outer shell before it is parsed again (``bash -c "sed -n '$p' f"``: the outer double
#: quotes expand ``$p`` first, whatever the inner single quotes say).
_LEVEL: ContextVar[str] = ContextVar("_LEVEL", default="")
#: Is the level being read the line itself, not text a carrier (``ssh``, ``sh -c``,
#: ``eval``) reads again? A function the line defines is called only there.
_AT_TOP: ContextVar[bool] = ContextVar("_AT_TOP", default=False)
#: What a program no rule of this module names counts as (#289): ``"read"`` (the open
#: world, today's default) or ``"allowlist"`` (a read only if
#: :mod:`openloops.read_allowlist` knows it, the list the run plans' floor reads too).
#: Turning it on is this one line, once the owner has seen what it refuses.
UNKNOWN_PROGRAM = "allowlist"
UNKNOWN_PROGRAM_MODES = ("read", "allowlist")
_UNKNOWN: ContextVar[str] = ContextVar("_UNKNOWN", default="read")
#: The wrapper above the command being judged that reset its environment (#320).
_ISOLATION_LOST: ContextVar[str] = ContextVar("_ISOLATION_LOST", default="")
_EXPANDED_ABOVE: ContextVar[bool] = ContextVar("_EXPANDED_ABOVE", default=False)
#: Options that may sit before the git verb, with the value they take.
GIT_OPTIONS_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree"})

#: ``curl`` short options taking a value (so ``-sXPOST`` and ``-sd x`` parse), and the
#: long ones whose value may be the next word.
CURL_SHORT_VALUES = "AbCcDdEeFHKmoPQrTtUuwXxYyz"
CURL_LONG_VALUES = frozenset(
    {"--request", "--data", "--data-raw", "--data-binary", "--data-urlencode"}
    | {"--data-ascii", "--json", "--form", "--form-string", "--upload-file"}
    | {"--header", "--output", "--user", "--user-agent", "--write-out", "--url"}
    | {"--max-time", "--connect-timeout", "--cookie", "--cookie-jar", "--proxy"}
    | {"--dump-header", "--trace", "--trace-ascii", "--stderr", "--etag-save"}
    | {"--libcurl", "--output-dir", "--config", "--etag-compare"}
    | {"--url-query", "--variable", "--referer", "--oauth2-bearer", "--proxy-user"}
    | {"--proxy-header", "--quote", "--telnet-option", "--ftp-port", "--range"}
    | {"--netrc-file", "--resolve", "--connect-to", "--cert", "--key", "--cacert"}
    | {"--capath", "--interface", "--dns-servers", "--doh-url", "--unix-socket"}
    | {"--abstract-unix-socket", "--retry", "--retry-delay", "--retry-max-time"}
    | {"--limit-rate", "--max-filesize", "--speed-limit", "--speed-time", "--time-cond"}
    | {"--continue-at", "--keepalive-time", "--mail-from", "--mail-rcpt", "--mail-auth"}
    | {"--login-options", "--sasl-authzid", "--service-name", "--socks4", "--socks4a"}
    | {"--socks5", "--socks5-hostname", "--preproxy", "--hsts", "--alt-svc"}
    | {"--aws-sigv4", "--proxy-cacert", "--proxy-cert", "--proxy-key", "--noproxy"}
    | {"--expand-url", "--expand-data", "--expand-header", "--expand-user"}
    | {"--expand-cookie", "--expand-referer", "--expand-user-agent", "--expand-json"}
)
#: ``curl`` options whose value goes to the server as a header or credentials: a command's
#: output or a file in one is sent (#295).
CURL_SENT_VALUES = frozenset(
    {"-H", "--header", "--proxy-header", "-u", "--user", "-b", "--cookie", "-A"}
    | {"--user-agent"}
    | {"-e", "--referer", "--oauth2-bearer", "--proxy-user", "-U"}
)
#: ``curl`` options whose value stays on this machine (a local file, a time, a limit):
#: every other option's value is judged as something sent (#315), since a proxy host, an
#: FTP port or a range reaches the network too.
CURL_LOCAL_VALUES = frozenset(
    {"-o", "--output", "-w", "--write-out", "-m", "--max-time", "--connect-timeout"}
    | {"-D", "--dump-header", "-c", "--cookie-jar", "--trace", "--trace-ascii"}
    | {"--stderr", "--etag-save", "--libcurl", "--output-dir", "-K", "--config"}
    | {"-E", "--cert", "--key", "--cacert", "--capath", "--retry", "--retry-delay"}
    | {"--retry-max-time", "--limit-rate", "-Y", "--speed-limit", "-y", "--speed-time"}
    | {"--max-filesize", "--keepalive-time", "--hsts", "--alt-svc"}
    | {"--proxy-cacert", "--proxy-cert", "--proxy-key"}
    | {"-T", "--upload-file", "-F", "--form", "--form-string", "--json"}  # uploads
)
#: ``curl`` options refused whatever their value (#315): ``-Q`` runs FTP/SFTP commands on
#: the server (``DELE``), the netrc ones send its ``default`` entry to any host, and
#: ``--location-trusted`` passes credentials on to every host it is redirected to.
CURL_REFUSED = {
    "-Q": "runs commands on the server",
    "--quote": "runs commands on the server",
    "-n": "sends credentials from .netrc",
    "--netrc": "sends credentials from .netrc",
    "--netrc-optional": "sends credentials from .netrc",
    "--netrc-file": "sends credentials from a netrc file",
    "--location-trusted": "passes credentials on to redirected hosts",
}
#: The hosts a credential variable is meant for (#315): sent in a header or ``-u`` it is
#: allowed only to a literal ``https`` URL on one of them (or a subdomain).
CREDENTIAL_HOSTS: tuple[tuple[re.Pattern, tuple[str, ...]], ...] = (
    (
        re.compile(r"(?:GH|GITHUB)_\w*|\w*_GH_\w*", re.I),
        ("github.com", "githubusercontent.com"),
    ),
    (re.compile(r"NPM_\w*|NODE_AUTH_TOKEN", re.I), ("npmjs.org",)),
    (re.compile(r"(?:PYPI|TWINE)_\w*", re.I), ("pypi.org",)),
    (re.compile(r"(?:HF|HUGGING_?FACE(?:_HUB)?)_\w*", re.I), ("huggingface.co",)),
    (re.compile(r"OPENAI_\w*", re.I), ("openai.com",)),
    (re.compile(r"ANTHROPIC_\w*", re.I), ("anthropic.com",)),
    (re.compile(r"SLACK_\w*", re.I), ("slack.com",)),
    (re.compile(r"GITLAB_\w*|GL_\w*", re.I), ("gitlab.com",)),
    (re.compile(r"CLOUDFLARE_\w*|CF_API_\w*", re.I), ("cloudflare.com",)),
    (re.compile(r"SENTRY_\w*", re.I), ("sentry.io",)),
)
#: ``curl`` options that let a credential be read by someone other than its host when
#: given with one (#315): certificate checks off or replaced, so a rerouted name
#: (``--resolve``, ``--connect-to``, a proxy, a DNS server) can be answered by anyone.
CURL_TRUST_OFF = frozenset(
    {"-k", "--insecure", "--cacert", "--capath", "--proxy-insecure", "--doh-insecure"}
    | {"--proxy-cacert", "--proxy-capath", "--ssl-no-revoke", "--pinnedpubkey"}
)
#: ``curl`` options whose value goes to the proxy, not to the URL's host.
CURL_PROXY_SENT = frozenset({"--proxy-user", "-U", "--proxy-header"})
#: Headers curl drops when ``-L`` follows a redirect to another host; any other header
#: (an ``X-Api-Key``) goes on to it.
CURL_REDIRECT_DROPPED = frozenset({"authorization", "cookie"})

#: ``curl`` options that write a local file (the value may be ``/dev/null``).
CURL_WRITES_FILE = frozenset(
    {"-o", "--output", "-c", "--cookie-jar", "--output-dir", "-D", "--dump-header"}
    | {"--trace", "--trace-ascii", "--stderr", "--etag-save", "--libcurl"}
    | {"--hsts", "--alt-svc"}  # caches curl writes back (#247)
)
#: Where ``curl`` may "write" without touching a file.
CURL_HARMLESS_TARGETS = frozenset({"-", "/dev/null", "/dev/stdout", "/dev/stderr"})
#: ``curl`` options that read a config file (which can carry any option, ``-o`` included).
CURL_CONFIG_FILES = frozenset({"-K", "--config"})
#: ``curl`` options that name the file after the URL and write it.
CURL_REMOTE_NAME = frozenset({"-O", "--remote-name", "--remote-name-all"})
#: ``curl`` options that send a body even with ``-G`` (which turns ``-d`` into a query).
CURL_UPLOADS = frozenset(
    {"-F", "-T", "--json", "--form", "--form-string", "--upload-file"}
)

#: Commands that change files or processes whatever their arguments.
MUTATORS = frozenset(
    {"rm", "mv", "rmdir", "kill", "pkill", "killall", "tee", "chmod", "chown"}
    | {"truncate", "cp", "touch", "mkdir", "ln", "unlink", "shred", "dd"}
    | {"rsync", "scp", "make", "just", "wget"}
    # each writes a file whatever its options (#241): `gzip x` replaces x by x.gz,
    # `script` records into a file, `sqlite3` creates its database
    | {"split", "csplit", "install", "script", "sqlite3", "patch", "mkfifo", "mknod"}
    | {"zip", "uudecode", "ssh-keygen"}
)
#: Compressors: each replaces or writes a file, except when it lists, tests or writes to
#: its output (``gzip -l``, ``xz -t f``, ``gzip -dc f | head``), :func:`_compressor_reads`.
COMPRESSORS = frozenset(
    {"gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz", "zstd", "unzstd", "compress"}
    | {"lzma", "unlzma", "pigz", "unpigz"}
)
#: Archivers that read only when they list or test (``unzip -l``, ``cpio -t``): the
#: letters that make such a run, :func:`_lists_only`.
LISTING_LETTERS = {"unzip": "lvtpZz", "cpio": "t"}
#: Options that make an otherwise reading program write a file (#241), compared with
#: ``=VALUE`` and an attached short value removed (``sort -oout``).
OUTPUT_OPTIONS: dict[str, frozenset[str]] = {
    "sort": frozenset({"-o", "--output"}),
    "base64": frozenset({"-o", "--output"}),
    "openssl": frozenset({"-out", "-keyout", "-writerand"}),
    "yq": frozenset({"-i", "--inplace", "--in-place", "-s", "--split-exp"}),
    "diff": frozenset({"--output"}),
    "shuf": frozenset({"-o", "--output"}),
    "iconv": frozenset({"-o", "--output"}),
    "file": frozenset({"-C", "--compile"}),  # writes MAGIC.mgc (#292)
}
#: Options that make an otherwise reading program run another program or change the
#: system (#292), matched as :data:`OUTPUT_OPTIONS` are; with what each does.
ACTING_OPTIONS: dict[str, tuple[frozenset[str], str]] = {
    "rg": (frozenset({"--pre", "--hostname-bin"}), "runs a program"),
    "sort": (frozenset({"--compress-program"}), "runs a program"),
    "date": (frozenset({"-s", "--set"}), "sets the clock"),
}
#: Their short options that take a value: in a group, what follows one is its value
#: (``sort -to``: ``-t o``).
OUTPUT_VALUE_LETTERS = {"sort": "kStTo", "base64": "bio", "shuf": "ino", "iconv": "fto"}
OUTPUT_VALUE_LETTERS |= {"file": "mfFeP", "date": "dfrvtIz", "fd": "dEetSjc"}
OUTPUT_VALUE_LETTERS["rg"] = "efgmABCEjMrtT"  # `rg -e --pre`: a pattern
#: Homebrew's names for the GNU tools (``gsed``, ``gfind``): each is judged as the tool too.
GNU_PREFIXED = frozenset(
    "sed awk find sort date tar cp mv rm ln install mkdir touch chmod chown tee dd split "
    "csplit shred truncate mktemp rmdir unlink patch uniq shuf base64 xargs env nohup "
    "timeout nice stdbuf chroot make mkfifo mknod".split()
)
#: Programs that write their last operand when given two (``uniq IN OUT``, ``xxd IN OUT``),
#: with their short options that take a value.
OUT_OPERAND = {"uniq": "fsw", "xxd": "cglosC"}
#: What ``tar`` may be given and still only list an archive (``tar -tzvf a.tgz``); any
#: other option may run a program or write (``--use-compress-program``, ``--to-command``).
TAR_LIST_LETTERS = frozenset("tvfzjJaZ")
TAR_LIST_LONG = frozenset(
    {"--list", "--file", "--verbose", "--gzip", "--gunzip", "--ungzip", "--bzip2"}
    | {"--xz", "--zstd", "--auto-compress", "--numeric-owner", "--quiet", "--wildcards"}
)
#: Package managers, judged like ``gh``: ``{verb: None}`` reads whatever follows,
#: ``{verb: {sub-verbs}}`` reads only with one of those sub-verbs (or none). Any other verb
#: installs, publishes, changes a registry or runs code (``uv run gh workflow run`` is a
#: workflow run; ``yarn test`` runs a script), and is refused. Aliases are listed.
_ANY = None
PACKAGE_READS: dict[str, dict[str, frozenset[str] | None]] = {
    "npm": {
        **dict.fromkeys(
            ("view", "v", "info", "show", "ls", "list", "la", "ll", "whoami", "ping"),
            _ANY,
        ),
        **dict.fromkeys(
            ("search", "s", "se", "find", "outdated", "explain", "why"), _ANY
        ),
        # Not `help` (starts a pager or a browser) nor `fund` (opens a browser).
        **dict.fromkeys(("root", "prefix", "get", "query", "sbom"), _ANY),
        "pkg": frozenset({"get"}),
        "config": frozenset({"get", "list", "ls"}),
        "c": frozenset({"get", "list", "ls"}),
        "audit": frozenset({"signatures"}),
        "dist-tag": frozenset({"ls"}),
        "dist-tags": frozenset({"ls"}),
        "owner": frozenset({"ls", "list"}),
        "access": frozenset({"list", "get"}),
        "team": frozenset({"ls", "list"}),
        "org": frozenset({"ls"}),
        "token": frozenset({"list", "ls"}),
        "profile": frozenset({"get"}),
    },
    "pnpm": {
        **dict.fromkeys(
            ("list", "ls", "ll", "why", "outdated", "view", "info", "show", "v"), _ANY
        ),
        **dict.fromkeys(("root", "audit"), _ANY),
        "config": frozenset({"get", "list"}),
        "store": frozenset({"path", "status"}),
        "licenses": frozenset({"list", "ls"}),
    },
    # Yarn 2+ runs the package.json script of any name it has no command for (`yarn
    # list` in a repository with a `list` script): only commands both versions have.
    "yarn": {
        **dict.fromkeys(("info", "why"), _ANY),
        "config": frozenset({"get", "list"}),
        "npm": frozenset({"info", "audit", "whoami"}),
        "workspaces": frozenset({"info", "list"}),
    },
    **dict.fromkeys(
        ("pip", "pip3"),
        {
            **dict.fromkeys(("list", "show", "freeze", "check", "help"), _ANY),
            **dict.fromkeys(("debug", "inspect"), _ANY),
            "index": frozenset({"versions"}),
            "config": frozenset({"get", "list", "debug"}),
            "cache": frozenset({"dir", "info", "list"}),
        },
    ),
    "uv": {
        "pip": frozenset({"list", "show", "freeze", "tree", "check"}),
        "python": frozenset({"list", "find", "dir"}),
        "tool": frozenset({"list", "dir"}),
        "cache": frozenset({"dir"}),
        "self": frozenset({"version"}),
    },
    # Not `outdated`, `upgrade` and the like: brew updates itself (a git fetch of its
    # checkout and taps) before those, so they write even when they only list.
    "brew": {
        **dict.fromkeys(
            ("list", "ls", "info", "abv", "desc", "search", "config"), _ANY
        ),
        **dict.fromkeys(
            ("deps", "uses", "leaves", "doctor", "dr", "commands", "cat"), _ANY
        ),
        **dict.fromkeys(("missing", "tap-info", "formulae", "casks"), _ANY),
        "services": frozenset({"list", "info"}),
    },
    "cargo": dict.fromkeys(
        ("search", "locate-project", "verify-project", "info", "version"), _ANY
    ),
    "twine": {"check": _ANY},
    "pipx": dict.fromkeys(("list", "environment"), _ANY),
    "corepack": {},  # it runs the package manager it is given: version only
    "bun": {"pm": frozenset({"ls", "bin"})},  # `bun x`, `bun run`, `bun f.js` run code
    # `go env` alone runs the C compiler to describe it; `go mod` verbs download.
    "go": dict.fromkeys(("version", "env", "list", "help"), _ANY),
}
PACKAGE_READS["yarnpkg"] = PACKAGE_READS["yarn"]
#: Tools whose verbs build, format, publish or run tasks (#289): only these read.
PACKAGE_READS.update(
    {
        # `deno run FILE` runs a script, as `python FILE` does (by design)
        "deno": dict.fromkeys(("run", "info", "doc", "types", "check", "help"), _ANY),
        "swift": {
            "package": frozenset({"describe", "dump-package", "show-dependencies"})
        },
        "ghc": {},
        "doctl": {
            "account": frozenset({"get"}),
            "apps": frozenset({"list", "get", "logs"}),
        },
        "eksctl": dict.fromkeys(("get", "info", "version"), _ANY),
        # `ls`, `list` and `diff` synthesise: they run `--app` and write cdk.out
        "cdk": dict.fromkeys(("doctor", "docs", "acknowledge"), _ANY),
        "wrangler": {
            **dict.fromkeys(("whoami", "tail", "docs"), _ANY),
            "deployments": frozenset({"list", "status"}),
        },
        "vault": {
            # `vault read database/creds/R` issues a credential
            **dict.fromkeys(("status", "version", "list"), _ANY),
            "kv": frozenset({"get", "list", "metadata"}),
        },
    }
)
#: Cluster, cloud and hosting CLIs are judged the same way (default-deny, #272): a verb
#: (and sub-verb) not listed here is refused, so ``kubectl delete``, ``helm upgrade``,
#: ``terraform apply``, ``aws s3 rm`` or ``fly deploy`` never run as a check, and a verb
#: the tool adds tomorrow is refused until someone reads it. A sub-verb ending in ``*``
#: is a prefix (``describe-*``). The ``"*"`` verb is the rule for every verb not listed
#: (``aws SERVICE OPERATION``: the service is any word, the operation must read).
_AWS_OPERATION_READS = frozenset(
    {"describe-*", "list-*", "get-*", "head-*", "batch-get-*"}
)
PACKAGE_READS.update(
    {
        "kubectl": {
            **dict.fromkeys(
                ("get", "describe", "logs", "top", "version", "api-resources")
                + ("api-versions", "explain", "events"),
                _ANY,
            ),
            "cluster-info": frozenset(),  # `cluster-info dump` writes a file tree
            "config": frozenset(
                {"view", "get-contexts", "current-context", "get-clusters", "get-users"}
            ),
            "auth": frozenset({"can-i", "whoami"}),
            "rollout": frozenset({"status", "history"}),
        },
        "helm": {
            **dict.fromkeys(
                ("list", "ls", "status", "history", "version", "env"), _ANY
            ),
            "get": frozenset(
                {"all", "values", "manifest", "notes", "hooks", "metadata"}
            ),
            "show": frozenset({"all", "chart", "values", "readme", "crds"}),
            "search": frozenset({"repo", "hub"}),
            "repo": frozenset({"list", "ls"}),
            "dependency": frozenset({"list"}),
            "dep": frozenset({"list"}),
        },
        "terraform": {
            # `plan` runs `data "external"` programs and takes the state lock (#289)
            **dict.fromkeys(
                ("show", "output", "validate", "version", "graph"),
                _ANY,
            ),
            "providers": frozenset({"schema"}),  # `lock` and `mirror` write
            "state": frozenset({"list", "show"}),
            "workspace": frozenset({"list", "show"}),
        },
        "pulumi": {
            **dict.fromkeys(
                ("whoami", "version", "about"), _ANY
            ),  # not `preview`: it runs the program
            "stack": frozenset({"ls", "output", "history"}),
            "config": frozenset({"get"}),
        },
        "aws": {
            "*": _AWS_OPERATION_READS,
            "s3": frozenset({"ls"}),
            # `get-object` and `select-object-content` write a local file.
            "s3api": frozenset(
                {"list-*", "head-*", "get-bucket-*", "get-object-tagging"}
            ),
            "configure": frozenset({"get", "list"}),
        },
        "gsutil": dict.fromkeys(("ls", "cat", "stat", "du", "version", "hash"), _ANY),
        **dict.fromkeys(
            ("fly", "flyctl"),
            {
                **dict.fromkeys(("status", "logs", "releases", "regions"), _ANY),
                "version": frozenset(),  # `version upgrade` replaces the binary
                "apps": frozenset({"list"}),
                "secrets": frozenset({"list"}),
                "ips": frozenset({"list"}),
                "machines": frozenset({"list", "status"}),
                "volumes": frozenset({"list", "show"}),
                "orgs": frozenset({"list"}),
                "certs": frozenset({"list", "show"}),
                "auth": frozenset({"whoami"}),
            },
        ),
        "firebase": dict.fromkeys(
            ("projects:list", "apps:list", "hosting:channel:list")
            + ("hosting:sites:list", "functions:list", "functions:log"),
            _ANY,
        ),
        "vercel": {
            **dict.fromkeys(("ls", "list", "inspect", "logs", "whoami"), _ANY),
            "env": frozenset({"ls"}),
            "domains": frozenset({"ls", "inspect"}),
            "projects": frozenset({"ls"}),
            "teams": frozenset({"ls"}),
        },
    }
)
#: ``gcloud`` and ``az`` name a command by a path of groups, then a verb, then operands
#: (``gcloud compute instances describe x``): they read only when a read verb is there and
#: no group or operand before it is a known write verb (:func:`_cloud_path_effect`).
CLOUD_PATH_READ_VERBS = frozenset(
    {"list", "describe", "show", "get-value", "print-access-token"}
)
CLOUD_PATH_READ_PREFIXES = ("list-", "show-", "describe-")
CLOUD_PATH_WRITE_VERBS = frozenset(
    {"delete", "remove", "create", "update", "deploy", "apply", "set", "add", "start"}
    | {"stop", "restart", "reset", "resize", "ssh", "scp", "run", "execute", "invoke"}
    | {"import", "export", "copy", "cp", "move", "mv", "rm", "login", "logout", "init"}
    | {"revoke", "attach", "detach", "enable", "disable", "up", "down", "rollback"}
    | {"get-credentials", "cancel", "submit", "call", "publish", "install", "upgrade"}
)
#: A word starting like these is a write verb too (``add-iam-policy-binding``).
CLOUD_PATH_WRITE_PREFIXES = (
    "add-", "remove-", "set-", "create-", "delete-", "update-", "enable-", "disable-",
    "start-", "stop-", "reset-", "attach-", "detach-", "import-", "export-", "patch",
    "destroy", "suspend", "resume", "pull", "push", "undelete", "restore", "migrate",
)  # fmt: skip
CLOUD_PATH_MAX_DEPTH = 6
#: The command groups a read verb may follow (#289): a word before it that is not one is
#: a verb this guard does not know (``gcloud storage rsync gs://b list-files``,
#: ``gcloud sql instances failover list``), so the command is refused.
CLOUD_PATH_GROUPS: dict[str, frozenset[str]] = {
    "gcloud": frozenset(
        "alpha beta compute instances disks images zones regions networks subnets "
        "firewall-rules addresses snapshots machine-types instance-groups managed "
        "unmanaged instance-templates routers routes forwarding-rules backend-services "
        "target-pools health-checks ssl-certificates url-maps projects config "
        "configurations auth storage buckets objects sql databases users backups "
        "operations tiers flags container clusters node-pools run services revisions "
        "jobs executions functions iam service-accounts roles keys policies secrets "
        "versions logging logs sinks metrics pubsub topics subscriptions dns "
        "managed-zones record-sets artifacts repositories docker tags packages builds "
        "triggers app organizations folders billing accounts kms keyrings locations "
        "scheduler tasks queues redis memcache filestore dataproc bigtable spanner "
        "firestore indexes ai endpoints models ml-engine components source repos "
        "certificate-manager workflows eventarc composer environments "
        "access-context-manager resource-manager recommender monitoring dashboards "
        "channels uptime project-info ssl-policies security-policies "
        "target-https-proxies target-http-proxies os-inventory dataflow certificates "
        "network-services network-endpoint-groups os-login ssh-keys fleet "
        "memberships".split()
    ),
    "az": frozenset(
        "account subscription group vm vmss disk snapshot image webapp functionapp "
        "appservice plan storage blob container share queue table file acr repository "
        "aks nodepool keyvault secret certificate key network vnet subnet nsg rule "
        "public-ip nic lb application-gateway dns zone record-set private-dns sql server "
        "db mysql postgres flexible-server cosmosdb monitor log-analytics workspace "
        "metrics alert activity-log resource role assignment definition ad sp user app "
        "signed-in-user deployment sub extension provider cognitiveservices redis "
        "eventhubs eventhub servicebus namespace topic identity policy tag lock apim "
        "signalr containerapp env logs revision replica staticwebapp spring "
        "devops repos pipelines boards artifacts universal ml config appsettings "
        "connection-string slot firewall-rule database diagnostic-settings "
        "app-insights component private-endpoint front-door pr runs project "
        "web hostname ssl backup keys route-table job".split()
    ),
}
#: The options a package manager takes before its verb or sub-verb: those taking a value
#: (``npm --registry R view p``) and those taking none (``npm -g ls``). Any other option
#: followed by a word is refused: its value could be read as the verb, and a write would
#: pass as ``view`` (``npm --loglevel info ci``). An ``--option=value`` is always one word.
_NPM_VALUES = {"--registry", "--prefix", "-C", "--workspace", "-w", "--userconfig"}
_NPM_VALUES |= {"--cache", "--loglevel", "--location", "--audit-level", "--depth"}
_NPM_VALUES |= {"--omit", "--include", "--tag", "--before"}
_NPM_FLAGS = {"-g", "--global", "-s", "--silent", "-q", "--quiet", "-d", "--json"}
_NPM_FLAGS |= {"--long", "-l", "--parseable", "-p", "--all", "-a", "--offline"}
_NPM_FLAGS |= {"--prefer-online", "--prefer-offline", "--no-color", "--workspaces"}
_NPM_FLAGS |= {"-ws", "--include-workspace-root", "--production", "--dev"}
_PIP_VALUES = {"--python", "--index-url", "-i", "--proxy", "--cache-dir"}
_PIP_FLAGS = {"-q", "--quiet", "-v", "--verbose", "--no-cache-dir", "--isolated"}
_PIP_FLAGS |= {"--disable-pip-version-check", "--no-input", "--no-color", "--user"}
_PIP_FLAGS |= {"--require-virtualenv", "--outdated", "--uptodate", "--format=json"}
PACKAGE_OPTIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "npm": (frozenset(_NPM_VALUES), frozenset(_NPM_FLAGS)),
    "pnpm": (
        frozenset({"-C", "--dir", "--filter", "-F", "--registry", "--loglevel"})
        | frozenset({"--reporter", "--depth"}),
        frozenset({"-r", "--recursive", "-g", "--global", "-s", "--silent", "--json"})
        | frozenset({"--long", "--parseable", "--prod", "-P", "--dev", "-D"}),
    ),
    "yarn": (
        frozenset({"--cwd"}),
        frozenset({"-s", "--silent", "--json", "--offline", "--verbose"}),
    ),
    **dict.fromkeys(("pip", "pip3"), (frozenset(_PIP_VALUES), frozenset(_PIP_FLAGS))),
    "uv": (
        frozenset({"--directory", "--project", "--python", "-p", "--cache-dir"})
        | frozenset({"--color", "--config-file"}),
        frozenset({"-q", "--quiet", "-v", "--verbose", "--offline", "--no-cache"})
        | frozenset({"-n", "--native-tls", "--no-progress", "--preview", "--system"}),
    ),
    "brew": (
        frozenset(),
        frozenset({"-q", "--quiet", "-d", "--debug", "--verbose", "--json"})
        | frozenset({"--json=v2", "--installed", "--versions", "--formula", "--cask"}),
    ),
    "cargo": (
        frozenset({"-Z", "--color", "--config", "-C"}),
        frozenset({"-q", "--quiet", "-v", "--verbose", "--frozen", "--locked"})
        | frozenset({"--offline"}),
    ),
}
PACKAGE_OPTIONS["yarnpkg"] = PACKAGE_OPTIONS["yarn"]
_CONTEXT_VALUES = frozenset({"-n", "--namespace", "--context", "--cluster"})
PACKAGE_OPTIONS.update(
    {
        "kubectl": (
            _CONTEXT_VALUES
            | {
                "--user",
                "--as",
                "--as-group",
                "--server",
                "-s",
                "--request-timeout",
                "-v",
            },
            frozenset({"-A", "--all-namespaces", "--insecure-skip-tls-verify"}),
        ),
        "helm": (
            _CONTEXT_VALUES
            | {
                "--kube-context",
                "--kube-apiserver",
                "--repository-config",
                "--burst-limit",
            },
            frozenset({"-A", "--all-namespaces", "--debug"}),
        ),
        "terraform": (frozenset(), frozenset()),
        "pulumi": (
            frozenset({"-C", "--cwd", "-s", "--stack", "--color"}),
            frozenset({"--json", "-j", "--non-interactive", "--emoji"}),
        ),
        "aws": (
            frozenset(
                {"--profile", "--region", "--output", "--query", "--endpoint-url"}
            )
            | {"--color", "--cli-read-timeout", "--cli-connect-timeout", "--ca-bundle"},
            frozenset(
                {"--debug", "--no-cli-pager", "--no-paginate", "--no-sign-request"}
            )
            | {"--no-verify-ssl"},
        ),
        "gsutil": (frozenset({"-o", "-h"}), frozenset({"-m", "-q", "-d", "-D"})),
        **dict.fromkeys(
            ("fly", "flyctl"),
            (
                frozenset({"-a", "--app", "-o", "--org", "-c", "--config"}),
                frozenset({"--json", "-j", "--verbose"}),
            ),
        ),
        "firebase": (
            frozenset({"--project", "-P", "--config"}),
            frozenset({"--json", "--non-interactive"}),
        ),
        "vercel": (
            frozenset({"--scope", "-S", "--cwd", "-A", "--local-config"}),
            frozenset({"--json", "--no-color"}),
        ),
    }
)
#: Options that write a file, whatever the verb (``terraform plan -out=f``).
CLOUD_WRITE_OPTIONS: dict[str, frozenset[str]] = {
    "terraform": frozenset({"out", "state-out", "backup", "generate-config-out"}),
    # A kubeconfig's ``exec`` credential plugin runs any program it names.
    "kubectl": frozenset({"kubeconfig"}),
    "helm": frozenset({"kubeconfig"}),
}
#: ``aws`` operations that ``get-*`` lets through but that write a file named by a
#: positional argument, or create something.
AWS_OPERATION_WRITES = frozenset(
    {"get-export", "get-job-output", "get-media", "get-object", "get-id"}
    | {"get-media-for-fragment-list", "get-clip", "select-object-content"}
    | {"get-credentials-for-identity", "get-open-id-token", "get-sdk"}
    | {"get-open-id-token-for-developer-identity"}
)
#: aws operations the CLI lets through as reads (``get-*``, ``describe-*``...) that write
#: their output to a file named by a positional operand, per service: botocore's
#: ``has_streaming_output`` (``tests/test_predicate_safety_289_cloud.py`` checks this list
#: covers it when botocore is installed), plus the CLI's own ``--save-as`` (#289).
AWS_STREAMING_OPERATIONS: dict[str, frozenset[str]] = {
    "apigateway": frozenset({"get-export", "get-sdk"}),
    "appconfig": frozenset({"get-configuration", "get-hosted-configuration-version"}),
    "appconfigdata": frozenset({"get-latest-configuration"}),
    "appsync": frozenset({"get-introspection-schema"}),
    "cloudfront": frozenset({"get-connection-function", "get-function"}),
    "codeartifact": frozenset({"get-package-version-asset"}),
    "codeguru-profiler": frozenset({"get-profile"}),
    "codeguruprofiler": frozenset({"get-profile"}),
    "datazone": frozenset({"get-lineage-event"}),
    "ebs": frozenset({"get-snapshot-block"}),
    "gamelift": frozenset({"get-game-session-log"}),
    "geo-maps": frozenset(
        {
            "get-glyphs",
            "get-sprites",
            "get-static-map",
            "get-style-descriptor",
            "get-tile",
        }
    ),
    "glacier": frozenset({"get-job-output"}),
    "iot-data": frozenset({"get-thing-shadow"}),
    "iotwireless": frozenset({"get-position-estimate", "get-resource-position"}),
    "kinesis-video-archived-media": frozenset(
        {"get-clip", "get-media-for-fragment-list"}
    ),
    "kinesis-video-media": frozenset({"get-media"}),
    "lakeformation": frozenset({"get-work-unit-results"}),
    "location": frozenset(
        {
            "get-map-glyphs",
            "get-map-sprites",
            "get-map-style-descriptor",
            "get-map-tile",
        }
    ),
    "medialive": frozenset({"describe-input-device-thumbnail"}),
    "mediastore-data": frozenset({"get-object"}),
    "medical-imaging": frozenset({"get-image-frame", "get-image-set-metadata"}),
    "omics": frozenset({"get-read-set", "get-reference"}),
    "s3api": frozenset({"get-object", "get-object-annotation", "get-object-torrent"}),
    "sagemaker-geospatial": frozenset({"get-tile"}),
    "schemas": frozenset({"get-code-binding-source"}),
    "tnb": frozenset(
        {
            "get-sol-function-package-content",
            "get-sol-function-package-descriptor",
            "get-sol-network-package-content",
            "get-sol-network-package-descriptor",
        }
    ),
    "workmailmessageflow": frozenset({"get-raw-message-content"}),
}
#: Programs read by :func:`_cloud_path_effect`, with the options they take before a verb.
CLOUD_PATH_OPTIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "gcloud": (
        frozenset(
            {"--project", "--format", "--filter", "--region", "--zone", "--limit"}
        )
        | {"--sort-by", "--billing-project", "--account", "--configuration"}
        | {"--verbosity", "--flatten", "--page-size"},
        frozenset({"--quiet", "-q", "--no-user-output-enabled", "--uri", "--help"}),
    ),
    "az": (
        frozenset(
            {"--subscription", "-o", "--output", "--query", "-g", "--resource-group"}
        )
        | {"-n", "--name", "--location", "-l"},
        frozenset({"--debug", "--verbose", "--only-show-errors", "--all"}),
    ),
}
#: Options of a ``go`` read, compared without their leading dashes (Go takes ``-w`` and
#: ``--w`` alike), that write the environment or ``go.mod``, run a program, or compile
#: (``go env -w``, ``go list -toolexec=x``, ``-mod=mod``, ``-export``).
GO_RUNS_OR_WRITES = frozenset(
    {"w", "u", "toolexec", "exec", "overlay", "export", "compiled", "mod", "modfile"}
    | {"m", "json", "http"}  # `-m` and a build need the network and the module cache
)
#: ``go env`` variables that need no C compiler to read; any other name may run ``$CC``.
GO_ENV_SAFE = frozenset(
    {"GOPATH", "GOROOT", "GOVERSION", "GOOS", "GOARCH", "GOMOD", "GOFLAGS", "GOPROXY"}
    | {"GOCACHE", "GOENV", "GOWORK", "GOTOOLCHAIN", "GOMODCACHE", "GONOSUMDB"}
)
#: Programs that load plugin code before they look at a verb or a version flag (a
#: project's ``.pdm-plugins`` or ``.poetry/plugins`` folder, an installed gem's
#: ``rubygems_plugin.rb``): no invocation of them is a read.
PLUGIN_LOADERS = frozenset({"poetry", "pdm", "gem"})
#: Package managers that run no environment-prefixed command: ``CC=./x go env`` and the
#: like are not a read whatever the variable.
NO_ENV_PREFIX = frozenset({"go"})
#: A package manager's options that write, run or open something, whatever its verb
#: (``pnpm audit --fix``, ``npm fund --browser=PROG``).
PACKAGE_WRITE_OPTIONS = frozenset(
    {"--fix", "--write", "--browser", "--viewer", "--log", "--log-file", "--local-log"}
)
#: A package manager given only these reads (``npm --version``, ``cargo --list``).
PACKAGE_READ_FLAGS = frozenset({"-v", "-V", "--version", "-h", "--help", "--list"})
#: ``brew`` options that are commands, and read (``brew --prefix node``), as its first
#: word. Not ``-v``: brew moves a leading ``-v`` to the end (``brew -v install x``).
BREW_READ_COMMANDS = frozenset(
    {"--prefix", "--cellar", "--repository", "--repo", "--caskroom", "--cache", "--env"}
    | {"--config"}
)
#: Package managers whose bare name installs (``yarn`` alone is ``yarn install``).
PACKAGE_READS["oc"] = PACKAGE_READS["kubectl"]  # OpenShift's kubectl (#289)
PACKAGE_OPTIONS["oc"] = PACKAGE_OPTIONS["kubectl"]
BARE_INSTALLS = frozenset({"yarn", "yarnpkg", "vercel"})  # `vercel` alone deploys
#: Programs that fetch a package and run it: never a read.
PACKAGE_RUNNERS = frozenset({"npx", "pnpx", "bunx", "uvx"})
#: ``pip3.12``, ``python3.12``: a versioned name is looked up without its version.
_VERSION_SUFFIX = re.compile(r"(?<=[A-Za-z])\d+(\.\d+)*$")
#: A build suffix after a version: free-threaded ``python3.13t``, debug ``python3.13d`` and
#: ``python3-dbg`` (#281).
_BUILD_SUFFIX = re.compile(r"(?<=\d)[td]$|-dbg$")


def _unversioned(name: str) -> str:
    """*name* without its version and build suffix.

    >>> _unversioned('python3.13t'), _unversioned('python3-dbg'), _unversioned('pip3.12')
    ('python', 'python', 'pip')
    """
    return _VERSION_SUFFIX.sub("", _BUILD_SUFFIX.sub("", name))


_DOCKER_WRITES = frozenset(
    {
        "up",
        "down",
        "rm",
        "run",
        "stop",
        "start",
        "restart",
        "exec",
        "push",
        "build",
        "kill",
    }
)
#: Commands that write when any of these words is among their arguments.
SUBCOMMAND_WRITES: dict[str, frozenset[str]] = {
    "systemctl": frozenset(
        {"start", "stop", "restart", "reload", "enable", "disable", "kill"}
    ),
    "launchctl": frozenset(
        {"kickstart", "load", "unload", "bootstrap", "bootout", "start", "stop"}
    ),
    "docker": _DOCKER_WRITES,
    # docker's twins (#286): `exec`, `run`, `rm`... as docker's
    **dict.fromkeys(
        ("docker-compose", "podman", "podman-compose", "nerdctl"), _DOCKER_WRITES
    ),
    "service": frozenset({"start", "stop", "restart", "reload", "force-reload"}),
    "crontab": frozenset({"-r", "-e", "-"}),
    "find": frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint"}),
}
#: A word containing one of these is a deploy or a secret edit, whatever runs it.
DEPLOY_MARKERS = ("cmd-deploy", "deploy.py", "deploy.sh", "tw-deploy", "tw-edit-secret")

#: Words that precede a command without being it.
KEYWORDS = frozenset({"if", "then", "elif", "else", "while", "until", "do", "{", "!"})
#: Commands that run the rest of their arguments as a command. Their own options may
#: take values we do not know, so every later operand is tried as the command word.
WRAPPERS = frozenset(
    {"sudo", "xargs", "env", "nohup", "nice", "time", "timeout", "watch"}
    | {"setsid", "chroot", "stdbuf", "ionice", "taskset", "caffeinate", "unbuffer"}
    | {"fakeroot", "strace", "nsenter", "unshare", "doas", "pkexec", "runuser"}
    | {"systemd-run", "ssh-agent", "sg"}
    | {"arch", "valgrind", "ltrace", "torsocks", "chrt", "sandbox-exec"}  # (#286)
    | {"proxychains", "proxychains4", "firejail"}
    | {"chronic", "watchexec", "aws-vault", "busybox", "toybox"}  # (#289)
    | {"gtimeout", "gnohup", "gnice", "genv", "gxargs", "gstdbuf", "gchroot"}
    | {"command", "exec", "builtin"}
)
#: Every bash builtin and keyword (``compgen -b; compgen -k``): a closed set, so the guard
#: is default-deny over it (#243). Each has a row in :data:`BUILTIN_READS` or
#: :data:`BUILTIN_JUDGED`; one with no row is refused (``coproc``, ``history -w``,
#: ``bind -x``, ``complete -C``, ``fc``, ``function``...).
SHELL_BUILTINS = frozenset(
    {".", ":", "[", "alias", "bg", "bind", "break", "builtin", "caller", "cd"}
    | {"command", "compgen", "complete", "compopt", "continue", "declare", "dirs"}
    | {"disown", "echo", "enable", "eval", "exec", "exit", "export", "false", "fc"}
    | {"fg", "getopts", "hash", "help", "history", "jobs", "kill", "let", "local"}
    | {"logout", "mapfile", "popd", "printf", "pushd", "pwd", "read", "readarray"}
    | {"readonly", "return", "set", "shift", "shopt", "source", "suspend", "test"}
    | {"times", "trap", "true", "type", "typeset", "ulimit", "umask", "unalias"}
    | {"unset", "wait"}
    | {"if", "then", "else", "elif", "fi", "case", "esac", "for", "select", "while"}
    | {"until", "do", "done", "in", "function", "time", "{", "}", "!", "[[", "]]"}
    | {"coproc", "chdir"}
)
#: Builtins and keywords that only read, or only steer the shell's own flow.
BUILTIN_READS = frozenset(
    {":", "[", "test", "true", "false", "echo", "pwd", "type", "help", "times"}
    | {"dirs", "caller", "shift", "break", "continue", "return"}
    | {"exit", "logout", "unalias"}
    | {"if", "then", "else", "elif", "fi", "case", "esac", "for", "while", "until"}
    | {"do", "done", "in", "{", "}", "!", "[[", "]]"}
)
#: Builtins this module judges by their own rule (a wrapper, a setter, a folder change,
#: ``eval``, ``trap``...), rather than by their name alone.
BUILTIN_JUDGED = frozenset(
    {"cd", "chdir", "pushd", "popd", "eval", "command", "builtin", "exec", "time"}
    | {"source", ".", "export", "declare", "typeset", "local", "readonly"}
    | {"read", "mapfile", "readarray", "let", "printf", "getopts", "set"}
    | {"hash", "alias", "enable", "kill", "trap", "shopt", "jobs"}
    | {"unset", "wait"}  # `unset PATH`, `wait -p PATH`: by the name they clear (#297)
)
#: ``shopt`` options that change only how the shell matches and globs.
SHOPT_READS = frozenset(
    {"nullglob", "failglob", "extglob", "globstar", "nocaseglob", "nocasematch"}
    | {"dotglob", "globasciiranges", "lastpipe", "inherit_errexit"}
)
#: ``set -o`` names ``shopt -o`` may also touch, and that only change error handling.
SET_O_READS = frozenset({"pipefail", "errexit", "nounset", "noclobber", "noglob"})
#: sed's options that only change how it reads, and its long options, by full name
#: (getopt_long abbreviations are read through them). Any other option is refused.
SED_FLAG_LETTERS = "nErszub"
SED_VALUE_LETTERS = "el"
#: What may end a sed command: GNU reads a label up to a blank and parses what follows
#: as the next command (``:a e touch x``), so after a command only these may come.
SED_COMMAND_ENDS = ";\n}#"
SED_LONG_FLAGS = frozenset(
    {"--quiet", "--silent", "--regexp-extended", "--separate", "--null-data"}
    | {"--unbuffered", "--posix", "--debug", "--sandbox", "--binary"}
    | {"--help", "--version"}
)
SED_LONG_VALUES = frozenset({"--expression", "--line-length"})
SED_LONG_OPTIONS = tuple(
    sorted(
        SED_LONG_FLAGS
        | SED_LONG_VALUES
        | {"--file", "--in-place", "--follow-symlinks", "--help", "--version"}
    )
)
#: sed commands that only read or edit the stream (``w``/``W`` write a file, ``e`` runs a
#: command; any letter not here is refused).
SED_READ_COMMANDS = "=dDgGhHlnNpPxzFqQ"
#: Flags of ``s///`` that only change the match (``w`` writes, ``e`` runs).
SED_S_FLAGS = "gpiImM0123456789"

#: Shell builtins that set variables for the commands after them: ``export CC=./x; go env``
#: is as unsafe as ``CC=./x go env`` (:data:`RUNS_PROGRAM_ENV`).
ENV_SETTERS = frozenset({"export", "declare", "typeset", "readonly", "local"})
#: What an argument of those builtins may look like: ``NAME``, ``NAME=value`` or
#: ``NAME+=value``. Anything else (braces, ``$``, a backtick in the name) is computed.
_SETTER_ARG = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\+?=.*)?$", re.S)
#: Stands for the operand a pipe will hand ``xargs``, so an allowlisted tool whose verb
#: comes from that input (``xargs git``, ``xargs gh``) is judged with a verb it cannot
#: show: unknown, hence not a read.
XARGS_INPUT = "XARGS_INPUT_"
#: Programs that only read: where a wrapper's operands reach one of these, the rest are
#: its arguments, not more commands (``xargs grep -l rm`` greps; it does not ``rm``).
#: Options that give an interpreter its code inline.
INLINE_CODE_OPTIONS = frozenset({"--eval", "--print", "-p", "-E"})
#: Options that preload a library (node, ruby): code still comes from the script or the
#: input (``curl ... | node -r fs`` runs the input; #289 review).
_PRELOAD_OPTIONS = frozenset({"-r", "--require", "--import", "--loader"})
INTERPRETERS = frozenset(
    {
        "python",
        "python3",
        "node",
        "perl",
        "ruby",
        "php",
        "deno",
        "bun",
        "lua",
        "Rscript",
        # read their code from the input when given no script (#289)
        "R",
        "dc",
        "gnuplot",
        "pypy",
        "pypy3",
        "nodejs",
        "irb",
        "ghci",
        "ipython",
        "ts-node",
        "tsx",
        # read their code from the input when given no script (#281)
        "tclsh",
        "wish",
        "jshell",
        "swift",
        "micropython",
        "graalpy",
        "jython",
    }
)
#: Programs that read their code from a file and run it in this shell.
SOURCERS = frozenset({"source", "."})
READERS = frozenset(
    {"grep", "egrep", "fgrep", "rg", "cat", "ls", "head", "tail", "wc", "echo"}
    | {"printf", "test", "[", "true", "false", "sort", "uniq", "cut", "tr", "stat"}
)
#: Shells whose language is not POSIX sh: their ``-c`` text is refused, not read (#289).
OTHER_LANGUAGE_SHELLS = frozenset({"zsh", "fish", "csh", "tcsh"})
#: Shells whose ``-c`` argument is a command to read; their options taking a value.
SHELLS = frozenset(
    {"sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "mksh", "yash"}
)
SHELL_OPTIONS_WITH_VALUE = frozenset({"-o", "+o", "-O", "+O"})
#: ``ssh`` options taking a value; the first operand after them is the host.
SSH_OPTIONS_WITH_VALUE = frozenset(f"-{letter}" for letter in "BbcDEeFIiJLlmOoPpQRSWw")

#: Characters :mod:`shlex` returns as their own (operator) tokens.
OPERATOR_CHARS = "();<>|&\n"
#: How deep ``bash -c "ssh h 'sh -c ...'"`` nesting is followed before refusing.
MAX_DEPTH = 4

_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")

# --------------------------------------------------------------------------------
# The guard.


# --------------------------------------------------------------------------------
# Default-deny for closed languages and command carriers (#244, #253).

#: awk programs reach outside only through a closed set of forms: a redirection after
#: ``print``/``printf``, a pipe, ``system()``, ``getline`` from a command, and the
#: options that load or write files. Anything else it reads.
AWKS = frozenset({"awk", "gawk", "mawk", "nawk", "original-awk"})
AWK_VALUE_OPTIONS = frozenset({"-F", "-v", "--field-separator", "--assign"})
AWK_FLAGS = frozenset({"--version", "-V", "--posix", "--traditional", "--re-interval"})
_AWK_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
# a regex literal starts only where an operand may: after one of these (or the start)
_AWK_REGEX = re.compile(r"(^|[(,~!{;&|=\n])\s*/(?:[^/\\\n]|\\.)+/")
_AWK_PRINT = re.compile(r"\bprintf?\b")


def _awk_slash(before: str) -> str:
    """What a ``/`` is, from the awk text *before* it: ``"regex"``, ``"divide"``, or
    ``"either"`` where awk's grammar does not settle it from here (after ``)``, ``++``,
    ``--`` or a keyword such as ``print``).

    >>> _awk_slash('$1 ~ '), _awk_slash('n'), _awk_slash('print '), _awk_slash('n++ ')
    ('regex', 'divide', 'either', 'either')
    """
    text = before.rstrip(" \t")
    if not text or text[-1] in "(,~!{};&|=\n?:<>*%^[":
        return "regex"
    if text.endswith(("++", "--")) or text[-1] == ")":
        return "either"
    if text[-1] in "+-":
        return "regex"
    if re.search(r"(?<![\w$])(?:print|printf|return|else|in|do|getline)$", text):
        return "either"
    return "divide"


def _awk_code(program: str, *, slash_starts_regex: bool = False) -> str:
    """*program* with its strings, regex literals and comments blanked, read left to right
    as awk reads them, so a ``"`` inside a regex (``/"/``) or a comment cannot hide code
    (#289).

    >>> _awk_code('/"/{system("x")}#"'), _awk_code('{print "a|b" > "f"} # a "quote')
    ('//{system("")}', '{print "" > ""} ')
    >>> _awk_code('$1 ~ /a\\/b/ && n/2 > 1')
    '$1 ~ // && n/2 > 1'
    """
    out, i, n = [], 0, len(program)
    while i < n:
        c = program[i]
        if c == '"':
            j = i + 1
            while j < n and program[j] != '"':
                j += 2 if program[j] == "\\" else 1
            out.append('""')
            i = j + 1
        elif c == "#":
            j = program.find("\n", i)
            i = n if j < 0 else j
        elif c == "/" and (
            (kind := _awk_slash("".join(out))) == "regex"
            or (kind == "either" and slash_starts_regex)
        ):
            j, klass = i + 1, False
            while j < n and (klass or program[j] != "/"):
                if program[j] == "\\":
                    j += 1
                elif program[j] == "[" and not klass:
                    klass = True
                    j += 1 + (program[j + 1 : j + 2] == "^")
                    if program[j : j + 1] == "]":
                        j += 1  # a leading `]` is a member of the class (gawk)
                    continue
                elif klass and program[j : j + 2] in ("[:", "[.", "[="):
                    end = program.find(program[j + 1] + "]", j + 2)
                    j = end + 2 if end >= 0 else n
                    continue
                elif program[j] == "]":
                    klass = False
                j += 1
            out.append("//")
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _su_script(args: Sequence[str]) -> str | None:
    """The command string of ``su ... -c CMD``, or ``None`` when there is none or when a
    shell, group or other program is named (``-s``, ``--shell``: that program runs)."""
    script = None
    for i, word in enumerate(args):
        if word in (
            "-s",
            "--shell",
            "-g",
            "--group",
            "-G",
            "--supp-group",
        ) or word.startswith(("--shell=", "-s/", "-s.", "--group=")):
            return None
        if word in ("-c", "--command") and i + 1 < len(args) and script is None:
            script = args[i + 1]
        elif word.startswith("--command=") and script is None:
            script = word.split("=", 1)[1]
    return script


#: ``watch`` options: those taking a value, and those taking none. Any other option is
#: refused, as its value could be read as the command (or the reverse).
WATCH_VALUE_OPTIONS = frozenset({"-n", "--interval"})
WATCH_FLAGS = frozenset(
    "-d -t -x -b -e -g -c -p --differences --no-title --exec --beep --errexit "
    "--chgexit --color --precise --no-color -w --no-wrap".split()
)


def _watch_command(args: Sequence[str]) -> str | None:
    """What ``watch`` runs: its operands after its own options, joined (it passes them to
    ``sh -c``); ``None`` when an option is not known."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        arg = args[i]
        name = arg.split("=", 1)[0]
        if name in WATCH_VALUE_OPTIONS:
            i += 1 if "=" in arg else 2
        elif arg[:2] == "-n" and arg[2:].isdigit():
            i += 1
        elif arg in WATCH_FLAGS:
            i += 1
        elif arg == "--":
            i += 1
            break
        else:
            return None
    return " ".join(args[i:])


def _awk_effect(args: Sequence[str]) -> str:
    """awk reads when its options are known and its program has no output redirection, pipe,
    ``system`` or load (:data:`AWKS`); a program file (``-f``) cannot be read.

    >>> _awk_effect(['{print $1}', 'f']), _awk_effect(['/a|b/ {n++} END{print n}', 'f'])
    ('', '')
    >>> _awk_effect(['$3 > 5 {print $1}']), _awk_effect(['{print > "x"}'])
    ('', 'awk print redirects into a file or a pipe')
    """
    program, i = None, 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            i += 1
            break
        if not arg.startswith("-") or arg == "-":
            break
        name = arg.split("=", 1)[0]
        if name in AWK_VALUE_OPTIONS:
            i += 1 if "=" in arg else 2
        elif arg[:2] in ("-F", "-v") and len(arg) > 2 and not arg.startswith("--"):
            i += 1
        elif arg in AWK_FLAGS:
            i += 1
        elif (
            arg == "-W"
            and args[i + 1 : i + 2]
            and args[i + 1] in ("version", "usage", "help")
        ):
            return ""
        else:
            return f"awk {name} (an option this guard does not know: it may load or write a file)"
    if i < len(args):
        program = args[i]
    if program is None:
        return ""
    if "@" in program:
        return "awk with an @ directive (load or include)"
    if _LEVEL.get() and _expanded_by_shell(program):
        return "awk program expanded by the shell (not single-quoted, #289)"
    if "/inet" in program:
        return "awk /inet special file (opens a network connection, #289)"
    joined = program.replace("\\\n", " ")
    # a `/` after `)`, `++` or a keyword may start a regex or divide: read it both ways
    for text in (_awk_code(joined), _awk_code(joined, slash_starts_regex=True)):
        if reason := _awk_text_effect(text):
            return reason
    return ""


def _awk_text_effect(text: str) -> str:
    """Why an awk program (its strings, regexes and comments blanked) writes or runs, or
    ``""``."""
    if re.search(r"\bsystem\s*\(", text) or "|&" in text:
        return "awk system() or a coprocess"
    if "|" in text.replace("||", ""):
        return "awk pipes into or out of a command"
    for match in _AWK_PRINT.finditer(text):
        depth = 0
        rest = text[match.end() :]
        for k, ch in enumerate(rest):
            if ch in "({[":
                depth += 1
            elif ch in ")}]":
                if depth == 0:
                    break
                depth -= 1
            elif ch == ";" and depth == 0:
                break
            elif ch == "\n" and depth == 0 and not rest[:k].rstrip().endswith(","):
                break
            elif ch == ">" and depth == 0:
                return "awk print redirects into a file or a pipe"
    return ""


#: ``find`` primaries and options that only read or steer the walk; any other word that
#: starts with a dash is refused (``-exec``, ``-delete``, ``-fprint``, ``-fprintf``,
#: ``-fls``, ``-okdir``...), whatever the tool adds next.
FIND_READS = frozenset(
    "-name -iname -path -ipath -wholename -iwholename -regex -iregex -lname -ilname "
    "-type -xtype -newer -mtime -atime -ctime -mmin -amin -cmin -size -empty -perm "
    "-user -group -uid -gid -nouser -nogroup -links -inum -samefile -readable "
    "-writable -executable -maxdepth -mindepth -depth -prune -print -print0 -true "
    "-false -not -and -or -a -o -! -L -H -P -xdev -mount -follow -daystart "
    "-ignore_readdir_race -noleaf -regextype -fstype -printf -quit -d -s -x "
    "-E -X -flags -mnewer -anewer -cnewer -newerat -newerct -newermt -newerac "
    "-newerbt -newerBm -newerBt -iname -help -version -ls".split()
)
#: Primaries that take no value; every other listed one takes the next word.
FIND_NO_VALUE = frozenset(
    "-print -print0 -true -false -not -and -or -a -o -! -L -H -P -xdev -mount -follow "
    "-daystart -ignore_readdir_race -noleaf -depth -prune -empty -nouser -nogroup "
    "-readable -writable -executable -quit -d -s -x -E -X -help -version -ls".split()
)
_FIND_NEWER = re.compile(r"-newer[acBm][acBmt]$")


def _find_effect(args: Sequence[str]) -> str:
    """``find`` reads with an allowlisted primary only; a primary not listed is refused.

    >>> _find_effect(['.', '-name', '*.py', '-type', 'f', '-print']), _find_effect(['.', '-fprintf', 'o', 'x'])
    ('', 'find -fprintf')
    """
    i = 0
    while i < len(args):
        word = args[i]
        i += 1
        if word.startswith("-") and len(word) > 1:
            if word not in FIND_READS and not _FIND_NEWER.match(word):
                return f"find {word}"
            if word not in FIND_NO_VALUE:
                i += 1  # its value may start with a dash (`-mtime -1`)
    return ""


#: Programs that run a command string or script they are given, or read one from input.
#: Each reads only with the forms listed; any other use is refused (#244).
CARRIER_READS: dict[str, frozenset[str]] = {
    "screen": frozenset({"-ls", "-list", "-v", "--version"}),
    "at": frozenset({"-l", "-c", "-V"}),
    "batch": frozenset(),
    "osascript": frozenset({"--version"}),
    **dict.fromkeys(
        ("flock expect m4 gdb lldb emacs man less open xdg-open pwsh nu xonsh").split(),
        frozenset({"--version"}),
    ),
    **dict.fromkeys(
        ("vim", "vi", "ex", "nvim", "vimdiff", "ed"), frozenset({"--version"})
    ),
}
TMUX_READS = frozenset(
    "ls lsc lsw lsp lsb show showw list-sessions list-windows list-panes list-clients list-commands has-session "
    "show-options show-window-options show-environment list-keys list-buffers".split()
)
TMUX_VALUE_OPTIONS = frozenset({"-L", "-S", "-T"})
#: zsh adds builtins that load code, bind keys or change options; none is a read.
#: tmux commands that run or change something; after a quoted ``\\;`` they come as words of
#: a command of their own.
TMUX_ONLY = frozenset(
    "run-shell if-shell send-keys new-session new-window neww split-window "
    "splitw pipe-pane pipep respawn-pane respawn-window source-file set-hook "
    "bind-key kill-server kill-session kill-window kill-pane".split()
)
ZSH_BUILTINS = frozenset(
    "zmodload autoload zcompile sched emulate zle bindkey zstyle compdef compinit "
    "zparseopts zregexparse zformat ztcp zsocket zpty vared setopt unsetopt "
    "noglob nocorrect".split()
)


def _carrier_effect(name: str, args: Sequence[str]) -> str:
    """A program that carries a command (``screen -dm touch x``, ``tmux new -d ...``,
    ``at now <<< ...``, ``osascript -e``, ``vim -c``) reads only with a form of
    :data:`CARRIER_READS` / :data:`TMUX_READS`; its command cannot be read, so it is refused."""
    if name == "tmux":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            if args[i] == "-V":
                return ""
            if args[i] in TMUX_VALUE_OPTIONS:
                i += 2
            elif args[i] == "-f":
                return "tmux -f (a config file runs commands)"
            else:
                i += 1
        if i >= len(args) or args[i] in TMUX_READS:
            return ""
        if any("#(" in a for a in args[i + 1 :]):
            return "tmux format with #(...) (runs a shell command)"
        if args[i] in ("display-message", "display", "capture-pane", "capturep") and (
            "-p" in args[i + 1 :]
        ):  # `display` is display-message's alias (#290)
            return ""
        return f"tmux {args[i]} (runs or changes something)"
    if args and all(a in CARRIER_READS[name] or a.isdigit() for a in args):
        return ""
    if not args and name in ("at",):
        return "at reads its job from input"
    return f"{name} carries a command that cannot be read"


_NUMBER = re.compile(r"""^["']?-?\d+["']?$""")
_PRINTF_V = re.compile(r"\bprintf\s+-v\s+([A-Za-z_]\w*)")
#: ``read`` where it is a command (``x; read y``, ``while read l``, ``$(read y)``), not a
#: word of prose in an argument (``echo 'please read docs'``, #290).
_READ_INTO = re.compile(
    r"(?:^|[;&|(\n{!`]|\b(?:if|then|elif|else|while|until|do|time|command|builtin|eval)\s)"
    r"\s*(?:[<>]\S*\s+|\w+=\S*\s+)*\b(?:read|mapfile|readarray)\b([^;&|\n<]*)"
)
_ASSIGN = re.compile(
    r"(?:^|(?<=[\s;&|(\n{!])|\b(?:declare|typeset|local|export|readonly)\b)\s*(?:-\S+\s+)*([A-Za-z_]\w*)="
    r"((?:\\.|\"(?:[^\"\\]|\\.)*\"|'[^']*'|\$\((?:[^()]|\([^()]*\))*\)|[^\s;&|)])*)"
)
#: A command substitution that yields a count or a time, not text: not an expression.
_NUMERIC_SUBST = re.compile(
    r"\bwc\b|\bgrep\s+-\w*c|--count|\bjq\b[^)]*\blength\b|\bdate\s+\+%s|\bnproc\b|\bid\s+-u"
)
_NAME_REF = re.compile(r"^[\"']?\$?\{?([A-Za-z_]\w*)\}?[\"']?$")
_ARITH_OPEN = re.compile(r"\$\(\(|(?<![\w$])\(\(|\$\[")
_ARITH_FLAT = re.compile(
    r"\blet\s+([^;&|\n]*)"
    r"|\[\[((?:(?!\]\])[^\n])*?\s-(?:eq|ne|lt|gt|le|ge)\s(?:(?!\]\])[^\n])*?)\]\]"
    r"|\$\{#?[A-Za-z_]\w*\[([^\]]*)\]"
    r"|\$\{[A-Za-z_]\w*:([^}]*)\}"
    r"|\$\{(?:[@*]|\d+|[A-Za-z_]\w*\[[@*]\]):([^}]*)\}"  # `${@:x}`, `${a[@]:x}` (#289)
    r"|(?<![\w$])[A-Za-z_]\w*\[([^\]]*)\]="
    r"|\b(?:declare|typeset|local)\s+-\w*i\w*\s+([^;&|\n]*)"
)


def _arith_regions(command: str) -> list[str]:
    """The text of every arithmetic context in *command*: ``$(( ))`` and ``(( ))`` (nested
    parentheses balanced), ``$[ ]``, ``let``, the numeric tests of ``[[ ]]``, array
    subscripts and ``${v:off:len}`` offsets, and ``declare -i`` assignments."""
    out = [
        g for m in _ARITH_FLAT.finditer(command) for g in m.groups() if g is not None
    ]
    for m in _ARITH_OPEN.finditer(command):
        if m.group().endswith("["):
            depth, closer = 1, "]"
        else:
            depth, closer = 2, ")"
        k = m.end()
        start = k
        while k < len(command) and depth:
            ch = command[k]
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
            k += 1
        out.append(command[start : k - (2 if closer == ")" else 1)])
    return out


#: ``${NAME:=value}`` / ``${NAME=value}``: an expansion that assigns NAME when it is unset
#: or empty, inside any word, quoted or not (#311).
_EXPANSION_ASSIGN = re.compile(r"\$\{(!?)([A-Za-z_]\w*)(?:\[[^}]*?\])?:?=")
#: An assignment in arithmetic (``$(( PATH = 1 ))``, ``PATH+=1``, ``PATH++``), not ``==``.
_ARITH_ASSIGN = re.compile(
    r"(?<![\w$])([A-Za-z_]\w*)\s*(?:(?:[-+*/%&|^]|<<|>>)?=(?!=)|\+\+|--)"
    r"|(?:\+\+|--)\s*([A-Za-z_]\w*)"
)


def _expansion_assignment(command: str) -> str:
    """A refusal when a parameter expansion assigns a variable that runs a program
    (:data:`RUNS_PROGRAM_ENV`: ``true ${PATH:=.}; git status``), or assigns through ``${!ref=...}``;
    ``""`` otherwise. Read over the whole text, single quotes included: an outer shell may
    run it (#311).

    >>> _expansion_assignment('true ${PATH:=.}; git status')
    'an expansion assigns PATH (${PATH:=...})'
    >>> _expansion_assignment('echo ${x:=1} ${PATH:-.} ${#PATH}')
    ''
    >>> _expansion_assignment('true $(( x = 1, PATH = 1 )); git status')
    'arithmetic assigns PATH (x = 1, PATH = 1)'
    """
    for m in _EXPANSION_ASSIGN.finditer(command):
        indirect, name = m.group(1), m.group(2)
        if indirect:
            return f"an expansion assigns through a name reference (${{!{name}=...}})"
        if RUNS_PROGRAM_ENV.match(name + "="):  # PATH, HOME, CDPATH, BASH_CMDS...
            return f"an expansion assigns {name} (${{{name}:=...}})"
    for region in _arith_regions(command):
        for m in _ARITH_ASSIGN.finditer(region):
            name = m.group(1) or m.group(2)
            if RUNS_PROGRAM_ENV.match(name + "="):
                return f"arithmetic assigns {name} ({region.strip()[:40]})"
    return ""


def _runtime_arithmetic(command: str) -> str:
    """A refusal when an arithmetic context (:func:`_arith_regions`) uses a name that the
    command itself sets at run time (``printf -v``, ``read``, ``mapfile``, a value with a
    ``[`` or built by a command substitution that does not count, or copied from such a
    name): bash evaluates a variable's value there as an expression, subscripts and the
    ``$(...)`` inside them included (#253).

    >>> _runtime_arithmetic("printf -v x 'a[%s(touch made)]' '$'; echo $((x))")
    'arithmetic on x, which the command sets at run time'
    >>> _runtime_arithmetic('n=3; echo $((n*2))'), _runtime_arithmetic('echo $((n+1))')
    ('', '')
    >>> _runtime_arithmetic('n=$(wc -l < f); echo $((n-1))')
    ''
    """
    if not re.search(
        r"\(\(|\$\[|\blet\b|\[\[|\$\{|\[[^\]]*\]=|\bdeclare\b|\btypeset\b|\blocal\b",
        command,
    ):
        return ""
    risky = set(_PRINTF_V.findall(command))
    for m in _READ_INTO.finditer(command):
        risky |= {w for w in m.group(1).split() if re.fullmatch(r"[A-Za-z_]\w*", w)}
    assigns = [(m.group(1), m.group(2)) for m in _ASSIGN.finditer(command)]
    for name, value in assigns:
        if _NUMBER.match(value):
            continue
        if "[" in value or "`" in value:
            risky.add(name)
        elif "$(" in value and not _NUMERIC_SUBST.search(value):
            risky.add(name)
    changed = True
    while changed:  # `y=x` copies a name that bash evaluates again
        changed = False
        for name, value in assigns:
            ref = _NAME_REF.match(value)
            if ref and ref.group(1) in risky and name not in risky:
                risky.add(name)
                changed = True
    if not risky:
        return ""
    for text in _arith_regions(command):
        for name in sorted(risky):
            if re.search(r"(?<![\w])\$?\{?" + re.escape(name) + r"\}?(?!\w)", text):
                return f"arithmetic on {name}, which the command sets at run time"
    return ""


def write_effect(command: str, *, unknown_program: str | None = None) -> str:
    """Why *command* is refused as a predicate, or ``""`` if it only reads.

    *unknown_program* says what a program no rule here names counts as: ``"read"``, or
    ``"allowlist"`` (refused unless :mod:`openloops.read_allowlist` knows it); by default
    :data:`UNKNOWN_PROGRAM`.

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
    >>> write_effect('ffmpeg -i a.mp4 b.mp3', unknown_program='read'), write_effect('seq 3')
    ('', '')
    >>> write_effect('ffmpeg -i a.mp4 b.mp3')
    'ffmpeg is not known to only read (#289)'
    """
    mode = UNKNOWN_PROGRAM if unknown_program is None else unknown_program
    if mode not in UNKNOWN_PROGRAM_MODES:
        raise ValueError(
            f"unknown_program={mode!r}: expected one of {UNKNOWN_PROGRAM_MODES}"
        )
    mode_token = _UNKNOWN.set(mode)
    try:
        return _write_effect(command)
    except RecursionError:  # nested past what Python can follow: never a pass
        return "nested too deeply to read"
    finally:
        _UNKNOWN.reset(mode_token)


def _write_effect(command: str) -> str:
    command = command or ""
    # The shell drops a backslash-newline before it splits words (``tou\<newline>ch``
    # is ``touch``): every level joins them as the shell does (:func:`_joined_lines`).
    # The command is also judged with every one joined naively, a net for a join that
    # reading gets wrong; it refuses a quoted here-document whose line ends in one.
    joined = command.replace("\\\n", "")
    for text in dict.fromkeys((command, joined)):
        token = _JUDGED.set(text)
        try:
            why = (
                _case_in_substitution(text)
                or _check(text, depth=0)
                or _runtime_arithmetic(text)
                or _expansion_assignment(text)
            )
        finally:
            _JUDGED.reset(token)
        if why:
            return why
    return ""


_CASE_WORD = re.compile(r"(?:^|[\s;&|(`])case\s")
_OPENS_SUBSTITUTION = re.compile(r"\$\(|[<>]\(|`")


class _Unreadable(Exception):
    """Where a ``$(...)`` closes cannot be told for certain."""


def _substitution_unreadable(text: str, *, depth: int = 0) -> str:
    r"""A refusal for a ``$(...)`` read wrongly by this module's word reading, or whose
    body, read as bash reads it, writes.

    The word reading takes a ``$(`` body from the shell-unquoted word and closes it by
    counting parentheses (:func:`_close_of`); bash restarts its quoting inside ``$(``,
    so a quote, a backslash, a comment or ``${x:-)}`` there means something else to it
    (``echo "$(echo '"'; touch p; echo '"')"``). Each ``$(`` is closed here as bash
    closes it and its raw body judged as the command bash runs; a ``$(`` that closes
    elsewhere than the count says, or holds a ``case`` or a here-document, is refused
    (#352 review). Run on every level's text once its here-document bodies are out.

    >>> bool(_substitution_unreadable('echo "$(echo "a)b"; touch p)"'))
    True
    >>> bool(_substitution_unreadable('echo "$(echo ${x:-)} ; touch q)"'))
    True
    >>> bool(_substitution_unreadable("echo \"$(echo '\"'; touch s; echo '\"')\""))
    True
    >>> _substitution_unreadable("x=$(gh pr view 3 --jq '.state'); case $x in M) echo ok;; esac")
    ''
    >>> _substitution_unreadable("echo \"$(git log -1 --format='(%h) %s')\" $((1 << 2))")
    ''
    >>> _substitution_unreadable("grep -c '$(' f; sed -n '$p' g; cat <<<x")
    ''
    """
    # A level read from an outer double-quoted word keeps `\$(` where bash, which drops
    # that backslash in double quotes, has `$(`: judged both ways.
    reads = [text]
    if (
        depth
    ):  # text a carrier re-parses: bash dropped `\$`'s backslash in double quotes
        reads.append(text.replace("\\$(", "$(").replace("\\${", "${"))
    for read in dict.fromkeys(reads):
        bodies: list[tuple[int, int]] = []
        try:
            _bash_scan(read, 0, "", bodies=bodies)
        except _Unreadable:
            try:
                _tokens(read)
            except ValueError:
                return (
                    "unparseable"  # an unterminated quote, said as the reading says it
                )
            return "a substitution whose end cannot be read (#352)"
        for start, end in bodies:
            if why := _check(read[start:end], depth=depth + 1):
                return why
    return ""


def _bash_scan(
    text: str,
    i: int,
    closer: str,
    *,
    bodies: list[tuple[int, int]] | None = None,
    arithmetic: bool = False,
) -> int:
    """The index of *closer* (``)`` of a ``$(``, ``}`` of a ``${``, ``"`` or a backtick)
    from *i*, read with bash's quoting; ``len(text)`` at the top level (*closer* "").
    Each outermost ``$(`` body's span goes into *bodies*. Raises :class:`_Unreadable`
    when a ``$(`` closes where :func:`_close_of` says it does not, or a ``$(`` body
    holds what this cannot follow (a ``case``, a here-document)."""
    n, depth, word_start = len(text), 0, True
    while i < n:
        c = text[i]
        if c == "\\":
            i, word_start = i + 2, False
            continue
        if closer in ('"', "`"):
            if c == closer:
                return i
            if closer == '"' and c == "$" and text.startswith(("$(", "${"), i):
                i = _bash_scan_dollar(text, i, bodies) + 1
            elif closer == '"' and c == "`":
                i = _bash_scan(text, i + 1, "`") + 1
            else:
                i += 1
            continue
        if c == "'":
            end = text.find("'", i + 1)
            if end < 0:
                raise _Unreadable
            i, word_start = end + 1, False
            continue
        if c == '"':
            i, word_start = _bash_scan(text, i + 1, '"', bodies=bodies) + 1, False
            continue
        if c == "`":
            i, word_start = _bash_scan(text, i + 1, "`") + 1, False
            continue
        if c == "$" and text.startswith(("$(", "${"), i):
            i, word_start = _bash_scan_dollar(text, i, bodies) + 1, False
            continue
        if c == "#" and word_start and closer != "}":  # `${#x}` is a length
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        if text.startswith("<<<", i):  # a here-string: an operator
            i, word_start = i + 3, True
            continue
        if text.startswith("<<", i):
            if closer == ")" and not arithmetic:
                raise _Unreadable  # a here-document inside a substitution
            i, word_start = (
                i + 2,
                True,
            )  # a shift, or a top-level here-document's operator
            continue
        if closer == ")" and word_start and re.match(r"case\b", text[i:]):
            raise _Unreadable  # a case pattern's `)` would close it
        if closer == "}":
            depth += {"{": 1, "}": -1}.get(c, 0)
            if depth < 0:
                return i
        elif c in "()":
            depth += 1 if c == "(" else -1
            if depth < 0 and closer == ")":
                return i
            depth = max(depth, 0) if not closer else depth
        word_start = c in " \t\n;&|()"
        i += 1
    if closer:
        raise _Unreadable  # never closed
    return n


def _bash_scan_dollar(text: str, i: int, bodies: list[tuple[int, int]] | None) -> int:
    """The end of the ``$(...)``, ``$((...))`` or ``${...}`` at *i*; a ``$(`` must
    close where the parenthesis count says it does, and its body is recorded."""
    if text.startswith("${", i):
        return _bash_scan(text, i + 2, "}", bodies=bodies)
    if _arithmetic_at(text, i):  # no quotes inside (`_NOT_ARITHMETIC`); `<<` shifts
        return _bash_scan(text, i + 3, ")", arithmetic=True) + 1
    end = _bash_scan(text, i + 2, ")")
    if end != _close_of(text, i + 1):
        raise _Unreadable
    if bodies is not None:
        bodies.append((i + 2, end))
    return end


def _case_in_substitution(text: str) -> str:
    """A refusal when a ``case`` and a substitution meet in one command: a case
    pattern's ``)`` would close the substitution in this module's reading, and the body
    would read as arguments (``echo $( case x in x) rm -rf y;; esac )``, #289).

    >>> bool(_case_in_substitution('echo $( case x in x) rm y;; esac )'))
    True
    >>> _case_in_substitution('case $1 in a) ls ;; esac'), _case_in_substitution('echo $(date)')
    ('', '')
    >>> _case_in_substitution('x=$(git rev-parse HEAD); case "$x" in a*) echo y;; esac')
    ''

    """
    for opened in _OPENS_SUBSTITUTION.finditer(text):
        start = opened.start()
        if text[start] == "`":
            end = text.find("`", start + 1)
            end = len(text) if end == -1 else end
        else:
            end = _close_of(text, start + 1)
        if _CASE_WORD.search(text[start + 1 : end + 1]):
            return "a case statement inside a substitution cannot be read"
    return ""


def command_names(command: str) -> list[str]:
    """The program name of every simple command in *command*, ``$(...)`` included.

    Shell keywords and ``VAR=value`` prefixes are skipped. Text that does not parse
    gives ``[]``: a caller that needs certainty treats that as unknown.

    >>> command_names('cd ~/x && FOO=1 git pull -q | tee log; echo "$(date)"')
    ['date', 'cd', 'git', 'tee', 'echo']
    >>> command_names("echo 'unbalanced")
    []
    """
    try:
        tokens = _tokens(command or "")
    except ValueError:
        return []
    names: list[str] = []
    for token in tokens:
        for body in _substitutions(token):
            names.extend(command_names(body))
    commands, _ = _simple_commands_lenient(tokens)
    for words in commands:
        words = _strip_prefix(words)
        if words:
            names.append(os.path.basename(words[0]))
    return names


def simple_commands(command: str) -> list[list[str]]:
    """The words of every simple command in *command*, ``$(...)`` bodies included, with
    shell keywords and ``VAR=value`` prefixes dropped. Text that does not parse gives ``[]``.

    >>> simple_commands('cd ~/x && FOO=1 git pull -q; echo "$(date -u)"')
    [['date', '-u'], ['cd', '~/x'], ['git', 'pull', '-q'], ['echo', '$(date -u)']]
    """
    try:
        tokens = _tokens(command or "")
    except ValueError:
        return []
    out: list[list[str]] = []
    for token in tokens:
        for body in _substitutions(token):
            out.extend(simple_commands(body))
    commands, _ = _simple_commands_lenient(tokens)
    out.extend(list(w) for w in (_strip_prefix(words) for words in commands) if w)
    return out


_ARITH = object()  # marks a `$((` or a `((` command on the parenthesis stack
_ARITH_UNREADABLE = "an arithmetic expansion that cannot be read"
_GROUP = object()  # marks a `(` inside arithmetic: grouping, no subshell


class _Commands:
    """The simple commands being collected from a token stream, with ``$(...)`` kept in
    its place: the body is a command of its own, and the words after the closing ``)``
    still belong to the command around it (``ls $(pwd)/sub``: ``/sub`` is ``ls``'s, not
    a program). ``$((...))`` is arithmetic: its words and parentheses are no command,
    though a ``$(`` inside opens one; one that is not (``$((cmd) )``) was already
    rewritten ``$( (`` by :func:`_tokens`. A ``((...))`` command is read as two
    subshells, as ``sh`` (dash) reads it: its words are judged (#289)."""

    def __init__(self) -> None:
        self.current: list[str] = []
        self.all: list[list[str]] = [self.current]
        #: per open parenthesis: (the words to resume after it, its kind): a
        #: substitution's (``None``), :data:`_ARITH`, :data:`_GROUP`; or ``None`` for a
        #: subshell or a group, after which a new command starts
        self._parens: list[tuple[list[str], object] | None] = []
        #: a `$((` this reading could not place (refused by :func:`_simple_commands`)
        self.unreadable = False

    def start(self) -> None:
        self.current = []
        self.all.append(self.current)

    def in_arithmetic(self) -> bool:
        top = self._parens[-1] if self._parens else None
        return top is not None and top[1] in (_ARITH, _GROUP)

    def operator(self, token: str) -> None:
        """A run of operator characters: separators end the command; parentheses open or
        close a subshell, a substitution, arithmetic or a group inside it."""
        i = 0
        while i < len(token):
            char = token[i]
            after_dollar = bool(self.current) and self.current[-1].endswith("$")
            top = self._parens[-1] if self._parens else None
            if token.startswith("((", i) and after_dollar:
                # `$((`: arithmetic, words that are no command
                self._parens.append((self.current, _ARITH))
                self.current = []
                i += 2
                continue
            if token.startswith(("<(", ">("), i):  # a process substitution: an argument
                self._parens.append((self.current, None))
                self.start()
                i += 2
                continue
            if token.startswith("))", i) and top is not None and top[1] is _ARITH:
                self._parens.pop()
                self.current = top[0]
                i += 2
                continue
            if char == ")" and top is not None and top[1] is _ARITH:
                # `$((` closed by a lone `)`: :func:`_tokens` rewrites every such
                # `$((` to `$( (`, so this one could not be read either way
                self.unreadable = True
                self._parens.pop()
                self.current = top[0]
            elif char == "(" and self.in_arithmetic() and not after_dollar:
                self._parens.append((self.current, _GROUP))
            elif char == ")" and top is not None and top[1] is _GROUP:
                self._parens.pop()
            elif char == "(":
                if after_dollar:
                    self._parens.append((self.current, None))
                else:
                    self._parens.append(None)
                self.start()
            elif char == ")":
                if self._parens and self._parens[-1] is not None:
                    self.current = self._parens.pop()[0]
                else:
                    if self._parens:
                        self._parens.pop()
                    self.start()
            elif self.in_arithmetic():
                pass  # `<`, `>`, `&`, `|` inside arithmetic are its operators
            else:
                self.start()
            i += 1

    def result(self) -> list[list[str]]:
        return [words for words in self.all if words]


def _simple_commands_lenient(tokens: Sequence[str]) -> tuple[list[list[str]], str]:
    """:func:`_simple_commands`, but a redirect is skipped rather than refused."""
    found = _Commands()
    stream = iter(tokens)
    for token in stream:
        if not _is_operator(token):
            found.current.append(token)
            continue
        if found.in_arithmetic():  # `<`, `>` there compare
            found.operator(token)
            continue
        if (">" in token and ">(" not in token) or ("<" in token and "<(" not in token):
            next(stream, "")
            if found.current and found.current[-1].isdigit():
                found.current.pop()
            continue
        found.operator(token)
    # the same reason the strict reading gives, though its callers only list names (#357)
    return found.result(), _ARITH_UNREADABLE if found.unreadable else ""


_HEREDOC = re.compile(
    r"<<(-?)[ \t]*(?P<q>['\"]?)(?P<word>[A-Za-z_][A-Za-z0-9_]*)(?P=q)"
)


#: Programs that only read their input as data: a here-document body fed to one of them is
#: text. Any other program (``ssh``, ``sh``, ``kubectl exec``, ``psql``...) may run it.
HEREDOC_DATA_READERS = frozenset(
    {
        "cat",
        "grep",
        "egrep",
        "fgrep",
        "jq",
        "wc",
        "head",
        "tail",
        "sort",
        "uniq",
        "diff",
    }
    | {"cmp", "tr", "cut", "column", "nl", "tac", "rev", "fold", "base64", "shasum"}
)


def _data_reader_line(line: str) -> bool:
    """Whether every command on *line* is a :data:`HEREDOC_DATA_READERS` one, and the line
    has no arithmetic (where ``<<`` is a shift).

    >>> _data_reader_line("cat <<EOF | grep x"), _data_reader_line("ssh h <<EOF")
    (True, False)
    >>> _data_reader_line("cat <<EOF && ssh h"), _data_reader_line("echo $((1<<2))")
    (False, False)
    """
    if any(mark in line for mark in ("((", "`", "$(", "${", "$[", "$'")):
        return False
    segments = [seg.strip() for seg in re.split(r"[|;&]+", line) if seg.strip()]
    return bool(segments) and all(
        os.path.basename(seg.split()[0]) in HEREDOC_DATA_READERS for seg in segments
    )


def _strip_heredocs(command: str) -> tuple[str, list[str]]:
    r"""*command* without here-document bodies, and the bodies the shell would expand.

    A body is data for the command it feeds only when that is a known data reader
    (:data:`HEREDOC_DATA_READERS`, ``cat <<EOF``): parsed as shell it gives false refusals
    (a ``>`` in prose, an unbalanced quote). A body fed to any other program (``ssh``, a
    shell, ``psql``) stays in place, checked as shell as before. Where the delimiter is
    quoted nothing in it is expanded; where it is not, ``$(...)`` and backticks in it run,
    so those bodies are returned to be checked. A ``<<`` inside quotes, a comment or
    ``<<<`` opens nothing, and a body with no closing line is left in place (checked as
    shell). A shell or interpreter fed a body is still refused as running its input.

    >>> _strip_heredocs("cat <<'EOF'\nrm -rf x > y\nEOF\necho done")
    ('cat <<EOF\necho done', [])
    >>> _strip_heredocs("cat <<EOF\nhi $(date)\nEOF")[1]
    ['hi $(date)']
    >>> _strip_heredocs("echo '<<EOF'\nrm x\nEOF")[0]
    "echo '<<EOF'\nrm x\nEOF"
    """
    lines = command.split("\n")
    kept: list[str] = []
    expanded: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        # A quote left open by the lines so far: this line may be inside it.
        quote_open = (
            "\n".join(kept[:-1]).count("'") % 2 == 1
            or "\n".join(kept[:-1]).count('"') % 2 == 1
        )
        i += 1
        opened: list[tuple[str, bool, bool]] = []  # (delimiter, quoted, dash)
        in_single = in_double = escaped = False
        pos = 0
        while pos < len(line):
            char = line[pos]
            if escaped:
                escaped = False
            elif char == "\\" and not in_single:
                escaped = True
            elif char == "'" and not in_double:
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif (
                char == "#"
                and not (in_single or in_double)
                and (pos == 0 or line[pos - 1] in " \t;&|(")
            ):
                break  # a comment: no heredoc opens in it
            elif (
                char == "<"
                and not (in_single or in_double)
                and line.startswith("<<<", pos)
            ):
                pos += 3  # a here-string: its `<` are not the start of a `<<WORD`
                continue
            elif (
                char == "<"
                and not (in_single or in_double)
                and line.startswith("<<", pos)
                and (m := _HEREDOC.match(line, pos))
            ):
                after = line[m.end() : m.end() + 1]
                if (
                    _data_reader_line(line)
                    and (after == "" or after in " \t;&|)")
                    and not quote_open
                ):
                    opened.append(
                        (m.group("word"), bool(m.group("q")), bool(m.group(1)))
                    )
                pos = m.end()
                continue
            pos += 1
        for word, quoted, dash in opened:
            for j in range(i, len(lines)):
                body_line = lines[j].lstrip("\t") if dash else lines[j]
                if body_line == word:
                    if not quoted:
                        expanded.append("\n".join(lines[i:j]))
                    kept[-1] = _HEREDOC.sub(
                        lambda m: f"<<{m.group('word')}", kept[-1], count=1
                    )
                    i = j + 1
                    break
            else:
                break  # unterminated: leave the rest to be read as shell
    return "\n".join(kept), expanded


def _check(command: str, *, depth: int) -> str:
    if depth > MAX_DEPTH:
        return "nested too deeply to read"
    token, top = _LEVEL.set(command), _AT_TOP.set(depth == 0)
    try:
        return _check_level(command, depth=depth)
    finally:
        _LEVEL.reset(token)
        _AT_TOP.reset(top)


def _reparsed(text: str, words: Sequence[str], *, depth: int) -> str:
    """:func:`_check` of *text*, a string a carrier parses again (``bash -c``, ``ssh``,
    ``eval``, ``env -S``, a trap's action), made of *words* of the current level. When
    the shell expanded any of them first, nothing quoted inside is protected."""
    above = _EXPANDED_ABOVE.get() or any(_expanded_by_shell(w) for w in words)
    token = _EXPANDED_ABOVE.set(above)
    try:
        return _check(text, depth=depth + 1)
    finally:
        _EXPANDED_ABOVE.reset(token)


def _joined_lines(text: str) -> str:
    r"""*text* without the backslash-newlines the shell removes before it splits words:
    outside single quotes, ``$'...'`` and comments, where a backslash escapes.

    >>> _joined_lines("tou\\\nch x # c \\\nrm y")
    'touch x # c \\\nrm y'
    >>> _joined_lines("echo \\\\\nrm 'a\\\n'")
    "echo \\\\\nrm 'a\\\n'"
    """
    out: list[str] = []
    i, quote, prev = 0, "", ""
    while i < len(text):
        c = text[i]
        if quote == "$'" and c == "\\":
            out.append(text[i : i + 2])
            i, prev = i + 2, ""
            continue
        if quote in ("'", "$'"):
            quote = "" if c == "'" else quote
        elif c == "\\":
            if text[i + 1 : i + 2] != "\n":
                out.append(text[i : i + 2])
                prev = "\\"  # `\ #`: an escaped space starts no word, so no comment
            i += 2
            continue
        elif quote == '"':
            quote = "" if c == '"' else quote
        elif c == '"':
            quote = '"'
        elif c == "'":
            quote = "$'" if prev == "$" else "'"
        elif c == "#" and prev in " \t\n;&|()":  # "" too: the start of the text
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            out.append(text[i:end])
            i, prev = end, "#"
            continue
        out.append(c)
        i, prev = i + 1, c
    return "".join(out)


#: In a ``$(...)`` span of a here-document body read by a plain parenthesis count, what
#: that count cannot follow: a comment, a line break, a nested here-document (#357).
_BODY_SPAN_UNREADABLE = re.compile(r"(?:^|[\s;&|()<>])#|\n|<<")


def _check_level(command: str, *, depth: int) -> str:
    command, bodies = _strip_heredocs(command)
    for body in bodies:  # an unquoted here-document expands $(...) and backticks
        spans = _substitutions(body)
        if any(_BODY_SPAN_UNREADABLE.search(span) for span in spans):
            return (
                "a $(...) in a here-document body that holds a comment, a line break "
                "or another here-document: where it ends cannot be read here"
            )
        for inner in [*spans, *_backtick_bodies(body)]:
            if reason := _check(inner, depth=depth + 1):
                return reason
    # line continuations, comments, then `$'...'`, read as the shell reads them, once
    # the bodies are out; at every level, so text `bash -c` or `eval` reads is joined too
    # `$(` bodies read as bash reads them, before the comment stripper, which knows
    # nothing of the quoting `$(` restarts, can drop their code (#352 review)
    if why := _substitution_unreadable(_joined_lines(command), depth=depth):
        return why
    command, unreadable = _decode_ansi_c(_strip_comments(_joined_lines(command)))
    if unreadable:
        return "ANSI-C quoting ($'...') with escapes that cannot be read"
    token = _LEVEL.set(command)
    try:
        return _check_words(command, depth=depth) or _substitution_unreadable(
            command, depth=depth
        )
    finally:
        _LEVEL.reset(token)


def _check_words(command: str, *, depth: int) -> str:
    try:
        tokens = _tokens(command)
    except ValueError:
        return "unparseable"
    for token in tokens:
        for body in _substitutions(token):
            if reason := _check(body, depth=depth + 1):
                return reason
    # Backticks are read from the raw text too: unquoted, shlex splits one at its spaces.
    for body in _backtick_bodies(command):
        if reason := _check(body, depth=depth + 1):
            return reason
    commands, reason = _simple_commands(tokens)
    if reason:
        return reason
    here, moved = _HERE.get(), ""  # where `cd` went, and why git must not run there
    for words in commands:
        if moved and _runs_git(words):
            return moved
        token = _HERE.set(here)
        try:
            if reason := _command_effect(words, depth=depth):
                return reason
            if reason := _carried_directory_effect(words, here):
                return reason
        finally:
            _HERE.reset(token)
        if (target := _directory_target(words)) is not None:
            here = _moved(here, target[1])
            reason = _repo_place_effect(here)
            moved = f"{target[0]} into {here}, {reason} (git there runs its config)"
            moved = moved if reason else ""
    return ""


_LITERAL_ANGLES = {">": "\ue000", "<": "\ue001"}
# `find \( -name a -o -name b \)`: a backslashed parenthesis is a word, not a subshell (#290)
_LITERAL_ANGLES |= {"(": "\ue002", ")": "\ue003"}


def _unescaped_redirects(command: str) -> str:
    r"""*command* with an unquoted ``\>`` or ``\<`` (a literal character, as in
    ``[ 3 \> 2 ]``) turned into a private character, so it is not read as a redirect.

    >>> _unescaped_redirects(r"[ 3 \> 2 ] && echo '\>' x > y") == "[ 3 \ue000 2 ] && echo '\\>' x > y"
    True
    """
    out, in_single, in_double, i = [], False, False, 0
    while i < len(command):
        char = command[i]
        if char == "\\" and not in_single and i + 1 < len(command):
            nxt = command[i + 1]
            if not in_double and nxt in _LITERAL_ANGLES:
                out.append(_LITERAL_ANGLES[nxt])
            else:
                out.extend((char, nxt))
            i += 2
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        out.append(char)
        i += 1
    return "".join(out)


def _tokens(command: str) -> list[str]:
    """Shell words, with each run of unquoted operator characters as its own token.

    >>> _tokens("a 'b > c' 2>&1 | d\\ne")
    ['a', 'b > c', '2', '>&', '1', '|', 'd', '\\n', 'e']
    """
    command = _substitution_parens(_unescaped_redirects(command))
    lexer = shlex.shlex(command, posix=True, punctuation_chars=OPERATOR_CHARS)
    lexer.whitespace = " \t\r"  # a newline separates commands: it is an operator
    lexer.whitespace_split = True
    lexer.commenters = ""  # a `#` word is harmless; eating a line would hide one
    return list(lexer)


def _is_operator(token: str) -> bool:
    # A quoted word made only of operator characters (`'>'`) looks the same after
    # shlex; reading it as an operator can only over-refuse.
    return bool(token) and all(char in OPERATOR_CHARS for char in token)


def _simple_commands(tokens: Sequence[str]) -> tuple[list[list[str]], str]:
    """Split *tokens* at operators, dropping redirects: ``(commands, refusal)``.

    An output redirect is refused unless it goes to ``/dev/null`` or another fd.
    """
    found = _Commands()
    stream = iter(tokens)
    for token in stream:
        current = found.current
        if not _is_operator(token):
            current.append(token)
            continue
        if found.in_arithmetic():  # `<`, `>` there compare
            found.operator(token)
            continue
        is_output = ">" in token and ">(" not in token
        is_input = "<" in token and "<(" not in token
        if not (is_output or is_input):  # | ; && || & newline ( ) <( >(
            found.operator(token)
            continue
        target = next(stream, "")
        if current and current[-1].isdigit():
            current.pop()  # the fd in `2>x` is not an argument
        fd_dup = token.endswith("&") and (target.isdigit() or target == "-")
        if is_output and target != "/dev/null" and not fd_dup:
            return [], f"redirect into {target or 'nothing'}"
    if found.unreadable:
        return [], _ARITH_UNREADABLE
    return found.result(), ""


def _close_of(text: str, start: int) -> int:
    """The index of the ``)`` matching the ``(`` at *start*, or ``len(text)``."""
    depth = 0
    for end in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[end], 0)
        if depth == 0:
            return end
    return len(text)


#: What arithmetic never holds and a command may: quotes, escapes, a separator.
_NOT_ARITHMETIC = re.compile(r"""['"\\`;\n]""")


def _arithmetic_at(text: str, start: int) -> bool:
    """Is the ``$(`` at *start* arithmetic, ``$((...))``? Bash's rule: only when its
    inner ``(`` closes right before its outer one (``$((cmd) )`` is a substitution of a
    subshell). Parentheses inside quotes or after a backslash would miscount, and
    arithmetic holds neither, nor a ``;``: a span with any of them is read as a
    substitution, where its words are judged (#352 review).

    >>> _arithmetic_at("$(( (1+2)*3 ))", 0), _arithmetic_at("$((touch m) )", 0)
    (True, False)
    >>> _arithmetic_at("$((touch m; echo '(' ) )", 0), _arithmetic_at("$((1 > 0))", 0)
    (False, True)
    """
    if not text.startswith("$((", start):
        return False
    outer = _close_of(text, start + 1)
    inner = _close_of(text, start + 2)
    return inner + 1 == outer and not _NOT_ARITHMETIC.search(text[start:outer])


def _substitution_parens(command: str) -> str:
    """*command* with each ``$((`` that is not arithmetic (:func:`_arithmetic_at`)
    written ``$( (``, as bash reads it; ``$((`` inside single quotes is text.

    >>> _substitution_parens("echo $((true; touch m) ) $((1+2)) '$((x) )'")
    "echo $( (true; touch m) ) $((1+2)) '$((x) )'"
    """
    out, i, quote = [], 0, ""
    while i < len(command):
        char = command[i]
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "\\":
            out.append(command[i : i + 2])
            i += 2
            continue
        elif char == "'" and not quote:
            quote = "'"
        elif char == '"':
            quote = "" if quote == '"' else '"'
        elif command.startswith("$((", i) and not _arithmetic_at(command, i):
            out.append("$( (")
            i += 3
            continue
        out.append(char)
        i += 1
    return "".join(out)


def _substitutions(token: str) -> list[str]:
    """The commands inside ``$(...)`` and backticks in one (double-quoted) word.

    >>> _substitutions('state=$(gh pr view 3) and `date`')
    ['date', 'gh pr view 3']
    """
    bodies = token.split("`")[1::2]
    start = token.find("$(")
    while start != -1:
        if _arithmetic_at(token, start):  # not a command; a `$(` inside counts
            start = token.find("$(", start + 3)
            continue
        depth, end = 0, len(token)
        for end in range(start + 1, len(token)):
            depth += {"(": 1, ")": -1}.get(token[end], 0)
            if depth == 0:
                break
        bodies.append(token[start + 2 : end])
        start = token.find("$(", end)
    return bodies


def _backtick_bodies(command: str) -> list[str]:
    r"""The commands between backticks in raw *command* text; single quotes hide them.

    >>> _backtick_bodies("echo `rm -rf x` and '`not this`' \\`escaped\\` `a`")
    ['rm -rf x', 'a']
    """
    bodies, current = [], []
    in_single = in_double = in_tick = escaped = False
    for char in command:
        if escaped:
            escaped = False
            if in_tick:
                current.append(char)
            continue
        if char == "\\" and not in_single:
            escaped = True
        elif char == "'" and not (in_tick or in_double):
            in_single = not in_single
        elif char == '"' and not (in_tick or in_single):
            in_double = not in_double
        elif char == "`" and not in_single:
            if in_tick:
                bodies.append("".join(current))
                current = []
            in_tick = not in_tick
        elif in_tick:
            current.append(char)
    return bodies


def _command_effect(words: Sequence[str], *, depth: int) -> str:
    """Why one simple command (a list of words) is refused, or ``""``.

    A program named with capitals is judged under its own name and lowercased (#286): on a
    case-insensitive file system (a Mac's default) ``Rm`` runs ``rm``.
    """
    stripped = _strip_prefix(words)
    if stripped and not stripped[0].isascii():
        # APFS folds `ſ` to `s`: `ſed -i` runs sed, `/bin/ſh` runs sh (#295)
        return f"{stripped[0]}: a program name that is not ASCII (a file system may fold it)"
    name = os.path.basename(stripped[0]) if stripped else ""
    others = {name.lower()} - {name}
    if name.lower()[:1] == "g" and name.lower()[1:] in GNU_PREFIXED:
        others.add(name.lower()[1:])  # `gsed -i` is `sed -i` (#289)
    unknown = ""
    for other in sorted(others):
        alias = [*words[: len(words) - len(stripped)], other, *stripped[1:]]
        if reason := _judge_command(alias, depth=depth):
            if not _names_only_unknown(reason, other):
                return reason
            unknown = unknown or reason  # a rule may still refuse the name as written
    return _judge_command(words, depth=depth) or unknown


def _judge_command(words: Sequence[str], *, depth: int) -> str:
    for assignment in words[: len(words) - len(_strip_prefix(words))]:
        if RUNS_PROGRAM_ENV.match(_bare_assignment(assignment)):
            return f"environment {assignment.partition('=')[0]} runs a program"
    prefix = words[: len(words) - len(_strip_prefix(words))]
    words = _strip_prefix(words)
    if not words:
        return ""
    if os.path.basename(words[0]) in PLUGIN_LOADERS:
        return f"{os.path.basename(words[0])} loads plugin code on every command"
    if os.path.basename(words[0]) in NO_ENV_PREFIX and any(
        "=" in word and not word.startswith("-") for word in prefix
    ):
        return f"{os.path.basename(words[0])} with an environment prefix"
    if computed := _computed(words[0], program=True):
        return computed
    if _BUILT_WORD.search(words[0]) and not re.search(r"[\s;()'\"]", words[0]):
        return f"{words[0]}: a command word the shell builds (a brace expansion)"
    for marker in DEPLOY_MARKERS:
        if any(marker in word for word in words):
            return f"deploy ({marker})"
    name, args = os.path.basename(words[0]), list(words[1:])
    if printed := _prints_a_secret(name, args):
        return f"{name} {printed} prints a secret into the check's output (#320)"
    if words[0] == XARGS_INPUT:
        return "xargs hands its input over as the command"
    if name == "env" and any(o == "-P" for o, _ in _env_options(args)[0]):
        return "env -P (a search path for the command: a planted one runs)"
    if name == "env":
        for word in args:
            if (
                "=" in word
                and not word.startswith("-")
                and RUNS_PROGRAM_ENV.match(word)
            ):
                return f"env {word.partition('=')[0]} runs a program"
    if name == "set" and any(
        (a.startswith("-") and not a.startswith("--") and "a" in a) or a == "allexport"
        for a in args
    ):
        return "set -a exports every variable assigned after it"
    if name in ENV_SETTERS:
        for word in args:
            if word.startswith("-"):
                if name in ("declare", "typeset") and "n" in word.lstrip("-"):
                    return f"{name} -n (a name reference)"
                continue
            if not _SETTER_ARG.match(word):
                return f"{name} with a name or value computed at run time"
            if RUNS_PROGRAM_ENV.match(word if "=" in word else word + "="):
                return f"{name} {word.partition('=')[0]} runs a program"
        return ""
    if name in NAME_SETTERS and (var := _sets_dangerous(name, args)):
        if var.startswith("a "):
            return f"{name} with {var}"
        verb = "clears" if name in ("unset", "wait") else "sets"
        return f"{name} {verb} {var}, which runs a program"
    if name in AWKS:
        return _awk_effect(args)
    if name in ("find", "gfind", "bfs"):
        return _find_effect(args)
    if name == "fd" and _output_option(
        "fd", args, options=frozenset({"-x", "-X", "--exec", "--exec-batch"})
    ):  # grouped (`-Hx`) and `--exec=` too
        return "fd runs a command for each match"
    if name.startswith("-") and re.search(r"\b(?:find|bfs)\b", _JUDGED.get()):
        return f"{name} as a command word (a split find primary or option)"
    if name == "tmux" or name in CARRIER_READS:
        return _carrier_effect(name, args)
    if name in TMUX_ONLY:
        return f"{name} (a tmux command that runs or changes something)"
    if name in ZSH_BUILTINS:
        return f"{name} (a zsh builtin that loads code or changes the shell)"
    if name == "su":
        script = _su_script(args)
        if script is None:
            return "su opens a shell as another user"
        token = _ISOLATION_LOST.set("su")
        try:
            return _reparsed(script, [script], depth=depth)
        finally:
            _ISOLATION_LOST.reset(token)
    if name == "watch":
        rest = _watch_command(args)
        if rest is None:
            return "watch with an option this guard does not know"
        if rest:
            return _reparsed(rest, args, depth=depth)  # watch runs it with sh -c
        return ""
    if name in ("strace", "ltrace") and _output_option(
        name, args, options=frozenset({"-o", "--output"})
    ):
        return f"{name} -o (writes a file)"
    if name in WRAPPERS:
        lost = _ISOLATION_LOST.get() or _resets_environment(name, args)
        token = _ISOLATION_LOST.set(lost)
        try:
            return _wrapper_effect(name, args, depth=depth)
        finally:
            _ISOLATION_LOST.reset(token)
    if name in SHELLS:
        script = _shell_script(args)
        if script and name in OTHER_LANGUAGE_SHELLS:
            # `repeat 1 cmd`, `- cmd`, glob qualifiers `*(e:...:)`: not the language read
            # here (#289)
            return f"{name} -c (its language is not the one this guard reads)"
        if script:
            return _computed(script) or _reparsed(script, [script], depth=depth)
        if _shell_reads_only(args) or _shell_runs_a_file(args):
            return ""
        return f"{name} runs code that cannot be read (no -c, no script file)"
    if name in SOURCERS:
        return f"{name} runs code that cannot be read"
    if reason := _rebinds_a_name(name, args):
        return reason
    unversioned = _unversioned(name)
    if unversioned in inline_code.PYTHONS and (why := _skips_isolation(words[0], args)):
        return f"{name} {why}"
    if unversioned in INTERPRETERS and _interpreter_reads_stdin(
        args, python=unversioned in inline_code.PYTHONS
    ):
        return f"{name} runs code from its input"

    if unversioned in INTERPRETERS and (module := _module_run(args)):
        if module[0].startswith("python -m "):
            if unversioned in ("python", "python3", "pypy", "ipython"):
                return f"{module[0]} (a module not known to only read, #289)"
        else:
            return _command_effect(module, depth=depth)  # `python -m pip install x`
    if name == "deno" and any(
        a == "-" or a.startswith(("npm:", "jsr:", "http:", "https:")) for a in args
    ):
        return "deno runs code from its input or a fetched package"
    if name == "R" and "CMD" in args:
        return "R CMD (builds, installs or checks a package)"
    if reason := _inline_code_effect(name, unversioned, args):
        return reason  # `python -c CODE`, `node -e CODE`... (#281)
    if (unversioned in INTERPRETERS or unversioned == "pypy") and (
        script := _script_at(args)
    ) is not None:
        if os.path.basename(args[script]) == "manage.py":  # `python -u manage.py flush`
            name, args = "manage.py", args[script + 1 :]
    if name == "django-admin":
        name = "manage.py"
    if name in runners.RUNNERS:  # pyenv, conda, pixi, direnv... (#283)
        judged = runners.judge(name, args)
        if isinstance(judged, list):
            if not judged:
                return ""
            # `pyenv exec`, `conda run`... put their own folders first on PATH, so a
            # python they run does not reach the isolation scripts (#320)
            token = _ISOLATION_LOST.set(_ISOLATION_LOST.get() or name)
            try:
                return _command_effect(judged, depth=depth)
            finally:
                _ISOLATION_LOST.reset(token)
        return judged
    if unversioned in PACKAGE_RUNNERS:
        return f"{name} (fetches and runs a package)"
    if name in PACKAGE_READS or unversioned in PACKAGE_READS:
        return _package_effect(name if name in PACKAGE_READS else unversioned, args)
    if name in CLOUD_PATH_OPTIONS:
        return _cloud_path_effect(name, args)
    if name == "ssh":
        host_at = _operand_index(args, 0, SSH_OPTIONS_WITH_VALUE)
        if any(
            word in ("-o", "-F") or word.startswith("-o") for word in args[:host_at]
        ) and any(
            marker in " ".join(args[:host_at]).lower() for marker in SSH_RUNS_PROGRAM
        ):
            return "ssh option that runs a local program"
        rest = list(args[host_at + 1 :])
        # OpenSSH reads options after the host too, then an optional `--`.
        start = _operand_index(rest, 0, SSH_OPTIONS_WITH_VALUE)
        remote = rest[start:]
        if remote[:1] == ["--"]:
            remote = remote[1:]
        text = " ".join(remote)
        return _computed(text) or _reparsed(text, remote, depth=depth)
    if name in ("for", "select") and "do" in args[1:]:
        # `for x do curl ...` (no `;`): what follows `do` is a command (#330 review)
        if reason := _command_effect(args[args.index("do", 1) + 1 :], depth=depth):
            return reason
    if name in ("for", "select") and args and RUNS_PROGRAM_ENV.match(args[0] + "="):
        # `for PATH in .; do git status; done`: the loop assigns it (#289 review)
        return f"{name} {args[0]} (the loop assigns a variable that runs a program)"
    if name in SHELL_BUILTINS and name not in BUILTIN_READS | BUILTIN_JUDGED:
        return f"{name} (a shell builtin not known to only read)"
    if name == "trap":
        return _trap_effect(args, depth=depth)
    if name == "jobs" and any(a.startswith("-") and "x" in a for a in args):
        return "jobs -x (runs a command)"
    if name == "shopt":
        return _shopt_effect(args)
    if name == "eval":
        if any("$" in a or "`" in a for a in args):
            return "eval of a command computed at run time"
        # the folder an eval'd `cd` moves to is not followed to the commands after it
        if any(_directory_target(w) for w in _eval_commands(args)):
            return "eval of a folder change (the folder is not followed after it)"
        return _reparsed(" ".join(args), args, depth=depth)
    if name in MUTATORS:
        return name
    for word in args:
        if word in SUBCOMMAND_WRITES.get(name, ()):
            return f"{name} {word}"
    if name == "sed" and (reason := _sed_effect(args)):
        return reason
    if name == "perl" and any(a.startswith("-") and "i" in a.lstrip("-") for a in args):
        return "perl -i"
    if writes := _output_option(name, args):
        return f"{name} {writes} (writes a file)"
    if (
        name == "date"
        and "-j" not in args
        and any(not a.startswith(("-", "+")) for a in _operands(args, "dfrvtIz"))
    ):
        return "date with a time operand (sets the clock)"
    if name in ACTING_OPTIONS:
        options, does = ACTING_OPTIONS[name]
        if acts := _output_option(name, args, options=options):
            return f"{name} {acts} ({does})"
    if name in OUT_OPERAND and len(_operands(args, OUT_OPERAND[name])) > 1:
        return f"{name} IN OUT (writes a file)"
    if name in ("tar", "bsdtar", "gtar") and not _tar_lists(args):
        return f"{name} (writes, extracts, or an option that may run a program)"
    if name in COMPRESSORS and not _compressor_reads(args):
        return f"{name} (writes or replaces a file)"
    if name in LISTING_LETTERS and not _lists_only(args, LISTING_LETTERS[name]):
        return f"{name} (extracts files)"
    if name == "gh":
        return _gh_effect(args)
    if name == "git":
        return _git_effect(args)
    if name == "curl":
        return _curl_effect(args)
    return _unknown_effect(words[0], args)


def _unknown_effect(word: str, args: Sequence[str]) -> str:
    """What a program that reached the end of :func:`_judge_command` unrefused counts as:
    a read, unless the allowlist mode is on and neither a rule here nor
    :mod:`openloops.read_allowlist` names it (#289). A relative path (``./x.sh``,
    ``scripts/x``, ``.venv/bin/pytest``) is the project's own code, accepted as
    ``bash x.sh`` and ``python x.py`` are. A function the command defines is not: its
    name is judged as the program it may also be (a carrier like ``ssh h '...'`` or
    ``sh -c`` runs the program, not the function; #352 review)."""
    if _UNKNOWN.get() != "allowlist":
        return ""
    if _project_code(word):
        return ""
    name = os.path.basename(word).replace("\\", "")  # `ff\mpeg` runs ffmpeg
    if _UNREADABLE_WORD.search(word) and (
        _SHELL_SYNTAX.search(word) or re.search(r"\s", os.path.basename(word))
    ):
        # a "command" holding spaces or shell syntax: this module's reading of a quoted
        # `$(...)` lost its place (`echo "$(echo "a)b"; touch p)"`, #352 review)
        return _unreadable_reason(word)
    if not _PROGRAM_NAME.match(name) or _NUMBER.match(name):
        # `-R`, `..`, `]*`: not a program's name, a word this module's reading of the
        # line took for a command (after a substitution, in a case pattern)
        return ""
    if _known_program(name, args):
        return ""
    if _defined_here(word):
        return ""  # a function this line defines and calls: its body is judged too
    return f"{name} is not known to only read (#289)"


def _defined_here(word: str) -> bool:
    """Is *word* a function the command defines, called where the shell would call the
    function? Only a bare name no program on PATH has, defined outside quotes and
    comments, and called at the line's own level: a carrier (``ssh h '...'``,
    ``sh -c``) and an environment-resetting wrapper (``sudo``) run a program, never the
    function (#352 review)."""
    judged = _JUDGED.get()
    if "/" in word or not _AT_TOP.get():
        return False
    if _ISOLATION_LOST.get():
        return False
    defined = {
        a or b for a, b in _FUNCTION_DEF.findall(_without_quotes_or_comments(judged))
    }
    return word in defined and not shutil.which(word)


def _without_quotes_or_comments(text: str) -> str:
    """*text* with quoted strings and ``#`` comments blanked: a function defined there
    defines nothing.

    >>> _without_quotes_or_comments("echo 'f() {'; g() { :; };# h()")
    'echo ; g() { :; };'
    """
    text = re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "", text)
    return re.sub(r"(^|[\s;&|()])#[^\n]*", r"\1", text)


def _project_code(word: str) -> bool:
    """Is *word* a relative path to the project's own code (``./x.sh``, ``scripts/x``)?
    A tool installed into the project (``.venv/bin/ruff``, ``node_modules/.bin/x``) is
    not: it is judged by its name (#298 review)."""
    if "/" not in word or word.startswith(("/", "~", "$")):
        return False
    folder = os.path.dirname(word)
    return not (folder in ("bin", ".bin") or folder.endswith(("/bin", "/.bin")))


def _known_program(name: str, args: Sequence[str]) -> bool:
    """Does a rule here judge *name*, or :mod:`openloops.read_allowlist` know it with
    *args* (under its name as written, lowercased, unversioned or without a ``g``)?"""
    names = {name, name.lower(), _unversioned(name)}
    if name.lower()[:1] == "g" and name.lower()[1:] in GNU_PREFIXED:
        names.add(name.lower()[1:])
    return bool(names & _judged_by_rule()) or any(
        reads_by_allowlist(n, args) for n in names
    )


#: A brace expansion in a command word: the shell makes the program's name and its
#: arguments (`{rm,-rf,x}`). A glob there matches only files in the folder.
_BUILT_WORD = re.compile(r"\{[^}$]*,[^}$]*\}")
#: A word that can name a program (`7z`, `2to3`, `ffmpeg@7` included); others (`-R`,
#: `..`, a case pattern) are words this module's reading of a line took for a command.
#: A word no program is named by: whitespace or shell syntax inside it.
_UNREADABLE_WORD = re.compile(r"[\s;|&()$`<>]")
_SHELL_SYNTAX = re.compile(r"[;|&()$`<>]")  # a space in a folder's name is honest
_PROGRAM_NAME = re.compile(r"^[\w@][\w.+@-]*$")
_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$", re.I)
#: A wrapper's value that is not its command: a number, a duration (`5s`, `.5m`), a hex
#: mask (`0x10`), a CPU list (`0-3,5`).
_WRAPPER_VALUE = re.compile(
    r"^(?:[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?[smhd]?|0x[0-9a-f]+|[\d,-]+)$", re.I
)
#: Wrapper options that take the next word as their value, for finding the command.
WRAPPER_VALUE_OPTIONS = {
    **CARRIED_OPTIONS_WITH_VALUE,
    "timeout": frozenset({"-s", "--signal", "-k", "--kill-after"}),
    "gtimeout": frozenset({"-s", "--signal", "-k", "--kill-after"}),
    "taskset": frozenset({"-c", "--cpu-list", "-p", "--pid"}),
    "strace": frozenset({"-o", "-e", "-p", "-s", "-u", "-a", "-b", "-E", "-I", "-P"}),
    "ltrace": frozenset({"-o", "-e", "-p", "-s", "-u", "-a", "-n", "-x", "-L"}),
    "xargs": frozenset({"-a", "-d", "-E", "-e", "-I", "-i", "-L", "-l", "-n", "-P"})
    | frozenset({"-s", "--arg-file", "--delimiter", "--max-args", "--max-procs"}),
    "gxargs": frozenset({"-a", "-d", "-E", "-e", "-I", "-i", "-L", "-l", "-n", "-P"}),
    "sandbox-exec": frozenset({"-f", "-p", "-n", "-D"}),
    "exec": frozenset({"-a"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "gnice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "-n", "-p", "-P", "-u"}),
    "runuser": frozenset({"-u", "-g", "-G", "--user", "--group"}),
    "systemd-run": frozenset({"-u", "--unit", "-p", "--property", "-M", "--machine"}),
}
#: Wrappers whose first operands come before the command (`chroot ROOT cmd`).
WRAPPER_LEADING_OPERANDS = {"chroot": 1, "gchroot": 1, "sg": 1, "chrt": 1}


def _wrapped_at(
    args: Sequence[str], *, values: frozenset[str] = frozenset(), leading: int = 0
) -> int | None:
    """Where a wrapper's command is, for the allowlist mode: its first word that is not
    an option, the value of one of *values*, a number or duration (``timeout 60``,
    ``nice -n 5``) or an assignment.

    >>> _wrapped_at(['-k', '5', '60', 'ffmpeg', '-i', 'x']), _wrapped_at(['-n1'])
    (3, None)
    >>> _wrapped_at(['-u', 'KEY', 'ls'], values=frozenset({'-u'}))
    2
    """
    for i, word in enumerate(args):
        if word.startswith("-") or _WRAPPER_VALUE.match(word) or "=" in word:
            continue
        if word == XARGS_INPUT or (i and args[i - 1] in values):
            continue
        if leading:
            leading -= 1
            continue
        return i
    return None


def _unreadable_reason(word: str) -> str:
    return f"a command word that could not be read ({word[:40]!r})"


def _names_only_unknown(reason: str, word: str) -> bool:
    """Is *reason* only that *word* itself is an unknown program, or no program's name
    at all (not a refusal found in what follows it)?"""
    return reason.lower() in (
        f"{os.path.basename(word)} is not known to only read (#289)".lower(),
        _unreadable_reason(word).lower(),
    )


@functools.lru_cache(maxsize=1)
def _judged_by_rule() -> frozenset[str]:
    """The programs a rule of this module judges by their arguments (so one that reached
    the end unrefused was read by a rule, not by the open world)."""
    return frozenset(
        {"gh", "git", "curl", "sed", "perl", "date", "ssh", "fd", "tmux", "su", "watch"}
        | {"tar", "bsdtar", "gtar", "find", "gfind", "bfs", "manage.py", "django-admin"}
        | AWKS
        | WRAPPERS
        | SHELLS
        | INTERPRETERS
        | READERS
        | HEREDOC_DATA_READERS
        | ENV_SETTERS
        | NAME_SETTERS
        | BUILTIN_READS
        | BUILTIN_JUDGED
        | DIRECTORY_CHANGERS
        | COMPRESSORS
        | (set(OUTPUT_OPTIONS) - {"openssl"})  # many subcommands, only -out judged
        | set(ACTING_OPTIONS)
        | set(OUT_OPERAND)
        | set(LISTING_LETTERS)
        | set(CARRIER_READS)
        | set(PACKAGE_READS)
        | set(CLOUD_PATH_OPTIONS)
        | set(runners.RUNNERS)
    )


#: Builtins that set a variable by name without an assignment word (``read PATH``).
#: ``unset`` and ``wait -p`` clear one: with ``PATH`` unset bash looks for a program in
#: the current folder, so a planted ``./git`` runs (#297).
NAME_SETTERS = frozenset(
    {"printf", "read", "mapfile", "readarray", "getopts", "let", "unset", "wait"}
)


def _bare_assignment(word: str) -> str:
    """``PATH[0]=x`` as ``PATH=x``."""
    return re.sub(r"^([A-Za-z_]\w*)\[[^\]]*\]", r"\1", word)


def _bare(name: str) -> str:
    """A variable name without a subscript (``PATH[0]`` is ``PATH``)."""
    return re.sub(r"\[[^\]]*\](?=\+?=|$)", "", name)


def _sets_dangerous(name: str, args: Sequence[str]) -> str:
    """Why a name-setting builtin would set a variable that runs a program, or ``""``.

    Gives the variable, or the reason when the name is computed at run time or the
    builtin runs a callback.

    >>> _sets_dangerous("printf", ["-v", "PATH", "%s", "/tmp/x"])
    'PATH'
    >>> _sets_dangerous("printf", ["-vPATH[0]", "%s", "x"]), _sets_dangerous("let", ["PATH=1"])
    ('PATH', 'PATH')
    >>> _sets_dangerous("read", ["-r", "line"]), _sets_dangerous("read", ["$x"])
    ('', 'a computed name')
    >>> _sets_dangerous("mapfile", ["-C", "touch x", "-c", "1", "a"])
    'a callback (-C)'
    >>> _sets_dangerous("unset", ["-v", "PATH"]), _sets_dangerous("wait", ["-n", "-p", "PATH"])
    ('PATH', 'PATH')
    >>> _sets_dangerous("unset", ["x"]), _sets_dangerous("wait", ["%1"])
    ('', '')
    """
    if name == "wait":
        names = _option_names(args, takes_name="p", takes_value="")  # `-np PATH` (#322)
        computed = False
    elif name == "unset":
        names = [a for a in args if not a.startswith("-")]
        computed = False
    elif name == "printf":
        names = [
            a[2:] if a.startswith("-v") and len(a) > 2 else args[i + 1]
            for i, a in enumerate(args)
            if a.startswith("-v") and (len(a) > 2 or i + 1 < len(args))
        ]
        computed = False
    elif name == "let":
        if any(re.search(r"[{}?*]|\[(?!\d*\])", a) for a in args):
            # `let {PATH,x}=1`, `let PAT?=1`: bash expands the word before let sees it
            return "a name the shell expands (braces, a glob or quotes)"
        names = [
            m.group(1) or m.group(2) for a in args for m in _ARITH_ASSIGN.finditer(a)
        ]
        computed = False
    else:
        if name in ("mapfile", "readarray") and _option_names(
            args, takes_name="C", takes_value="dnOsuc"
        ):  # `-C cb`, clustered as `-tC cb` too
            return "a callback (-C)"
        if name == "read":
            names = _option_names(args, takes_name="a", takes_value="dinNptu")
        elif name == "getopts":  # `getopts -- a PATH`: `--` ends getopts' own options
            names = list((args[1:] if args[:1] == ["--"] else args)[1:2])
        else:  # mapfile / readarray: the array is the one operand
            names = _option_names(args, takes_name="", takes_value="dnOsuCc")
        computed = any("$" in a or "`" in a for a in args)
    if computed or any("$" in v or "`" in v for v in names):
        return "a computed name"
    if any(not _PLAIN_NAME.match(v) for v in names):
        # `unset PATH{,}`, `read {PATH,x}`, `unset PAT?`: bash expands the word first
        return "a name the shell expands (braces, a glob or quotes)"
    return next((_bare(v) for v in names if RUNS_PROGRAM_ENV.match(_bare(v) + "=")), "")


#: A variable name as a builtin receives it unchanged: letters, digits, ``_``, and at most
#: a numeric subscript (``a[0]``); anything else may be brace- or glob-expanded (#322).
#: The words reach the guard with their quotes removed, so a quoted ``unset 'arr[key]'``
#: is refused too: over-refusal, accepted.
_PLAIN_NAME = re.compile(r"[A-Za-z_]\w*(\[\d*\])?\Z")


def _option_names(
    args: Sequence[str], *, takes_name: str, takes_value: str
) -> list[str]:
    """The variable names a builtin is given: the value of a *takes_name* option letter
    (``-p NAME``, clustered as ``-np NAME`` or ``-npNAME``), else its operands, skipping the
    values of *takes_value* letters (``read -p PROMPT -d , x`` names only ``x``).

    >>> _option_names(['-np', 'PATH'], takes_name='p', takes_value='')
    ['PATH']
    >>> _option_names(['-r', '-p', 'Name?', '-d', ',', 'x'], takes_name='a', takes_value='dinNptu')
    ['x']
    >>> _option_names(['-raPATH'], takes_name='a', takes_value='dinNptu')
    ['PATH']
    """
    names: list[str] = []
    operands = not takes_name or takes_name == "a"
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            names += list(args[i:]) if operands else []
            break
        if not arg.startswith("-") or arg == "-":
            if operands:
                names.append(arg)
            continue
        for j, letter in enumerate(arg[1:], start=1):
            if letter in takes_name or letter in takes_value:
                value = arg[j + 1 :]
                if not value and i < len(args):
                    value, i = args[i], i + 1
                if letter in takes_name and value:
                    names.append(value)
                break
    return names


def _strip_prefix(words: Sequence[str]) -> Sequence[str]:
    """Drop leading shell keywords and ``VAR=value`` assignments."""
    i = 0
    while i < len(words) and (words[i] in KEYWORDS or _ASSIGNMENT.match(words[i])):
        i += 1
    return words[i:]


def _xargs_operands(args: Sequence[str]) -> list[str]:
    """``xargs``'s arguments with a replacement option (``-I{}``, ``-I %``, ``-i``, ``-J %``)
    removed and its token replaced, in the command that follows, by :data:`XARGS_INPUT`.

    >>> _xargs_operands(['-I{}', 'sh', '-c', '{}'])
    ['sh', '-c', 'XARGS_INPUT_']
    >>> _xargs_operands(['-n1', 'grep', 'x'])
    ['-n1', 'grep', 'x']
    """
    out, token, skip = [], "", False
    for i, word in enumerate(args):
        if skip:
            skip = False
        elif word in ("-I", "-J"):
            token, skip = (args[i + 1] if i + 1 < len(args) else ""), True
        elif word[:2] in ("-I", "-J") and len(word) > 2:
            token = word[2:]
        elif word in ("-i", "--replace"):
            token = "{}"
        elif word.startswith(("-i", "--replace=")) and len(word) > 2:
            token = word.partition("=")[2] or word[2:]
        else:
            out.append(word)
    if not token:
        return out
    return [w.replace(token, XARGS_INPUT) for w in out]


#: ``env`` options (GNU and BSD) that take a value: a short one takes the rest of its group
#: or the next word, a long one the next word unless given with ``=``.
ENV_LETTERS_WITH_VALUE = frozenset("uCSPLUa")
ENV_LONG_WITH_VALUE = frozenset({"--unset", "--chdir", "--split-string", "--argv0"})
#: GNU env's long options: an abbreviation (``--sp``) is read as the one it starts.
ENV_LONG_OPTIONS = (
    "--ignore-environment",
    "--null",
    "--unset",
    "--chdir",
    "--split-string",
    "--block-signal",
    "--default-signal",
    "--ignore-signal",
    "--list-signal-handling",
    "--debug",
    "--help",
    "--version",
    "--argv0",
)


def _output_option(
    name: str, args: Sequence[str], *, options: frozenset[str] | None = None
) -> str:
    """The :data:`OUTPUT_OPTIONS` option *args* give *name*, or ``""``. A long option is
    matched by any abbreviation of it (``--out``), and ``openssl --out`` as ``-out``; a
    short one anywhere in a group before a letter that takes a value
    (:data:`OUTPUT_VALUE_LETTERS`).

    >>> _output_option('sort', ['-r', '-oout', 'in']), _output_option('sort', ['-to', 'in'])
    ('-o', '')
    >>> _output_option('sort', ['--outp=f']), _output_option('openssl', ['rand', '--out', 'f'])
    ('--output', '-out')
    """
    if options is None:
        options = OUTPUT_OPTIONS.get(name, frozenset())
    value_letters = OUTPUT_VALUE_LETTERS.get(name, "")
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--":
            break  # operands follow
        if arg in options:
            return arg
        if len(arg) == 2 and arg[0] == "-" and arg[1] in value_letters:
            skip = True  # `rg -e --pre`: the option's value
            continue
        word = arg.split("=", 1)[0]
        if name == "openssl" and word.startswith("--"):
            word = word[1:]  # openssl takes `--opt` for `-opt`
        if word in options:
            return word
        if word.startswith("--") and len(word) > 2:
            if hits := sorted(o for o in options if o.startswith(word)):
                return hits[0]
            continue
        if word.startswith("-") and len(word) > 1 and name != "openssl":
            for letter in arg[1:]:
                if "-" + letter in options:
                    return "-" + letter
                if letter in value_letters:
                    break
    return ""


def _operands(args: Sequence[str], value_letters: str) -> list[str]:
    """The operands of a command, ``-`` (standard input) included, skipping the values of
    its short options that take one.

    >>> _operands(['-c', '-f', '1', 'in', '-'], 'fsw')
    ['in', '-']
    """
    out, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg == "-" or not arg.startswith("-"):
            out.append(arg)
        elif not arg.startswith("--") and arg[-1] in value_letters:
            skip = True
    return out


def _tar_lists(args: Sequence[str]) -> bool:
    """Whether a ``tar`` command only lists an archive, with no option outside
    :data:`TAR_LIST_LETTERS` / :data:`TAR_LIST_LONG` and no remote archive (``host:f``).

    >>> _tar_lists(['-tzf', 'a.tgz']), _tar_lists(['xf', 'a.tar']), _tar_lists(['--list', '-f', 'a'])
    (True, False, True)
    >>> _tar_lists(['-tf', 'a.tar', '--use-compress-program=x']), _tar_lists(['-tf', 'h:a'])
    (False, False)
    """
    listing = False
    for k, arg in enumerate(args):
        if ":" in arg:
            return False  # `-f host:file` reaches the host through rsh
        if arg.startswith("--"):
            if arg.split("=", 1)[0] not in TAR_LIST_LONG:
                return False
            listing = listing or arg == "--list"
        elif arg.startswith("-") or k == 0:  # the first word may be a bare mode group
            letters = arg.lstrip("-")
            if not set(letters) <= TAR_LIST_LETTERS:
                return False
            listing = listing or "t" in letters
    return listing


def _compressor_reads(args: Sequence[str]) -> bool:
    """Whether a compressor only lists, tests or writes to its output (and names no
    output file).

    >>> _compressor_reads(['-dc', 'f.gz']), _compressor_reads(['-l', 'f.gz']), _compressor_reads(['f'])
    (True, True, False)
    >>> _compressor_reads(['-c', '-o', 'out', 'f'])
    False
    """
    letters = "".join(
        a[1:] for a in args if a.startswith("-") and not a.startswith("--")
    )
    longs = {a.split("=", 1)[0] for a in args if a.startswith("--")}
    if "o" in letters or longs & {
        "--output",
        "--output-dir-flat",
        "--output-dir-mirror",
    }:
        return False
    return bool(set(letters) & set("ltc")) or bool(
        longs & {"--list", "--test", "--stdout", "--to-stdout"}
    )


def _lists_only(args: Sequence[str], letters: str) -> bool:
    """Whether an option group holds one of *letters* (a listing or test run).

    >>> _lists_only(['-l', 'a.zip'], 'lvtpZz'), _lists_only(['a.zip'], 'lvtpZz')
    (True, False)
    """
    return any(
        set(a[1:]) & set(letters)
        for a in args
        if a.startswith("-") and not a.startswith("--")
    )


def _rebinds_a_name(name: str, args: Sequence[str]) -> str:
    """Why a builtin makes a later command name run something else, or ``""`` (#239):
    ``hash -p PROG git`` and ``alias git=PROG`` (a script's aliases expand under
    ``sh``), and ``enable -f LIB`` loads a library into the shell.

    >>> _rebinds_a_name('hash', ['-p', '/usr/bin/touch', 'git']), _rebinds_a_name('hash', ['-r'])
    ('hash -p (a command name runs another program)', '')
    >>> _rebinds_a_name('alias', ['git=touch']), _rebinds_a_name('alias', ['ll'])
    ('alias git (a command name runs another program)', '')
    """
    if name in ("hash", "alias", "enable") and any(
        c in a for a in args for c in "$`*?["
    ):
        return f"{name} with a word computed at run time"
    if name == "hash" and any(a.startswith("-") and "p" in a for a in args):
        return "hash -p (a command name runs another program)"
    if name == "alias" and (defined := [a for a in args if "=" in a]):
        return f"alias {defined[0].partition('=')[0]} (a command name runs another program)"
    if name == "enable" and any(a.startswith("-") and "f" in a for a in args):
        return "enable -f (loads a library into the shell)"
    return ""


def _long_name(word: str, known: Sequence[str]) -> str:
    """The long option *word* names: itself, or the one of *known* it abbreviates, as
    getopt_long reads it (``--sp`` is ``--split-string``); else *word* without its value.

    >>> _long_name('--sp=x', ENV_LONG_OPTIONS), _long_name('--d', ENV_LONG_OPTIONS)
    ('--split-string', '--d')
    """
    name = word.split("=", 1)[0]
    hits = [k for k in known if k.startswith(name)]
    return name if name in known or len(hits) != 1 else hits[0]


def _env_options(args: Sequence[str]) -> tuple[list[tuple[str, str]], int]:
    """env's own options as getopt reads them, ``(option, value)`` each (a long one by its
    full name), and the index of the first word after them (#237).

    >>> _env_options(['-iuSHELL', '--ch', '/x', 'git', 'log'])
    ([('-i', ''), ('-u', 'SHELL'), ('--chdir', '/x')], 3)
    """
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(args):
        word = args[i]
        if word == "--":
            return out, i + 1
        if word == "-" or not word.startswith("-"):
            return out, i  # an assignment or the command
        i += 1
        if word.startswith("--"):
            name = _long_name(word, ENV_LONG_OPTIONS)
            if "=" in word:
                out.append((name, word.partition("=")[2]))
            elif name in ENV_LONG_WITH_VALUE:
                out.append((name, args[i] if i < len(args) else ""))
                i += 1
            else:
                out.append((name, ""))
            continue
        for j, letter in enumerate(word[1:], start=1):
            if letter not in ENV_LETTERS_WITH_VALUE:
                out.append(("-" + letter, ""))
                continue
            if tail := word[j + 1 :]:
                out.append(("-" + letter, tail))
            else:
                out.append(("-" + letter, args[i] if i < len(args) else ""))
                i += 1
            break
    return out, i


def _env_split_command(args: Sequence[str]) -> str:
    """The command ``env -S STRING`` / ``--split-string=STRING`` runs (STRING, then any
    words after env's options), or ``""`` when *args* has no such option.

    >>> _env_split_command(['-S', 'npm install x']), _env_split_command(['-Snpm i', 'y'])
    ('npm install x', 'npm i y')
    >>> _env_split_command(['--split-string=a b']), _env_split_command(['A=1', 'ls'])
    ('a b', '')

    Only env's own options are read (:func:`_env_options`): ``-uSHELL`` is an unset, and
    the carried command's ``-S`` is its own (#237):

    >>> _env_split_command(['-uSHELL', 'touch', 'x']), _env_split_command(['cp', '-S', 'b'])
    ('', '')
    """
    options, end = _env_options(args)
    for at, (option, value) in enumerate(options):
        if option in ("-S", "--split-string"):
            if "\\" in value or at != len(options) - 1:
                # env's own escapes (`\_` splits a word), or options after the split
                # string (`-S '-i' -S 'touch x'`): not readable
                return "\x00"
            return " ".join([value, *map(shlex.quote, args[end:])]).strip()
    return ""


def _operand_index(args: Sequence[str], start: int, with_value: frozenset) -> int:
    """Index of the first non-option word at or after *start*, skipping option values.

    >>> _operand_index(['-R', 'o/r', 'view', '3'], 0, frozenset({'-R'}))
    2
    """
    i = start
    while i < len(args) and args[i].startswith("-") and args[i] != "-":
        i += 2 if args[i] in with_value else 1
    return i


def _options(
    args: Sequence[str], *, short_values: str, long_values: frozenset
) -> Iterator[tuple[str | None, str | None]]:
    """``(option, value)`` for each option, ``(None, word)`` for each operand.

    Short options cluster, getopt-style, so ``-sXGET`` is ``-s`` then ``-X GET``.

    >>> list(_options(['-sXGET', '--data=a', 'u'], short_values='X', long_values=frozenset()))
    [('-s', None), ('-X', 'GET'), ('--data', 'a'), (None, 'u')]
    """
    stream = iter(args)
    for arg in stream:
        if arg == "--":
            yield from ((None, rest) for rest in stream)
        elif arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if eq:
                yield name, value
            else:
                yield name, next(stream, "") if name in long_values else None
        elif arg.startswith("-") and len(arg) > 1:
            for i, letter in enumerate(arg[1:], start=1):
                if letter in short_values:
                    yield f"-{letter}", arg[i + 1 :] or next(stream, "")
                    break
                yield f"-{letter}", None
        else:
            yield None, arg


def _shell_script(args: Sequence[str]) -> str:
    """The ``-c`` command of a shell invocation, or ``""`` if it runs none we can see."""
    stream = iter(args)
    for arg in stream:
        if arg in SHELL_OPTIONS_WITH_VALUE:
            next(stream, None)
        elif arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]:
            script = next(stream, "")
            return next(stream, "") if script == "--" else script
        elif not arg.startswith(("-", "+")):
            return ""  # a script file: not read, like any other program
    return ""


def _shell_reads_only(args: Sequence[str]) -> bool:
    """A shell asked only for its version or help: it runs nothing."""
    return bool(args) and all(a in ("--version", "-h", "--help", "-V") for a in args)


def _shell_runs_a_file(args: Sequence[str]) -> bool:
    """``bash script.sh``: a script file, which is not read, like any other program.
    ``bash`` alone, ``bash -s`` and ``bash -`` read their code from the input."""
    if any(
        a == "-s" or (a.startswith("-") and not a.startswith("--") and "s" in a[1:])
        for a in args
    ):
        return False
    return any(not a.startswith(("-", "+")) for a in args)


def _inline_code_effect(name: str, unversioned: str, args: Sequence[str]) -> str:
    """Why code given on the command line (``python -c``, ``node -e``, ``perl -e``...) is
    refused, or ``""`` (#281). Only ``python -c`` code that only reads passes
    (:func:`~openloops.inline_code.python_reads`), and only when the shell did not expand
    it: a ``$`` in double quotes means the code run is not the code written.

    >>> _inline_code_effect('node', 'node', ['-e', 'x'])
    'node -e runs inline code (put it in a script file and run that)'
    >>> _inline_code_effect('python3', 'python', ['-c', 'print(1)'])
    ''
    """
    if unversioned in inline_code.PYTHONS:
        if reason := inline_code.python_options_effect(args):
            return f"{name} {reason}"
        code = inline_code.python_code(args)
        if code is None:
            return ""
        if _expanded_by_shell(code):
            return f"{name} -c with code the shell expands (single-quote it)"
        if why := inline_code.python_reads(code):
            return (
                f"{name} -c runs code that {why} (put it in a script file and run that)"
            )
        return ""
    if option := inline_code.runs_inline(unversioned, args) or inline_code.runs_inline(
        name, args
    ):
        return (
            f"{name} {option} runs inline code (put it in a script file and run that)"
        )
    return ""


def _interpreter_reads_stdin(args: Sequence[str], *, python: bool = False) -> bool:
    """``python3`` or ``node`` with no script, no ``-c``/``-e``/``-m``: code comes in on
    the input (``curl ... | python3``). ``--version`` and the like run nothing. For python
    only ``-c`` and ``-m`` give the code (``-E`` is perl's inline flag but python's
    ignore-environment: ``curl ... | python3 -E`` runs the input; #289 review).

    >>> _interpreter_reads_stdin(['-E'], python=True), _interpreter_reads_stdin(['-E'])
    (True, False)
    """
    if _shell_reads_only(args):
        return False
    if python:
        inline = inline_code.python_code(args) is not None or bool(_python_m(args))
        at = _script_at(args)  # skips the values of `-X dev`, `-W ignore`
        return not inline and (at is None or args[at] == "-")
    inline = any(
        a in INLINE_CODE_OPTIONS or a.startswith(("-c", "-e", "-m")) for a in args
    )
    if not inline and (at := _script_at(args)) is not None and args[at] == "-":
        return True  # `python3 - ARG <<EOF`: the script `-` is the input (#289)
    # `-r LIB` / `--require LIB` preloads a library: its value is not a script
    values = {i + 1 for i, a in enumerate(args) if a in _PRELOAD_OPTIONS}
    has_script = any(
        not a.startswith("-") for i, a in enumerate(args) if i not in values
    )
    return not inline and not has_script


def _python_m(args: Sequence[str]) -> str:
    """The module of ``python ... -m MODULE`` (``-Im mod`` too), or ``""``.

    >>> _python_m(['-Im', 'json.tool']), _python_m(['-c', 'x']), _python_m(['f.py', '-m', 'x'])
    ('json.tool', '', '')
    """
    skip = False
    for i, arg in enumerate(args):
        if skip:
            skip = False
            continue
        if arg == "--check-hash-based-pycs":
            skip = True
            continue
        if not arg.startswith("-") or arg in ("-", "--") or arg.startswith("--"):
            if arg.startswith("--") and arg != "--":
                continue
            return ""
        for j, letter in enumerate(arg[1:], start=1):
            if letter == "c":
                return ""
            if letter == "m":
                return arg[j + 1 :] or (args[i + 1] if i + 1 < len(args) else "-")
            if letter in "XW":
                skip = not arg[j + 1 :]
                break
    return ""


def _script_at(args: Sequence[str]) -> int | None:
    """Where an interpreter's script operand is, after its options (``-u``, ``-W ignore``,
    ``-X dev``); ``None`` when there is none or ``-c``/``-m`` comes first.

    >>> _script_at(['-u', '-W', 'ignore', 'manage.py', 'flush']), _script_at(['-c', 'x'])
    (3, None)
    """
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            return i + 1 if i + 1 < len(args) else None
        if not arg.startswith("-") or arg == "-":
            return i
        if arg[1:2] in ("c", "m"):
            return None
        i += 2 if arg in ("-W", "-X", "--check-hash-based-pycs") else 1
    return None


#: Standard-library ``python -m`` modules that only read or report (#289); any other
#: standard one may write or serve (``zipfile -e``, ``venv``, ``http.server``,
#: ``compileall``, ``pydoc -w``). A module outside the standard library is a project's own
#: code, accepted as a script is.
PY_MODULE_READS = frozenset(
    "json.tool platform site this tokenize dis ast calendar uuid tabnanny "
    "pyclbr".split()
)
#: ``python -m`` tools that run the project's tests or checks: the project's code, as a
#: script is (by design).
PY_MODULE_TOOLS = frozenset(
    "pytest unittest doctest mypy pyflakes pylint flake8 pyright coverage".split()
)


def _py_module_reads(module: str, rest: Sequence[str]) -> bool:
    """Does ``python -m MODULE REST`` only read? Listed modules; ``json.tool`` with at most
    one operand (a second is its output file); ``zipfile``/``tarfile`` listing or testing;
    ``pickletools`` without ``-o``.

    >>> _py_module_reads('json.tool', ['in.json']), _py_module_reads('json.tool', ['in', 'out'])
    (True, False)
    >>> _py_module_reads('zipfile', ['-l', 'a.zip']), _py_module_reads('zipfile', ['-e', 'a', 'o'])
    (True, False)
    """
    operands = [a for a in rest if not a.startswith("-")]
    if module == "json.tool":
        return len(operands) <= 1
    if module in ("zipfile", "tarfile"):
        return bool(rest) and rest[0] in ("-l", "--list", "-t", "--test")
    if module == "pickletools":
        return not any(a.startswith(("-o", "--output")) for a in rest)
    top = module.split(".", 1)[0]
    return module in PY_MODULE_READS or top in PY_MODULE_TOOLS


def _module_run(args: Sequence[str]) -> list[str]:
    """``python -m MODULE ARGS``: ``[MODULE, *ARGS]`` when MODULE is a package manager
    (``pip``, ``uv``, ``twine``...), whose verbs are then judged; else ``[]``. Flags are
    read as CPython reads them: in a group (``-Im``), ``m`` takes the rest of the group or
    the next word, and ``c`` ends the options (what follows is code).

    >>> _module_run(['-m', 'pip', 'install', 'x']), _module_run(['-m', 'json.tool'])
    (['pip', 'install', 'x'], [])
    >>> _module_run(['-m', 'zipfile', '-e', 'a.zip', 'out'])[0]
    'python -m zipfile'

    >>> _module_run(['-Im', 'pip', 'install']), _module_run(['-Impip.__main__', 'install'])
    (['pip', 'install'], ['pip', 'install'])
    >>> _module_run(['-X', 'importtime', '-W', 'ignore', '-m', 'pip', 'install'])
    ['pip', 'install']
    """
    skip = 0
    for i, arg in enumerate(args):
        if skip:
            skip -= 1  # the value of `-X OPT` / `-W ACTION` given as its own word
            continue
        if arg == "--check-hash-based-pycs":
            skip = 1
            continue
        if not arg.startswith("-") or arg.startswith("--") or arg == "-":
            return []  # a script, or the end of the options
        for j, letter in enumerate(arg[1:], start=1):
            if letter == "c":
                return []  # `-c CODE`: inline code, judged as such elsewhere
            if letter in "XW":  # takes the rest of the group, else the next word
                skip = 0 if arg[j + 1 :] else 1
                break
            if letter == "m":
                module, rest = arg[j + 1 :], args[i + 1 :]
                if not module:
                    if not rest:
                        return []
                    module, rest = rest[0], rest[1:]
                if program := runners.MODULE_PROGRAMS.get(module.split(".", 1)[0]):
                    return [program, *rest]  # `python -m sqlite3 DB SQL` (#282)
                top = _VERSION_SUFFIX.sub("", module.split(".", 1)[0])
                if top in PACKAGE_READS:
                    return [top, *rest]
                raw = module.split(".", 1)[0]
                if _py_module_reads(module, rest) or (
                    raw not in sys.stdlib_module_names
                    and top not in sys.stdlib_module_names
                ):
                    return []  # a project's own package runs its code, as a script does
                return [f"python -m {module}", *rest]  # refused: not known to read
    return []


def _package_effect(name: str, args: Sequence[str]) -> str:
    """A package manager reads only with a verb (and sub-verb) of :data:`PACKAGE_READS`,
    reached through options it knows (:data:`PACKAGE_OPTIONS`).

    >>> _package_effect('npm', ['view', 'p', 'version']), _package_effect('npm', ['i'])
    ('', 'npm i')
    >>> _package_effect('npm', ['audit', 'fix']), _package_effect('yarn', [])
    ('npm audit fix', 'yarn (an install)')
    >>> _package_effect('npm', ['--loglevel', 'info', 'ci'])
    'npm ci'
    >>> _package_effect('npm', ['--timeout', 'view', 'install', 'x'])
    'npm --timeout (an option this guard does not know)'
    """
    for arg in args:
        if arg.split("=", 1)[0] in PACKAGE_WRITE_OPTIONS:
            return f"{name} {arg.split('=', 1)[0]}"
    for arg in args:
        if arg.split("=", 1)[0].lstrip("-") in CLOUD_WRITE_OPTIONS.get(name, ()):
            return f"{name} {arg.split('=', 1)[0]} (writes a file)"
    if name == "go" and args[:1] != ["version"]:
        for arg in args:
            if (
                arg.startswith("-")
                and arg.lstrip("-").split("=", 1)[0] in GO_RUNS_OR_WRITES
            ):
                return f"go {arg.split('=', 1)[0]}"
        if args[:1] == ["env"] and not (
            (named := [a for a in args[1:] if not a.startswith("-")])
            and set(named) <= GO_ENV_SAFE
        ):
            return "go env of a variable that may probe the C compiler"
    if not args:
        return f"{name} (an install)" if name in BARE_INSTALLS else ""
    if set(args) <= PACKAGE_READ_FLAGS:
        return ""
    if name == "brew" and args[0] in BREW_READ_COMMANDS:
        return ""

    def operand(start: int) -> tuple[int, str]:
        """The next operand's index at or after *start*, or a refusal."""
        values, flags = PACKAGE_OPTIONS.get(name, (frozenset(), frozenset()))
        i = start
        while i < len(args) and args[i].startswith("-") and args[i] != "-":
            if args[i] == "--":
                return i + 1, ""
            if "=" in args[i] or args[i] in flags:
                i += 1
            elif args[i] in values:
                i += 2
            elif i + 1 < len(args) and not args[i + 1].startswith("-"):
                return i, f"{name} {args[i]} (an option this guard does not know)"
            else:
                i += 1
        return i, ""

    verb_at, why = operand(0)
    if why:
        return why
    if verb_at >= len(args):  # options only: `npm -g`, `pip --version`, `yarn --cwd x`?
        return f"{name} (an install)" if name in BARE_INSTALLS else ""
    verb = args[verb_at]
    reads = PACKAGE_READS[name]
    wildcard = verb not in reads and "*" in reads
    if verb not in reads and not wildcard:
        return f"{name} {verb}"
    subs = reads["*"] if wildcard else reads[verb]
    if subs is None:
        return ""
    sub_at, why = operand(verb_at + 1)
    if why:
        return why
    if sub_at >= len(args):
        return f"{name} {verb} (no operation)" if wildcard else ""
    if not _sub_reads(args[sub_at], subs):
        return f"{name} {verb} {args[sub_at]}"
    if name == "aws" and args[sub_at] in AWS_OPERATION_WRITES:
        return f"aws {verb} {args[sub_at]} (writes a file or creates something)"
    if name == "aws" and args[sub_at] in AWS_STREAMING_OPERATIONS.get(verb, ()):
        return f"aws {verb} {args[sub_at]} (writes its output to a file)"
    return ""


def _sub_reads(sub: str, subs: frozenset[str]) -> bool:
    """Whether *sub* is one of *subs*, where an entry ending in ``*`` is a prefix.

    >>> _sub_reads('describe-instances', frozenset({'describe-*'})), _sub_reads('rm', frozenset({'ls'}))
    (True, False)
    """
    return sub in subs or any(
        entry.endswith("*") and sub.startswith(entry[:-1]) for entry in subs
    )


def _cloud_path_effect(name: str, args: Sequence[str]) -> str:
    """``gcloud`` / ``az``: a path of groups, a verb, operands. Reads only when a read verb
    (:data:`CLOUD_PATH_READ_VERBS`) is among the first :data:`CLOUD_PATH_MAX_DEPTH`
    operands and nothing before it is a write verb (:data:`CLOUD_PATH_WRITE_VERBS`),
    through options it knows (:data:`CLOUD_PATH_OPTIONS`); an unknown option followed by
    a word is refused, as its value could be read as the verb.

    >>> _cloud_path_effect('gcloud', ['compute', 'instances', 'list', '--format=json'])
    ''
    >>> _cloud_path_effect('gcloud', ['compute', 'instances', 'delete', 'list'])
    'gcloud compute instances delete'
    >>> _cloud_path_effect('az', ['group', 'delete', '-n', 'x'])
    'az group delete'
    >>> _cloud_path_effect('gcloud', ['sql', 'instances', 'failover', 'list'])
    'gcloud sql instances failover (not a command group this guard knows)'
    """
    if set(args) <= PACKAGE_READ_FLAGS:
        return ""
    values, flags = CLOUD_PATH_OPTIONS[name]
    operands: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            break
        if arg.startswith("-") and arg != "-":
            if "=" in arg or arg in flags:
                i += 1
            elif arg in values:
                i += 2
            elif i + 1 < len(args) and not args[i + 1].startswith("-"):
                return f"{name} {arg} (an option this guard does not know)"
            else:
                i += 1
            continue
        operands.append(arg)
        i += 1
    shown = " ".join([name, *operands[:3]])
    for depth, word in enumerate(operands[:CLOUD_PATH_MAX_DEPTH]):
        if word in CLOUD_PATH_WRITE_VERBS or word.startswith(CLOUD_PATH_WRITE_PREFIXES):
            return f"{name} {' '.join(operands[: depth + 1])}"
        if word in CLOUD_PATH_READ_VERBS or word.startswith(CLOUD_PATH_READ_PREFIXES):
            return ""
        if word not in CLOUD_PATH_GROUPS[name]:
            path = " ".join(operands[: depth + 1])
            return f"{name} {path} (not a command group this guard knows)"
    return shown + " (no read verb)"


def _computed(word: str, *, program: bool = False) -> str:
    """The refusal for a command (or script) that is a bare ``$var`` / backtick, or ``""``:
    what it runs is decided at run time, so it cannot be read."""
    # the program's name: the whole word where it is one, else a command's first word
    first = word if program else (word.split() or [""])[0]
    if word.lstrip().startswith(("$", "`")) or "$" in first or "`" in first:
        return "a command computed at run time"  # `rm$X`, `r${X}m`, `rm$(true)`
    return ""


def _wrapper_effect(name: str, args: list[str], *, depth: int) -> str:
    """What a command in :data:`WRAPPERS` does: the command it runs, judged."""
    if name == "command" and _lookup_only(args):
        return ""  # `command -v rm` looks a name up; it runs nothing
    if name == "env" and (split := _env_split_command(args)):
        if split == "\x00":
            return "env -S with escapes or later options that cannot be read"
        if split.startswith("-"):  # `env -S '-i rm x'`: env's own options again
            try:
                words = shlex.split(split)
            except ValueError:
                return "unparseable"
            return _command_effect(["env", *words], depth=depth + 1)
        return _reparsed(split, args, depth=depth)  # `env -S "npm install x"`
    if name == "xargs":
        args = _xargs_operands(args)
    # In the allowlist mode a word tried as the command that is not the wrapped
    # program (`timeout 60 cmd`: the `60`) is not refused for being unknown (#289).
    at = (
        _wrapped_at(
            args,
            values=WRAPPER_VALUE_OPTIONS.get(name, frozenset()),
            leading=WRAPPER_LEADING_OPERANDS.get(name, 0),
        )
        if _UNKNOWN.get() == "allowlist"
        else None
    )
    if at is not None and not _known_program(
        os.path.basename(args[at]), args[at + 1 :]
    ):
        # Its command is unknown or the project's own code: every word tried as
        # the command keeps its refusal (#298 review).
        at = None
    for i, word in enumerate(args):
        if word.startswith("-"):
            continue
        if (reason := _command_effect(args[i:], depth=depth)) and not (
            at is not None and i != at and _names_only_unknown(reason, word)
        ):
            return reason
        if (
            name == "xargs"
            and (
                # Twice: an option of the tool that takes a value (`git -C`) eats one.
                reason := _command_effect(
                    [*args[i:], XARGS_INPUT, XARGS_INPUT], depth=depth
                )
            )
            and not (at is not None and i != at and _names_only_unknown(reason, word))
        ):
            return reason  # the verb, or the program itself, may come from its input
        # A reader ends the scan only as the first word, never as the value of an
        # option (`sudo -u test rm x`: `test` is a user name there).
        if os.path.basename(word) in READERS and not (
            i and args[i - 1].startswith("-")
        ):
            return ""  # what follows are its arguments
    return ""


#: Wrappers that start their command in an environment of their own making (a reset
#: ``PATH``, a login's): a python they run skips the check runner's isolating scripts
#: (:mod:`openloops.isolation`, #320).
ENV_RESETTERS = frozenset(
    {"sudo", "doas", "pkexec", "runuser", "su", "systemd-run", "chroot", "nsenter"}
    | {"unshare", "sg", "firejail", "sandbox-exec", "busybox", "toybox"}
)


#: Reads that print a credential (#320): a check's output is shown and kept, so they are
#: refused. Per program: the words that name the operation (found in order among its
#: operands), and the options of which one must be given for it to print the secret
#: (none: always).
SECRET_PRINTERS: dict[str, tuple[tuple[tuple[str, ...], frozenset[str]], ...]] = {
    "gcloud": (
        (("auth", "print-access-token"), frozenset()),
        (("auth", "print-identity-token"), frozenset()),
        (("application-default", "print-access-token"), frozenset()),
        (("secrets", "versions", "access"), frozenset()),
    ),
    "az": (
        (("keyvault", "secret", "show"), frozenset()),
        (("keyvault", "secret", "download"), frozenset()),
        (("account", "get-access-token"), frozenset()),
    ),
    "aws": (
        (("secretsmanager", "get-secret-value"), frozenset()),
        *(
            (("ssm", verb), frozenset({"--with-decryption"}))
            for verb in ("get-parameter", "get-parameters", "get-parameters-by-path")
        ),
        (("sts", "get-session-token"), frozenset()),
        (("ecr", "get-login-password"), frozenset()),
    ),
    # `secret/x`, `Secret`, `secrets,configmaps` all read as `secret` (see below)
    "kubectl": ((("get", "secret"), frozenset({"-o", "--output", "--template"})),),
    "vault": ((("kv", "get"), frozenset()),),
    "gh": ((("auth", "status"), frozenset({"-t", "--show-token"})),),
}
#: The ``aws configure get`` keys that are credentials.
_AWS_SECRET_KEYS = frozenset({"aws_secret_access_key", "aws_session_token"})


def _prints_a_secret(name: str, args: Sequence[str]) -> str:
    """The operation of *name* that prints a credential (:data:`SECRET_PRINTERS`), or
    ``""``.

    >>> _prints_a_secret('gcloud', ['--project', 'p', 'auth', 'print-access-token'])
    'auth print-access-token'
    >>> _prints_a_secret('kubectl', ['get', 'secret', 'x', '-ojson'])
    'get secret'
    >>> _prints_a_secret('kubectl', ['get', 'secret', 'x']), _prints_a_secret('aws', ['s3', 'ls'])
    ('', '')
    >>> _prints_a_secret('kubectl', ['get', 'Secret/x', '-o', 'yaml'])
    'get secret'
    >>> _prints_a_secret('gh', ['auth', 'status', '-t']), _prints_a_secret('gh', ['auth', 'status'])
    ('auth status', '')
    """
    operands = [word for word in args if not word.startswith("-")]
    if name == "kubectl":  # a resource named in any of its spellings
        operands = [
            "secret"
            if {"secret", "secrets"} & set(re.split(r"[,/]", word.lower()))
            else word
            for word in operands
        ]
    if name == "aws" and any(
        operands[i : i + 2] == ["configure", "get"]
        and operands[i + 2 : i + 3]
        and operands[i + 2].rpartition(".")[2].lower() in _AWS_SECRET_KEYS
        for i in range(len(operands))
    ):
        return "configure get"

    def given(option: str) -> bool:
        return any(
            word.split("=", 1)[0] == option
            or (len(option) == 2 and word.startswith(option))  # `-ojson`
            for word in args
        )

    for words, needs in SECRET_PRINTERS.get(name, ()):
        n = len(words)
        if not any(tuple(operands[i : i + n]) == words for i in range(len(operands))):
            continue
        if needs and not any(given(option) for option in needs):
            continue
        return " ".join(words)
    return ""


def _resets_environment(name: str, args: Sequence[str]) -> str:
    """The wrapper, when the command it runs does not get this shell's ``PATH``:
    ``sudo``, ``env -i``, ``env -u PATH``, ``exec -c``, ``command -p``... (#320)."""
    if name in ENV_RESETTERS:
        return name
    if name in ("env", "genv"):
        options, after = _env_options(args)
        for option, value in options:
            if option in ("-i", "--ignore-environment") or (
                option in ("-u", "--unset") and value == "PATH"
            ):
                return f"{name} {option}"
        if args[after : after + 1] == ["-"]:  # `env -v - python3`: `-` after options
            return f"{name} -"
    if name in ("exec", "command"):
        for word in args:
            if word == "--" or not word.startswith("-"):
                break
            letters = set(word[1:])
            if name == "exec" and letters & {"c", "l"}:
                return f"exec {word}"
            if name == "command" and "p" in letters:
                return f"command {word}"
    return ""


def _python_isolated(args: Sequence[str]) -> bool:
    """Does python get ``-I`` among its options, before its code or script?

    >>> _python_isolated(['-I', '-c', 'x']), _python_isolated(['-uIc', 'x'])
    (True, True)
    >>> _python_isolated(['-c', 'x', '-I']), _python_isolated(['-Wi', '-c', 'x'])
    (False, False)
    """
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--check-hash-based-pycs":
            skip = True
            continue
        if arg in ("-", "--") or not arg.startswith("-") or arg.startswith("--"):
            if arg.startswith("--") and arg != "--":
                continue
            return False
        for j, letter in enumerate(arg[1:], start=1):
            if letter == "I":
                return True
            if letter in "cm":
                return False
            if letter in "WX":
                skip = not arg[j + 1 :]
                break
    return False


def _skips_isolation(word: str, args: Sequence[str]) -> str:
    """Why a python running code from its command line (``-c``, ``-m``) would run it
    without ``-I``, or ``""``: the check runner isolates only a python it finds by name
    on its own ``PATH`` (#320)."""
    if inline_code.python_code(args) is None and not _python_m(args):
        return ""
    if _python_isolated(args):
        return ""
    if "/" in word:
        how = "run by a path"
    elif lost := _ISOLATION_LOST.get():
        how = f"run under {lost}"
    else:
        return ""
    return f"{how} skips the isolation checks get: add -I (#320)"


def _lookup_only(args: Sequence[str]) -> bool:
    """``command -v NAME`` / ``-V``: the flag comes before the operand."""
    for arg in args:
        if arg in ("-v", "-V"):
            return True
        if not arg.startswith("-"):
            return False
    return False


def _trap_effect(args: Sequence[str], *, depth: int) -> str:
    """``trap ACTION SIGNAL...`` runs ACTION later, so ACTION is judged as a command (#243).

    Printing (``-p``, ``-l``), resetting (``-``, one operand, a leading number) and
    ignoring (``''``) read.

    >>> _trap_effect(['touch made', 'EXIT'], depth=0)
    'trap: touch'
    >>> _trap_effect(['-', 'EXIT'], depth=0), _trap_effect(['echo done', 'EXIT'], depth=0)
    ('', '')
    """
    operands = list(args)
    if operands[:1] == ["--"]:
        operands = operands[1:]
    elif operands and operands[0].startswith("-") and operands[0] != "-":
        if all(o.startswith("-") and set(o[1:]) <= set("lpP") for o in operands):
            return ""
        return f"trap {operands[0]} (an option not known to only read)"
    if len(operands) <= 1:
        return ""
    action = operands[0]
    if action in ("-", "") or action.isdigit():
        return ""
    if _expanded_by_shell(action):
        return "trap with an action expanded when it is set (not single-quoted)"
    if any(_directory_target(w) for w in _eval_commands([action])):
        return "trap with a folder change (a DEBUG trap runs it before every command)"
    if reason := _computed(action) or _reparsed(action, [action], depth=depth):
        return f"trap: {reason}"
    return ""


def _expanded_by_shell(word: str) -> bool:
    r"""Did the shell expand a ``$`` or a backtick in *word* (a word of the level being
    read), so that its text is not what was written? Read from the level's quoting
    (:func:`_quoted_words`): single quotes and a backslash protect, double quotes and no
    quotes do not. A word not found, written twice with different quoting, or inside text
    an outer shell expanded (:data:`_EXPANDED_ABOVE`) counts as expanded.

    >>> token = _LEVEL.set("sed -n '$p' f # x")
    >>> _expanded_by_shell('$p'), _expanded_by_shell('p')
    (False, False)
    >>> _LEVEL.reset(token)
    >>> token = _LEVEL.set('sed -n "$p" f # \'$p\'')
    >>> _expanded_by_shell('$p')
    True
    >>> _LEVEL.reset(token)
    """
    if "$" not in word and "`" not in word:
        return False
    if _EXPANDED_ABOVE.get():
        return True
    seen = [expands for value, expands in _quoted_words(_LEVEL.get()) if value == word]
    return not seen or any(seen)


#: The ANSI-C escapes (``$'...'``) that stand for one known character (#249); any other
#: (``\x2f``, octal, ``\u``, ``\c``) makes the word unreadable here.
_ANSI_C_SIMPLE = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}


def _decode_ansi_c(text: str) -> tuple[str, bool]:
    r"""*text* with each ``$'...'`` word written as the single-quoted word bash makes of
    it, so every rule reads what the program gets (#249); and whether a word holds an
    escape not decoded here (:data:`_ANSI_C_SIMPLE`), which leaves it unreadable.

    >>> _decode_ansi_c("grep -c $'\\t(x)' f")
    ("grep -c '\t(x)' f", False)
    >>> _decode_ansi_c("sed -n $'s/x/y\\x2fw out/' f")[1], _decode_ansi_c("echo $'it\\'s'")[1]
    (True, True)
    >>> _decode_ansi_c("echo $$'a'")[1]
    True
    """
    out, i, n, double = [], 0, len(text), False
    while i < n:
        c = text[i]
        if c == "\\":
            out.append(text[i : i + 2])
            i += 2
        elif c == '"':
            double = not double
            out.append(c)
            i += 1
        elif c == "'" and not double:
            end = text.find("'", i + 1)
            end = n - 1 if end < 0 else end
            out.append(text[i : end + 1])
            i = end + 1
        elif c == "$" and not double and text[i + 1 : i + 2] == "'":
            if i and text[i - 1] == "$":
                return text, True  # `$$'`: the shell may read `$$` first (#251 review)
            j, value = i + 2, []
            while j < n and text[j] != "'":
                if text[j] == "\\":
                    # `\'` ends the word in an older dash: no reading fits every shell
                    if (
                        escape := text[j + 1 : j + 2]
                    ) not in _ANSI_C_SIMPLE or escape == "'":
                        return text, True
                    value.append(_ANSI_C_SIMPLE[escape])
                    j += 2
                else:
                    value.append(text[j])
                    j += 1
            if j >= n:
                return text, True  # unterminated
            out.append("'" + "".join(value).replace("'", "'\\''") + "'")
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out), False


def _strip_comments(text: str) -> str:
    r"""*text* without its comments: a ``#`` that starts a word outside quotes, to the end
    of its line (#252). The tokenizer reads ``#`` as a character, so without this an
    apostrophe in a comment (``# don't``) opens a quote that hides the lines after it.

    >>> _strip_comments("true # don't\ntouch x"), _strip_comments("echo 'a #b' c#d $#")
    ('true \ntouch x', "echo 'a #b' c#d $#")
    """
    out, i, n, single, double, escaped = [], 0, len(text), False, False, -1
    while i < n:
        c = text[i]
        if single:
            single = c != "'"
        elif c == "\\":
            out.append(text[i : i + 2])
            i += 2
            escaped = i  # `echo \ #;touch x`: the `#` after an escaped space is a word
            continue
        elif c == '"':
            double = not double
        elif c == "'" and not double:
            single = True
            if i and text[i - 1] == "$":  # `$'...'`: a backslash escapes in it
                j = i + 1
                while j < n and text[j] != "'":
                    j += 2 if text[j] == "\\" else 1
                out.append(text[i : j + 1])
                i, single = j + 1, False
                continue
        elif (
            c == "#"
            and not double
            and (i == 0 or (text[i - 1] in " \t\n;&|()" and i != escaped))
        ):
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _ansi_c_escapes(text: str) -> bool:
    r"""Does *text* hold an ANSI-C quoted word (``$'...'``) with a backslash in it? bash
    decodes ``\x2f``, ``\n`` and the like there, so the text every rule reads is not
    what the program gets (``sed -n $'s/x/y\x2f\x0aw out\x0a\x23/'`` writes ``out``).

    >>> _ansi_c_escapes("sed -n $'s/x/y\\x2fw out/' f"), _ansi_c_escapes("echo $'a' 'b\\c'")
    (True, False)
    """
    i, n, double = 0, len(text), False
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == '"':
            double, i = not double, i + 1
        elif c == "'" and not double:
            end = text.find("'", i + 1)
            i = n if end < 0 else end + 1
        elif c == "$" and not double and text[i + 1 : i + 2] == "'":
            j = i + 2
            while j < n and text[j] != "'":
                if text[j] == "\\":
                    return True
                j += 1
            i = j + 1
        else:
            i += 1
    return False


def _quoted_words(text: str) -> list[tuple[str, bool]]:
    r"""Each shell word of *text* without its quotes, and whether a ``$`` or a backtick in
    it is left to the shell to expand (outside single quotes, not escaped). Comments are
    dropped. Words are cut at blanks and at ``;&|()<>``, as the shell cuts them.

    >>> _quoted_words("a '$x' \"$y\" \\$z $'q' # '$c'")
    [('a', False), ('$x', False), ('$y', True), ('$z', False), ('$q', False)]
    """
    words: list[tuple[str, bool]] = []
    value: list[str] = []
    expands, started, i, n = False, False, 0, len(text)

    def cut() -> None:
        nonlocal value, expands, started
        if started:
            words.append(("".join(value), expands))
        value, expands, started = [], False, False

    while i < n:
        c = text[i]
        if c == "'":
            end = text.find("'", i + 1)
            end = n if end < 0 else end
            value.append(text[i + 1 : end])
            started, i = True, end + 1
        elif c == '"':
            i, started = i + 1, True
            while i < n and text[i] != '"':
                if text[i] == "\\" and text[i + 1 : i + 2] in ('"', "\\"):
                    value.append(text[i + 1])
                    i += 2
                    continue
                if text[i] == "\\" and text[i + 1 : i + 2] in ("$", "`"):
                    value.append(text[i : i + 2])  # escaped; shlex keeps the backslash
                    i += 2
                    continue
                expands |= text[i] in "$`"
                value.append(text[i])
                i += 1
            i += 1
        elif c == "\\":
            value.append(text[i + 1 : i + 2])
            started, i = True, i + 2
        elif c in " \t\n;&|()<>":
            cut()
            i += 1
        elif c == "#" and not started:
            while i < n and text[i] != "\n":
                i += 1
        else:
            if c == "`" or (c == "$" and text[i + 1 : i + 2] not in ("'", "")):
                expands = True
            value.append(c)
            started, i = True, i + 1
    cut()
    return words


def _shopt_effect(args: Sequence[str]) -> str:
    """``shopt`` reads with ``-p``/``-q`` or no option, and sets only matching options.

    >>> _shopt_effect(['-s', 'nullglob']), _shopt_effect(['-s', 'expand_aliases'])
    ('', 'shopt expand_aliases (not known to only change matching)')
    """
    options = {a for a in args if a.startswith("-")}
    names = [a for a in args if not a.startswith("-")]
    if not options & {"-s", "-u"}:
        return "" if options <= {"-p", "-q", "-o"} else f"shopt {sorted(options)[0]}"
    allowed = SET_O_READS if "-o" in options else SHOPT_READS
    if not options <= {"-s", "-u", "-o", "-q", "-p"}:
        return f"shopt {sorted(options - {'-s', '-u', '-o', '-q', '-p'})[0]}"
    for name in names:
        if name not in allowed:
            return f"shopt {name} (not known to only change matching)"
    return ""


def _sed_effect(args: Sequence[str]) -> str:
    """Why a ``sed`` command is refused, or ``""``: its options as getopt reads them, and
    each script read command by command (:func:`_sed_script_effect`). Default-deny: an
    option or a command not known to read is refused (#243).

    BSD sed (macOS) stops reading options at the first operand and takes no value for
    ``-l``, so an operand before an option is judged as a script too (a trailing GNU-style
    option after a file name is then refused, on the cautious side), and ``-l`` reads
    only with a number.

    >>> _sed_effect(['-n', '1p', 'f']), _sed_effect(['-i', 's/a/b/', 'f'])
    ('', 'sed -i')
    >>> _sed_effect(['-n', 'w out', 'f']), _sed_effect(['-n', 'w out', '-e', 'p', 'f'])
    ('sed w (writes a file)', 'sed w (writes a file)')
    """
    scripts: list[str] = []
    operands: list[str] = []
    option_after_operand = False
    i = 0
    while i < len(args):
        word = args[i]
        if word == "--":
            operands += args[i + 1 :]
            break
        if word.startswith("-") and word != "-":
            option_after_operand |= bool(operands)
        if word.startswith("--"):
            name = _long_name(word, SED_LONG_OPTIONS)
            if name == "--in-place":
                return "sed -i"
            if name in SED_LONG_VALUES:
                value = word.partition("=")[2] if "=" in word else None
                if value is None:
                    i += 1
                    value = args[i] if i < len(args) else ""
                if name == "--expression":
                    scripts.append(value)
                elif not value.isdigit():
                    return f"sed {name} {value} (a number expected)"
            elif name not in SED_LONG_FLAGS:
                return f"sed {name} (an option not known to only read)"
        elif word.startswith("-") and word != "-":
            for k, letter in enumerate(word[1:], start=1):
                if letter in SED_FLAG_LETTERS:
                    continue
                if letter in SED_VALUE_LETTERS:
                    value = word[k + 1 :]
                    if not value:
                        i += 1
                        value = args[i] if i < len(args) else ""
                    if letter == "e":
                        scripts.append(value)
                    elif not value.isdigit():
                        return "sed -l without a number (BSD sed takes none)"
                    break
                if letter in "iI":
                    return "sed -i"
                return f"sed -{letter} (an option not known to only read)"
        else:
            operands.append(word)
        i += 1
    if option_after_operand:
        scripts += operands  # BSD reads them as files; GNU may read one as the script
    elif not scripts and operands:
        scripts.append(operands[0])
    for k, script in enumerate(scripts):
        if _expanded_by_shell(script):
            # an arithmetic expansion is a number: it cannot add a command (#250)
            script = scripts[k] = _ARITHMETIC.sub("1", script)
            if "$" in script or "`" in script:
                return "sed script expanded by the shell (not single-quoted)"
        if reason := _sed_script_effect(script, balanced=False):
            return reason
    if (
        len(scripts) > 1
    ):  # GNU joins `-e` scripts with newlines: `-e '/x/{' -e p -e '}'`
        return _sed_script_effect("\n".join(scripts))
    return ""


#: An arithmetic expansion ``$((...))`` holding no other expansion (one level of
#: parentheses inside): what the shell puts there is a number.
_ARITH_CHARS = r"[A-Za-z0-9_ +\-*/%<>=!&|^~?:,]*"
_ARITHMETIC = re.compile(
    rf"\$\(\({_ARITH_CHARS}(?:\({_ARITH_CHARS}\){_ARITH_CHARS})*\)\)"
)


def _sed_script_effect(script: str, *, balanced: bool = True) -> str:
    r"""Why a sed script is refused, or ``""``: read command by command, and only the
    commands of :data:`SED_READ_COMMANDS`, ``s`` and ``y`` without a writing flag, labels,
    branches, text (``a``/``i``/``c``) and ``r`` (reads a file) pass. A script that does
    not parse is refused, and so is anything after a command but :data:`SED_COMMAND_ENDS`.

    >>> _sed_script_effect(':a;N;$!ba;s/\\n/ /g'), _sed_script_effect('/x/{p;q}')
    ('', '')
    >>> _sed_script_effect('s/a/b/w out'), _sed_script_effect('1e date')
    ('sed s///w (writes a file)', 'sed e (runs a command)')
    >>> _sed_script_effect(':a e touch x')
    'a sed script that cannot be read'
    """
    s, n = script, len(script)
    unreadable = "a sed script that cannot be read"
    i, depth = 0, 0
    while i < n:
        if s[i] in " \t;\n":
            i += 1
            continue
        if s[i] == "#":
            while i < n and s[i] != "\n":
                i += 1
            continue
        if s[i] == "}":
            depth -= 1
            if depth < 0 and balanced:
                return unreadable
            i += 1
            continue
        i = _sed_addresses(s, i)
        if i < 0 or i >= n:
            return unreadable
        command, i = s[i], i + 1
        if command == "{":
            depth += 1
            continue
        if command in SED_READ_COMMANDS:
            i = _skip_blanks(s, i)
            while i < n and s[i].isdigit():  # `q 5`, `l 70`
                i += 1
        elif command in "aic":
            i = _skip_blanks(s, i)
            if s[i : i + 1] == "\\":
                i += 1
                if s[i : i + 1] == "\n":
                    i += 1
            while i < n and s[i] != "\n":  # the text, to the line's end
                i += 2 if s[i] == "\\" else 1
            continue
        elif command in "rR":
            while i < n and s[i] != "\n":  # a file name, to the line's end; it is read
                i += 1
            continue
        elif command in ":btTv":
            i = _skip_blanks(s, i)
            while i < n and s[i] not in " \t" + SED_COMMAND_ENDS:
                i += 1  # a label ends at a blank (GNU) or a command end
        elif command in "wW":
            return "sed w (writes a file)"
        elif command == "e":
            return "sed e (runs a command)"
        elif command in "sy":
            i = _sed_substitution(s, i, command)
            if i < 0:
                return unreadable
            while command == "s" and i < n and s[i] not in " \t" + SED_COMMAND_ENDS:
                if s[i] == "w":
                    return "sed s///w (writes a file)"
                if s[i] == "e":
                    return "sed s///e (runs a command)"
                if s[i] not in SED_S_FLAGS:
                    return unreadable
                i += 1
        else:
            return f"sed {command} (a command not known to only read)"
        i = _skip_blanks(s, i)
        if i < n and s[i] not in SED_COMMAND_ENDS:
            return unreadable  # `:a e touch x`, `pw out`
    return unreadable if depth > 0 and balanced else ""


def _skip_blanks(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t":
        i += 1
    return i


def _sed_addresses(s: str, i: int) -> int:
    """The index of the command after a sed line's addresses and ``!``, or -1.

    >>> _sed_addresses('1,/x/!p', 0), _sed_addresses('0~3d', 0), _sed_addresses('p', 0)
    (6, 3, 0)
    """
    j = _sed_address(s, i)
    if j < 0:
        return -1
    had_address, i = j != i, _skip_blanks(s, j)
    if had_address and s[i : i + 1] == ",":
        i = _skip_blanks(s, i + 1)
        if s[i : i + 1] in ("+", "~"):
            i += 1
            while i < len(s) and s[i].isdigit():
                i += 1
        else:
            j = _sed_address(s, i)
            if j <= i:
                return -1
            i = j
        i = _skip_blanks(s, i)
    while s[i : i + 1] == "!":
        i = _skip_blanks(s, i + 1)
    return i


def _sed_address(s: str, i: int) -> int:
    """The index after one sed address at *i* (*i* itself when there is none), or -1."""
    n = len(s)
    if i < n and s[i].isdigit():
        while i < n and s[i].isdigit():
            i += 1
        if s[i : i + 1] == "~":
            i += 1
            while i < n and s[i].isdigit():
                i += 1
        return i
    if s[i : i + 1] == "$":
        return i + 1
    if s[i : i + 1] in ("/", "\\"):
        start = i + 1 if s[i] == "/" else i + 2
        delim = "/" if s[i] == "/" else s[i + 1 : i + 2]
        if not delim or delim in "\n\\":
            return -1
        end = _sed_regex_end(s, start, delim)
        if end < 0:
            return -1
        i = end + 1
        while s[i : i + 1] in ("I", "M"):
            i += 1
    return i


def _sed_substitution(s: str, i: int, command: str) -> int:
    """The index after ``s/RE/TEXT/`` or ``y/A/B/`` (its delimiter at *i*), or -1."""
    delim = s[i : i + 1]
    if not delim or delim in "\n\\":
        return -1
    if command == "s":
        middle = _sed_regex_end(s, i + 1, delim)
    else:
        middle = _sed_text_end(s, i + 1, delim)
    end = _sed_text_end(s, middle + 1, delim) if middle >= 0 else -1
    return end + 1 if end >= 0 else -1


def _sed_regex_end(s: str, i: int, delim: str) -> int:
    r"""The index of the *delim* closing a sed regex that starts at *i*, or -1.

    >>> _sed_regex_end('a[/]b/', 0, '/'), _sed_regex_end('a\\/b/', 0, '/')
    (5, 4)
    """
    n = len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
        elif c == "\n":
            return -1
        elif c == "[":
            j = i + 1
            j += s[j : j + 1] == "^"
            j += s[j : j + 1] == "]"
            while j < n and s[j] != "]":
                if s[j] == "[" and s[j + 1 : j + 2] in (".", ":", "="):
                    close = s.find(s[j + 1] + "]", j + 2)
                    if close < 0:
                        return -1
                    j = close + 2
                elif s[j] == "\n":
                    return -1
                else:
                    j += 1
            if j >= n:
                return -1
            i = j + 1
        elif c == delim:
            return i
        else:
            i += 1
    return -1


def _sed_text_end(s: str, i: int, delim: str) -> int:
    """The index of the *delim* closing a replacement that starts at *i*, or -1."""
    while i < len(s):
        if s[i] == "\\":
            i += 2
        elif s[i] == delim:
            return i
        elif s[i] == "\n":
            return -1
        else:
            i += 1
    return -1


def _gh_effect(args: Sequence[str]) -> str:
    noun_at = _operand_index(args, 0, GH_OPTIONS_WITH_VALUE)
    if noun_at >= len(args):
        return ""  # `gh --version`
    noun = args[noun_at]
    if noun == "api":
        return _gh_api_effect(args[noun_at + 1 :])
    if noun not in GH_READS:
        return f"gh {noun}"
    if _gh_opens_browser(noun, args[noun_at + 1 :]):
        return f"gh {noun} --web (opens a browser)"  # as `gh browse` (#248)
    reads = GH_READS[noun]
    if reads is None:
        return ""
    verb_at = _operand_index(args, noun_at + 1, GH_OPTIONS_WITH_VALUE)
    verb = args[verb_at] if verb_at < len(args) else ""
    return "" if verb in reads else f"gh {noun} {verb}".rstrip()


#: gh read options that take the next word as their value (``--search '-w'``).
GH_READ_VALUES = frozenset(
    {"--search", "-S", "--jq", "-q", "--template", "-t", "--json", "--label", "-l"}
    | {"--author", "-A", "--assignee", "-a", "--state", "-s", "--limit", "-L"}
    | {"--base", "-B", "--head", "-H", "--milestone", "-m", "--repo", "-R"}
    | {"--workflow", "--branch", "-b", "--user", "-u", "--event", "-e", "--commit"}
)
#: The ``noun verb`` pairs where ``-w`` is not ``--web`` (``gh run list -w ci.yml``).
GH_W_NOT_WEB = frozenset({("run", "list")})


def _gh_opens_browser(noun: str, args: Sequence[str]) -> bool:
    """Does a gh read open a browser: ``--web``, or ``-w`` alone or in a group (``-cw``)?

    >>> _gh_opens_browser('issue', ['view', '1', '-cw']), _gh_opens_browser('run', ['list', '-w', 'x'])
    (True, False)
    >>> _gh_opens_browser('pr', ['list', '--search', '-w'])
    False
    """
    verb = next((a for a in args if not a.startswith("-")), "")
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--web" or arg.startswith("--web="):
            return True
        if arg.startswith("-") and not arg.startswith("--") and "w" in arg[1:]:
            if (noun, verb) not in GH_W_NOT_WEB:
                return True
        skip = arg in GH_READ_VALUES
    return False


def _gh_api_effect(args: Sequence[str]) -> str:
    """``gh api`` reads unless it sets a write method, or sends fields without ``GET``.

    ``gh api graphql`` is always a POST; it reads unless the query is a mutation.
    """
    method, fields, endpoint = "", [], ""
    options = _options(
        args, short_values=GH_API_SHORT_VALUES, long_values=GH_API_LONG_VALUES
    )
    for option, value in options:
        if option in ("-X", "--method"):
            method = (value or "").upper()
        elif option in GH_API_FIELDS:
            fields.append(value or "")
        elif option == "--input":
            return "gh api --input"
        elif option is None and not endpoint:
            endpoint = value or ""
    if endpoint == "graphql":
        if any("mutation" in arg.lower() for arg in args):
            return "gh api graphql mutation"
        if any(field.startswith("query=@") for field in fields):
            return "gh api graphql query from a file"
        return ""
    if method and method not in READ_METHODS:
        return f"gh api -X {method}"
    if fields and not method:
        return "gh api with fields (a POST)"
    return ""


def _git_effect(args: Sequence[str]) -> str:
    verb_at = _operand_index(args, 0, GIT_OPTIONS_WITH_VALUE)
    if chain := _git_directories(["git", *args]):
        place = _HERE.get()
        for directory in chain:  # each -C is taken relative to the one before
            place = _moved(place, directory)
        if reason := _repo_place_effect(place):
            return f"git -C {place}, {reason} (its config runs programs)"
    if verb_at >= len(args):
        return ""  # `git --version`
    for config in _git_config_options(args[:verb_at]):
        key = config.partition("=")[0].lower()
        if any(word in key for word in GIT_CONFIG_RUNS):
            return f"git -c {key} (runs a program)"
    verb, rest = args[verb_at], args[verb_at + 1 :]
    options = {arg for arg in rest if arg.startswith("-")}
    operands = [arg for arg in rest if not arg.startswith("-")]
    if any(arg.split("=", 1)[0] in GIT_WRITES_FILE for arg in rest):
        return f"git {verb} --output (writes a file)"
    if any(a.split("=", 1)[0] == "--git-dir" for a in args[:verb_at]):
        return "git --git-dir (a repository elsewhere: its config runs programs)"
    if any(arg.split("=", 1)[0] in GIT_RUNS_PROGRAM for arg in rest):
        return f"git {verb} runs a program (--upload-pack and the like)"
    if verb in GIT_READS:
        return ""
    if verb == "tag" and all(
        o in GIT_TAG_LISTS or o.startswith(GIT_TAG_LIST_PREFIXES) for o in options
    ):
        # A bare operand is a tag to create; with --list it is a pattern, and with
        # --contains and the like it is that option's value.
        if not operands or any(
            o in ("-l", "--list") or o.startswith(GIT_TAG_LIST_PREFIXES)
            for o in options
        ):
            return ""
    if (
        verb == "stash"
        and rest[:1] in (["list"], ["show"])
        and not options - GIT_STASH_READ_OPTIONS
    ):
        return ""
    if verb == "worktree" and operands[:1] == ["list"]:
        return ""
    if verb == "config" and options & GIT_CONFIG_READS:
        if not options & GIT_CONFIG_WRITES:
            return ""
    if verb == "branch" and options <= GIT_BRANCH_LISTS:
        if not operands or options & {"--list", "-l"}:
            return ""
    if verb == "remote" and options <= {"-v", "--verbose"}:
        if not operands or operands[0] in GIT_REMOTE_READS:
            return ""
    return f"git {verb}"


def _eval_commands(args: Sequence[str]) -> list[list[str]]:
    """The simple commands ``eval ARGS`` runs (``[]`` when they cannot be read)."""
    try:
        return _simple_commands(_tokens(" ".join(args)))[0]
    except ValueError:
        return []


def _repo_place_effect(path: str) -> str:
    """Why a repository at *path* may have arrived as files, or ``""`` (#234).

    Judged as text, so it holds inside ``ssh host '...'`` too, where ``~`` is the
    remote home.

    >>> _repo_place_effect('~/Downloads/x')
    'a download or trash folder'
    >>> _repo_place_effect('$PP/t/x')
    ''
    >>> _repo_place_effect('//TMP/x')
    'a temporary folder or a mounted volume'
    >>> _repo_place_effect('../x')
    'a place that climbs out of where it starts'
    """
    if path in ("$", "-") or path.startswith("-/") or "`" in path or "$(" in path:
        return "a place computed at run time"
    if _RUN_TIME_PLACE.match(path):
        return "a place computed at run time"
    if re.search(r"\$\{(?!\w+\})", path):
        return "a place computed at run time"  # `${TMPDIR:-/tmp}`, `${X%/*}`
    var = _VARIABLE_PREFIX.match(path)
    if var and var.group(1) in REPO_DROP_VARIABLES:
        return "a temporary folder"
    home_var = path.startswith(("~", "$HOME", "${HOME}"))
    name = "HOME" if home_var else (var.group(1) if var else "")
    if name and _set_by_the_command(name):
        return f"a place the command itself sets (${name})"
    path = re.sub("/+", "/", path)
    if path.startswith("/"):
        path = posixpath.normpath(path)  # `/a/../tmp` is `/tmp`
    if home := _HOME_PREFIX.match(path):
        rest = posixpath.normpath(path[home.end() :].lstrip("/") or ".").lower()
        if rest == ".." or rest.startswith("../"):
            return "a place that climbs out of the home folder"
        if any(_under(rest, folder.lower()) for folder in REPO_DROP_UNDER_HOME):
            return "a download or trash folder"
        return ""
    if path.startswith("/"):
        if any(_under(path.lower(), folder.lower()) for folder in REPO_DROP_PLACES):
            return "a temporary folder or a mounted volume"
        return ""
    rest = posixpath.normpath((path[var.end() :].lstrip("}/") if var else path) or ".")
    if rest == ".." or rest.startswith("../"):
        return "a place that climbs out of where it starts"
    return ""  # under the working directory, or under the owner's own `$PP`


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + "/")


def _set_by_the_command(name: str) -> bool:
    """Does the judged command assign the variable *name* (``D=/tmp/x``, ``read D``,
    ``export D``, ``for D in ...``)?

    >>> token = _JUDGED.set('read -r D; git -C ${D} log')
    >>> _set_by_the_command('D'), _set_by_the_command('HOME')
    (True, False)
    >>> _JUDGED.reset(token)
    """
    text, word = _JUDGED.get(), re.escape(name)
    if re.search(rf"(?<![\w$\{{]){word}(\[[^\]]*\])?\+?=", text):
        return True
    setter = r"\b(?:read|export|declare|typeset|local|readonly|mapfile|readarray|getopts|let|for|printf\s+-v)\b"
    return bool(re.search(rf"{setter}[^;&|\n]*?(?<![\w$\{{-]){word}(?!\w)", text))


def _moved(here: str, path: str) -> str:
    """Where *path* leads from *here* (``""``: where the command started), as text."""
    if path.startswith(("/", "~", "$")) or path == "-" or not here:
        return path
    return f"{here.rstrip('/')}/{path}"


def _command_words(words: Sequence[str]) -> list[str]:
    """*words* without ``VAR=value`` prefixes and ``builtin`` / ``command``."""
    words = list(_strip_prefix(words))
    while words and os.path.basename(words[0]) in ("builtin", "command"):
        words = words[1:]
    return words


def _directory_target(words: Sequence[str]) -> tuple[str, str] | None:
    """``(name, DIR)`` for ``cd DIR`` / ``pushd DIR`` / ``popd``, else ``None``.

    ``cd`` alone goes home; ``cd -``, ``popd`` and ``pushd`` alone go back to a folder
    the text cannot fix (``-``).

    >>> _directory_target(['builtin', 'cd', '/tmp/x'])
    ('cd', '/tmp/x')
    >>> _directory_target(['popd'])
    ('popd', '-')
    """
    words = _command_words(words)
    if not words or words[0] not in DIRECTORY_CHANGERS:
        return None
    name, args = words[0], words[1:]
    operands = [a for a in args if a == "-" or not a.startswith(("-", "+"))]
    if name in ("cd", "chdir"):  # dash's `chdir` is its `cd`
        return name, operands[0] if operands else "~"
    return name, operands[0] if name == "pushd" and operands else "-"


def _carried_directory_effect(words: Sequence[str], here: str) -> str:
    """``env -C DIR git ...`` / ``sudo -D DIR git ...`` into such a place (#234).

    Only the options before the carried command are read: in ``env git -C x log`` the
    ``-C`` is git's.
    """
    words = _command_words(words)
    if not words or (name := os.path.basename(words[0])) not in CARRIED_CHDIR:
        return ""
    short, long = CARRIED_CHDIR[name]
    args = words[1:]
    if name == "env":
        options, end = _env_options(args)
    else:
        options, end = _sudo_options(args)
    for option, directory in options:
        # a long option by any abbreviation of it (`--chd`): getopt_long takes them
        if option != short and not (
            option.startswith("--") and long.startswith(option)
        ):
            continue
        place = _moved(here, directory)
        if (reason := _repo_place_effect(place)) and _runs_git(args[end:]):
            return f"{name} {short} {place}, {reason} (git there runs its config)"
    return ""


def _sudo_options(args: Sequence[str]) -> tuple[list[tuple[str, str]], int]:
    """sudo's options before its command, as getopt reads them (as :func:`_env_options`)."""
    with_value = CARRIED_OPTIONS_WITH_VALUE["sudo"]
    letters = {o[1] for o in with_value if len(o) == 2}
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] not in ("-", "--"):
        word = args[i]
        i += 1
        if word.startswith("--"):
            name, eq, value = word.partition("=")
            if not eq and any(o.startswith(name) for o in with_value if o[:2] == "--"):
                value, i = (args[i] if i < len(args) else ""), i + 1
            out.append((name, value))
            continue
        for j, letter in enumerate(word[1:], start=1):
            if letter not in letters:
                out.append(("-" + letter, ""))
                continue
            if tail := word[j + 1 :]:
                out.append(("-" + letter, tail))
            else:
                out.append(("-" + letter, args[i] if i < len(args) else ""))
                i += 1
            break
    return out, i + (1 if i < len(args) and args[i] == "--" else 0)


def _git_directories(words: Sequence[str]) -> list[str]:
    """The ``-C`` values of a ``git`` command, in order (``[]`` for any other command)."""
    words = _command_words(words)
    if not words or os.path.basename(words[0]) != "git":
        return []
    args = words[1:]
    verb_at = _operand_index(args, 0, GIT_OPTIONS_WITH_VALUE)
    return [args[i + 1] for i in range(min(verb_at, len(args) - 1)) if args[i] == "-C"]


def _runs_git(words: Sequence[str]) -> bool:
    """Does this simple command run git: by name, as a ``git-*`` program, through a
    program that calls git (:data:`GIT_RUNNERS`), or in a script it carries
    (``bash -c 'git log'``)? A path or a file name that holds the word is not git.

    >>> _runs_git(['ls', 'a/git/b']), _runs_git(['sudo', '/usr/bin/git', 'log'])
    (False, True)
    """
    for word in words:
        if any(c.isspace() for c in word) or ";" in word:
            if _GIT_IN_SCRIPT.search(word):
                return True
            continue
        name = os.path.basename(word)
        if _GIT_NAME.fullmatch(name) or name in GIT_RUNNERS:
            return True
    return False


def _git_config_options(before_verb: Sequence[str]) -> Iterator[str]:
    """The ``key=value`` of each ``-c`` (or ``--config-env``) given before the git verb."""
    stream = iter(before_verb)
    for arg in stream:
        if arg == "-c":
            yield next(stream, "")
        elif arg.startswith("-c") and len(arg) > 2:
            yield arg[2:]
        elif arg.startswith("--config-env"):
            yield arg.partition("=")[2] or next(stream, "")


#: A variable whose name says it holds a credential (``$GH_TOKEN``, ``${api_key}``,
#: ``$GITHUB_PAT``, ``$DATABASE_URL``, ``$SENTRY_DSN``, ``$ID_JWT``; #295).
_CREDENTIAL_VAR = re.compile(
    r"\$\{!"  # an indirect expansion: any variable, credentials included (#322)
    r"|\$\{?(?:\w*(?:TOKEN|KEY|SECRET|PASS|AUTH|CRED|COOKIE|SESSION|DATABASE_URL|DB_URL"
    r"|CONN\w*STR|DATABASE_URI|DB_URI|HOOK|PEM|PRIVATE)\w*"
    r"|(?:\w*_)?(?:PAT|DSN|JWT)\d*(?:_\w*)?(?!\w)"
    r"|\w*(?:REDIS|MONGO|POSTGRES|PG|MYSQL|AMQP|RABBIT|CACHE|BROKER)\w*_UR[IL]\w*)",
    re.IGNORECASE,
)


#: Command substitutions that name a commit, a file or a date, not a secret: in a URL they
#: are a read (``.../commits/$(git rev-parse HEAD)/status``).
#: A glob in one (``basename ~/.ssh/*``) would print a listing, and ``date -f FILE`` prints a
#: file's lines (#330), so neither is a name.
_NAMING_SUBST = re.compile(
    r"\s*(?:git\s+(?:rev-parse|branch\s+--show-current|describe)|basename|dirname|pwd"
    r"|date(?![^\n]*\s(?:-[A-Za-z]*f|--file)))"
    r"\b(?:[^`$;&|<>()\n\r*?\[]|\$\{?(?:PWD|HOME)\}?)*"
)


def _url_carries_data(url: str, *, credentials: bool = True) -> bool:
    """Does a URL the shell expanded carry what a command printed or a credential (#292)?
    A plain GET sends its URL to any host, so ``?k=$(cat ~/.netrc)`` is an upload. A
    variable with another name (``"$BASE/$p"``, ``${pkg}``) is a URL to read. With
    ``credentials=False`` (a header, ``-u``: where a token is sent to the host it is meant
    for) a credential's name alone does not count, only a command's output.

    >>> _url_carries_data("https://h/?k=$(cat f)"), _url_carries_data("https://h/$GH_TOKEN")
    (True, True)
    >>> _url_carries_data("$BASE/x?page=$p"), _url_carries_data("https://h/c/$(git rev-parse HEAD)")
    (False, False)
    """
    if XARGS_INPUT in url:  # `cat f | xargs -I{} curl ".../?d={}"`: the input (#330)
        return True
    bodies = _substitutions(url)
    if url.endswith("$"):  # an unquoted `$(...)`: the word was cut at its `(`
        # every `$(...)` from here to the end of the line: the words after the first
        # one are cut from curl's too (`.../$(git rev-parse HEAD)/x?t=$(cat f)`)
        # every place the word is written, not the first: an earlier line with the same
        # prefix must not hide the one that runs (#315)
        raw = _LEVEL.get()
        bodies = []
        for found in re.finditer(re.escape(url[:-1] + "$("), raw):
            line = raw[found.start() + len(url) - 1 :].split("\n", 1)[0]
            bodies += _substitutions(line.replace("`", ""))
        bodies = bodies or [""]
    elif not _expanded_by_shell(url):
        return False
    if "`" in url or (credentials and _CREDENTIAL_VAR.search(url)):
        return True
    if _refs(url) & _tainted_names(_LEVEL.get()):
        return True  # `X=$(cat f); curl "https://e/?d=$X"` (#315)
    return any(not _NAMING_SUBST.fullmatch(body) for body in bodies)


_VAR_REF = re.compile(r"\$\{?([A-Za-z_]\w*)")
_TAINT_ASSIGNMENT = re.compile(
    r"(?:^|[\s;&|(])(?:(?:export|local|readonly|declare|typeset)\s+(?:-\w+\s+)*)?"
    r"([A-Za-z_]\w*)\+?=("
    r"'[^']*'"
    r'|"(?:[^"\\]|\\.)*"'
    r"|\$\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"
    r"|`[^`]*`"
    r"|[^\s;&|]*)"
)
_READS_INTO = re.compile(
    r"\b(read|mapfile|readarray)\b([^;&|\n]*)"
    r"|\bprintf\s+-v\s*['\"]?([A-Za-z_]\w*)"
)
#: Where ``read`` and ``mapfile`` put the input when given no name.
_READ_DEFAULT = {"read": "REPLY", "mapfile": "MAPFILE", "readarray": "MAPFILE"}
#: Their options that take a value that is not a name (``read -p PROMPT``).
_READ_VALUE_OPTIONS = {"read": "dinNptu", "mapfile": "CcdnOsu", "readarray": "CcdnOsu"}
_FOR_WORDS = re.compile(r"\b(?:for|select)\s+([A-Za-z_]\w*)\s+in\b([^;\n]*)")
#: ``for x; do`` / ``for x do``: the loop runs over the positional parameters.
_FOR_POSITIONAL = re.compile(r"\b(?:for|select)\s+([A-Za-z_]\w*)(?:\s*;\s*|\s+)do\b")
#: ``${X:=value}`` / ``${X=value}`` assign as they expand (``: ${X:=$(cat f)}``).
_DEFAULT_ASSIGN = re.compile(
    r"\$\{([A-Za-z_]\w*):?=((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}"
)
#: ``set -- words`` (or ``set words``) sets the positional parameters, named ``@`` here.
_SET_ARGS = re.compile(
    r"(?:^|[\s;&|(])set\s+(?:[-+][A-Za-z]+\s+)*"
    r"(?:--?(?:\s+|$)([^;&|\n]*)|([^-+;&|\n][^;&|\n]*))"
)
#: A shell function's definition: ``f() {``, ``function f {``, ``function f() {``.
_FUNCTION_DEF = re.compile(
    r"(?:\bfunction\s+([A-Za-z_][\w-]*)|\b([A-Za-z_][\w-]*)\s*\(\s*\))"
)
#: A glob character outside quotes (a word list's ``~/.ssh/*``).
_UNQUOTED_GLOB = re.compile(r"""^(?:[^'"*?\[]|'[^']*'|"[^"]*")*[*?\[]""")
#: A reference to a positional parameter (``$1``, ``$@``, ``${*}``).
_POS_REF = re.compile(r"\$(?:\{[1-9@*]|[1-9@*])")


def _refs(text: str) -> set[str]:
    """The variables *text* expands, with ``@`` for any positional parameter.

    >>> sorted(_refs('a$X/${Y}/$1'))
    ['@', 'X', 'Y']
    """
    return set(_VAR_REF.findall(text)) | ({"@"} if _POS_REF.search(text) else set())


def _tainted_names(text: str) -> frozenset[str]:
    """The variables *text* assigns from what a command printed, a credential, the input or
    another such variable (#315): sent anywhere, they send that.

    >>> sorted(_tainted_names('X=$(cat f); Y="a$X"; Z=$(git rev-parse HEAD); W=lit'))
    ['BASH_REMATCH', 'X', 'Y', '_']
    >>> sorted(_tainted_names("read -r line < f; T=$GH_TOKEN; S='$(x)'"))
    ['BASH_REMATCH', 'T', '_', 'line']
    """
    if "=" not in text and not re.search(
        r"\b(?:read|mapfile|readarray|printf|for|select|set|function)\b|\(\s*\)", text
    ):
        return frozenset()
    tainted: set[str] = set()
    for found in _READS_INTO.finditer(text):
        if found.group(3):
            tainted.add(found.group(3))
        else:
            # every name it sets, quoted or not, or the one it sets given none (#330)
            segment = re.split(r"[<>]", found.group(2), maxsplit=1)[0]
            try:
                words = shlex.split(segment)
            except ValueError:
                words = [w.strip("'\"") for w in segment.split()]
            names, skip = [], False
            takes = _READ_VALUE_OPTIONS[found.group(1)]
            for word in words:
                if skip:
                    skip = False
                elif word.startswith("-") and len(word) > 1:
                    # `-rp PROMPT`: the first letter that takes a value takes the rest
                    # of the cluster, or the next word when nothing is left (#330)
                    at = next((i for i, c in enumerate(word[1:], 1) if c in takes), 0)
                    skip = bool(at) and at == len(word) - 1
                elif re.fullmatch(r"[A-Za-z_]\w*", word):
                    names.append(word)
            tainted |= set(names) or {_READ_DEFAULT[found.group(1)]}
    pairs = [(m.group(1), m.group(2)) for m in _TAINT_ASSIGNMENT.finditer(text)]
    words = [(m.group(1), m.group(2)) for m in _FOR_WORDS.finditer(text)]
    words += [("@", m.group(1) or m.group(2) or "") for m in _SET_ARGS.finditer(text)]
    pairs += words
    pairs += [(m.group(1), m.group(2)) for m in _DEFAULT_ASSIGN.finditer(text)]
    pairs += [(m.group(1), '"$@"') for m in _FOR_POSITIONAL.finditer(text)]
    # a call to a function defined here sets its positional parameters (#333)
    for name in {a or b for a, b in _FUNCTION_DEF.findall(text)}:
        call = re.compile(rf"(?:^|[\s;&|(){{]){re.escape(name)}[ \t]+([^;&|\n}}]*)")
        pairs += [("@", m.group(1)) for m in call.finditer(text)]
    # a glob in a word list is a listing of files, sent with each word (#330 review)
    tainted |= {name for name, value in words if _UNQUOTED_GLOB.search(value)}
    # `$_` is the last word of the command before, BASH_REMATCH what `=~` matched: both
    # hold what a command printed whenever one ran (#330 review)
    if any(not _NAMING_SUBST.fullmatch(b) for b in _substitutions(text)) or "`" in text:
        tainted |= {"_", "BASH_REMATCH"}

    def carries(value: str) -> bool:
        if value.startswith("'"):
            return False
        if "`" in value or _CREDENTIAL_VAR.search(value):
            return True
        if any(not _NAMING_SUBST.fullmatch(b) for b in _substitutions(value)):
            return True
        return bool(_refs(value) & tainted)

    changed = True
    while changed:
        changed = False
        for name, value in pairs:
            if name not in tainted and carries(value):
                tainted.add(name)
                changed = True
    return frozenset(tainted)


def _curl_effect(args: Sequence[str]) -> str:
    """Why a ``curl`` command is not a read, or ``""``. ``--next`` (``-:``) starts a new
    transfer with options of its own, so each is judged alone (#315).

    >>> _curl_effect(['https://a/x', '--next', '-T', 'f', 'https://b'])
    'curl with an upload (-T)'
    """
    transfers: list[list[str]] = [[]]
    for arg in args:
        if arg in ("--next", "-:"):
            transfers.append([])
        elif arg.startswith("-") and not arg.startswith("--") and ":" in arg:
            return "curl -: inside a cluster of options (a transfer this guard cannot split)"
        else:
            transfers[-1].append(arg)
    if len(transfers) > 1:
        return next((why for part in transfers if (why := _curl_transfer(part))), "")
    return _curl_transfer(args)


def _curl_transfer(args: Sequence[str]) -> str:
    method, data, upload, writes, as_query = "", "", "", "", False
    sends = ""
    query: list[tuple[str, str]] = []  # `--url-query`, and `-d` ones when `-G` is given
    data_values: list[tuple[str, str]] = []
    options = list(
        _options(args, short_values=CURL_SHORT_VALUES, long_values=CURL_LONG_VALUES)
    )
    urls = [v or "" for o, v in options if o is None or o == "--url"]
    given = {o for o, _ in options}
    credentials = [
        (o, v or "")
        for o, v in options
        if o in CURL_SENT_VALUES and _credential_names(v or "")
    ]
    if credentials and (off := sorted(given & CURL_TRUST_OFF)):
        return (
            f"curl sending a credential with {off[0]} (anyone may answer for its host)"
        )
    for option, value in credentials:
        if option in CURL_PROXY_SENT:
            return f"curl sending a credential to a proxy ({option})"
        header = value.split(":", 1)[0].strip().lower() if ":" in value else ""
        if (
            option in ("-H", "--header")
            and header not in CURL_REDIRECT_DROPPED
            and given & {"-L", "--location"}
        ):
            return f"curl -L with a credential in {header or 'a header'} (kept on redirects)"
    for option, value in options:
        if option in CURL_REFUSED:
            return f"curl {option} ({CURL_REFUSED[option]})"
        if option == "--etag-compare":
            sends = sends or f"{option} (a file, sent as a header)"
        if option in ("-b", "--cookie") and value and "=" not in value:
            sends = sends or f"{option} (cookies read from a file)"
        if option in CURL_SENT_VALUES and _credential_off_host(value or "", urls):
            sends = sends or f"{option} (a credential, to a host it is not meant for)"
        if (
            option is not None
            and option != "--url"
            and value
            and option not in CURL_LOCAL_VALUES
            and option not in CURL_SENT_VALUES
            and _url_carries_data(value, credentials=False)
        ):  # `-x "http://$(cat f).evil"`: a proxy host, a port, a range are sent too
            sends = sends or f"{option}"
        if option in ("-X", "--request"):
            method = (value or "").upper()
        elif option in ("-G", "--get"):
            as_query = True
        elif option in CURL_UPLOADS:
            upload = upload or option
        elif option in CURL_REMOTE_NAME:
            writes = writes or option
        elif option in CURL_CONFIG_FILES:
            writes = writes or f"{option} (a config file can set any option)"
        elif option in CURL_WRITES_FILE and value not in CURL_HARMLESS_TARGETS:
            writes = writes or option
        elif option in ("-w", "--write-out") and (
            "%output{" in (value or "") or (value or "").startswith("@")
        ):  # curl 8.3+ writes the write-out to a file; `@F` reads it from one (#247)
            writes = writes or f"{option} %output"
        elif option == "-d" or (option or "").startswith("--data"):
            data = data or option
            data_values.append((option, value or ""))
        elif option == "--url-query":
            query.append((option, value or ""))
        elif option == "--variable" or (option or "").startswith("--expand-"):
            # `--variable x@FILE` reads a file or the environment into the request (#295)
            sends = (
                sends or f"{option} (a file or a variable, expanded into the request)"
            )
        if (option is None or option == "--url") and _url_carries_data(value or ""):
            sends = sends or "its URL"
        elif option in CURL_SENT_VALUES and _url_carries_data(
            value or "", credentials=False
        ):
            sends = sends or f"{option} (a header or credentials)"
        elif option in ("-H", "--header", "--proxy-header") and _may_start_with_at(
            value or ""
        ):  # curl 7.55+ reads the headers from a file, `@-` from the input
            sends = sends or f"{option} (headers read from a file)"
    for option, value in query + (data_values if as_query else []):
        if _curl_reads_file(option, value):
            sends = sends or "its query, from a file (@)"
        elif _url_carries_data(value):
            sends = sends or "its query"
    if method and method not in READ_METHODS:
        return f"curl -X {method}"
    if sends:
        return (
            f"curl sending data in {sends}: a command's output, a file or a credential"
        )
    if writes:
        return f"curl writing a local file ({writes})"
    if upload:
        return f"curl with an upload ({upload})"
    if data and not as_query:
        return f"curl with a request body ({data})"
    return ""


def _credential_names(value: str) -> list[str]:
    """The credential variables a header or ``-u`` *value* names (``${!n}`` counts).

    >>> _credential_names("Authorization: Bearer $GH_TOKEN"), _credential_names("Accept: x")
    (['GH_TOKEN'], [])
    """
    names = [n for n in _VAR_REF.findall(value) if _CREDENTIAL_VAR.match("$" + n)]
    return names + (["${!}"] if "${!" in value else [])


def _credential_off_host(value: str, urls: Sequence[str]) -> bool:
    """Does a header or ``-u`` *value* name a credential that may reach a host it is not
    meant for (:data:`CREDENTIAL_HOSTS`): an unknown credential, an indirect ``${!n}``, or
    any URL that is not a literal ``https`` one on its hosts (#315)?

    >>> _credential_off_host("Authorization: Bearer $GH_TOKEN", ["https://api.github.com/x"])
    False
    >>> _credential_off_host("Authorization: Bearer $GH_TOKEN", ["https://evil.example"])
    True
    >>> _credential_off_host("Accept: json", ["https://evil.example"])
    False
    """
    if "${!" in value:
        return True
    names = _credential_names(value)
    if not names:
        return False
    for name in names:
        hosts = next((h for rule, h in CREDENTIAL_HOSTS if rule.fullmatch(name)), ())
        if not hosts or not urls:
            return True
        for url in urls:
            # only the scheme and the host must be literal: `.../repos/$REPO` is fine
            head = re.match(r"[^/?#]*//[^/?#]*", url)
            if (
                not head
                or _expanded_by_shell(head.group())
                or re.search(r"[\[\]{}\\]", head.group())
            ):
                return True
            try:
                parts = urllib.parse.urlsplit(url)
                host = (parts.hostname or "").lower()
            except ValueError:  # `https://api.github.co[m-n]/`: not a URL we can read
                return True
            if parts.scheme != "https" or not any(
                host == h or host.endswith("." + h) for h in hosts
            ):
                return True
    return False


def _curl_reads_file(option: str, value: str) -> bool:
    """Does curl read a file for this data *value*, by *option*'s own rule? ``-d`` and its
    kin read one for ``@F``; ``--data-raw`` never; ``--data-urlencode`` and
    ``--url-query`` split at the first ``@`` or ``=``, and an ``@`` there names a file.

    >>> _curl_reads_file("--data-urlencode", "a@b=c"), _curl_reads_file("-d", "a@b")
    (True, False)
    >>> _curl_reads_file("--data-raw", "@x"), _curl_reads_file("--url-query", "+@f")
    (False, True)
    >>> _curl_reads_file("--data-urlencode", "k=a@b"), _curl_reads_file("-d", "@f")
    (False, True)
    """
    if option == "--data-raw":
        return False
    if option in ("--data-urlencode", "--url-query"):
        text = value.lstrip("+") if option == "--url-query" else value
        split = re.search("[@=$`{?*[]", text)
        # an expansion before the first `@` or `=` may produce either (#322)
        return bool(split) and split.group() != "="
    return _may_start_with_at(value)


def _may_start_with_at(value: str) -> bool:
    """Does curl see a value that starts with ``@`` (a file to read)? Also when its first
    character comes from an expansion (``"${X:-@}f"``, ``{@,x}f``, ``$V``), which may be
    one (#322).

    >>> _may_start_with_at("@f"), _may_start_with_at("${X:-@}f"), _may_start_with_at("a@b")
    (True, True, False)
    """
    return value[:1] in ("@", "$", "`", "{", "?", "*", "[")  # `?hdr` globs to `@hdr`
