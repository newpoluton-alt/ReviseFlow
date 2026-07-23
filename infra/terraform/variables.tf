variable "aws_region" {
  description = "AWS region in which to create the reference infrastructure."
  type        = string
  default     = "eu-central-1"
}

variable "project_name" {
  description = "Short project identifier used in resource names."
  type        = string
  default     = "reviseflow"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,19}$", var.project_name))
    error_message = "project_name must be 3-20 lowercase alphanumeric or hyphen characters and start with a letter."
  }
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,7}$", var.environment))
    error_message = "environment must be 2-8 lowercase alphanumeric or hyphen characters and start with a letter."
  }
}

variable "vpc_cidr" {
  description = "IPv4 CIDR for the VPC. A /16 leaves space for the generated /24 subnets."
  type        = string
  default     = "10.42.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0)) && can(regex("/16$", var.vpc_cidr))
    error_message = "vpc_cidr must be a valid /16 IPv4 CIDR."
  }
}

variable "availability_zone_count" {
  description = "Number of availability zones. RDS requires at least two."
  type        = number
  default     = 2

  validation {
    condition     = contains([2, 3], var.availability_zone_count)
    error_message = "availability_zone_count must be 2 or 3."
  }
}

variable "enable_nat_gateway" {
  description = "Create one NAT gateway for outbound access from private subnets. This incurs hourly and data-processing charges."
  type        = bool
  default     = false
}

variable "database_name" {
  description = "Initial PostgreSQL database name."
  type        = string
  default     = "reviseflow"

  validation {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9_]{0,62}$", var.database_name))
    error_message = "database_name must be a valid PostgreSQL identifier with at most 63 characters."
  }
}

variable "database_master_username" {
  description = "RDS master username. AWS manages the generated password in Secrets Manager."
  type        = string
  default     = "reviseflow_admin"
}

variable "database_engine_version" {
  description = "PostgreSQL engine version accepted by RDS in the selected region."
  type        = string
  default     = "16.14"
}

variable "database_parameter_group_family" {
  description = "RDS parameter group family matching the selected PostgreSQL major version."
  type        = string
  default     = "postgres16"
}

variable "database_instance_class" {
  description = "RDS instance class. Increase this for production workloads."
  type        = string
  default     = "db.t4g.micro"
}

variable "database_allocated_storage_gib" {
  description = "Initial RDS gp3 storage allocation in GiB."
  type        = number
  default     = 20

  validation {
    condition = (
      var.database_allocated_storage_gib >= 20 &&
      floor(var.database_allocated_storage_gib) == var.database_allocated_storage_gib
    )
    error_message = "database_allocated_storage_gib must be a whole number of at least 20."
  }
}

variable "database_max_allocated_storage_gib" {
  description = "Upper bound for RDS storage autoscaling in GiB."
  type        = number
  default     = 100

  validation {
    condition = (
      var.database_max_allocated_storage_gib >= 20 &&
      floor(var.database_max_allocated_storage_gib) == var.database_max_allocated_storage_gib
    )
    error_message = "database_max_allocated_storage_gib must be a whole number of at least 20."
  }
}

variable "database_multi_az" {
  description = "Run the database with a synchronous standby in another availability zone."
  type        = bool
  default     = false
}

variable "database_backup_retention_days" {
  description = "Number of days to retain automated RDS backups."
  type        = number
  default     = 7

  validation {
    condition = (
      var.database_backup_retention_days >= 1 &&
      var.database_backup_retention_days <= 35 &&
      floor(var.database_backup_retention_days) == var.database_backup_retention_days
    )
    error_message = "database_backup_retention_days must be a whole number between 1 and 35."
  }
}

variable "database_deletion_protection" {
  description = "Protect the RDS instance from accidental deletion."
  type        = bool
  default     = true
}

variable "object_lock_retention_days" {
  description = "Default S3 Object Lock governance retention for every uploaded object version."
  type        = number
  default     = 30

  validation {
    condition = (
      var.object_lock_retention_days >= 1 &&
      floor(var.object_lock_retention_days) == var.object_lock_retention_days
    )
    error_message = "object_lock_retention_days must be a positive whole number."
  }
}

variable "noncurrent_version_expiration_days" {
  description = "Expire non-current S3 object versions after this many days, once Object Lock permits deletion."
  type        = number
  default     = 365

  validation {
    condition = (
      var.noncurrent_version_expiration_days >= 2 &&
      floor(var.noncurrent_version_expiration_days) == var.noncurrent_version_expiration_days
    )
    error_message = "noncurrent_version_expiration_days must be a whole number of at least two."
  }
}

variable "tags" {
  description = "Additional tags applied to all resources."
  type        = map(string)
  default     = {}
}
