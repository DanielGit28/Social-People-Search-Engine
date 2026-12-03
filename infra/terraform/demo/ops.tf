# ECR, logs, dashboard, alarm, budget.

resource "aws_ecr_repository" "backend" {
  name                 = "eulerphi/backend"
  image_tag_mutability = "MUTABLE"
  force_delete         = true # `make cloud-down` removes images too
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "backend" {
  repository = aws_ecr_repository.backend.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 5 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 5 }
      action       = { type = "expire" }
    }]
  })
}

# Every container logs JSON lines here (docker awslogs driver, one stream per container).
resource "aws_cloudwatch_log_group" "app" {
  name              = "/${local.name}/app"
  retention_in_days = var.log_retention_days
}

# Request latency from the API's structured logs (event=http.request, duration_ms).
resource "aws_cloudwatch_log_metric_filter" "api_latency" {
  name           = "api-latency"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ $.event = \"http.request\" && $.duration_ms = * }"
  metric_transformation {
    name      = "ApiLatencyMs"
    namespace = "PeopleSearch"
    value     = "$.duration_ms"
    unit      = "Milliseconds"
  }
}

resource "aws_cloudwatch_log_metric_filter" "api_5xx" {
  name           = "api-5xx"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ $.event = \"http.request\" && $.status >= 500 }"
  metric_transformation {
    name          = "Api5xx"
    namespace     = "PeopleSearch"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "${local.name}-api-5xx"
  alarm_description   = "API returned 5xx responses"
  namespace           = "PeopleSearch"
  metric_name         = "Api5xx"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_dashboard" "this" {
  dashboard_name = local.name
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6
        properties = {
          title  = "API latency (ms)"
          region = var.region
          view   = "timeSeries"
          stat   = "p95"
          period = 60
          metrics = [
            ["PeopleSearch", "ApiLatencyMs", { stat = "p50", label = "p50" }],
            ["PeopleSearch", "ApiLatencyMs", { stat = "p95", label = "p95" }],
            ["PeopleSearch", "ApiLatencyMs", { stat = "p99", label = "p99" }],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6
        properties = {
          title  = "Requests and 5xx (per minute)"
          region = var.region
          view   = "timeSeries"
          period = 60
          metrics = [
            ["PeopleSearch", "ApiLatencyMs", { stat = "SampleCount", label = "requests" }],
            ["PeopleSearch", "Api5xx", { stat = "Sum", label = "5xx" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 6, width = 8, height = 6
        properties = {
          title  = "CPU %"
          region = var.region
          view   = "timeSeries"
          period = 60
          stat   = "Average"
          metrics = [
            ["AWS/EC2", "CPUUtilization", "InstanceId", aws_instance.app.id, { label = "app host" }],
            ["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", aws_db_instance.postgres.identifier, { label = "postgres" }],
            ["AWS/ElastiCache", "EngineCPUUtilization", "CacheClusterId", "${local.name}-001", { label = "valkey" }],
            ["AWS/ES", "CPUUtilization", "DomainName", local.name, "ClientId", local.account_id, { label = "opensearch" }],
          ]
        }
      },
      {
        type = "metric", x = 8, y = 6, width = 8, height = 6
        properties = {
          title  = "OpenSearch search latency (ms) and JVM memory %"
          region = var.region
          view   = "timeSeries"
          period = 60
          metrics = [
            ["AWS/ES", "SearchLatency", "DomainName", local.name, "ClientId", local.account_id, { stat = "Average" }],
            ["AWS/ES", "JVMMemoryPressure", "DomainName", local.name, "ClientId", local.account_id, { stat = "Maximum", yAxis = "right" }],
          ]
        }
      },
      {
        type = "log", x = 16, y = 6, width = 8, height = 6
        properties = {
          title  = "Indexing freshness: write -> searchable (ms)"
          region = var.region
          view   = "timeSeries"
          query  = "SOURCE '${aws_cloudwatch_log_group.app.name}' | filter event = 'index.applied' | stats pct(freshness_ms, 50) as p50, pct(freshness_ms, 95) as p95 by bin(1m)"
        }
      },
      {
        type = "log", x = 0, y = 12, width = 24, height = 6
        properties = {
          title  = "Errors (all services)"
          region = var.region
          view   = "table"
          query  = "SOURCE '${aws_cloudwatch_log_group.app.name}' | filter level = 'error' | fields @timestamp, service, event, trace_id | sort @timestamp desc | limit 50"
        }
      },
    ]
  })
}

resource "aws_budgets_budget" "monthly" {
  name         = local.name
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = var.alert_email == "" ? [] : [50, 80, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}
