variable "name" { type = string }
variable "bucket" { type = string }
variable "bucket_arn" { type = string }
variable "source_dir" { type = string }

resource "aws_kinesis_stream" "events" {
  name             = "${var.name}-events"
  shard_count      = 1
  retention_period = 24
  encryption_type  = "KMS"
  kms_key_id       = "alias/aws/kinesis"
}

resource "aws_dynamodb_table" "features" {
  name         = "${var.name}-features"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"
  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
  ttl {
    attribute_name = "expires"
    enabled        = true
  }
  server_side_encryption { enabled = true }
}

resource "aws_sqs_queue" "dlq" {
  name                      = "${var.name}-events-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

data "archive_file" "processor" {
  type        = "zip"
  output_path = "${path.root}/.build/processor.zip"
  source {
    filename = "recsys/__init__.py"
    content  = "# package\n"
  }
  dynamic "source" {
    for_each = fileset("${var.source_dir}/streaming", "*.py")
    content {
      filename = "recsys/streaming/${source.value}"
      content  = "# ${source.value}\n${file("${var.source_dir}/streaming/${source.value}")}"
    }
  }
}

resource "aws_iam_role" "processor" {
  name = "${var.name}-processor"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "lambda.amazonaws.com" } }]
  })
}

resource "aws_cloudwatch_log_group" "processor" {
  name              = "/aws/lambda/${var.name}-processor"
  retention_in_days = 14
}

resource "aws_iam_role_policy" "processor" {
  role = aws_iam_role.processor.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Resource = aws_kinesis_stream.events.arn,
      Action = ["kinesis:GetRecords", "kinesis:GetShardIterator", "kinesis:DescribeStream", "kinesis:DescribeStreamSummary", "kinesis:ListShards"] },
      { Effect = "Allow", Resource = "*", Action = ["kinesis:ListStreams"] },
      { Effect = "Allow", Resource = aws_dynamodb_table.features.arn, Action = ["dynamodb:PutItem"] },
      { Effect = "Allow", Resource = aws_sqs_queue.dlq.arn, Action = ["sqs:SendMessage"] },
      { Effect = "Allow", Resource = "${aws_cloudwatch_log_group.processor.arn}:*", Action = ["logs:CreateLogStream", "logs:PutLogEvents"] }
    ]
  })
}

resource "aws_lambda_function" "processor" {
  function_name    = "${var.name}-processor"
  role             = aws_iam_role.processor.arn
  runtime          = "python3.12"
  handler          = "recsys.streaming.lambda_handler.handler"
  filename         = data.archive_file.processor.output_path
  source_code_hash = data.archive_file.processor.output_base64sha256
  timeout          = 60
  memory_size      = 256
  environment {
    variables = {
      FEATURE_TABLE = aws_dynamodb_table.features.name
      DLQ_URL       = aws_sqs_queue.dlq.url
    }
  }
  depends_on = [aws_cloudwatch_log_group.processor, aws_iam_role_policy.processor]
}

resource "aws_lambda_event_source_mapping" "events" {
  event_source_arn               = aws_kinesis_stream.events.arn
  function_name                  = aws_lambda_function.processor.arn
  starting_position              = "LATEST"
  batch_size                     = 100
  maximum_retry_attempts         = 5
  maximum_record_age_in_seconds  = 3600
  bisect_batch_on_function_error = true
  function_response_types        = ["ReportBatchItemFailures"]
  destination_config {
    on_failure { destination_arn = aws_sqs_queue.dlq.arn }
  }
}

resource "aws_cloudwatch_log_group" "firehose" {
  name              = "/aws/firehose/${var.name}"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_stream" "firehose" {
  name           = "delivery"
  log_group_name = aws_cloudwatch_log_group.firehose.name
}

resource "aws_iam_role" "firehose" {
  name = "${var.name}-firehose"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "firehose.amazonaws.com" } }]
  })
}

resource "aws_iam_role_policy" "firehose" {
  role = aws_iam_role.firehose.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Resource = aws_kinesis_stream.events.arn,
      Action = ["kinesis:DescribeStream", "kinesis:GetShardIterator", "kinesis:GetRecords", "kinesis:ListShards"] },
      { Effect = "Allow", Resource = [var.bucket_arn, "${var.bucket_arn}/*"],
      Action = ["s3:AbortMultipartUpload", "s3:GetBucketLocation", "s3:ListBucket", "s3:ListBucketMultipartUploads", "s3:PutObject"] },
      { Effect = "Allow", Resource = "${aws_cloudwatch_log_group.firehose.arn}:*", Action = ["logs:PutLogEvents"] }
    ]
  })
}

resource "aws_kinesis_firehose_delivery_stream" "archive" {
  name        = "${var.name}-archive"
  destination = "extended_s3"

  kinesis_source_configuration {
    kinesis_stream_arn = aws_kinesis_stream.events.arn
    role_arn           = aws_iam_role.firehose.arn
  }

  extended_s3_configuration {
    role_arn            = aws_iam_role.firehose.arn
    bucket_arn          = var.bucket_arn
    prefix              = "bronze/events/dt=!{partitionKeyFromQuery:dt}/event_type=!{partitionKeyFromQuery:event_type}/"
    error_output_prefix = "bronze/errors/!{firehose:error-output-type}/"
    buffering_size      = 64
    buffering_interval  = 300
    compression_format  = "GZIP"

    dynamic_partitioning_configuration { enabled = true }

    processing_configuration {
      enabled = true
      processors {
        type = "MetadataExtraction"
        parameters {
          parameter_name  = "MetadataExtractionQuery"
          parameter_value = "{dt:(.timestamp|floor|strftime(\"%Y-%m-%d\")),event_type:.event_type}"
        }
        parameters {
          parameter_name  = "JsonParsingEngine"
          parameter_value = "JQ-1.6"
        }
      }
    }

    cloudwatch_logging_options {
      enabled         = true
      log_group_name  = aws_cloudwatch_log_group.firehose.name
      log_stream_name = aws_cloudwatch_log_stream.firehose.name
    }
  }
  depends_on = [aws_iam_role_policy.firehose]
}

output "stream_name" { value = aws_kinesis_stream.events.name }
output "stream_arn" { value = aws_kinesis_stream.events.arn }
output "table_name" { value = aws_dynamodb_table.features.name }
output "table_arn" { value = aws_dynamodb_table.features.arn }
output "dlq_name" { value = aws_sqs_queue.dlq.name }
output "processor_name" { value = aws_lambda_function.processor.function_name }
output "firehose_name" { value = aws_kinesis_firehose_delivery_stream.archive.name }
