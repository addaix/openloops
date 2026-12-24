"""The detector of browser steps with no prompt, and the prompt's one template (ADR-029).
Every text here is invented."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

import openloops
from openloops import tools
from openloops.browser_ask import PLACES, browser_ask
from openloops.browser_prompt import STOP_RULES, browser_prompt
from openloops.task_lint import check_task, repair_task

DATA = Path(openloops.__file__).parent / "data"
PATHS = (
    "The shop needs a second name (Netlify dashboard, site acorn-shop):\n"
    "1. Domains → **Aliases** → Add alias: shop.example.com. Save.\n"
)
PROMPT = browser_prompt("x is on", "https://console.example.com/x", ["Click On."])


@pytest.mark.parametrize(
    "text",
    [
        PATHS,
        "Go to https://dash.cloudflare.com/profile/api-tokens and click Create.",
        "In Figma, rename the team library to Acorn.",
        "At https://dashboard.example.dev/teams, rename the team Oak to Elm.",
        "**Ask:** switch the theme (GitLab → Preferences → Appearance), then tell me.",
        "Open https://console.example.dev/webhooks and press Add.",
        # a word that only looks like a device, or a "no" about something else
        "Go to https://dash.cloudflare.com/x (the Pathfinder zone) and click Save.",
        "At https://dash.cloudflare.com/x, add your phone number and click Save.",
        "At https://dash.cloudflare.com/x, click Save without changing the rest.",
    ],
)
def test_steps_in_a_console_ask_for_a_prompt(text):
    read = browser_ask(text)
    assert (read.verdict, read.prompt, read.decision) == ("sure", "absent", "ask")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "The report is at https://example.com/report, see section 2.",
        "> 1. Go to https://dash.cloudflare.com/x and click Save",
        "```\n1. Go to https://dash.cloudflare.com/x and click Save\n```",
        "<details>\n\nGo to https://dash.cloudflare.com/x and click Save\n\n</details>",
        "| GitLab → Preferences → Appearance | click Save |",
        "- [x] Go to https://dash.cloudflare.com/x and click Save",
        "I opened https://dash.cloudflare.com/x and the record is there.",
        "Do not click Delete at https://dash.cloudflare.com/x.",
        "In System Settings → Displays → Night Shift, turn on the schedule.",
        "In [`app/x.py`](https://github.com/o/r/blob/main/app/x.py), set `y` to 3.",
        "The data flows source → Parser → Store.",
        "The path is AWS S3 → Lambda → DynamoDB → Glue.",
        "Open https://dash.cloudflare.com/login and sign in.",
    ],
)
def test_what_is_not_a_step_for_the_reader_passes(text):
    assert browser_ask(text).decision == "pass"


@pytest.mark.parametrize(
    ("added", "state"),
    [
        (f"**Browser prompt:**\n\n```text\n{PROMPT}\n```", "present"),
        (f"Paste this:\n\n```text\n{PROMPT}\n```", "present"),
        ("**Browser prompt:** none: one tap on your phone", "none"),
        ("The browser prompt above does it.", "present"),
    ],
)
def test_a_prompt_or_a_reason_settles_it(added, state):
    read = browser_ask(f"{PATHS}\n{added}")
    assert (read.prompt, read.decision) == (state, "pass")


def test_a_prompt_without_a_stop_rule_is_still_owed():
    block = "**Browser prompt:**\n\n```text\nOpen https://console.example.com/x and click On.\n```"
    read = browser_ask(f"{PATHS}\n{block}")
    assert (read.prompt, read.decision) == ("unsafe", "ask")


UNSAFE = "```text\nOpen https://console.example.com/x and click Delete. Enter the password.\n```"


@pytest.mark.parametrize(
    "header",
    [
        "Browser prompt (paste the block below):",
        "Prompt for Claude in Chrome:",
        "Chrome prompt, copy the block below:",
        "### Browser prompt",
    ],
)
def test_no_header_makes_an_unsafe_block_pass(header):
    read = browser_ask(f"{PATHS}\n{header}\n\n{UNSAFE}")
    assert (read.prompt, read.decision) == ("unsafe", "ask")


@pytest.mark.parametrize(
    "said",
    [
        "I did not write a Chrome prompt; the steps above are short.",
        "The Browser prompt is missing, see above.",
        "There is no browser prompt yet, sorry.",
        "Ask me if you want a prompt for Claude in Chrome.",
        "```\nopen https://example.net/y failed; stopped, exit code 1\n```",
        "> **Browser prompt:** none: quoted from elsewhere",
    ],
)
def test_talk_of_a_prompt_settles_nothing(said):
    assert browser_ask(f"{PATHS}\n{said}").decision == "ask"


def test_a_prompt_written_as_plain_text_counts():
    text = f"{PATHS}\nFor Claude in Chrome:\n\n{PROMPT}"
    assert browser_ask(text).prompt == "present"


def test_a_stop_word_in_a_note_is_no_prompt():
    text = f"{PATHS}\nThe job stopped with exit code 3, see https://example.net/y"
    assert browser_ask(text, place="note").decision == "ask"


@pytest.mark.parametrize(
    "unit",
    [
        "x ",
        " ",
        "github ",
        ". A",
        "[",
        "→",
        "<!-- ",
        "a/",
        "stop ",
        "https://a.b/ ",
        "```\n",
    ],
)
@pytest.mark.parametrize("place", ["reply", "page"])
def test_hostile_text_is_read_in_bounded_time(unit, place):
    """About 0.1 s each on an idle machine; the bound leaves room for a loaded one."""
    text = "Go to https://dash.cloudflare.com/x" + unit * (100_000 // len(unit)) + "y"
    start = time.process_time()
    browser_ask(text, place=place)
    assert time.process_time() - start < 3


def test_an_html_page_keeps_what_is_quoted_and_what_is_a_step():
    step = "Go to <a href='https://dash.cloudflare.com/x'>the page</a> and click <b>Save</b>"
    page = "<!doctype html><head><title>x</title></head><body>{}</body>"
    assert (
        browser_ask(page.format(f"<ol><li>{step}</li></ol>"), place="page").decision
        == "ask"
    )
    for quoted in ("<blockquote>{}</blockquote>", "<pre>{}</pre>", "<details>{}</details>",
                   "<table><tr><td>{}</td></tr></table>"):  # fmt: skip
        read = browser_ask(page.format(quoted.format(step)), place="page")
        assert read.decision == "pass", quoted
    prompt = f"<ol><li>{step}</li></ol><p>For Claude in Chrome:</p><pre>{PROMPT}</pre>"
    assert browser_ask(page.format(prompt), place="page").prompt == "present"


def test_a_pull_request_counts_only_steps_for_its_reader():
    text = "Go to https://dash.cloudflare.com/x and click Save."
    assert browser_ask(text, place="pr").decision == "pass"
    assert browser_ask(f"**Ask:** {text}", place="pr").decision == "ask"


def test_a_note_may_be_the_prompt_itself():
    assert browser_ask(PROMPT, place="note").prompt == "present"


def test_the_persons_own_apps_are_no_console():
    text = "Open https://admin.example.net/settings and click Save."
    assert browser_ask(text).decision == "ask"
    assert browser_ask(text, own_hosts=("example.net",)).decision == "pass"


def test_an_unknown_place_is_refused():
    with pytest.raises(ValueError, match="place is one of"):
        browser_ask("x", place="letter")
    assert "reply" in PLACES


def test_own_hosts_come_from_the_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENLOOPS_OWN_HOSTS", raising=False)
    config = tmp_path / "config.json"
    monkeypatch.setenv("OPENLOOPS_CONFIG", str(config))
    assert tools._own_hosts() == ()
    config.write_text('{"remind": {"open_url": "https://loops.example.net/x"}}')
    assert tools._own_hosts() == ("loops.example.net",)
    config.write_text('{"browser": {"own_hosts": ["example.net"]}}')
    assert tools._own_hosts() == ("example.net",)
    monkeypatch.setenv("OPENLOOPS_OWN_HOSTS", "a.example, b.example")
    assert tools._own_hosts() == ("a.example", "b.example")


def test_the_lint_warns_and_does_not_refuse_what_only_the_detector_sees():
    found = [f for f in check_task(PATHS) if f.code == "browser-prompt-missing"]
    assert [f.level for f in found] == ["warning"]


@pytest.mark.parametrize(
    "body",
    [
        "**Ask:** x\n1. Go to https://dash.cloudflare.com/x, click Save and comment done",
        "**Ask:** x\n1. Go to http://console.aws.amazon.com/x and click Save.",
        "**Ask:** x\n1. Go to https://dash.cloudflare.com/x and click Save.\n```bash\nls\n```",
        "**Ask:** x\n1. Go to https://dash.cloudflare.com/x in the terminal and click Save.",
        "**Ask:** .\n1. Go to https://dash.cloudflare.com/x and click Save.",
    ],
)
def test_a_body_the_template_would_refuse_is_still_a_finding(body):
    """The draft is lenient: one odd issue must not stop a sweep over all of them."""
    body += "\n**Verify:** `test -f x`"
    found = [
        f for f in check_task(body, ref="o/r#1") if f.code == "browser-prompt-missing"
    ]
    assert [f.level for f in found] == ["error"]
    repair_task(body, ref="o/r#1")


def test_the_advice_and_the_template_come_with_the_reading():
    read = tools.browser_ask(PATHS, own_hosts=[])
    assert "ol browser-prompt" in read["advice"] and STOP_RULES in read["template"]
    assert (
        "body itself" in tools.browser_ask(PATHS, place="note", own_hosts=[])["advice"]
    )
    assert tools.browser_ask("Done.", own_hosts=[])["advice"] == ""


def test_a_step_with_backticks_does_not_break_the_fence():
    field = tools.browser_prompt(
        "x", "https://example.com/x", ["Paste ```a``` and press On"]
    )
    assert field.count("````") == 2
    assert browser_ask(f"{PATHS}\n{field}").prompt == "present"


def _ol(*args, text=""):
    return subprocess.run(
        [sys.executable, "-m", "openloops", *args],
        input=text,
        capture_output=True,
        text=True,
    )


def test_the_command_exits_one_only_when_a_prompt_is_owed():
    asked = _ol("browser-ask", "--place", "comment", text=PATHS)
    assert asked.returncode == 1 and "no Browser prompt" in asked.stdout
    assert _ol("browser-ask", text="All done.").returncode == 0


# ------------------------------------------------------------------ the template


def test_every_prompt_carries_the_stop_rules_and_satisfies_the_detector():
    assert PROMPT.endswith(STOP_RULES)
    assert browser_ask(f"{PATHS}\n```text\n{PROMPT}\n```").decision == "pass"


def test_the_skill_shows_exactly_what_the_template_writes():
    page = DATA / "skills/openloops-needs-human/references/console-asks.md"
    example = (
        page.read_text(encoding="utf-8").split("````markdown\n")[1].split("\n````")[0]
    )
    written = _ol(
        "browser-prompt",
        "ada@example.org is a Viewer of the project example-app",
        "https://console.example.com/projects/example-app/members",
        'Click "Add member".',
        "Enter ada@example.org and choose the role Viewer.",
        'Click "Save", after my OK.',
        "--if-lost",
        "Projects → example-app → Members",
        "--signed-in",
        "owner@example.org",
        "--done-when",
        "ada@example.org is in the list of members, as Viewer, after a reload",
    )
    assert written.stdout.strip() == example


def test_a_prompt_with_a_credential_is_refused():
    key = "ghp_" + "a1B2" * 9
    done = _ol("browser-prompt", "x", "https://console.example.com/x", f"Enter {key}.")
    assert done.returncode != 0 and key not in done.stdout


# ------------------------------------------------------------------ the costs


def test_the_costs_make_asking_right_at_the_measured_precision():
    tomllib = pytest.importorskip("tomllib")
    costs = tomllib.loads((DATA / "costs/browser-ask.toml").read_text())["costs"]

    def cheapest(p):
        return min(
            costs["steps"],
            key=lambda d: p * costs["steps"][d] + (1 - p) * costs["none"][d],
        )

    assert set(costs["steps"]) == set(costs["none"]) == {"ask", "note", "pass"}
    assert cheapest(0.84) == "ask"  # the measured precision of the sure tier
    assert cheapest(0.001) == "pass"
