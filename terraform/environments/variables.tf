variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "enable_streaming" {
  type    = bool
  default = false
}

variable "enable_model_registry" {
  type    = bool
  default = false
}

variable "enable_mwaa" {
  type    = bool
  default = false
}

variable "enable_redshift" {
  type    = bool
  default = false
}

variable "enable_quicksight_policy" {
  type    = bool
  default = false
}

variable "api_image_uri" {
  type    = string
  default = ""
}

variable "api_key_ssm_name" {
  type    = string
  default = "/recsys/dev/api-key"
}

variable "alert_email" {
  type    = string
  default = ""
}

variable "monthly_budget_usd" {
  type    = number
  default = 10
}

variable "github_repository" {
  type    = string
  default = ""
}

variable "github_environment" {
  type    = string
  default = "staging"
}

variable "github_oidc_provider_arn" {
  type    = string
  default = ""
}

variable "extra_pull_ecr_arns" {
  type    = list(string)
  default = []
}

variable "mwaa_subnet_ids" {
  type    = list(string)
  default = []
}

variable "mwaa_security_group_ids" {
  type    = list(string)
  default = []
}

variable "mwaa_execution_role_arn" {
  type    = string
  default = ""
}

variable "pseudonym_ssm_name" {
  type    = string
  default = "/recsys/dev/pseudonym-key"
}
