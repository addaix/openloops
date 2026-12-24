"""The risk floor's argument-aware reads (READ_FORMS): a program the floor cannot read in
general may read in one form, checked word by word (``crowsnest config get KEY``: prints one
config value, exit 0/1/2, writes nothing). Any other use of that program stays ``show``.

And ``env CMD``: ``env`` reads only on its own; the program it runs is judged like any.
"""

import pytest

from openloops.command_risk import risk_floor

RUN = [
    "crowsnest config get guard.recent_days",
    "crowsnest config get courier.deliver_hosts --quiet",
    "crowsnest config get courier.owner_keys.claude-ai --quiet",
    "crowsnest config get guard.recent_days --json",
    "crowsnest config get guard.recent_days --config ~/c.toml",
    "crowsnest config get guard.recent_days --config=~/c.toml --quiet",
    "crowsnest config get a.b --quiet && echo set",
    '[ "$(crowsnest config get guard.recent_days)" = 3 ]',
    "crowsnest config get -h",
    "crowsnest --help",
    "env",
    "env | grep -c PATH",
    "env -0",
    "notices channels",
    "notices status n-1",
    "notices route 'x' --kind next",
    # #402: names and lengths only, never a value
    "priv secrets names",
    "priv secrets names --on mac tw iq",
    "priv secrets names -o tw",
    "priv secrets names --on=iq",
    "priv secrets check OPENAI_KEY --on mac tw",
    "priv secrets check --source tw -n GH_TOKEN",
    "priv secrets names | grep -q '^local *ANTHROPIC_API_KEY '",
    "priv secrets check",
    "priv secrets check PROMPT_KEY --source prompter",
]

SHOW = [
    "crowsnest",
    "crowsnest config",
    "crowsnest config get a.b c.d",
    "crowsnest config get a.b --frobnicate",
    "crowsnest config get a.b --config",
    "crowsnest get config a.b",
    "crowsnest claims o/r#1",
    "crowsnest triage",
    "crowsnest spawn x",
    "crowsnest config get a.b && crowsnest release o/r#1",
    "crowsnest --help config get a.b",
    "/opt/bin/crowsnest claim o/r#1",
    # env runs the program after it
    "env python x.py",
    "env A=1 python x.py",
    "env -i HOME=/x python x.py",
    "env -u X crowsnest spawn x",
    "env -- python x.py",
    "env -S 'python x.py'",
    # found by the adversarial review: argcomplete's variables make any argcomplete CLI
    # (crowsnest is one) overwrite a file with its completions
    "_ARGCOMPLETE=1 _ARGCOMPLETE_STDOUT_FILENAME=~/.zshrc COMP_LINE='crowsnest ' COMP_POINT=10 crowsnest config get a",
    "env _ARGCOMPLETE=1 _ARGCOMPLETE_STDOUT_FILENAME=f crowsnest -h",
    "_ARGCOMPLETE=1 crowsnest --help",
    "PYTHONPERFSUPPORT=1 crowsnest config get a",
    # a program given by path is whatever file sits there
    "./crowsnest config get a",
    "/tmp/evil/crowsnest config get a",
    "./ls",
    "./cat x",
    "env ./ls",
    "notices send x",
    "notices tick",
    "notices retract n-1",
    "notices poll",
    "notices hook",
    "notices",
    # #402: the verbs beside `names` that change secrets stay shown
    "priv secrets push",
    "priv secrets push --on tw",
    "priv secrets rotate-ssh-key",
    "priv secrets",
    "priv secrets names && priv secrets push",
    # #402 review: these source (run) the file they name
    "priv secrets names --file local:/x/.env",
    "priv secrets names -f local:/tmp/x.sh",
    "priv secrets names --file=local:/tmp/x.sh",
    "priv secrets names -flocal:/tmp/x.sh",
    "priv secrets names --on local:/tmp/x.sh",
    "priv secrets names --on=local:/tmp/x.sh",
    "priv secrets names --on mac local:/tmp/x.sh",
    "priv secrets names -olocal:/tmp/x.sh",
    "priv secrets names --fi local:/tmp/x.sh",
    "priv secrets check X --on local:/tmp/x.sh",
    "priv secrets check X --source local:/tmp/x.sh",
    "priv secrets check ../x",
    # #443: waits at the terminal for the value
    "priv secrets check NAME --source prompt --on tw",
    "priv secrets check NAME --source=prompt",
    "priv secrets check NAME -s prompt",
    "priv secrets names --something-new",
    "priv pkg add-package x",
]


@pytest.mark.parametrize("command", RUN)
def test_a_read_form_runs(command):
    assert risk_floor(command) == ("run", []), (command, risk_floor(command))


@pytest.mark.parametrize("command", SHOW)
def test_any_other_form_is_shown(command):
    assert risk_floor(command)[0] != "run", command


def test_the_owner_verify_shapes_name_only_ssh_now():
    """Verify lines that read crowsnest's config and also check another machine over ssh:
    crowsnest is no longer what the floor cannot read; ssh still is."""
    level, reasons = risk_floor(
        "crowsnest config get a.b --quiet && ssh h 'crowsnest post --help' >/dev/null"
    )
    assert level == "show" and not any("crowsnest" in r for r in reasons), reasons
