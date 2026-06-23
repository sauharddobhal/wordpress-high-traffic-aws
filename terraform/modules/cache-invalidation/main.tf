# Packages and deploys the cache-invalidation Lambda from scripts/cache-invalidation-lambda,
# fronted by a Lambda Function URL (no API Gateway needed for a single webhook endpoint;
# Function URLs are the right-sized tool here). Auth type is NONE at the Function URL
# level, the shared-secret check inside the handler is what actually gates access, since
# a WordPress webhook plugin can't easily do SigV4-signed requests.

data "archive_file" "lambda_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../../../scripts/cache-invalidation-lambda"
  output_path = "${path.module}/.build/cache-invalidation-lambda.zip"
  excludes    = ["tests", "requirements.txt", "__pycache__"]
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.name_prefix}-cache-invalidation-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy_attachment" "lambda_basic_execution" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Scoped to exactly this distribution, not "cloudfront:*" on "*"; a webhook function
# compromised by a leaked shared secret should only be able to invalidate cache, not
# touch any other CloudFront distribution in the account.
data "aws_iam_policy_document" "lambda_invalidation_access" {
  statement {
    effect    = "Allow"
    actions   = ["cloudfront:CreateInvalidation"]
    resources = [var.cloudfront_distribution_arn]
  }
}

resource "aws_iam_role_policy" "lambda_invalidation_access" {
  name   = "${var.name_prefix}-cache-invalidation-policy"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda_invalidation_access.json
}

resource "aws_lambda_function" "this" {
  function_name    = "${var.name_prefix}-cache-invalidation"
  role             = aws_iam_role.lambda.arn
  handler          = "handler.handler"
  runtime          = "python3.12"
  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      CLOUDFRONT_DISTRIBUTION_ID = var.cloudfront_distribution_id
      WEBHOOK_SHARED_SECRET      = var.webhook_shared_secret
    }
  }
}

resource "aws_lambda_function_url" "this" {
  function_name      = aws_lambda_function.this.function_name
  authorization_type = "NONE"
}
