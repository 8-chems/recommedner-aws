# QuickSight itself is not provisioned. This is the read policy to attach to its service role.
variable "name" { type = string }
variable "bucket_arn" { type = string }

resource "aws_iam_policy" "read" {
  name = "${var.name}-quicksight-read"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Resource = [var.bucket_arn], Action = ["s3:ListBucket", "s3:GetBucketLocation"] },
      { Effect = "Allow", Resource = "${var.bucket_arn}/analytics/*", Action = ["s3:GetObject"] },
      { Effect = "Allow", Resource = "${var.bucket_arn}/athena-results/*", Action = ["s3:GetObject", "s3:PutObject"] },
      { Effect = "Allow", Resource = "*", Action = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
      "athena:GetWorkGroup", "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartitions"] }
    ]
  })
}
