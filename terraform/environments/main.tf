terraform {
  required_version = ">= 1.6"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.80" }
    archive = { source = "hashicorp/archive", version = "~> 2.6" }
  }
  # Remote state: copy backend.tf.example to backend.tf.
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "recsys", Environment = var.environment, ManagedBy = "terraform" }
  }
}

locals {
  name      = "recsys-${var.environment}"
  streaming = var.enable_streaming
  api       = var.api_image_uri != ""
  stream_alarms = !local.streaming ? {} : {
    processor-errors = { namespace = "AWS/Lambda", metric = "Errors", statistic = "Sum", threshold = 0,
    dimensions = { FunctionName = module.streaming[0].processor_name } }
    iterator-age-ms = { namespace = "AWS/Lambda", metric = "IteratorAge", statistic = "Maximum", threshold = 60000,
    dimensions = { FunctionName = module.streaming[0].processor_name } }
    dlq-depth = { namespace = "AWS/SQS", metric = "ApproximateNumberOfMessagesVisible", statistic = "Maximum", threshold = 0,
    dimensions = { QueueName = module.streaming[0].dlq_name } }
    s3-delivery-age-s = { namespace = "AWS/Firehose", metric = "DeliveryToS3.DataFreshness", statistic = "Maximum", threshold = 900,
    dimensions = { DeliveryStreamName = module.streaming[0].firehose_name } }
  }
  api_alarms = !local.api ? {} : {
    api-errors = { namespace = "AWS/Lambda", metric = "Errors", statistic = "Sum", threshold = 5,
    dimensions = { FunctionName = module.api[0].function_name } }
    api-duration-ms = { namespace = "AWS/Lambda", metric = "Duration", statistic = "Average", threshold = 1000,
    dimensions = { FunctionName = module.api[0].function_name } }
  }
}

module "storage" {
  source = "../modules/storage"
  name   = local.name
}

module "ecr" {
  source = "../modules/ecr"
  name   = local.name
}

module "analytics" {
  source = "../modules/analytics"
  name   = local.name
  bucket = module.storage.bucket
}

module "streaming" {
  count      = local.streaming ? 1 : 0
  source     = "../modules/streaming"
  name       = local.name
  bucket     = module.storage.bucket
  bucket_arn = module.storage.arn
  source_dir = "${path.root}/../../src/recsys"
}

module "api" {
  count              = local.api ? 1 : 0
  source             = "../modules/api"
  name               = local.name
  environment        = var.environment
  image_uri          = var.api_image_uri
  api_key_ssm_name   = var.api_key_ssm_name
  pseudonym_ssm_name = var.pseudonym_ssm_name
  table_name         = try(module.streaming[0].table_name, "")
  table_arn          = try(module.streaming[0].table_arn, "")
  stream_name        = try(module.streaming[0].stream_name, "")
  stream_arn         = try(module.streaming[0].stream_arn, "")
}

module "monitoring" {
  source             = "../modules/monitoring"
  name               = local.name
  region             = var.region
  alert_email        = var.alert_email
  monthly_budget_usd = var.monthly_budget_usd
  alarms             = merge(local.stream_alarms, local.api_alarms)
}

module "mlops" {
  count      = var.enable_model_registry ? 1 : 0
  source     = "../modules/mlops"
  name       = local.name
  bucket_arn = module.storage.arn
  ecr_arn    = module.ecr.arn
}

module "cicd" {
  count              = local.api && var.github_oidc_provider_arn != "" ? 1 : 0
  source             = "../modules/cicd"
  name               = local.name
  repository         = var.github_repository
  environment        = var.github_environment
  oidc_provider_arn  = var.github_oidc_provider_arn
  ecr_arns           = [module.ecr.arn]
  pull_only_ecr_arns = var.extra_pull_ecr_arns
  function_arn       = module.api[0].function_arn
  bucket_arn         = module.storage.arn
}

module "mwaa" {
  count              = var.enable_mwaa ? 1 : 0
  source             = "../modules/mwaa"
  name               = local.name
  bucket_arn         = module.storage.arn
  subnet_ids         = var.mwaa_subnet_ids
  security_group_ids = var.mwaa_security_group_ids
  execution_role_arn = var.mwaa_execution_role_arn
}

module "redshift" {
  count  = var.enable_redshift ? 1 : 0
  source = "../modules/redshift"
  name   = local.name
}

module "quicksight" {
  count      = var.enable_quicksight_policy ? 1 : 0
  source     = "../modules/quicksight"
  name       = local.name
  bucket_arn = module.storage.arn
}
