"""Cluster, cloud and hosting CLIs are default-deny, with a read-verb allowlist (#272)."""

import pytest

from openloops.predicate_safety import write_effect

WRITES = [
    # the issue's cases
    "kubectl rollout restart deploy/x",
    "kubectl delete pod x",
    "helm upgrade x y",
    "terraform apply",
    "pulumi up",
    "aws s3 rm s3://b/x",
    "aws lambda invoke --function-name f o",
    "gcloud compute instances delete x",
    "gsutil rm gs://b/x",
    "az group delete -n x",
    "flyctl deploy",
    "fly deploy",
    "firebase deploy",
    "vercel --prod",
    "vercel",
    # the honest mistake the issue names: a write next to a read
    "kubectl rollout restart deploy/x && kubectl get pods",
    # verbs and shapes nobody listed
    "kubectl apply -f x.yaml",
    "kubectl exec -it pod -- sh",
    "kubectl --context prod scale deploy/x --replicas=0",
    "kubectl -n x rollout undo deploy/y",
    "kubectl auth reconcile -f r.yaml",
    "kubectl config use-context prod",
    "helm install a b",
    "helm uninstall a",
    "helm rollback a 1",
    "helm repo add x https://y",
    "terraform destroy",
    "terraform init",
    "terraform state rm a.b",
    "terraform workspace select prod",
    "terraform plan -out=plan.bin",
    "terraform -chdir=infra apply",
    "pulumi destroy",
    "pulumi stack rm x",
    "aws ec2 terminate-instances --instance-ids i-1",
    "aws s3 cp x s3://b/x",
    "aws s3 sync . s3://b",
    "aws s3api get-object --bucket b --key k out",
    "aws s3api put-object --bucket b --key k",
    "aws --profile p ec2 stop-instances --instance-ids i",
    "aws configure set region x",
    "aws ssm start-session --target i",
    "aws ec2",
    "gcloud compute instances create x",
    "gcloud compute instances delete list",  # an instance named like a read verb
    "gcloud app deploy",
    "gcloud container clusters get-credentials c",
    "gcloud compute ssh vm --command ls",
    "gcloud config set project x",
    "az vm start -n x",
    "az group delete --name show",
    "az rest --method DELETE --url x",
    "gsutil cp a gs://b/a",
    "gsutil rsync -d a gs://b",
    "fly secrets set A=b",
    "fly scale count 0",
    "fly apps destroy x",
    "firebase hosting:disable",
    "vercel env add X",
    "vercel rm x",
    "vercel --prod --yes",
    # an option's value must never be read as the verb
    "kubectl --mystery get delete pod x",
    "aws --mystery describe-x ec2 terminate-instances",
]
READS = [
    "kubectl get pods",
    "kubectl get pods -n x -o json",
    "kubectl -n x get deploy/y -o jsonpath='{.status.readyReplicas}'",
    "kubectl --context c describe node n",
    "kubectl logs deploy/x --tail=20",
    "kubectl top pods",
    "kubectl version --client",
    "kubectl config view",
    "kubectl config current-context",
    "kubectl auth can-i delete pods",
    "kubectl rollout status deploy/x",
    "kubectl rollout history deploy/x",
    "kubectl api-resources",
    "helm list -A",
    "helm status x -n y",
    "helm get values x",
    "helm history x",
    "helm show chart repo/x",
    "helm version",
    "terraform show",
    "terraform output -json",
    # `terraform plan` runs `data "external"` programs and takes the state lock (#289)
    "terraform validate",
    "terraform validate",
    "terraform version",
    "terraform state list",
    "terraform workspace show",
    "pulumi stack ls",
    "pulumi stack output url",
    "pulumi whoami",
    "aws s3 ls s3://b/",
    "aws ec2 describe-instances --region us-east-1 --output json",
    "aws --profile p lambda list-functions",
    "aws sts get-caller-identity",
    "aws s3api list-objects-v2 --bucket b",
    "aws s3api head-object --bucket b --key k",
    "aws dynamodb get-item --table-name t --key '{}'",
    "aws configure get region",
    "aws --version",
    "gcloud compute instances list --format=json",
    "gcloud compute instances describe x --zone z",
    "gcloud config list",
    "gcloud auth list",
    "gcloud projects describe p",
    "az group show -n x",
    "az vm list -g g -o table",
    "az account show",
    "gsutil ls gs://b",
    "gsutil cat gs://b/x",
    "fly status -a x",
    "flyctl releases -a x",
    "fly apps list",
    "firebase projects:list",
    "vercel ls",
    "vercel inspect x",
    "vercel env ls",
    "vercel whoami",
]


@pytest.mark.parametrize("command", WRITES)
def test_a_cloud_cli_write_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", READS)
def test_a_cloud_cli_read_still_runs(command):
    assert write_effect(command) == "", (command, write_effect(command))


# What an independent review found passing as a read (each a write or a program run).
REVIEWED_WRITES = [
    "kubectl cluster-info dump --output-directory=/tmp/x",
    "kubectl get pods --kubeconfig=/dev/stdin",
    "helm --kubeconfig /tmp/evil list",
    "aws apigateway get-export --rest-api-id a --stage-name s --export-type swagger /tmp/out.json",
    "aws glacier get-job-output --account-id - --vault-name v --job-id j /tmp/out",
    "aws cognito-identity get-id --identity-pool-id x",
    "terraform plan --out=/tmp/plan",
    "terraform plan -generate-config-out=/tmp/gen.tf",
    "terraform providers lock",
    "terraform providers mirror /tmp/m",
    "pulumi preview",
    "pulumi stack graph /tmp/g.dot",
    "fly version upgrade",
    "flyctl version upgrade",
    "gcloud --flatten list compute instances delete vm1",
    "gcloud compute instances add-metadata list --metadata=k=v",
    "gcloud projects add-iam-policy-binding list --member=x --role=roles/owner",
    "gcloud pubsub subscriptions pull list-sub --auto-ack",
    "gcloud sql instances patch list --tier=x",
    "gcloud secrets versions destroy list --secret=s",
]


@pytest.mark.parametrize("command", REVIEWED_WRITES)
def test_a_reviewed_bypass_is_refused(command):
    assert write_effect(command) != "", command


def test_the_bare_forms_of_the_narrowed_verbs_still_read():
    for command in (
        "fly version",
        "kubectl cluster-info",
        "terraform providers schema -json",
        "helm repo ls",
    ):
        assert write_effect(command) == "", command
