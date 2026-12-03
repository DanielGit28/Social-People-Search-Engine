variable "region" {
  type    = string
  default = "us-east-1"
}

variable "app_instance_type" {
  description = "Runs api + 4 workers + Kafka in Docker. Free plan: EC2 must be free-tier eligible (t3.large is not)"
  type        = string
  default     = "m7i-flex.large"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "cache_node_type" {
  type    = string
  default = "cache.t4g.small"
}

variable "valkey_version" {
  type    = string
  default = "8.1"
}

variable "opensearch_instance_type" {
  description = "t3.medium (4 GB) for S1 k-NN vectors on 200K profiles; t3.small (2 GB) without embeddings"
  type        = string
  default     = "t3.medium.search"
}

variable "opensearch_version" {
  type    = string
  default = "OpenSearch_3.3"
}

variable "create_opensearch_slr" {
  description = "Create the OpenSearch service-linked role. false if it already exists in the account"
  type        = bool
  default     = false # the P3.5 smoke test created it; destroying that stack doesn't always delete it
}

variable "alert_email" {
  description = "Budget alerts go here. Empty = no budget notifications (the budget still exists)"
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  type    = number
  default = 40
}

variable "log_retention_days" {
  type    = number
  default = 7
}
