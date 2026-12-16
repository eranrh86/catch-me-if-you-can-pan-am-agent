#!/bin/bash
# Remove everything deploy.sh created: the namespace (pod, NLB, EBS volume), then the
# DNS record, certificate, IRSA role and ECR repository.
set -euo pipefail
cd "$(dirname "$0")"
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE="${AWS_PROFILE:-eranrh}" AWS_REGION=us-east-1
eval "$(aws configure export-credentials --format env)"

kubectl delete ns pan-am-agent --ignore-not-found --wait=true
terraform -chdir=terraform init -input=false >/dev/null
terraform -chdir=terraform destroy -input=false -auto-approve -var "lb_hostname=removed"
