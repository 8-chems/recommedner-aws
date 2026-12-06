variable "name" { type = string }
variable "image_uri" { type = string }
variable "environment" { type = string }
variable "api_key_ssm_name" { type = string }
variable "pseudonym_ssm_name" { type = string }
variable "table_name" { type = string }
variable "table_arn" { type = string }
variable "stream_name" { type = string }
variable "stream_arn" { type = string }

# Create the parameters yourself so the secrets never appear in code:
#   aws ssm put-parameter --type SecureString --name <name> --value <secret>
data "aws_ssm_parameter" "api_key" { name = var.api_key_ssm_name }
data "aws_ssm_parameter" "pseudonym" { name = var.pseudonym_ssm_name }

resource "aws_iam_role" "api" {
  name = "${var.name}-api"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }]
  })
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${var.name}-api"
  retention_in_days = 14
}

resource "aws_iam_role_policy" "api" {
  role = aws_iam_role.api.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [{ Effect = "Allow", Resource = "${aws_cloudwatch_log_group.api.arn}:*", Action = ["logs:CreateLogStream", "logs:PutLogEvents"] }],
      var.table_arn == "" ? [] : [{ Effect = "Allow", Resource = var.table_arn, Action = ["dynamodb:Query"] }],
      var.stream_arn == "" ? [] : [{ Effect = "Allow", Resource = var.stream_arn, Action = ["kinesis:PutRecords"] }]
    )
  })
}

resource "aws_lambda_function" "api" {
  function_name = "${var.name}-api"
  role          = aws_iam_role.api.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  memory_size   = 2048
  timeout       = 30
  publish       = true
  environment {
    # Note: this value is stored in Terraform state; protect the state bucket.
    variables = merge(
      { RECSYS_ENV = var.environment, API_KEY = data.aws_ssm_parameter.api_key.value, PSEUDONYM_KEY = data.aws_ssm_parameter.pseudonym.value },
      var.table_name == "" ? {} : { FEATURE_TABLE = var.table_name },
      var.stream_name == "" ? {} : { EVENT_STREAM = var.stream_name }
    )
  }
  lifecycle { ignore_changes = [image_uri] }
  depends_on = [aws_cloudwatch_log_group.api]
}

resource "aws_lambda_alias" "live" {
  name             = "live"
  function_name    = aws_lambda_function.api.function_name
  function_version = aws_lambda_function.api.version
  lifecycle { ignore_changes = [function_version] }
}

# AWS_IAM: callers must sign requests. No anonymous access.
resource "aws_lambda_function_url" "live" {
  function_name      = aws_lambda_function.api.function_name
  qualifier          = aws_lambda_alias.live.name
  authorization_type = "AWS_IAM"
}

output "function_name" { value = aws_lambda_function.api.function_name }
output "function_arn" { value = aws_lambda_function.api.arn }
output "url" { value = aws_lambda_function_url.live.function_url }
