resource "random_id" "bucket_suffix" {
  byte_length = 4
}

resource "aws_kms_key" "objects" {
  description             = "Encrypts ReviseFlow object versions"
  deletion_window_in_days = 30
  enable_key_rotation     = true

  lifecycle {
    prevent_destroy = true
  }

  tags = {
    Name = "${local.name}-objects"
  }
}

resource "aws_kms_alias" "objects" {
  name          = "alias/${local.name}-objects"
  target_key_id = aws_kms_key.objects.key_id
}

resource "aws_s3_bucket" "data" {
  bucket = "${local.name}-data-${data.aws_caller_identity.current.account_id}-${random_id.bucket_suffix.hex}"

  force_destroy       = false
  object_lock_enabled = true

  tags = {
    Name           = "${local.name}-data"
    DataProtection = "versioned-object-lock"
  }
}

resource "aws_s3_bucket_ownership_controls" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket = aws_s3_bucket.data.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.objects.arn
      sse_algorithm     = "aws:kms"
    }

    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_object_lock_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  depends_on = [aws_s3_bucket_versioning.data]

  rule {
    default_retention {
      mode = "GOVERNANCE"
      days = var.object_lock_retention_days
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  depends_on = [aws_s3_bucket_versioning.data]

  lifecycle {
    precondition {
      condition     = var.noncurrent_version_expiration_days > var.object_lock_retention_days
      error_message = "Non-current version expiration must exceed Object Lock retention."
    }
  }

  rule {
    id     = "version-hygiene"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_version_expiration_days
    }
  }
}

data "aws_iam_policy_document" "require_tls" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.data.arn,
      "${aws_s3_bucket.data.arn}/*"
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "require_tls" {
  bucket = aws_s3_bucket.data.id
  policy = data.aws_iam_policy_document.require_tls.json
}

data "aws_iam_policy_document" "application_storage" {
  statement {
    sid = "ListReviseFlowBucket"

    actions = [
      "s3:GetBucketLocation",
      "s3:ListBucket"
    ]

    resources = [aws_s3_bucket.data.arn]
  }

  statement {
    sid = "ReadWriteVersionedObjects"

    actions = [
      "s3:GetObject",
      "s3:PutObject"
    ]

    resources = ["${aws_s3_bucket.data.arn}/*"]
  }

  statement {
    sid = "UseObjectEncryptionKey"

    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey"
    ]

    resources = [aws_kms_key.objects.arn]
  }
}

resource "aws_iam_policy" "application_storage" {
  name        = "${local.name}-object-storage"
  description = "Least-privilege access to the ReviseFlow versioned object bucket"
  policy      = data.aws_iam_policy_document.application_storage.json
}
