"""What a comment shows depends on who can read it: the person's own words and commands only
in a private repository nobody else has access to. An organisation's members count, an
answer that cannot be read counts as shared, and the result row keeps the text."""

import json

import pytest

from openloops import closer
from test_other_readers import NOW, REF, Org

#: What the person or a script said; none of it may stand in a neutral comment.
OWN_WORDS = ("rotate --host db7", "test -f done", "the budget", "sell the boat", "ana-bot")

WHO = [
    (dict(), True),
    (dict(members=("Me", "ana")), False),
    (dict(listed=False), False),
    (dict(members=()), False),
]


class Desk(Org):
    """An :class:`Org` that keeps the comments and can be public."""

    def __init__(self, *, public=False, **who):
        super().__init__(**who)
        self.public, self.said = public, []

    def __call__(self, args, *, input=None):
        status, out = super().__call__(args, input=input)
        if list(args[:2]) == ["issue", "comment"]:
            self.said.append(input)
        if list(args[:2]) == ["repo", "view"] and self.public:
            return 0, "PUBLIC\n"
        return status, out


def _kw(gh):
    return {"gh": gh, "owners": ("org",), "login": "me", "shared_repos": ()}


def _ran(gh, status=0, **kw):
    kw = {"ran": "rotate --host db7", **kw}
    answers = lambda command: closer.PredicateOutcome(status)  # noqa: E731
    return closer.report(REF, attempt="a", run_check=answers, **_kw(gh), **kw)


def _failed(gh):
    return _ran(gh, status=1)


def _stuck(gh):
    return closer.task_done(REF, outcome="blocked", note="the budget", by="ana-bot", now=NOW, **_kw(gh))


def _checked(gh, **kw):
    return closer.record_check(
        REF, "needs-edit", note="the budget", proposal="sell the boat", by="ana-bot",
        now=NOW, **_kw(gh), **kw,
    )  # fmt: skip


def _decided(gh, **item):
    items = [{"id": REF, "decision": "sell the boat", "next": "the budget", **item}]
    (row,) = closer.record_decisions(items, batch="b", **_kw(gh))
    return row


def _put_off(gh):
    return closer.icebox_issue(REF, until="90d", why="the budget", now=NOW, **_kw(gh))


WRITERS = [_ran, _failed, _stuck, _checked, _decided, _put_off]


@pytest.mark.parametrize("write", WRITERS)
@pytest.mark.parametrize("who, shown", WHO)
def test_a_comment_shows_the_persons_words_only_where_nobody_else_reads(write, who, shown):
    gh = Desk(**who)
    row = write(gh)
    assert row["action"] not in ("refused", "error", "skipped"), row
    (comment,) = gh.said
    assert any(words in comment for words in OWN_WORDS) is shown, comment


@pytest.mark.parametrize("write", WRITERS)
def test_where_others_read_the_comment_is_the_one_of_a_public_repository(write):
    shared, public = Desk(members=("Me", "ana")), Desk(public=True)
    write(shared), write(public)
    assert shared.said == public.said and len(public.said) == 1


@pytest.mark.parametrize("write", WRITERS)
def test_a_moved_issue_is_worded_for_the_repository_it_lives_in(write):
    moved = dict(members=("Me", "ana"), url="org/team#3")
    there, here = Desk(**moved, alone=("org/private",)), Desk(**moved, alone=("org/team",))
    write(there), write(here)
    assert not any(words in there.said[0] for words in OWN_WORDS)
    assert any(words in here.said[0] for words in OWN_WORDS)


def test_the_result_keeps_what_the_comment_leaves_out():
    shared = dict(members=("Me", "ana"))
    assert _ran(Desk(**shared))["check"] == "test -f done"
    stuck, checked, decided = (w(Desk(**shared)) for w in (_stuck, _checked, _decided))
    assert stuck["note"] == checked["note"] == decided["next"] == "the budget"
    assert checked["proposal_text"] == decided["decision"] == "sell the boat"
    for row in (stuck, checked, decided):
        assert closer.LEFT_OUT in row["reason"]
    for write in (_stuck, _checked, _decided):
        assert closer.LEFT_OUT not in write(Desk())["reason"]


def test_the_icebox_keeps_the_reason_its_comment_leaves_out():
    row = _put_off(Desk(members=("Me", "ana")))
    assert row["why"] == "the budget" and closer.LEFT_OUT in row["reason"]
    assert closer.LEFT_OUT not in _put_off(Desk())["reason"]
    gh = Desk(members=("Me", "ana"))
    row = closer.icebox_issue(REF, until="90d", now=NOW, **_kw(gh))
    assert closer.LEFT_OUT not in row["reason"]  # no reason was given


def test_a_step_is_named_by_its_label_where_others_read():
    gh = Desk(members=("Me", "ana"))
    _ran(gh, ran_label="step s3 of run plan p")
    assert "step s3 of run plan p" in gh.said[0]


def test_who_reported_is_left_out_with_the_note():
    shared, alone = Desk(members=("Me", "ana")), Desk()
    who = {shared: dict(members=("Me", "ana")), alone: {}}
    for gh in who:
        row = closer.task_done(REF, outcome="needs-owner", by="ana-bot", now=NOW, **_kw(gh))
        assert row["by"] == "ana-bot"
        assert (closer.LEFT_OUT in row["reason"]) is (gh is shared)
        check = closer.record_check(REF, "done", by="ana-bot", now=NOW, **_kw(Desk(**who[gh])))
        assert check["by"] == "ana-bot"
        assert (closer.LEFT_OUT in check["reason"]) is (gh is shared)
    assert "ana-bot" not in shared.said[0] and "ana-bot" in alone.said[0]


def test_a_callers_own_template_that_names_the_decision_is_not_called_left_out():
    gh = Desk(members=("Me", "ana"))
    item = {"id": REF, "decision": "sell the boat"}
    (row,) = closer.record_decisions(
        [item], batch="b", template_public="Settled: {decision}", **_kw(gh)
    )
    assert "sell the boat" in gh.said[0] and row["reason"] == "recorded"
    # words of the neutral text itself: still said to be left out
    row = _decided(Desk(members=("Me", "ana")), decision="elsewhere")
    assert closer.LEFT_OUT in row["reason"]


def test_a_check_with_nothing_to_leave_out_does_not_say_so():
    row = closer.record_check(REF, "still-needed", now=NOW, **_kw(Desk(members=("Me", "a"))))
    assert row["reason"] == "checked: still-needed"


def test_a_decisions_own_public_line_is_used_wherever_others_read():
    line = "Settled; the next release has it."
    shared, alone = Desk(members=("Me", "ana")), Desk()
    _decided(shared, public=line), _decided(alone, public=line)
    assert shared.said[0].startswith(line) and "sell the boat" not in shared.said[0]
    assert "sell the boat" in alone.said[0] and line not in alone.said[0]


def test_a_dry_run_shows_the_comment_that_would_be_posted():
    shared = dict(members=("Me", "ana"))
    for write in (_ran, _checked):
        dry, wet = Desk(**shared), Desk(**shared)
        row = write(dry, dry_run=True)
        write(wet)
        assert row["comment"] == wet.said[0] and not dry.writes
        assert json.dumps(row)  # still flat and JSON-ready
