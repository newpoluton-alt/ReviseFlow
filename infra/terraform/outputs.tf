output "vpc_id" {
  description = "VPC containing the reference deployment."
  value       = aws_vpc.main.id
}

output "private_subnet_ids" {
  description = "Private subnet IDs for application compute."
  value       = values(aws_subnet.private)[*].id
}

output "application_security_group_id" {
  description = "Attach this security group to application compute to permit database access."
  value       = aws_security_group.application.id
}

output "object_bucket_name" {
  description = "Versioned and Object Lock-enabled data bucket."
  value       = aws_s3_bucket.data.id
}

output "application_storage_policy_arn" {
  description = "IAM policy to attach to the application task or instance role."
  value       = aws_iam_policy.application_storage.arn
}

output "database_endpoint" {
  description = "Private RDS hostname and port."
  value       = aws_db_instance.postgres.endpoint
}

output "database_name" {
  description = "Initial PostgreSQL database name."
  value       = aws_db_instance.postgres.db_name
}

output "database_master_secret_arn" {
  description = "Secrets Manager ARN containing the RDS-generated master credentials."
  value       = try(aws_db_instance.postgres.master_user_secret[0].secret_arn, null)
  sensitive   = true
}
