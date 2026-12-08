"""Inline interpreter code for the write guard (#281): which programs take code on their
command line, and the one form read here, ``python -c`` code whose syntax tree only reads.

Inline code (``python -c``, ``node -e``, ``perl -e``, ``ruby -e``, ``php -r``, ``R -e``,
``deno eval``...) can write, delete or send anything, so :mod:`predicate_safety` refuses it
by default. The exception is a ``python -c`` program made only of what this module lists:
imports of a few standard-library modules (:data:`MODULE_ATTRS`, each with the attributes
that read), a few builtins (:data:`SAFE_BUILTINS`), methods that read
(:data:`SAFE_METHODS`), ``open`` in a read mode, ``assert`` and ``sys.exit`` / ``raise
SystemExit``. That keeps the common Verify line a read::

    curl -fsS https://pypi.org/pypi/x/json | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["info"]["yanked"] else 1)'

Anything else (another module, a name not listed, a dunder, a definition, an attribute
set, a module passed around as a value) is refused, with the hint to put the code in a
script file. Pure: no I/O.

>>> python_reads('import json,sys; print(json.load(sys.stdin)["a"])')
''
>>> python_reads('import os; os.remove("x")')
'uses os.remove'
>>> runs_inline('node', ['-e', 'x']), runs_inline('perl', ['-Mfeature', 'f.pl'])
('-e', '')
"""

from __future__ import annotations

import ast
import builtins
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "INLINE_FORMS",
    "PYTHONS",
    "InlineForm",
    "python_code",
    "python_reads",
    "runs_inline",
]


@dataclass(frozen=True)
class InlineForm:
    """How one program takes code on its command line.

    *letters*: short options that take code (``e`` for ``-e``, also inside a group such as
    ``-ne``); *rest*: short options whose value is the rest of their group (``perl
    -Mfeature``: the ``e`` there is part of a module name); *long*: whole option words that
    take code (``--eval``, ``--eval=CODE``, erl's ``-eval``); *subcommands*: a first
    operand that makes what follows code (``deno eval``); *digits*: short options whose
    value is the digits that follow them (``perl -l0ne``: ``l`` takes ``0``, then ``ne``);
    *modules*: short options whose value is a module name and must look like one (``perl
    -M``: its text is spliced into ``use ...;``); *urls*: an operand that is a ``data:`` or
    ``http(s):`` URL is code (``deno run https://...``).
    """

    letters: str = ""
    rest: str = ""
    digits: str = ""
    modules: str = ""
    urls: bool = False
    long: frozenset[str] = frozenset()
    subcommands: frozenset[str] = frozenset()


_E = InlineForm(letters="e", long=frozenset({"--eval"}))
_JS = InlineForm(
    letters="ep",
    rest="rC",
    long=frozenset(
        {"--eval", "--print", "--import", "--loader", "--experimental-loader"}
    ),  # --import / --loader take a module, and a module can be a data: URL
)
#: What a ``perl -M`` / ``-m`` value may be: a module name, ``-`` for ``no``, an import list.
_PERL_MODULE = re.compile(r"-?[A-Za-z_][\w:]*(=[\w,:]*)?")
_URL_SCHEMES = ("data:", "http:", "https:")

