#!/bin/bash
# Runs ON the app host (as root, through SSM Run Command; see infra/deploy/cloud.sh).
#   host-deploy.sh up             mount Kafka volume, write .env from SSM, pull, migrate, start
#   host-deploy.sh seed USERS     generate + load + bootstrap index/Redis/PYMK (one-off job)
#   host-deploy.sh redis-rebuild  rebuild Valkey graph state + persona PYMK from Postgres
#   host-deploy.sh status         container status + /ready
# Needs env: IMAGE, AWS_REGION, SSM_PREFIX, LOG_GROUP, KAFKA_VOLUME_ID.
set -euo pipefail
cd /opt/people-search
COMPOSE=(docker compose -f docker-compose.prod.yml)
JOB=("${COMPOSE[@]}" run --rm --no-TTY jobs)

wait_for_bootstrap() {
  for _ in $(seq 60); do [ -f /opt/people-search/.bootstrapped ] && return; sleep 5; done
  echo "user_data never finished (no /opt/people-search/.bootstrapped)" >&2; exit 1
}

mount_kafka_volume() {
  mountpoint -q /data/kafka && return
  local dev="/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${KAFKA_VOLUME_ID//-/}"
  for _ in $(seq 30); do [ -e "$dev" ] && break; sleep 2; done
  [ -e "$dev" ] || { echo "Kafka volume $KAFKA_VOLUME_ID not attached" >&2; exit 1; }
  blkid "$dev" >/dev/null || mkfs.xfs -q "$dev"
  mkdir -p /data/kafka
  grep -q "$dev" /etc/fstab || echo "$dev /data/kafka xfs defaults,nofail 0 2" >> /etc/fstab
  mount /data/kafka
  chown 1000:1000 /data/kafka # apache/kafka runs as uid 1000
}

write_env() {
  umask 077
  {
    echo "IMAGE=$IMAGE"
    echo "AWS_REGION=$AWS_REGION"
    echo "LOG_GROUP=$LOG_GROUP"
    aws ssm get-parameters-by-path --region "$AWS_REGION" --path "$SSM_PREFIX/env" \
      --with-decryption --query 'Parameters[].[Name,Value]' --output text |
      while read -r name value; do echo "${name##*/}=$value"; done
  } > .env.new
  mv .env.new .env
}

ecr_login() {
  aws ecr get-login-password --region "$AWS_REGION" |
    docker login --username AWS --password-stdin "${IMAGE%%/*}" >/dev/null
}

case "${1:-}" in
  up)
    wait_for_bootstrap
    mount_kafka_volume
    mkdir -p data && chown 1000:1000 data
    write_env
    ecr_login
    "${COMPOSE[@]}" pull --quiet
    "${JOB[@]}" alembic -c packages/core/alembic.ini upgrade head
    "${COMPOSE[@]}" up -d --wait --remove-orphans
    docker image prune -f >/dev/null
    "${COMPOSE[@]}" ps
    ;;
  seed)
    users="${2:?usage: seed USERS}"
    "${JOB[@]}" python -m seed all --users "$users" --seed 42 --out "data/$users"
    ;;
  redis-rebuild)
    "${JOB[@]}" python -m seed bootstrap-redis
    "${JOB[@]}" python -m seed bootstrap-pymk
    ;;
  status)
    "${COMPOSE[@]}" ps
    curl -fsS localhost/ready && echo
    ;;
  *)
    echo "usage: $0 up | seed USERS | redis-rebuild | status" >&2; exit 2
    ;;
esac
