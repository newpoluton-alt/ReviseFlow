provider "aws" {
  region = var.aws_region

  default_tags {
    tags = merge(
      {
        Application = "ReviseFlow"
        Environment = var.environment
        ManagedBy   = "Terraform"
      },
      var.tags
    )
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

locals {
  name = lower("${var.project_name}-${var.environment}")

  availability_zones = slice(
    data.aws_availability_zones.available.names,
    0,
    var.availability_zone_count
  )

  az_indexes = {
    for index, availability_zone in local.availability_zones :
    availability_zone => index
  }
}
