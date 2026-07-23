resource "random_id" "final_snapshot_suffix" {
  byte_length = 4
}

resource "aws_db_subnet_group" "main" {
  name       = "${local.name}-database"
  subnet_ids = values(aws_subnet.private)[*].id

  tags = {
    Name = "${local.name}-database"
  }
}

resource "aws_db_parameter_group" "postgres" {
  name_prefix = "${local.name}-postgres-"
  family      = var.database_parameter_group_family
  description = "ReviseFlow PostgreSQL settings"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_db_instance" "postgres" {
  identifier = "${local.name}-postgres"

  engine         = "postgres"
  engine_version = var.database_engine_version
  instance_class = var.database_instance_class

  db_name  = var.database_name
  username = var.database_master_username
  port     = 5432

  manage_master_user_password = true

  allocated_storage     = var.database_allocated_storage_gib
  max_allocated_storage = var.database_max_allocated_storage_gib
  storage_type          = "gp3"
  storage_encrypted     = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.database.id]
  publicly_accessible    = false
  multi_az               = var.database_multi_az

  parameter_group_name = aws_db_parameter_group.postgres.name

  backup_retention_period = var.database_backup_retention_days
  backup_window           = "02:00-03:00"
  maintenance_window      = "sun:03:30-sun:04:30"

  auto_minor_version_upgrade           = true
  deletion_protection                  = var.database_deletion_protection
  iam_database_authentication_enabled  = true
  copy_tags_to_snapshot                = true
  enabled_cloudwatch_logs_exports      = ["postgresql", "upgrade"]

  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name}-final-${random_id.final_snapshot_suffix.hex}"

  tags = {
    Name               = "${local.name}-postgres"
    DataClassification = "confidential"
  }

  lifecycle {
    precondition {
      condition     = var.database_max_allocated_storage_gib >= var.database_allocated_storage_gib
      error_message = "Maximum database storage must be at least the initial allocation."
    }
  }
}