#: Programs (version suffix removed: ``python3.12`` is ``python``) that run code given on
#: their command line, and how. Every program here other than :data:`PYTHONS` is refused
#: whenever the form appears: the code cannot be read here.
INLINE_FORMS: dict[str, InlineForm] = {
    **dict.fromkeys(("node", "nodejs", "bun", "tsx", "ts-node"), _JS),
    "deno": InlineForm(
        long=frozenset({"--eval", "--eval-file"}),
        subcommands=frozenset({"eval"}),
        urls=True,
    ),
    "qjs": _E,
    "gjs": InlineForm(letters="c", long=frozenset({"--command"})),
    "perl": InlineForm(letters="eE", rest="IxiCdDVF", digits="l0", modules="Mm"),
    **dict.fromkeys(
        ("ruby", "irb", "jruby", "truffleruby"),
        InlineForm(letters="e", rest="IrxCEFKTW", digits="0"),
    ),
    "php": InlineForm(
        letters="rBRE",
        rest="fFdcztS",
        long=frozenset({"--process-begin", "--process-code", "--process-end"}),
    ),
    **dict.fromkeys(("lua", "luajit"), InlineForm(letters="e", rest="l")),
    **dict.fromkeys(
        ("R", "Rscript"), InlineForm(letters="e", long=frozenset({"--expr"}))
    ),
    "julia": InlineForm(
        letters="eE", rest="ptJLCOg", long=frozenset({"--eval", "--print"})
    ),
    **dict.fromkeys(
        ("groovy", "scala", "kotlin", "ghc", "ghci", "racket", "swift", "elixir", "iex")
        + ("clojure", "clj", "bb", "sbcl"),
        _E,
    ),
    "guile": InlineForm(letters="ce"),
    "erl": InlineForm(long=frozenset({"-eval", "-s", "-run"})),
    **dict.fromkeys(
        ("ipython", "micropython", "graalpy", "jython"), InlineForm(letters="c")
    ),
    "gnuplot": InlineForm(letters="e"),
    "dc": InlineForm(letters="e", long=frozenset({"--expression"})),
    **dict.fromkeys(("python", "pypy", "pythonw"), InlineForm(letters="c")),
}
#: The programs whose ``-c`` code is read (:func:`python_reads`) rather than refused.
PYTHONS = frozenset({"python", "pypy", "pythonw"})


def runs_inline(name: str, args: Sequence[str]) -> str:
    """The option by which *name* (version suffix removed) runs code from *args*, or ``""``.

    Every word is scanned, not only those before the first operand: an option taking a
    value this table does not know would otherwise hide a later ``-e`` (refusing a script
    that takes an ``-e`` argument of its own is the price).

    >>> runs_inline('perl', ['-lne', 'print', 'f']), runs_inline('node', ['--eval=x'])
    ('-e', '--eval')
    >>> runs_inline('perl', ['-l012ne', 'x']), runs_inline('perl', ['-pi.bak', 'f'])
    ('-e', '')
    >>> runs_inline('deno', ['eval', 'x']), runs_inline('deno', ['run', 'x.ts'])
    ('eval', '')
    >>> runs_inline('perl', ['-MList::Util=sum', 'f']), runs_inline('perl', ['-MPOSIX;system(1)'])
    ('', '-M')
    """
    form = INLINE_FORMS.get(name)
    if form is None:
        return ""
    first_operand = True
    for i, word in enumerate(args):
        if word == "--":
            break
        if not word.startswith("-") or word == "-":
            if first_operand and word in form.subcommands:
                return word
            if form.urls and word.startswith(_URL_SCHEMES):
                return word.split(":", 1)[0] + ":"
            first_operand = False
            continue
        head = word.split("=", 1)[0]
        if head in form.long:
            return head
        if word.startswith("--"):
            continue
        group, k = word[1:], 0
        while k < len(group):
            letter, k = group[k], k + 1
            if letter in form.letters:
                return f"-{letter}"
            if letter in form.rest:
                break  # the rest of the group is this option's value
            if letter in form.modules:
                value = group[k:] or (args[i + 1] if i + 1 < len(args) else "")
                if not _PERL_MODULE.fullmatch(value):
                    return f"-{letter}"
                break
            if letter in form.digits:
                while k < len(group) and group[k].isdigit():
                    k += 1
    return ""


def python_code(args: Sequence[str]) -> str | None:
    """The code of ``python ... -c CODE``, read as CPython reads its options, or ``None``.

    In a group (``-Ic``), ``c`` takes the rest of the group or the next word; ``-X`` /
    ``-W`` take a value; ``-m`` and the first operand end the options.

    >>> python_code(['-I', '-c', 'print(1)']), python_code(['-Icprint(1)'])
    ('print(1)', 'print(1)')
    >>> python_code(['-W', 'ignore', '-c', 'x']), python_code(['s.py', '-c', 'x'])
    ('x', None)
    >>> python_code(['-m', 'json.tool', '-c'])
    """
    skip = False
    for i, arg in enumerate(args):
        if skip:
            skip = False
            continue
        if arg == "--check-hash-based-pycs":
            skip = True
            continue
        if not arg.startswith("-") or arg in ("-", "--"):
            return None
        if arg.startswith("--"):
            continue
        for j, letter in enumerate(arg[1:], start=1):
            if letter == "c":
                return arg[j + 1 :] or (args[i + 1] if i + 1 < len(args) else "")
            if letter == "m":
                return None
            if letter in "XW":
                skip = not arg[j + 1 :]
                break
    return None


