#!/bin/bash
# First boot of the app host (Amazon Linux 2023): Docker + the compose plugin.
# Everything app-specific (mounting the Kafka volume, .env, compose up) happens on each
# deploy in infra/deploy/host-deploy.sh, run through SSM Run Command.
set -euxo pipefail

dnf install -y docker
systemctl enable --now docker
usermod -aG docker ssm-user 2>/dev/null || true

COMPOSE_VERSION=v2.40.3
mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL "https://github.com/docker/compose/releases/download/${COMPOSE_VERSION}/docker-compose-linux-x86_64" \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
docker compose version

mkdir -p /opt/people-search
touch /opt/people-search/.bootstrapped
