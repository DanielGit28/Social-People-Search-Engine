# Read by infra/deploy/*.sh via `terraform output -raw <name>`.

output "url" {
  value = "https://${aws_cloudfront_distribution.this.domain_name}"
}

output "region" {
  value = var.region
}

output "instance_id" {
  value = aws_instance.app.id
}

output "ecr_repository_url" {
  value = aws_ecr_repository.backend.repository_url
}

output "site_bucket" {
  value = aws_s3_bucket.site.bucket
}

output "deploy_bucket" {
  value = aws_s3_bucket.deploy.bucket
}

output "distribution_id" {
  value = aws_cloudfront_distribution.this.id
}

output "log_group" {
  value = aws_cloudwatch_log_group.app.name
}

output "ssm_prefix" {
  value = local.ssm_prefix
}

output "dashboard_url" {
  value = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards/dashboard/${local.name}"
}
