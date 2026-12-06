variable "name" { type = string }
variable "bucket_arn" { type = string }
variable "ecr_arn" { type = string }

resource "aws_sagemaker_model_package_group" "this" {
  model_package_group_name = "${var.name}-two-tower"
}

resource "aws_iam_role" "sagemaker" {
  name = "${var.name}-sagemaker"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "sagemaker.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "sagemaker" {
  role = aws_iam_role.sagemaker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Resource = [var.bucket_arn, "${var.bucket_arn}/*"],
      Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"] },
      { Effect = "Allow", Resource = "*", Action = ["ecr:GetAuthorizationToken"] },
      { Effect = "Allow", Resource = var.ecr_arn,
      Action = ["ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"] },
      { Effect = "Allow", Resource = "arn:aws:logs:*:*:log-group:/aws/sagemaker/*",
      Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"] },
      { Effect = "Allow", Resource = "*", Action = ["cloudwatch:PutMetricData"] }
    ]
  })
}

output "group" { value = aws_sagemaker_model_package_group.this.model_package_group_name }
output "role_arn" { value = aws_iam_role.sagemaker.arn }
