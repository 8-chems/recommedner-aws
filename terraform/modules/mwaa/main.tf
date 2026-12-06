# Expensive: billed while it exists. Needs two private subnets with outbound access.
variable "name" { type = string }
variable "bucket_arn" { type = string }
variable "subnet_ids" { type = list(string) }
variable "security_group_ids" { type = list(string) }
variable "execution_role_arn" { type = string }

resource "aws_mwaa_environment" "this" {
  name                 = var.name
  airflow_version      = "2.10.3"
  environment_class    = "mw1.small"
  dag_s3_path          = "airflow/dags/"
  requirements_s3_path = "airflow/requirements.txt"
  source_bucket_arn    = var.bucket_arn
  execution_role_arn   = var.execution_role_arn
  max_workers          = 2
  network_configuration {
    subnet_ids         = var.subnet_ids
    security_group_ids = var.security_group_ids
  }
}