def python_unsafe_path(args: Sequence[str]) -> str:
    """Why python would put the current folder first on ``sys.path``, or ``""``: ``-E``
    ignores ``PYTHONSAFEPATH``, which every check runs with (#289), unless ``-I`` or ``-P``
    is given too. Only ``-c`` and ``-m`` are affected (a script's own folder goes first).

    >>> python_unsafe_path(['-E', '-c', 'import json']), python_unsafe_path(['-EP', '-c', 'x'])
    ('-E (ignores PYTHONSAFEPATH: a planted module in this folder would be imported)', '')
    >>> python_unsafe_path(['-c', 'x']), python_unsafe_path(['-E', 'f.py'])
    ('', '')
    """
    letters, ends = "", ""
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg == "--check-hash-based-pycs":
            skip = True
            continue
        if not arg.startswith("-") or arg in ("-", "--") or arg.startswith("--"):
            if arg.startswith("--") and arg != "--":
                continue
            break
        for j, letter in enumerate(arg[1:], start=1):
            if letter in "cm":
                ends = letter
                break
            letters += letter
            if letter in "XW":
                skip = not arg[j + 1 :]
                break
        if ends:
            break
    if ends and "E" in letters and not set(letters) & {"I", "P"}:
        return "-E (ignores PYTHONSAFEPATH: a planted module in this folder would be imported)"
    return ""


#: ``-X`` options that change nothing outside the process (``pycache_prefix`` and ``perf``
#: write files).
SAFE_X = frozenset(
    "utf8 dev importtime warn_default_encoding no_debug_ranges faulthandler tracemalloc "
    "int_max_str_digits frozen_modules".split()
)


def python_options_effect(args: Sequence[str]) -> str:
    """Why python's own options (before ``-c``, ``-m`` or the script) are refused, or ``""``:
    ``-i`` runs the input as code after the program, ``-W`` with a dotted warning category
    imports that module, an ``-X`` not in :data:`SAFE_X` may write files.

    >>> python_options_effect(['-I', '-c', 'x']), python_options_effect(['-ic', 'x'])
    ('', '-i (runs its input as code after the program)')
    >>> python_options_effect(['-W', 'ignore::venv.X', '-c', 'pass'])
    '-W with a warning category from a module (imports it)'
    >>> python_options_effect(['-Xpycache_prefix=p', 'f.py']), python_options_effect(['-X', 'utf8', 'f.py'])
    ('-X pycache_prefix=p', '')
    """
    i = 0
    while i < len(args):
        arg, i = args[i], i + 1
        if arg == "--check-hash-based-pycs":
            i += 1
            continue
        if not arg.startswith("-") or arg in ("-", "--"):
            return ""
        if arg.startswith("--"):
            continue
        for j, letter in enumerate(arg[1:], start=1):
            if letter in "cm":
                return ""
            if letter == "i":
                return "-i (runs its input as code after the program)"
            if letter in "XW":
                value = arg[j + 1 :]
                if not value:
                    value, i = (args[i] if i < len(args) else ""), i + 1
                category = (value.split(":") + ["", "", ""])[2]
                if letter == "W" and "." in category:
                    return "-W with a warning category from a module (imports it)"
                if letter == "X" and value.split("=", 1)[0] not in SAFE_X:
                    return f"-X {value}"
                break
    return ""


# --------------------------------------------------------------------------------
# What a read-only python -c program may use.

