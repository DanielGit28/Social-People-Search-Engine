#!/usr/bin/env bash
# Runs on your machine, against the environment in infra/terraform/demo (after `make cloud-up`).
#   cloud.sh deploy          build + push the image, upload the frontend, start/update the host
#   cloud.sh web             frontend only: build, upload to S3, invalidate CloudFront
#   cloud.sh seed USERS      seed the cloud database (default 200000) - takes ~15 min
#   cloud.sh redis-rebuild   rebuild Valkey from Postgres
#   cloud.sh status          containers + /ready on the host, and /ready through CloudFront
#   cloud.sh logs [FILTER]   tail the CloudWatch log group (e.g. logs indexer)
# Never creates or destroys infrastructure: that's `make cloud-up` / `make cloud-down`.
set -euo pipefail
export MSYS_NO_PATHCONV=1 AWS_PAGER="" # Git Bash on Windows: don't rewrite /ssm/paths

ROOT="$(cd "$(dirname "$0")/../.." && (pwd -W 2>/dev/null || pwd))" # native path for Windows tools
TF_DIR="$ROOT/infra/terraform/demo"
out() { terraform -chdir="$TF_DIR" output -raw "$1"; }

REGION="$(out region)"
INSTANCE="$(out instance_id)"
REPO="$(out ecr_repository_url)"
DEPLOY_BUCKET="$(out deploy_bucket)"
URL="$(out url)"
KAFKA_VOLUME_ID="$(aws ec2 describe-volumes --region "$REGION" \
  --filters "Name=attachment.instance-id,Values=$INSTANCE" "Name=attachment.device,Values=/dev/sdf" \
  --query 'Volumes[0].VolumeId' --output text)"

# Run host-deploy.sh on the instance via SSM and print its output.
remote() {
  local image="${IMAGE:-$(cat "$ROOT/.cloud-image" 2>/dev/null || true)}"
  local script="set -e; for f in docker-compose.prod.yml host-deploy.sh; do"
  script+=" aws s3 cp --quiet s3://$DEPLOY_BUCKET/\$f /opt/people-search/\$f; done;"
  script+=" export IMAGE='$image' AWS_REGION='$REGION' SSM_PREFIX='$(out ssm_prefix)'"
  script+=" LOG_GROUP='$(out log_group)' KAFKA_VOLUME_ID='$KAFKA_VOLUME_ID';"
  script+=" bash /opt/people-search/host-deploy.sh $*"
  local params
  params="$(python -c 'import json,sys; print(json.dumps({"commands":[sys.argv[1]],"executionTimeout":["7200"]}))' "$script")"
  local id
  id="$(aws ssm send-command --region "$REGION" --instance-ids "$INSTANCE" \
    --document-name AWS-RunShellScript --comment "people-search: $*" \
    --parameters "$params" --query Command.CommandId --output text)"
  echo "ssm command $id: host-deploy.sh $*"
  local status=Pending
  while [[ "$status" == Pending || "$status" == InProgress || "$status" == Delayed ]]; do
    sleep 5
    status="$(aws ssm get-command-invocation --region "$REGION" --command-id "$id" \
      --instance-id "$INSTANCE" --query Status --output text 2>/dev/null || echo Pending)"
  done
  aws ssm get-command-invocation --region "$REGION" --command-id "$id" --instance-id "$INSTANCE" \
    --query '[StandardOutputContent, StandardErrorContent]' --output text | tail -60
  echo "status: $status"
  [[ "$status" == Success ]]
}

upload_bundle() {
  aws s3 cp --quiet "$ROOT/docker-compose.prod.yml" "s3://$DEPLOY_BUCKET/docker-compose.prod.yml"
  aws s3 cp --quiet "$ROOT/infra/deploy/host-deploy.sh" "s3://$DEPLOY_BUCKET/host-deploy.sh"
}

deploy_web() {
  echo "== frontend"
  (cd "$ROOT/frontend" && npm ci --no-audit --no-fund && npm run build)
  site="$(out site_bucket)"
  # Explicit content types: on Windows the CLI guesses from the registry (.js -> text/plain,
  # which browsers refuse for module scripts). Hashed asset names: cache forever.
  immutable="public, max-age=31536000, immutable"
  for ext_type in "js:text/javascript" "css:text/css" "svg:image/svg+xml"; do
    aws s3 cp --recursive "$ROOT/frontend/dist" "s3://$site" --exclude "*" --include "*.${ext_type%%:*}" \
      --content-type "${ext_type#*:}" --cache-control "$immutable" --no-progress
  done
  aws s3 sync --delete --exclude index.html --exclude "*.js" --exclude "*.css" --exclude "*.svg" \
    "$ROOT/frontend/dist" "s3://$site" --cache-control "$immutable" --no-progress
  aws s3 cp "$ROOT/frontend/dist/index.html" "s3://$site/index.html" --cache-control "no-cache" \
    --content-type "text/html; charset=utf-8" --no-progress
  aws cloudfront create-invalidation --distribution-id "$(out distribution_id)" \
    --paths "/*" --query Invalidation.Id --output text
}

case "${1:-}" in
  deploy)
    tag="$(git -C "$ROOT" rev-parse --short HEAD)"
    git -C "$ROOT" diff --quiet HEAD || tag="$tag-dirty-$(date +%s)"
    IMAGE="$REPO:$tag"
    echo "== image $IMAGE"
    aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${REPO%%/*}"
    docker build -t "$IMAGE" "$ROOT"
    docker push "$IMAGE"
    echo "$IMAGE" > "$ROOT/.cloud-image"

    deploy_web

    echo "== host"
    upload_bundle
    IMAGE="$IMAGE" remote up
    echo "== $URL/ready"
    curl -fsS "$URL/ready" && echo
    ;;
  seed)
    upload_bundle
    remote seed "${2:-200000}" # `seed all` also bootstraps the index, Valkey and persona PYMK
    ;;
  web) deploy_web ;;
  redis-rebuild) upload_bundle; remote redis-rebuild ;;
  status)
    upload_bundle
    remote status
    echo "== via CloudFront: $URL/ready"
    curl -fsS "$URL/ready" && echo
    ;;
  logs)
    aws logs tail "$(out log_group)" --region "$REGION" --since 10m --follow \
      ${2:+--log-stream-name-prefix "people-search-$2"}
    ;;
  *)
    sed -n '2,8p' "$0"; exit 2
    ;;
esac
