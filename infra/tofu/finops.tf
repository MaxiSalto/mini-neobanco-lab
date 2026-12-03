# ---------- Fase 8: FinOps ----------
# Presupuesto mensual del proyecto (filtrado por el tag que ponen los default_tags del provider).
# En el banco hay uno por producto/equipo y la alerta va al dueño del costo, no solo a infraestructura.
resource "aws_budgets_budget" "lab" {
  name         = "mini-neobanco-mensual"
  account_id   = data.aws_caller_identity.actual.account_id
  budget_type  = "COST"
  limit_amount = "50"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  cost_filter {
    name   = "TagKeyValue"
    values = ["user:project$mini-neobanco"]
  }
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED" # avisa ANTES de pasarse, por la proyección del mes
    subscriber_email_addresses = ["finops@example.com"]
  }
}