#: Builtins that read or compute. ``open`` is checked for its mode and may only be called.
SAFE_BUILTINS = frozenset(
    "print len sorted reversed any all sum min max abs round divmod pow int float str "
    "bool bytes list dict set frozenset tuple isinstance enumerate zip range map filter "
    "repr ord chr format next iter open SystemExit exit quit Exception ValueError "
    "KeyError IndexError LookupError TypeError OSError FileNotFoundError "
    "type".split()  # `type(e).__name__` (#290); what it makes still meets these rules
)
#: Every builtin name: a program may not bind one, even where the binding never runs
#: (``[0 for exec in ()]; exec(...)`` calls the real ``exec``).
_BUILTIN_NAMES = frozenset(dir(builtins))
_MATH = frozenset(name for name in dir(math) if not name.startswith("_"))
#: Each module a read may import, with the attributes that read. A value that is itself a
#: listed module (``os.path``) is a submodule.
MODULE_ATTRS: dict[str, frozenset[str]] = {
    "json": frozenset({"load", "loads", "dumps", "JSONDecodeError"}),
    "tomllib": frozenset({"load", "loads", "TOMLDecodeError"}),
    "sys": frozenset(
        "stdin stdout stderr argv exit version version_info platform executable maxsize".split()
    ),
    "re": frozenset(
        "search match fullmatch findall finditer sub subn split compile escape "
        "M MULTILINE I IGNORECASE S DOTALL X VERBOSE A ASCII".split()
    ),
    "math": _MATH,
    "os": frozenset(
        "path environ getenv listdir scandir getcwd sep linesep pathsep stat lstat "
        "access R_OK F_OK W_OK X_OK name cpu_count".split()
    ),
    "os.path": frozenset(
        "exists lexists isfile isdir islink ismount isabs expanduser expandvars join "
        "getsize getmtime getatime getctime realpath abspath normpath normcase basename "
        "dirname split splitext splitdrive relpath commonpath commonprefix samefile sep".split()
    ),
    "pathlib": frozenset({"Path", "PurePath", "PurePosixPath", "PosixPath"}),
    "datetime": frozenset({"datetime", "date", "timedelta", "timezone", "UTC"}),
    "collections": frozenset({"Counter", "defaultdict", "OrderedDict", "deque"}),
    "importlib": frozenset({"metadata"}),
    "importlib.metadata": frozenset({"version", "PackageNotFoundError"}),
    "hashlib": frozenset(
        "sha256 sha1 md5 sha512 sha224 sha384 blake2b blake2s".split()
    ),
    "csv": frozenset({"reader", "DictReader"}),
    "itertools": frozenset(
        "chain islice groupby count product permutations combinations accumulate "
        "zip_longest takewhile dropwhile repeat compress filterfalse pairwise batched".split()
    ),
}
#: Attribute names allowed on any value that is not a module: methods and fields that
#: read (of str, dict, list, set, re matches, files open for reading, paths, stat results,
#: dates). ``open`` is allowed only when called, with a read mode; ``replace`` is left out
#: (``Path.replace`` moves a file), as is every writer (``write``, ``unlink``, ``touch``...).
#: Dunder attributes that only name or describe (``type(e).__name__``, #290).
READ_DUNDERS = frozenset(
    {"__name__", "__qualname__", "__doc__", "__version__", "__module__"}
)
#: Safe methods that write when given an argument: ``Path.copy(target)`` (3.14), where
#: ``dict.copy()`` and ``list.copy()`` take none (#289).
ARGLESS_METHODS = frozenset({"copy"})
SAFE_METHODS = frozenset(
    # str
    "split rsplit splitlines strip lstrip rstrip lower upper casefold title capitalize "
    "swapcase startswith endswith find rfind index rindex count join format format_map "
    "partition rpartition isdigit isalpha isalnum isspace isnumeric isdecimal isupper "
    "islower istitle isidentifier removeprefix removesuffix zfill ljust rjust center "
    "encode decode expandtabs "
    # dict, list, set (on values the program made)
    "get items keys values copy setdefault update pop append extend insert sort reverse "
    "add discard union intersection difference symmetric_difference issubset issuperset "
    "isdisjoint "
    # re
    "group groups groupdict start end span search match fullmatch findall finditer sub "
    "subn pattern flags lastindex "
    # files open for reading, sys.stdin
    "read readline readlines readable buffer "
    # paths and directory entries
    "read_text read_bytes exists is_file is_dir is_symlink iterdir glob rglob stat lstat "
    "resolve absolute expanduser home cwd name stem suffix suffixes parent parents parts "
    "anchor as_posix as_uri joinpath with_name with_suffix with_stem relative_to "
    "is_relative_to is_absolute samefile path "
    # dates, versions, numbers, counters
    "now today utcnow fromisoformat fromtimestamp isoformat strftime strptime timestamp "
    "year month day hour minute second microsecond weekday isoweekday days seconds "
    "total_seconds astimezone utc tzinfo date major minor micro real imag bit_length "
    "is_integer most_common elements total hexdigest digest fieldnames".split()
)
#: ``open`` arguments besides the file and the mode.
_OPEN_KEYWORDS = frozenset({"mode", "encoding", "errors", "newline"})
#: Expression nodes whose children are checked the same way.
_COMPOUND = (
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Subscript, ast.Slice,
    ast.List, ast.Tuple, ast.Set, ast.Dict, ast.ListComp, ast.SetComp, ast.DictComp,
    ast.GeneratorExp, ast.JoinedStr, ast.FormattedValue, ast.Starred, ast.Lambda,
)  # fmt: skip
#: Nodes that carry no behaviour of their own.
_INERT = (ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.expr_context)


