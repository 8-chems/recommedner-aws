variable "name" { type = string }
variable "repository" { type = string }
variable "environment" { type = string }
variable "oidc_provider_arn" { type = string }
variable "ecr_arns" { type = list(string) }
variable "function_arn" { type = string }
variable "bucket_arn" { type = string }
variable "pull_only_ecr_arns" { type = list(string) }

resource "aws_iam_role" "deploy" {
  name = "${var.name}-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = var.oidc_provider_arn }
      Condition = { StringEquals = {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = "repo:${var.repository}:environment:${var.environment}"
      } }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  role = aws_iam_role.deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Resource = "*", Action = ["ecr:GetAuthorizationToken"] },
      { Effect = "Allow", Resource = var.ecr_arns, Action = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage"] },
      { Effect = "Allow", Resource = [var.function_arn, "${var.function_arn}:*"], Action = ["lambda:UpdateFunctionCode", "lambda:GetFunction",
      "lambda:GetFunctionConfiguration", "lambda:InvokeFunction", "lambda:UpdateAlias"] },
      { Effect = "Allow", Resource = var.bucket_arn, Action = ["s3:ListBucket"] },
      { Effect = "Allow", Resource = "${var.bucket_arn}/models/*", Action = ["s3:GetObject"] }
      ], length(var.pull_only_ecr_arns) == 0 ? [] : [
      { Effect = "Allow", Resource = var.pull_only_ecr_arns, Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"] }
    ])
  })
}

output "role_arn" { value = aws_iam_role.deploy.arn }
