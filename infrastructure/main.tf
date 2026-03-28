terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
  backend "s3" {
    bucket = "salesforce-devops-tfstate"
    key    = "cicd-pipeline/terraform.tfstate"
    region = "eu-west-2"
  }
}

provider "aws" {
  region = var.aws_region
}

# ─── Variables ────────────────────────────────────────────────────────────────

variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "eu-west-2"
}

variable "project_name" {
  description = "Project name prefix for resource naming"
  type        = string
  default     = "salesforce-devops-poc"
}

variable "environment" {
  description = "Deployment environment (dev / sit / uat / prod)"
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "sit", "uat", "prod"], var.environment)
    error_message = "environment must be one of: dev, sit, uat, prod"
  }
}

variable "salesforce_org_count" {
  description = "Number of Salesforce sandbox orgs managed by this pipeline"
  type        = number
  default     = 4
}

# ─── S3 — Deployment Artefact Store ───────────────────────────────────────────

resource "aws_s3_bucket" "artefacts" {
  bucket = "${var.project_name}-artefacts-${var.environment}"
  tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_s3_bucket_versioning" "artefacts" {
  bucket = aws_s3_bucket.artefacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "artefacts" {
  bucket = aws_s3_bucket.artefacts.id
  rule {
    id     = "expire-old-artefacts"
    status = "Enabled"
    filter { prefix = "packages/" }
    noncurrent_version_expiration { noncurrent_days = 90 }
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artefacts" {
  bucket = aws_s3_bucket.artefacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# ─── SSM — Salesforce Org Credentials ─────────────────────────────────────────

resource "aws_ssm_parameter" "sf_client_id" {
  name  = "/${var.project_name}/${var.environment}/salesforce/client_id"
  type  = "SecureString"
  value = "placeholder-set-via-CI"
  lifecycle { ignore_changes = [value] }
  tags  = { Project = var.project_name, Environment = var.environment }
}

resource "aws_ssm_parameter" "sf_client_secret" {
  name  = "/${var.project_name}/${var.environment}/salesforce/client_secret"
  type  = "SecureString"
  value = "placeholder-set-via-CI"
  lifecycle { ignore_changes = [value] }
  tags  = { Project = var.project_name, Environment = var.environment }
}

resource "aws_ssm_parameter" "sf_instance_url" {
  name  = "/${var.project_name}/${var.environment}/salesforce/instance_url"
  type  = "String"
  value = "https://placeholder.my.salesforce.com"
  lifecycle { ignore_changes = [value] }
  tags  = { Project = var.project_name, Environment = var.environment }
}

# ─── DynamoDB — Pipeline State & Deployment Ledger ────────────────────────────

resource "aws_dynamodb_table" "deployment_ledger" {
  name         = "${var.project_name}-deployments-${var.environment}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "deployment_id"
  range_key    = "timestamp"

  attribute {
    name = "deployment_id"
    type = "S"
  }
  attribute {
    name = "timestamp"
    type = "S"
  }
  attribute {
    name = "target_org"
    type = "S"
  }

  global_secondary_index {
    name            = "OrgIndex"
    hash_key        = "target_org"
    range_key       = "timestamp"
    projection_type = "ALL"
  }

  point_in_time_recovery { enabled = true }
  tags = { Project = var.project_name, Environment = var.environment }
}

# ─── SNS — Pipeline Notifications ─────────────────────────────────────────────

resource "aws_sns_topic" "pipeline_alerts" {
  name = "${var.project_name}-alerts-${var.environment}"
  tags = { Project = var.project_name, Environment = var.environment }
}

# ─── IAM — CI/CD Pipeline Role ────────────────────────────────────────────────

resource "aws_iam_role" "cicd_pipeline" {
  name = "${var.project_name}-cicd-role-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "codepipeline.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = { Project = var.project_name, Environment = var.environment }
}

resource "aws_iam_role_policy" "cicd_pipeline" {
  name = "${var.project_name}-cicd-policy-${var.environment}"
  role = aws_iam_role.cicd_pipeline.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket"]
        Resource = [aws_s3_bucket.artefacts.arn, "${aws_s3_bucket.artefacts.arn}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:GetParameters"]
        Resource = "arn:aws:ssm:${var.aws_region}:*:parameter/${var.project_name}/*"
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:Query"]
        Resource = aws_dynamodb_table.deployment_ledger.arn
      },
      {
        Effect   = "Allow"
        Action   = ["sns:Publish"]
        Resource = aws_sns_topic.pipeline_alerts.arn
      }
    ]
  })
}

# ─── CloudWatch — Pipeline Monitoring ─────────────────────────────────────────

resource "aws_cloudwatch_log_group" "pipeline_logs" {
  name              = "/salesforce-devops/${var.project_name}/${var.environment}"
  retention_in_days = 30
  tags              = { Project = var.project_name, Environment = var.environment }
}

resource "aws_cloudwatch_metric_alarm" "deployment_failures" {
  alarm_name          = "${var.project_name}-deployment-failures-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "DeploymentFailures"
  namespace           = "SalesforceDevOps/${var.project_name}"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  alarm_description   = "Triggers on any Salesforce deployment failure"
  alarm_actions       = [aws_sns_topic.pipeline_alerts.arn]
  tags                = { Project = var.project_name, Environment = var.environment }
}

# ─── Outputs ──────────────────────────────────────────────────────────────────

output "artefact_bucket" {
  description = "S3 bucket for deployment artefacts"
  value       = aws_s3_bucket.artefacts.bucket
}

output "deployment_table" {
  description = "DynamoDB table for deployment ledger"
  value       = aws_dynamodb_table.deployment_ledger.name
}

output "alerts_topic_arn" {
  description = "SNS topic ARN for pipeline alerts"
  value       = aws_sns_topic.pipeline_alerts.arn
}

output "cicd_role_arn" {
  description = "IAM role ARN for CI/CD pipeline"
  value       = aws_iam_role.cicd_pipeline.arn
}

output "log_group" {
  description = "CloudWatch log group for pipeline execution"
  value       = aws_cloudwatch_log_group.pipeline_logs.name
}
