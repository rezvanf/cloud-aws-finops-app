# Optional: only needed if `finops-report preflight` shows your existing role is missing
# a permission. Attaches the minimal read-only policy to that role; it creates no new role.
#
#   terraform init && terraform apply -var role_name=<your-existing-role-name>
#
# Apply in the payer (management) account. Cost Explorer and Organizations are global
# services, so the provider region only affects where Terraform makes API calls.

terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 5.0" }
  }
}

provider "aws" {
  region = "us-east-1"
}

variable "role_name" {
  description = "Name of the existing billing read role in the payer account"
  type        = string
}

data "aws_iam_role" "existing" {
  name = var.role_name
}

resource "aws_iam_policy" "finops_report_read" {
  name        = "finops-monthly-report-read"
  description = "Read-only access for the monthly FinOps report (Cost Explorer + Organizations)"
  policy      = file("${path.module}/required-permissions.json")
}

resource "aws_iam_role_policy_attachment" "attach" {
  role       = data.aws_iam_role.existing.name
  policy_arn = aws_iam_policy.finops_report_read.arn
}
