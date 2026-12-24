"""Tests for :mod:`openloops.held_prs` and its rendering in ``ol owed``."""

import time
from datetime import datetime, timezone

import pytest

from openloops.__main__ import _held_prs_report
from openloops.held_prs import held_prs, hold_reason, hold_waits_on
from openloops.obligations import GhUnavailable

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def _pr(
    number, *, title="Add x", body="", draft=False, created="2026-11-01", updated=None
):
    return {
        "repository": {"nameWithOwner": "me/r"},
        "number": number,
        "title": title,
        "url": f"https://github.com/me/r/pull/{number}",
        "body": body,
        "isDraft": draft,
        "createdAt": f"{created}T00:00:00Z",
        "updatedAt": f"{updated or created}T00:00:00Z",
    }


def test_the_three_hold_markers():
    assert (
        hold_reason(_pr(1, body="Adds x.\n\n**Held:** waits on DNS")) == "waits on DNS"
    )
    assert hold_reason(_pr(2, draft=True)) == "draft"
    assert (
        hold_reason(_pr(3, title="Held: secrets page")) == "title: Held: secrets page"
    )
    assert hold_reason(_pr(4, body="Nothing is held here: just words.")) == ""
    assert hold_reason(_pr(5, title="Held-out validation split")) == ""
    assert hold_reason(_pr(6, body="Held: none")) == ""
    assert (
        hold_reason(_pr(7, title="[Held] secrets page")) == "title: [Held] secrets page"
    )


def test_held_first_then_stalled_and_fresh_unmarked_prs_are_left_out():
    rows = [
        _pr(1, created="2026-12-01"),  # fresh, unmarked: not owed
        _pr(2, created="2026-11-10", updated="2026-11-12"),  # stalled
        _pr(3, body="Held: the owner's design call", created="2026-12-02"),
    ]
    report = held_prs(owners=["me"], prs_source=rows, now=NOW)
    assert report["counts"] == {"held": 1, "stalled": 1, "total": 2}
    assert [(r["kind"], r["number"]) for r in report["rows"]] == [
        ("held", 3),
        ("stalled", 2),
    ]
    assert report["rows"][1]["reason"] == "no Held: line, untouched 21d"


def test_a_failed_listing_is_unknown_never_empty():
    def broken(**_):
        raise GhUnavailable("gh: not logged in")

    report = held_prs(owners=["me"], prs_source=broken, now=NOW)
    assert (report["listed"], report["error"]) == (False, "gh: not logged in")
    assert _held_prs_report(report) == "PRs ?  could not check - gh: not logged in"


def test_the_rendering_names_each_reason():
    text = _held_prs_report(
        held_prs(owners=["me"], prs_source=[_pr(7, draft=True)], now=NOW)
    )
    assert "1 held for you, 0 stalled" in text
    assert "me/r#7" in text and "why: draft" in text


def test_ol_owed_prints_the_pr_section_and_no_prs_leaves_it_out(monkeypatch, capsys):
    from openloops import tools
    from openloops.__main__ import main

    monkeypatch.setattr(
        tools, "owed", lambda **kw: {"listed": False, "error": "offline"}
    )
    monkeypatch.setattr(
        tools,
        "held_prs",
        lambda **kw: held_prs(
            prs_source=[_pr(9, draft=True)],
            now=NOW,
            owners=["me"],
            stale_days=kw["stale_days"],
        ),
    )
    main(["owed"])
    assert "me/r#9" in capsys.readouterr().out
    main(["owed", "--no-prs"])
    assert "me/r#9" not in capsys.readouterr().out


def test_owners_that_cannot_be_resolved_read_unknown(monkeypatch):
    import sys

    module = sys.modules[
        "openloops.held_prs"
    ]  # the package's `held_prs` name is the function

    def unresolved():
        raise GhUnavailable("no owners to search")

    monkeypatch.setattr(module, "configured_owners", unresolved)
    assert held_prs(prs_source=[], now=NOW)["listed"] is False


@pytest.mark.parametrize(
    "line, words",
    [
        ("Waits-On: owner", ["owner"]),
        ("**Waits-On:** Owner.", ["owner"]),
        ("- waits-on: the owner (a design call)", ["owner"]),
        ("> Waits-On : ci, release", ["ci", "release"]),
        ("Waits-On: `upstream`, upstream", ["upstream"]),
        ("Waits-On: session (one, or two)\r", ["session"]),
        ("Waits-On: owner \u2014 a design call, by ear", ["owner"]),
        ("Waits-On: ci - the Windows job", ["ci"]),
        ("Waits-On: someone\nWaits-On: ci", ["ci"]),
        # unknown is said as unknown, never guessed from the wording
        ("Waits-On: not the owner", []),
        ("Waits-On: neither ci, owner, nor upstream", []),
        ("Waits-On: anyone but the session, owner", []),
        ("Waits-On: owner, Bob", []),
        ("Waits-On: owner | session | ci | release | upstream", []),
        ("Waits-On:", []),
        ("Waits-On:\nowner", []),
        ("It waits-on: owner", []),
    ],
)
def test_the_line_that_says_who_a_hold_waits_on(line, words):
    body = f"Adds x.\n\nHeld: a reason\n{line}\n"
    assert hold_waits_on(_pr(1, body=body)) == words
    assert hold_reason(_pr(1, body=body)) == "a reason"  # read as before


@pytest.mark.parametrize(
    "example",
    [
        "```\nHeld: why\nWaits-On: owner\n```",
        "    Waits-On: owner",
        "<!--\nWaits-On: owner\n-->",
    ],
)
def test_a_quoted_example_names_nobody(example):
    pr = _pr(1, body=f"Write:\n\n{example}\n\nHeld: red job\nWaits-On: ci\n")
    assert hold_waits_on(pr) == ["ci"]
    assert hold_waits_on(_pr(1, body=example)) == []


def test_a_body_with_windows_line_ends_reads_the_same():
    held = _pr(1, body="Held: a design call\r\nWaits-On: owner\r\n")
    assert hold_reason(held) == "a design call"
    text = _held_prs_report(held_prs(owners=["me"], prs_source=[held], now=NOW))
    assert "why: a design call (waits on: owner)" in text and "\r" not in text
    assert hold_reason(_pr(1, body="Held: none\r\n")) == ""


def test_each_row_says_who_it_waits_on_and_the_report_shows_it():
    rows = [
        _pr(1, body="Held: a name\nWaits-On: owner"),
        _pr(2, body="Held: waits on the owner"),
        _pr(3, draft=True, body="Waits-On: ci"),
        _pr(4, body="Waits-On: ci"),  # who, with no hold: only stalled
    ]
    report = held_prs(owners=["me"], prs_source=rows, now=NOW)
    said = {r["number"]: (r["kind"], r["waits_on"]) for r in report["rows"]}
    assert said == {
        1: ("held", ["owner"]),
        2: ("held", []),
        3: ("held", ["ci"]),
        4: ("stalled", []),
    }
    text = _held_prs_report(report)
    assert "why: a name (waits on: owner)" in text
    assert "why: waits on the owner\n" in text


def test_a_long_run_of_line_starts_takes_linear_time():
    for unit in ("> ", "- ", "*", "waits-on ", "waits-on: (", "<!--", "```\n", "~~~\n", "`", "~", "```a\n", "> ```\n"):
        body = (unit * 65_000)[:65_000]
        start = time.perf_counter()
        hold_waits_on({"body": body})
        assert time.perf_counter() - start < 2, unit
