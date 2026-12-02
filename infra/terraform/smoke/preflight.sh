#!/usr/bin/env bash
# Read-only checks before the P3.5 smoke apply. Creates nothing, costs nothing.
set -euo pipefail
REGION="${REGION:-us-east-1}"
export AWS_PAGER=""

echo "== identity"
aws sts get-caller-identity --output table

echo "== OpenSearch versions offered (newest first)"
aws opensearch list-versions --region "$REGION" --max-results 10 \
  --query 'Versions' --output text | tr '\t' '\n' | head -5

echo "== t3.small.search capabilities (EncryptionEnabled = at-rest support)"
LATEST=$(aws opensearch list-versions --region "$REGION" --max-results 1 --query 'Versions[0]' --output text)
aws opensearch list-instance-type-details --region "$REGION" --engine-version "$LATEST" \
  --query "InstanceTypeDetails[?InstanceType=='t3.small.search' || InstanceType=='t3.medium.search'].{type:InstanceType,encryption:EncryptionEnabled,az:AvailabilityZones}" \
  --output json

echo "== Valkey engine versions"
aws elasticache describe-cache-engine-versions --engine valkey --region "$REGION" \
  --query 'CacheEngineVersions[].EngineVersion' --output text

echo "== OpenSearch service-linked role"
if aws iam get-role --role-name AWSServiceRoleForAmazonOpenSearchService >/dev/null 2>&1; then
  echo "exists -> use -var create_opensearch_slr=false"
else
  echo "missing -> terraform will create it"
fi
