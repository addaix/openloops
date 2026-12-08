"""#289's remaining items: gcloud/az read paths, aws operations that write an output file,
and checks that run python with the current folder off ``sys.path``."""

import pytest

from openloops.obligations import CHECK_ENV, check_env, shell_predicate
from openloops.predicate_safety import write_effect


@pytest.mark.parametrize(
    "command",
    [
        "gcloud storage rsync gs://b list-files",
        "gcloud sql instances failover list",
        "gcloud config configurations activate list",
        "az acr build list-x",
        "aws iot-data get-thing-shadow --thing-name t out.json",
        "aws codeartifact get-package-version-asset --domain d out.tgz",
        "aws ebs get-snapshot-block --snapshot-id s out.bin",
        "aws omics get-read-set --id x out.bam",
        "aws newservice get-thing --name t ./out",  # any operation, a file operand
        # clearing what a check runs safely under
        'python3 -E -c "import json"',
        "python3 -Ec 'import json'",
        "python3 -E -m pip list",
        "env -u PYTHONSAFEPATH python3 -c x",
        "env --unset=PATH ls",
        "env -i ls",
        "unset PYTHONSAFEPATH; python3 -c 'import json'",
        "PYTHONSAFEPATH= python3 -c 'import json'",
    ],
)
def test_it_is_refused(command):
    assert write_effect(command)


@pytest.mark.parametrize(
    "command",
    [
        "gcloud compute instances list",
        "gcloud config get-value project",
        "gcloud projects list --format=json",
        "gcloud container clusters list",
        "az account show",
        "az group list -o table",
        "az storage account list",
        "aws ec2 describe-instances --instance-ids i-1 i-2",
        "aws ssm get-parameters --names a b",
        "aws sts get-caller-identity",
        "aws lambda get-function --function-name f --query Code.Location",
        'python3 -c "import json; print(1)"',
        "python3 -EI -c 'import json'",
        "env -u LANG ls",
    ],
)
def test_it_is_still_a_read(command):
    assert write_effect(command) == ""


def test_a_check_runs_with_the_current_folder_off_sys_path(tmp_path, monkeypatch):
    (tmp_path / "json.py").write_text("raise SystemExit(7)\n")
    monkeypatch.chdir(tmp_path)
    assert check_env({})["PYTHONSAFEPATH"] == CHECK_ENV["PYTHONSAFEPATH"]
    import sys

    if sys.version_info < (3, 11):
        pytest.skip("PYTHONSAFEPATH is read by python 3.11+")
    outcome = shell_predicate(f"{sys.executable} -c 'import json'", env={})
    assert outcome.status == 0  # the stdlib json, not the planted one (exit 7)