#: Methods whose result is a string (or bytes), so ``.replace`` on it is ``str.replace``.
_STRING_RESULTS = frozenset(
    "read read_text readline strip lstrip rstrip lower upper casefold title decode format "
    "join replace group as_posix removeprefix removesuffix expandtabs zfill".split()
)


def _string_replace(call: ast.Call) -> bool:
    """``S.replace(OLD, NEW)`` where ``S`` is certainly a string: a literal, an f-string,
    ``str(...)``, or the result of a method in :data:`_STRING_RESULTS`. Anything else may be
    ``Path`` itself (``Path.replace(src, dst)`` moves a file), so ``.replace`` stays refused.

    >>> _string_replace(ast.parse('"a".replace("a", "b")').body[0].value)
    True
    >>> _string_replace(ast.parse('Path.replace("a", "b")').body[0].value)
    False
    """
    func = call.func
    if not (isinstance(func, ast.Attribute) and func.attr == "replace"):
        return False
    if len(call.args) < 2 or any(isinstance(a, ast.Starred) for a in call.args):
        return False
    receiver = func.value
    if isinstance(receiver, ast.Constant):
        return isinstance(receiver.value, (str, bytes))
    if isinstance(receiver, ast.JoinedStr):
        return True
    if isinstance(receiver, ast.Call):
        inner = receiver.func
        if isinstance(inner, ast.Name):
            return inner.id == "str"
        return isinstance(inner, ast.Attribute) and inner.attr in _STRING_RESULTS
    return False


class _Refused(Exception):
    """Why a ``python -c`` program is not a read."""


def python_reads(code: str) -> str:
    """``""`` when the ``python -c`` program *code* only reads, else why not.

    >>> python_reads('import re,sys; m=re.search("x", sys.stdin.read()); sys.exit(0 if m else 1)')
    ''
    >>> python_reads('open("x", "w")'), python_reads('import subprocess')
    ('opens a file for writing', 'imports subprocess')
    >>> python_reads('from pathlib import Path; Path("x").unlink()')
    'uses .unlink'
    >>> python_reads('print("a-b".replace("-", "_"))'), python_reads('import pathlib; pathlib.Path("a").replace("b")')
    ('', 'uses .replace')
    """
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return "does not parse"
    try:
        _Reader(tree).check()
    except _Refused as refused:
        return str(refused)
    return ""


