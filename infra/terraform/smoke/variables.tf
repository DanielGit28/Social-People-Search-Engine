variable "region" {
  type    = string
  default = "us-east-1"
}

variable "cache_node_type" {
  type    = string
  default = "cache.t4g.small"
}

variable "valkey_version" {
  description = "Confirm with preflight.sh (aws elasticache describe-cache-engine-versions --engine valkey)"
  type        = string
  default     = "8.1"
}

variable "opensearch_instance_type" {
  type    = string
  default = "t3.small.search"
}

variable "opensearch_version" {
  description = "Confirm with preflight.sh (aws opensearch list-versions)"
  type        = string
  default     = "OpenSearch_3.3"
}

variable "opensearch_encrypt_at_rest" {
  description = "Set from preflight.sh: some small instance types don't support encryption at rest"
  type        = bool
  default     = true
}

variable "create_opensearch_slr" {
  description = "Create the OpenSearch service-linked role. Set false if preflight.sh shows it already exists"
  type        = bool
  default     = true
}
