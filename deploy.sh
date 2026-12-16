#!/bin/bash
# Build and deploy the Pan Am agent to eran-eks1 (your AWS account, us-east-1).
#   ./deploy.sh                       open to your current public IP only
#   SOURCE_IPS="1.2.3.4/32,5.6.7.8/32" ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

# Stale AWS keys in the shell environment would override the SSO profile.
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE="${AWS_PROFILE:-eranrh}" AWS_REGION=us-east-1
eval "$(aws configure export-credentials --format env)"  # terraform ignores SSO otherwise

SOURCE_IPS="${SOURCE_IPS:-$(curl -s https://api.ipify.org)/32}"
VERSION="${VERSION:-$(date +%Y%m%d-%H%M%S)}"
GIT_SHA="${GIT_SHA:-$(git rev-parse HEAD 2>/dev/null || echo unknown)}"  # Datadog Source Code Integration
SOURCE_RANGES="[\"${SOURCE_IPS//,/\",\"}\"]"

echo "== terraform: ECR, IRSA role, certificate"
terraform -chdir=terraform init -input=false >/dev/null
terraform -chdir=terraform apply -input=false -auto-approve \
  -var "lb_hostname=$(kubectl -n pan-am-agent get svc pan-am-agent -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)"
REPO=$(terraform -chdir=terraform output -raw ecr_repository_url)
ROLE_ARN=$(terraform -chdir=terraform output -raw role_arn)
CERT_ARN=$(terraform -chdir=terraform output -raw certificate_arn)
IMAGE="$REPO:$VERSION"

echo "== image $IMAGE (built in CodeBuild, arm64)"
BUCKET=$(terraform -chdir=terraform output -raw build_bucket)
ZIP=$(mktemp -t pan-am-agent).zip
zip -qr "$ZIP" Dockerfile requirements.txt app -x '*/__pycache__/*'
aws s3 cp --quiet "$ZIP" "s3://$BUCKET/source.zip"
rm -f "$ZIP"
BUILD_ID=$(aws codebuild start-build --project-name pan-am-agent \
  --environment-variables-override "name=IMAGE,value=$IMAGE,type=PLAINTEXT" \
  --query build.id --output text)
while :; do
  STATUS=$(aws codebuild batch-get-builds --ids "$BUILD_ID" --query 'builds[0].buildStatus' --output text)
  [ "$STATUS" != IN_PROGRESS ] && break
  sleep 10
done
if [ "$STATUS" != SUCCEEDED ]; then
  echo "image build $STATUS; logs:"
  aws logs tail "/aws/codebuild/pan-am-agent" --since 30m | tail -40
  exit 1
fi

echo "== kubernetes"
kubectl get ns pan-am-agent >/dev/null 2>&1 || kubectl create ns pan-am-agent
# The login password is static: kept in .app-password (git-ignored), created once if missing.
if [ ! -s .app-password ]; then
  (umask 077; openssl rand -base64 18 | tr -d '/+=\n' > .app-password)
  echo "   created the login password (user frank) in .app-password"
fi
kubectl -n pan-am-agent create secret generic pan-am-agent --from-file=APP_PASSWORD=.app-password \
  --dry-run=client -o yaml | kubectl apply -f -
sed -e "s|\${IMAGE}|$IMAGE|g" -e "s|\${ROLE_ARN}|$ROLE_ARN|g" -e "s|\${CERT_ARN}|$CERT_ARN|g" \
    -e "s|\${SOURCE_RANGES}|$SOURCE_RANGES|g" -e "s|\${VERSION}|$VERSION|g" -e "s|\${GIT_SHA}|$GIT_SHA|g" k8s/app.yaml | kubectl apply -f -
kubectl -n pan-am-agent rollout status deploy/pan-am-agent --timeout=300s

echo "== waiting for the load balancer"
for _ in $(seq 60); do
  LB=$(kubectl -n pan-am-agent get svc pan-am-agent -o jsonpath='{.status.loadBalancer.ingress[0].hostname}')
  [ -n "$LB" ] && break
  sleep 5
done
[ -n "$LB" ] || { echo "no load balancer hostname after 5 minutes"; exit 1; }

echo "== DNS: $(terraform -chdir=terraform output -raw url) -> $LB"
terraform -chdir=terraform apply -input=false -auto-approve -var "lb_hostname=$LB" >/dev/null
echo "Done: $(terraform -chdir=terraform output -raw url)  (open to $SOURCE_IPS)"
