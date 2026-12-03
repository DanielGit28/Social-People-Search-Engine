# Managed data stores in the private subnets, reachable only from the app host's SG.
# Connection strings go to SSM Parameter Store; the host writes its .env from them on deploy.

# --- RDS PostgreSQL 16 --------------------------------------------------------------------

resource "random_password" "db" {
  length  = 32
  special = false # goes into a URL; 32 alphanumerics is plenty
}

resource "aws_db_subnet_group" "this" {
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "postgres" {
  identifier              = local.name
  engine                  = "postgres"
  engine_version          = "16"
  instance_class          = var.db_instance_class
  allocated_storage       = 20
  storage_type            = "gp3"
  storage_encrypted       = true
  db_name                 = "people"
  username                = "people"
  password                = random_password.db.result
  db_subnet_group_name    = aws_db_subnet_group.this.name
  vpc_security_group_ids  = [aws_security_group.postgres.id]
  publicly_accessible     = false
  multi_az                = false
  backup_retention_period = 0    # demo: no automated backups (Postgres is reseeded from code)
  skip_final_snapshot     = true # `make cloud-down` must leave nothing behind
  deletion_protection     = false
  apply_immediately       = true
}

# --- ElastiCache Valkey -------------------------------------------------------------------

resource "aws_elasticache_subnet_group" "this" {
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "valkey" {
  replication_group_id       = local.name
  description                = "People search: graph sets, caches, PYMK, signals"
  engine                     = "valkey"
  engine_version             = var.valkey_version
  node_type                  = var.cache_node_type
  num_cache_clusters         = 1
  automatic_failover_enabled = false
  subnet_group_name          = aws_elasticache_subnet_group.this.name
  security_group_ids         = [aws_security_group.valkey.id]
  apply_immediately          = true
}

# --- OpenSearch Service -------------------------------------------------------------------

resource "aws_iam_service_linked_role" "opensearch" {
  count            = var.create_opensearch_slr ? 1 : 0
  aws_service_name = "opensearchservice.amazonaws.com"
}

# P3.5 finding: CreateDomain failed 1 s after creating the service-linked role.
resource "time_sleep" "opensearch_slr" {
  count           = var.create_opensearch_slr ? 1 : 0
  depends_on      = [aws_iam_service_linked_role.opensearch]
  create_duration = "30s"
}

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
    security_group_ids = [aws_security_group.opensearch.id]
  }

  encrypt_at_rest {
    enabled = true
  }
  node_to_node_encryption {
    enabled = true
  }
  domain_endpoint_options {
    enforce_https       = true
    tls_security_policy = "Policy-Min-TLS-1-2-2019-07"
  }

  # VPC domain: the security group is the gate (app host only), so the resource policy is open.
  access_policies = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = "*" }
      Action    = "es:ESHttp*"
      Resource  = "arn:aws:es:${var.region}:${local.account_id}:domain/${local.name}/*"
    }]
  })

  depends_on = [time_sleep.opensearch_slr]
}

# --- connection settings for the app host -------------------------------------------------

resource "aws_ssm_parameter" "env" {
  for_each = {
    DATABASE_URL    = "postgresql+psycopg://people:${random_password.db.result}@${aws_db_instance.postgres.address}:5432/people"
    REDIS_URL       = "redis://${aws_elasticache_replication_group.valkey.primary_endpoint_address}:6379/0"
    OPENSEARCH_URL  = "https://${aws_opensearch_domain.this.endpoint}:443"
    KAFKA_BOOTSTRAP = "kafka:9092"
  }
  name  = "${local.ssm_prefix}/env/${each.key}"
  type  = "SecureString" # free tier (standard), unlike Secrets Manager
  value = each.value
}
