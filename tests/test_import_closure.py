"""The package's ``__init__`` imports none of its submodules: it names them, and PEP 562's
``__getattr__`` loads each on first use (#93).

``from openloops.obligations import owed`` takes ``openloops.obligations``'s import lock and
only then imports the package. If another thread is running an ``__init__`` that imports
``obligations``, each waits for the other's lock and CPython hands one of them a half-built
module (``cannot import name 'DFLT_LIST_TIMEOUT' from partially initialized module``). An
``__init__`` that loads nothing cannot be part of that cycle. ``test_import_race`` shows
the deadlock itself; this test reads the imports, so it fails on the first eager one.
"""

from __future__ import annotations

import ast
from pathlib import Path

import openloops

INIT = Path(openloops.__file__)


def _runtime_imports(tree: ast.Module) -> list[str]:
    """The ``openloops`` imports ``__init__`` runs (those under ``if TYPE_CHECKING:`` do not)."""
    found = []
    for node in tree.body:
        if isinstance(node, ast.If) and ast.unparse(node.test) == "TYPE_CHECKING":
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.ImportFrom) and (
                sub.level or (sub.module or "").startswith("openloops")
            ):
                found.append(ast.unparse(sub))
            elif isinstance(sub, ast.Import) and any(
                a.name.startswith("openloops") for a in sub.names
            ):
                found.append(ast.unparse(sub))
    return found


def _type_checking_names(tree: ast.Module) -> dict[str, str]:
    names = {}
    for node in tree.body:
        if isinstance(node, ast.If) and ast.unparse(node.test) == "TYPE_CHECKING":
            for sub in node.body:
                if isinstance(sub, ast.ImportFrom):
                    for alias in sub.names:
                        names[alias.asname or alias.name] = sub.module.split(".", 1)[1]
    return names


def test_init_imports_no_submodule_at_import_time():
    tree = ast.parse(INIT.read_text(encoding="utf-8"))
    imports = [line for line in _runtime_imports(tree) if "import_module" not in line]
    # `__getattr__` imports inside its body when a name is asked for: that is the point
    top_level = [
        ast.unparse(n)
        for n in tree.body
        if isinstance(n, (ast.Import, ast.ImportFrom)) and ast.unparse(n) in imports
    ]
    assert not top_level, top_level


def test_every_public_name_is_mapped_and_resolves():
    assert set(openloops.__all__) == set(openloops._MODULE_OF)
    for name in openloops.__all__:
        assert getattr(openloops, name) is not None, name
    assert set(openloops.__all__) <= set(dir(openloops))


def test_the_type_checking_imports_match_the_map():
    tree = ast.parse(INIT.read_text(encoding="utf-8"))
    assert _type_checking_names(tree) == openloops._MODULE_OF


def test_a_submodule_does_not_hide_the_function_of_its_name():
    import openloops.exchanges  # noqa: F401
    import openloops.held_prs  # noqa: F401

    assert callable(openloops.exchanges) and callable(openloops.held_prs)
    assert openloops.exchanges.__module__ == "openloops.exchanges"


def test_a_patch_of_a_submodule_does_not_stay_behind_in_the_package():
    from unittest import mock

    import openloops.obligations as obligations

    real = obligations.owed
    with mock.patch("openloops.obligations.owed") as fake:
        assert openloops.owed is fake
    assert openloops.owed is real


def test_private_submodules_and_odd_names():
    assert openloops._sync.__name__ == "openloops._sync"
    assert not hasattr(openloops, "obligations.x")
    assert not hasattr(openloops, "no_such_thing")
    assert {"obligations", "tools"} <= set(dir(openloops))


def test_assigning_a_module_to_a_public_name_is_kept():
    import types
    from unittest import mock

    fake = types.ModuleType("fake")
    with mock.patch("openloops.held_prs", fake):
        assert openloops.held_prs is fake
    assert callable(openloops.held_prs)
