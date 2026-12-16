# Pan Am agent on AWS: an ECR repository for the image and an IRSA role that lets
# the pod call Claude in Amazon Bedrock. The app itself runs on the existing
# eran-eks1 cluster (see ../k8s).

terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "cluster_name" {
  type    = string
  default = "eran-eks1"
}

variable "namespace" {
  type    = string
  default = "pan-am-agent"
}

variable "ts_team" {
  type    = string
  default = "ese"
  validation {
    condition     = contains(["ese", "shared"], var.ts_team)
    error_message = "ts_team must be ese or shared (TS sandbox governance)."
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      ts_creator = "eran.rahmani@datadoghq.com"
      ts_team    = var.ts_team
      app        = "pan-am-agent"
      # Keeps the TS sandbox governance (csmwg) from stopping the demo's roles mid-event.
      ts_exempt  = "true"
      ts_purpose = "Datadog AI Agent Observability and Security demo - pan-am-agent"
    }
  }
}

variable "zone_name" {
  type    = string
  default = "ese-aws.pipsquack.ca"
}

variable "hostname" {
  type    = string
  default = "panam.eranrh.ese-aws.pipsquack.ca"
}

# Set on the second apply, once Kubernetes has created the NLB (deploy.sh does this).
variable "lb_hostname" {
  type    = string
  default = ""
}

data "aws_caller_identity" "me" {}

data "aws_route53_zone" "ese" {
  name = var.zone_name
}

# HTTPS: an ACM certificate for the app's name, validated through the ESE zone.
resource "aws_acm_certificate" "app" {
  domain_name       = var.hostname
  validation_method = "DNS"
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "cert_validation" {
  for_each = {
    for o in aws_acm_certificate.app.domain_validation_options : o.domain_name => o
  }
  zone_id = data.aws_route53_zone.ese.zone_id
  name    = each.value.resource_record_name
  type    = each.value.resource_record_type
  records = [each.value.resource_record_value]
  ttl     = 300
}

resource "aws_acm_certificate_validation" "app" {
  certificate_arn         = aws_acm_certificate.app.arn
  validation_record_fqdns = [for r in aws_route53_record.cert_validation : r.fqdn]
}

resource "aws_route53_record" "app" {
  count   = var.lb_hostname == "" ? 0 : 1
  zone_id = data.aws_route53_zone.ese.zone_id
  name    = var.hostname
  type    = "CNAME"
  records = [var.lb_hostname]
  ttl     = 60
}

data "aws_eks_cluster" "this" {
  name = var.cluster_name
}

locals {
  oidc_issuer = replace(data.aws_eks_cluster.this.identity[0].oidc[0].issuer, "https://", "")
}

resource "aws_ecr_repository" "app" {
  name                 = "pan-am-agent"
  image_tag_mutability = "MUTABLE"
  force_delete         = true
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_iam_role" "app" {
  name = "pan-am-agent-bedrock"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = "arn:aws:iam::${data.aws_caller_identity.me.account_id}:oidc-provider/${local.oidc_issuer}" }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.oidc_issuer}:sub" = "system:serviceaccount:${var.namespace}:pan-am-agent"
          "${local.oidc_issuer}:aud" = "sts.amazonaws.com"
        }
      }
    }]
  })
}

# Claude in Amazon Bedrock (the /anthropic/v1/messages endpoint) is authorized by bedrock-mantle:CreateInference.
resource "aws_iam_role_policy" "bedrock" {
  name = "bedrock-claude"
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["bedrock-mantle:CreateInference"]
      Resource = "*"
    }]
  })
}

# Image builds run in CodeBuild (ARM), so deploying needs no local Docker.
resource "aws_s3_bucket" "build" {
  bucket        = "pan-am-agent-build-${data.aws_caller_identity.me.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "build" {
  bucket                  = aws_s3_bucket.build.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_iam_role" "build" {
  name = "pan-am-agent-codebuild"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "codebuild.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "build" {
  name = "build-and-push"
  role = aws_iam_role.build.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:GetObjectVersion"]
        Resource = "${aws_s3_bucket.build.arn}/*"
      },
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
          "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = aws_ecr_repository.app.arn
      },
    ]
  })
}

resource "aws_codebuild_project" "app" {
  name          = "pan-am-agent"
  service_role  = aws_iam_role.build.arn
  build_timeout = 20

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    type            = "ARM_CONTAINER"
    compute_type    = "BUILD_GENERAL1_SMALL"
    image           = "aws/codebuild/amazonlinux-aarch64-standard:3.0"
    privileged_mode = true # docker build
  }

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.build.bucket}/source.zip"
    buildspec = <<-EOT
      version: 0.2
      phases:
        pre_build:
          commands:
            - aws ecr get-login-password | docker login --username AWS --password-stdin $${IMAGE%%/*}
        build:
          commands:
            - docker build -t $IMAGE .
        post_build:
          commands:
            - docker push $IMAGE
    EOT
  }
}

output "build_bucket" {
  value = aws_s3_bucket.build.bucket
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "role_arn" {
  value = aws_iam_role.app.arn
}

output "certificate_arn" {
  value = aws_acm_certificate_validation.app.certificate_arn
}

output "url" {
  value = "https://${var.hostname}"
}
