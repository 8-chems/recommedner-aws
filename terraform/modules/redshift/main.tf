variable "name" { type = string }

resource "aws_redshiftserverless_namespace" "this" {
  namespace_name        = var.name
  manage_admin_password = true
}

resource "aws_redshiftserverless_workgroup" "this" {
  namespace_name      = aws_redshiftserverless_namespace.this.namespace_name
  workgroup_name      = var.name
  base_capacity       = 8
  publicly_accessible = false
}
