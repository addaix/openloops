"""#297: shell keywords and reading builtins are not programs the floor cannot read."""

import pytest

from openloops.command_risk import risk_floor
# ------------------------------------------------------- loops and groups that only read (#297)


@pytest.mark.parametrize(
    "command",
    [
        "for f in a b; do echo $f; done",
        'ls | while read f; do wc -l "$f"; done',
        "{ echo a; echo b; }",
        "while read -r l; do echo $l; done < f",
        "if true; then echo a; fi",
        "for f in a; do if [ -f $f ]; then break; fi; done",
        "unset x; echo a",
        "sleep 1 & wait",
    ],
)
def test_a_loop_or_group_that_only_reads_is_run(command):
    assert risk_floor(command) == ("run", [])


@pytest.mark.parametrize(
    "command, level",
    [
        ("for f in a; do python y; done", "show"),
        ("case x in a) python y;; esac", "show"),
        ("{ python y; }", "show"),
        ("{ echo a; } > out", "show"),
        ("for f in a; do rm $f; done", "discuss"),
        ("echo a; done python y", "show"),  # a closing word with words after it
        # with PATH cleared bash runs ./git from the step's folder (#297 review)
        ("unset PATH; git status", "show"),
        ("unset -v PATH; gh pr list -R o/r", "show"),
        ("wait -p PATH; git status", "show"),
        ("wait -n -pPATH", "show"),
        ("unset HOME; gh pr list", "show"),
    ],
)
def test_keywords_never_hide_what_a_loop_runs(command, level):
    assert risk_floor(command)[0] == level
