# P7: the demo environment (PLAN.md Section 14). One root, one file per concern.
# `make cloud-up` plans and applies; never apply or destroy without Daniel's explicit yes.

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.80, < 7.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.12"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project = "eulerphi-takehome"
      Owner   = "daniel"
      Env     = "demo"
    }
  }
}

data "aws_caller_identity" "current" {}

data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  name       = "eulerphi-demo"
  azs        = slice(data.aws_availability_zones.available.names, 0, 2)
  account_id = data.aws_caller_identity.current.account_id
  ssm_prefix = "/${local.name}"
}
