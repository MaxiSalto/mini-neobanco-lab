# ---------- Fase 8: organización multi-cuenta (patrón Landing Zone / baseline FSI de aws-samples) ----------
# Un banco no usa UNA cuenta: separa por función para que un error o un acceso indebido quede contenido.
#   Security        log-archive: los logs de auditoría viven aparte, nadie de producto los puede borrar
#   Infrastructure  red, DNS, CI/CD compartidos
#   Workloads/Prod  los microservicios de producción (en el lab: la cuenta por defecto 000000000000)
#   Workloads/NonProd  dev / QA
#   Data            data-platform: lake, catálogo, Databricks
# Las SCP son "barandas" de la organización: ni el admin de una cuenta puede saltarlas.

resource "aws_organizations_organization" "banco" {
  feature_set          = "ALL"
  enabled_policy_types = ["SERVICE_CONTROL_POLICY"]
}

locals {
  root_id = aws_organizations_organization.banco.roots[0].id
}

resource "aws_organizations_organizational_unit" "top" {
  for_each  = toset(["Security", "Infrastructure", "Workloads", "Data"])
  name      = each.key
  parent_id = local.root_id
}

resource "aws_organizations_organizational_unit" "workloads" {
  for_each  = toset(["Prod", "NonProd"])
  name      = each.key
  parent_id = aws_organizations_organizational_unit.top["Workloads"].id
}

resource "aws_organizations_account" "cuenta" {
  for_each          = { log-archive = "Security", data-platform = "Data" }
  name              = each.key
  email             = "${each.key}@example.com" # en el banco: una casilla grupal por cuenta
  parent_id         = aws_organizations_organizational_unit.top[each.value].id
  close_on_deletion = true
}

# SCP 1: todo en us-east-1 (residencia de datos). Los servicios globales quedan exceptuados.
resource "aws_organizations_policy" "solo_region" {
  name       = "deny-fuera-de-us-east-1"
  depends_on = [aws_organizations_organization.banco] # sin organización no hay SCPs
  content = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "SoloRegionAprobada"
      Effect    = "Deny"
      NotAction = ["iam:*", "organizations:*", "sts:*", "budgets:*", "cloudfront:*", "route53:*", "support:*"]
      Resource  = "*"
      Condition = { StringNotEquals = { "aws:RequestedRegion" = ["us-east-1"] } }
    }]
  })
}

# SCP 2: nadie apaga ni borra la auditoría (requisito típico de regulador).
resource "aws_organizations_policy" "proteger_cloudtrail" {
  name       = "deny-apagar-cloudtrail"
  depends_on = [aws_organizations_organization.banco] # sin organización no hay SCPs
  content = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "AuditoriaIntocable"
      Effect   = "Deny"
      Action   = ["cloudtrail:StopLogging", "cloudtrail:DeleteTrail", "cloudtrail:UpdateTrail", "cloudtrail:PutEventSelectors"]
      Resource = "*"
    }]
  })
}

resource "aws_organizations_policy_attachment" "scp" {
  for_each = {
    "region-workloads"     = [aws_organizations_policy.solo_region.id, aws_organizations_organizational_unit.top["Workloads"].id]
    "region-data"          = [aws_organizations_policy.solo_region.id, aws_organizations_organizational_unit.top["Data"].id]
    "cloudtrail-workloads" = [aws_organizations_policy.proteger_cloudtrail.id, aws_organizations_organizational_unit.top["Workloads"].id]
    "cloudtrail-data"      = [aws_organizations_policy.proteger_cloudtrail.id, aws_organizations_organizational_unit.top["Data"].id]
  }
  policy_id = each.value[0]
  target_id = each.value[1]
}

output "cuentas" {
  value = { for k, a in aws_organizations_account.cuenta : k => a.id }
}