class _Reader:
    """Checks one parsed program against the allowlists; raises :class:`_Refused`."""

    def __init__(self, tree: ast.Module):
        self.tree = tree
        self.modules: dict[str, str] = {}  # name -> module it is bound to
        self.objects: dict[str, str] = {}  # name -> 'module.attr' imported from it
        self.locals: set[str] = set()

    # -- names ---------------------------------------------------------------------

    def _bind(self, table: dict[str, str], name: str, target: str) -> None:
        if name in _BUILTIN_NAMES:
            raise _Refused(f"rebinds {name}")
        bound = self.modules.get(name) or self.objects.get(name)
        if bound is not None and bound != target:
            raise _Refused(f"binds {name} twice")
        table[name] = target

    def _bind_imports(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name not in MODULE_ATTRS:
                        raise _Refused(f"imports {alias.name}")
                    if alias.asname:
                        self._bind(self.modules, alias.asname, alias.name)
                    else:  # `import os.path` binds `os`
                        top = alias.name.split(".")[0]
                        self._bind(self.modules, top, top)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level or module not in MODULE_ATTRS:
                    raise _Refused(f"imports {'.' * node.level}{module}")
                for alias in node.names:
                    if alias.name not in MODULE_ATTRS[module]:
                        raise _Refused(f"imports {module}.{alias.name}")
                    full = f"{module}.{alias.name}"
                    table = self.modules if full in MODULE_ATTRS else self.objects
                    self._bind(table, alias.asname or alias.name, full)

    def _bind_locals(self) -> None:
        names: list[str] = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Name) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                names.append(node.id)
            elif isinstance(node, ast.arg):
                names.append(node.arg)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                names.append(node.name)
        for name in names:
            if name in self.modules or name in self.objects or name in _BUILTIN_NAMES:
                raise _Refused(f"rebinds {name}")
            if name.startswith("__"):
                raise _Refused(f"uses {name}")
        self.locals.update(names)

    def _module(self, node: ast.expr) -> str | None:
        """The module *node* names (``os``, ``os.path``), or ``None``."""
        if isinstance(node, ast.Name):
            return self.modules.get(node.id)
        if isinstance(node, ast.Attribute) and (parent := self._module(node.value)):
            full = f"{parent}.{node.attr}"
            if node.attr in MODULE_ATTRS[parent] and full in MODULE_ATTRS:
                return full
        return None

    # -- statements ----------------------------------------------------------------

    def check(self) -> None:
        self._bind_imports()
        self._bind_locals()
        self._body(self.tree.body)

    def _body(self, statements: Sequence[ast.stmt]) -> None:
        for statement in statements:
            self._statement(statement)

    def _statement(self, s: ast.stmt) -> None:
        if isinstance(
            s, (ast.Import, ast.ImportFrom, ast.Pass, ast.Break, ast.Continue)
        ):
            return  # imports were checked when bound
        if isinstance(s, ast.Expr):
            return self._expr(s.value)
        if isinstance(s, ast.Assign):
            for target in s.targets:
                self._target(target)
            return self._expr(s.value)
        if isinstance(s, ast.AugAssign):
            self._target(s.target)
            return self._expr(s.value)
        if isinstance(s, ast.If):
            self._expr(s.test)
            self._body(s.body)
            return self._body(s.orelse)
        if isinstance(s, ast.For):
            self._target(s.target)
            self._expr(s.iter)
            self._body(s.body)
            return self._body(s.orelse)
        if isinstance(s, ast.With):
            for item in s.items:
                self._expr(item.context_expr)
                if item.optional_vars is not None:
                    self._target(item.optional_vars)
            return self._body(s.body)
        if isinstance(s, ast.Try):
            self._body(s.body)
            for handler in s.handlers:
                if handler.type is not None:
                    self._expr(handler.type)
                self._body(handler.body)
            self._body(s.orelse)
            return self._body(s.finalbody)
        if isinstance(s, ast.Assert):
            self._expr(s.test)
            if s.msg is not None:
                self._expr(s.msg)
            return None
        if isinstance(s, ast.Raise) and s.cause is None and s.exc is not None:
            exc = s.exc.func if isinstance(s.exc, ast.Call) else s.exc
            if isinstance(exc, ast.Name) and exc.id == "SystemExit":
                return self._expr(s.exc)
            raise _Refused("raises something other than SystemExit")
        raise _Refused(f"a {type(s).__name__} statement")

    def _target(self, t: ast.expr) -> None:
        if isinstance(t, ast.Name):
            return None  # bound in _bind_locals, which refused a clash
        if isinstance(t, (ast.Tuple, ast.List)):
            for element in t.elts:
                self._target(element)
            return None
        if isinstance(t, ast.Starred):
            return self._target(t.value)
        if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
            if t.value.id in self.locals:
                return self._expr(t.slice)
        raise _Refused("sets an attribute or an item of something it did not make")

    # -- expressions ---------------------------------------------------------------

    def _expr(self, e: ast.AST, *, called: bool = False, owner: bool = False) -> None:
        """*called*: *e* is the function of a call; *owner*: the value of an attribute."""
        if isinstance(e, ast.Constant):
            return None
        if isinstance(e, ast.Name):
            return self._name(e.id, called=called, owner=owner)
        if isinstance(e, ast.Attribute):
            return self._attribute(e, called=called, owner=owner)
        if isinstance(e, ast.Call):
            return self._call(e)
        if isinstance(e, ast.NamedExpr):
            return self._expr(e.value)
        if isinstance(e, _COMPOUND):
            return self._children(e)
        raise _Refused(f"a {type(e).__name__} expression")

    def _children(self, e: ast.AST) -> None:
        for child in ast.iter_child_nodes(e):
            if isinstance(child, _INERT):
                continue
            if isinstance(child, ast.comprehension):
                self._target(child.target)
                self._expr(child.iter)
                for condition in child.ifs:
                    self._expr(condition)
            elif isinstance(child, ast.arguments):
                for default in [*child.defaults, *child.kw_defaults]:
                    if default is not None:
                        self._expr(default)
            else:
                self._expr(child)

    def _name(self, name: str, *, called: bool, owner: bool) -> None:
        if name in self.locals or name in self.objects:
            return None
        if name in self.modules:
            if owner:
                return None
            raise _Refused(f"passes the module {name} around")
        if name in SAFE_BUILTINS:
            if name == "open" and not called:
                raise _Refused("passes open around")
            return None
        raise _Refused(f"uses {name}")

    def _attribute(self, e: ast.Attribute, *, called: bool, owner: bool) -> None:
        if e.attr in ARGLESS_METHODS and not called:
            raise _Refused(f"passes .{e.attr} around (Path.{e.attr} writes)")
        if e.attr.startswith("_") and e.attr not in READ_DUNDERS:
            raise _Refused(f"uses .{e.attr}")
        if (module := self._module(e.value)) is not None:
            if e.attr not in MODULE_ATTRS[module]:
                raise _Refused(f"uses {module}.{e.attr}")
            if f"{module}.{e.attr}" in MODULE_ATTRS and not owner:
                raise _Refused(f"passes the module {module}.{e.attr} around")
            return None
        if e.attr == "open" and not called:
            raise _Refused("passes .open around")
        if (
            e.attr not in SAFE_METHODS
            and e.attr not in READ_DUNDERS
            and e.attr != "open"
            and not e.attr.startswith("st_")
        ):
            raise _Refused(f"uses .{e.attr}")
        return self._expr(e.value, owner=True)

    def _call(self, e: ast.Call) -> None:
        func = e.func
        if (
            isinstance(func, ast.Name)
            and func.id == "open"
            and func.id not in self.locals
        ):
            self._open_mode(e, mode_at=1)
        elif isinstance(func, ast.Attribute) and func.attr == "open":
            self._open_mode(e, mode_at=0)
        if isinstance(func, ast.Name) and func.id == "type" and len(e.args) != 1:
            raise _Refused("type(...) with other than one argument (makes a class)")
        if (
            isinstance(func, ast.Attribute)
            and func.attr in ARGLESS_METHODS
            and (e.args or e.keywords)
        ):
            raise _Refused(
                f".{func.attr}(...) with an argument (Path.{func.attr} writes)"
            )
        if _string_replace(e):
            self._expr(
                func.value, owner=True
            )  # str.replace(old, new): not Path.replace
        else:
            self._expr(func, called=True)
        for arg in e.args:
            self._expr(arg)
        for keyword in e.keywords:
            self._expr(keyword.value)

    def _open_mode(self, e: ast.Call, *, mode_at: int) -> None:
        """``open(path, mode)`` / ``path.open(mode)``: only a literal read mode."""
        if any(isinstance(a, ast.Starred) for a in e.args) or len(e.args) > mode_at + 1:
            raise _Refused("opens a file with arguments it cannot read")
        modes = [*e.args[mode_at:]]
        for keyword in e.keywords:
            if keyword.arg not in _OPEN_KEYWORDS:
                raise _Refused("opens a file with arguments it cannot read")
            if keyword.arg == "mode":
                modes.append(keyword.value)
        for mode in modes:
            if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
                raise _Refused("opens a file with a mode it cannot read")
            if set(mode.value) & set("wax+"):
                raise _Refused("opens a file for writing")
