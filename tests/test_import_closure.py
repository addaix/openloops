"""No module that the package's ``__init__`` imports may import the package itself at its
top level (``from openloops import x``): the deterministic form of ``test_import_race``.

``from openloops import x`` imports ``openloops`` first, and while another thread is still
running the package's ``__init__``, Python makes that import wait for it. If that thread
in turn waits for a module this thread is loading (``__init__`` -> ``obligations`` ->
``predicate_safety`` -> ``from openloops import ...``), the two deadlock and CPython hands
one of them a half-built module. ``from openloops.x import name`` and ``import openloops.x
as x`` import only the submodule and never wait on the package. The race itself is rare
on a fast machine, so this test reads the imports instead of racing.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "openloops"


def _top_level_imports(module: str) -> tuple[set[str], list[str]]:
    """The submodules *module* imports at its top level, and its imports of the package."""
    path = PACKAGE / (module.replace(".", "/") + ".py")
    if not path.exists():
        path = PACKAGE / module.replace(".", "/") / "__init__.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    submodules: set[str] = set()
    of_package: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "openloops":
                of_package.append(ast.unparse(node))
                submodules.update(alias.name for alias in node.names)
            elif node.module.startswith("openloops."):
                submodules.add(node.module.removeprefix("openloops.").split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level:
            of_package.append(ast.unparse(node))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("openloops."):
                    submodules.add(alias.name.removeprefix("openloops.").split(".")[0])
    return submodules, of_package


def test_nothing_the_package_init_loads_imports_the_package_itself():
    seen: set[str] = set()
    todo, offenders = list(_top_level_imports("__init__")[0]), []
    while todo:
        module = todo.pop()
        if module in seen or not (
            (PACKAGE / f"{module}.py").exists() or (PACKAGE / module).is_dir()
        ):
            continue
        seen.add(module)
        submodules, of_package = _top_level_imports(module)
        offenders += [f"{module}: {line}" for line in of_package]
        todo += submodules
    assert "predicate_safety" in seen  # the closure really was walked
    assert not offenders, offenders
