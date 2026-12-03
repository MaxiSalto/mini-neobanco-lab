# ---------- Fase 8: identidades con mínimo privilegio ----------
# Cada servicio tiene SU rol, con permiso solo a lo que usa (lo que está en su código, nada más).
# En el banco los pods de EKS asumen el rol con EKS Pod Identity; por eso la trust policy apunta a pods.eks.
# En el lab los servicios siguen usando las claves "test" de floci: los roles quedan declarados y validados
# (analytics/auditoria.py los revisa con reglas de mínimo privilegio + Access Analyzer), pero floci no los hace cumplir en cada llamada.

locals {
  cuenta          = data.aws_caller_identity.actual.account_id
  kafka           = "arn:aws:kafka:us-east-1:${data.aws_caller_identity.actual.account_id}"
  leer_kms        = { Effect = "Allow", Action = ["kms:Decrypt"], Resource = aws_kms_key.datos.arn }
  descubrir_kafka = { Effect = "Allow", Action = ["kafka:ListClusters", "kafka:GetBootstrapBrokers"], Resource = "*" }

  secreto = { for s in ["transfers", "cards", "credits"] : s => {
    Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = aws_secretsmanager_secret.db[s].arn
  } }
  publicar = { for s in ["transfers", "cards", "credits"] : s => {
    Effect   = "Allow", Action = ["kafka-cluster:Connect", "kafka-cluster:DescribeTopic", "kafka-cluster:WriteData"]
    Resource = ["${local.kafka}:cluster/lab-events/*", "${local.kafka}:topic/lab-events/*/${s}.events"]
  } }

  permisos = {
    transfers = [local.secreto["transfers"], local.publicar["transfers"], local.leer_kms, local.descubrir_kafka,
    { Effect = "Allow", Action = ["dynamodb:GetItem"], Resource = aws_dynamodb_table.flags.arn }] # lee el kill switch
    cards   = [local.secreto["cards"], local.publicar["cards"], local.leer_kms, local.descubrir_kafka]
    credits = [local.secreto["credits"], local.publicar["credits"], local.leer_kms, local.descubrir_kafka]
    lake-ingestor = [local.descubrir_kafka,
      { Effect = "Allow", Action = ["kafka-cluster:Connect", "kafka-cluster:DescribeTopic", "kafka-cluster:ReadData", "kafka-cluster:AlterGroup", "kafka-cluster:DescribeGroup"]
      Resource = ["${local.kafka}:cluster/lab-events/*", "${local.kafka}:topic/lab-events/*/*", "${local.kafka}:group/lab-events/*/lake-ingestor"] },
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.lake.arn}/bronze/*" }, # solo escribe bronze
    { Effect = "Allow", Action = ["kms:GenerateDataKey"], Resource = aws_kms_key.datos.arn }]
    remediator = [
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Scan"]
    Resource = [aws_dynamodb_table.flags.arn, aws_dynamodb_table.incidents.arn] }]
  }
}

resource "aws_iam_role" "servicio" {
  for_each = local.permisos
  name     = "svc-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "pods.eks.amazonaws.com" },
    Action = ["sts:AssumeRole", "sts:TagSession"] }]
  })
  tags = { service = each.key }
}

resource "aws_iam_role_policy" "servicio" {
  for_each = local.permisos
  name     = "minimo-privilegio"
  role     = aws_iam_role.servicio[each.key].id
  policy   = jsonencode({ Version = "2012-10-17", Statement = each.value })
}

# --- personas: el analista de datos lee silver y consulta con Athena; bronze (con CBU) le está vedado ---
# En el banco esto es un "permission set" de IAM Identity Center (SSO), con MFA.
resource "aws_iam_role" "analista" {
  name = "analista-datos"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { AWS = "arn:aws:iam::${local.cuenta}:root" }, Action = "sts:AssumeRole",
    Condition = { Bool = { "aws:MultiFactorAuthPresent" = "true" } } }]
  })
}

resource "aws_iam_role_policy" "analista" {
  name = "lectura-silver-athena"
  role = aws_iam_role.analista.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "LeerSilver", Effect = "Allow", Action = ["s3:GetObject"], Resource = "${aws_s3_bucket.lake.arn}/silver/*" },
      { Sid = "ListarSilver", Effect = "Allow", Action = ["s3:ListBucket"], Resource = aws_s3_bucket.lake.arn,
      Condition = { StringLike = { "s3:prefix" = ["silver/*", "athena-results/*"] } } },
      { Sid = "ResultadosAthena", Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = "${aws_s3_bucket.lake.arn}/athena-results/*" },
      { Sid = "Athena", Effect = "Allow", Action = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults"],
      Resource = aws_athena_workgroup.lab.arn },
      { Sid = "Catalogo", Effect = "Allow", Action = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartitions"],
      Resource = ["arn:aws:glue:us-east-1:${local.cuenta}:catalog", aws_glue_catalog_database.lake.arn, "arn:aws:glue:us-east-1:${local.cuenta}:table/lake/*"] },
      local.leer_kms,
      # Un Deny explícito gana siempre: aunque otro permiso lo habilite por error, bronze queda cerrado.
      { Sid = "NuncaBronze", Effect = "Deny", Action = "s3:GetObject", Resource = "${aws_s3_bucket.lake.arn}/bronze/*" },
    ]
  })
}

# --- Databricks: el "storage credential" de Unity Catalog ---
# Así consume el banco: Databricks asume este rol para leer/escribir el lake (sin copiar archivos).
# El principal es el rol de Unity Catalog de Databricks (docs de Databricks, "Create a storage credential");
# el external ID es el ID de la cuenta de Databricks del banco. El rol también debe poder asumirse a sí mismo.
variable "databricks_external_id" {
  default = "00000000-0000-0000-0000-000000000000" # en el banco: el account ID de Databricks
}

resource "aws_iam_role" "databricks_uc" {
  name = "databricks-uc"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Principal = { AWS = ["arn:aws:iam::414351767826:role/unity-catalog-prod-UCMasterRole-14S5ZJVKOTYTL",
      "arn:aws:iam::${local.cuenta}:role/databricks-uc"] }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "sts:ExternalId" = var.databricks_external_id } }
    }]
  })
}

resource "aws_iam_role_policy" "databricks_uc" {
  name = "lake-para-unity-catalog"
  role = aws_iam_role.databricks_uc.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], Resource = "${aws_s3_bucket.lake.arn}/*" },
      { Effect = "Allow", Action = ["s3:ListBucket", "s3:GetBucketLocation"], Resource = aws_s3_bucket.lake.arn },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey*"], Resource = aws_kms_key.datos.arn },
      { Effect = "Allow", Action = "sts:AssumeRole", Resource = "arn:aws:iam::${local.cuenta}:role/databricks-uc" },
    ]
  })
}
