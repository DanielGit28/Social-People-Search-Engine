# P3.5 smoke test: can this Free-plan account create the planned ElastiCache
# and OpenSearch instance types? Apply, confirm, destroy. Nothing here is kept.

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.80, < 7.0"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project = "eulerphi-takehome"
      Owner   = "daniel"
      Env     = "smoke"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  name = "eulerphi-smoke"
  azs  = slice(data.aws_availability_zones.available.names, 0, 2)
}

# --- network: VPC + 2 private subnets (no IGW, no NAT: nothing here needs internet)

resource "aws_vpc" "this" {
  cidr_block           = "10.42.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = local.name }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.this.id
  cidr_block        = cidrsubnet(aws_vpc.this.cidr_block, 8, 10 + count.index)
  availability_zone = local.azs[count.index]
  tags              = { Name = "${local.name}-private-${count.index}" }
}

resource "aws_security_group" "data" {
  name        = "${local.name}-data"
  description = "Smoke test: VPC-internal access to Valkey and OpenSearch"
  vpc_id      = aws_vpc.this.id

  ingress {
    description = "Valkey from VPC"
    from_port   = 6379
    to_port     = 6379
    protocol    = "tcp"
    cidr_blocks = [aws_vpc.this.cidr_block]
  }
  ingress {
    description = "OpenSearch HTTPS from VPC"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = [aws_vpc.this.cidr_block]
  }
}

# --- ElastiCache Valkey, single node

resource "aws_elasticache_subnet_group" "this" {
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "valkey" {
  replication_group_id       = local.name
  description                = "P3.5 smoke test"
  engine                     = "valkey"
  engine_version             = var.valkey_version
  node_type                  = var.cache_node_type
  num_cache_clusters         = 1
  automatic_failover_enabled = false
  subnet_group_name          = aws_elasticache_subnet_group.this.name
  security_group_ids         = [aws_security_group.data.id]
  apply_immediately          = true
}

# --- OpenSearch Service, 1 node, VPC domain

resource "aws_iam_service_linked_role" "opensearch" {
  count            = var.create_opensearch_slr ? 1 : 0
  aws_service_name = "opensearchservice.amazonaws.com"
}

data "aws_caller_identity" "current" {}

resource "aws_opensearch_domain" "this" {
  domain_name    = local.name
  engine_version = var.opensearch_version

  cluster_config {
    instance_type          = var.opensearch_instance_type
    instance_count         = 1
    zone_awareness_enabled = false
  }

  ebs_options {
    ebs_enabled = true
    volume_type = "gp3"
    volume_size = 10
  }

  vpc_options {
    subnet_ids         = [aws_subnet.private[0].id]
    security_group_ids = [aws_security_group.data.id]
  }

  encrypt_at_rest {
    enabled = var.opensearch_encrypt_at_rest
  }
  node_to_node_encryption {
    enabled = true
  }
  domain_endpoint_options {
    enforce_https       = true
    tls_security_policy = "Policy-Min-TLS-1-2-2019-07"
  }

  # VPC domain: the security group is the gate, so the resource policy is open.
  access_policies = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = "*" }
      Action    = "es:*"
      Resource  = "arn:aws:es:${var.region}:${data.aws_caller_identity.current.account_id}:domain/${local.name}/*"
    }]
  })

  depends_on = [aws_iam_service_linked_role.opensearch]
}
