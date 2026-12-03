# Infraestructura como código (IaC) de la Fase 1.
# Esto es lo que en el banco escribe el equipo de plataforma con OpenTofu + Terramate.
# Mismo código, distinto endpoint: apuntado a AWS real crearía lo mismo.

terraform {
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.80" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

variable "aws_endpoint" {
  default = "http://floci:4566"
}

provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true
  s3_use_path_style           = true

  endpoints {
    rds            = var.aws_endpoint
    secretsmanager = var.aws_endpoint
    s3             = var.aws_endpoint
    sts            = var.aws_endpoint
    iam            = var.aws_endpoint
    kafka          = var.aws_endpoint
    dynamodb       = var.aws_endpoint
    glue           = var.aws_endpoint
    athena         = var.aws_endpoint
    redshift       = var.aws_endpoint
    organizations  = var.aws_endpoint # Fase 8
    kms            = var.aws_endpoint
    cloudtrail     = var.aws_endpoint
    budgets        = var.aws_endpoint
  }

  # FinOps: toda pieza lleva tags para saber de quién es y cuánto cuesta.
  default_tags {
    tags = { env = "lab", project = "mini-neobanco", managed_by = "opentofu", cost_center = "datos-lab", data_classification = "interna" }
  }
}

# Un microservicio por producto del MVP -> una base por microservicio ("persistencia propia").
locals {
  servicios = {
    transfers = "Transferencias"
    cards     = "Tarjeta prepaga empresas"
    credits   = "Creditos"
  }
}

resource "random_password" "db" {
  for_each = local.servicios
  length   = 20
  special  = false
}

resource "aws_db_instance" "svc" {
  for_each             = local.servicios
  identifier           = "${each.key}-db"
  engine               = "postgres"
  engine_version       = "16.3"
  instance_class       = "db.t3.micro"
  allocated_storage    = 20
  db_name              = each.key
  username             = "${each.key}_app"
  password             = random_password.db[each.key].result
  skip_final_snapshot  = true
  parameter_group_name = aws_db_parameter_group.cdc.name
  storage_encrypted    = true # Fase 8: cifrado en reposo con la llave del banco
  kms_key_id           = aws_kms_key.datos.arn
  tags                 = { service = each.key, product = each.value }
}

# Fase 4: CDC lee el log de transacciones (WAL). En RDS real se habilita con este parámetro + reboot.
# floci 2.6 lo aplica igual que RDS. El permiso de replicación (rds_replication) lo da lab.ps1.
resource "aws_db_parameter_group" "cdc" {
  name   = "lab-postgres16-cdc"
  family = "postgres16"
  parameter {
    name         = "rds.logical_replication"
    value        = "1"
    apply_method = "pending-reboot"
  }
}

# Nadie tiene la contraseña "a mano": el servicio la lee de Secrets Manager al arrancar.
resource "aws_secretsmanager_secret" "db" {
  for_each                = local.servicios
  name                    = "lab/${each.key}/db"
  recovery_window_in_days = 0
  kms_key_id              = aws_kms_key.datos.arn
  tags                    = { service = each.key }
}

resource "aws_secretsmanager_secret_version" "db" {
  for_each  = local.servicios
  secret_id = aws_secretsmanager_secret.db[each.key].id
  secret_string = jsonencode({
    host     = aws_db_instance.svc[each.key].address
    port     = aws_db_instance.svc[each.key].port
    dbname   = each.key
    username = aws_db_instance.svc[each.key].username
    password = random_password.db[each.key].result
  })
}

# Fase 2: Kafka administrado (MSK). Cada servicio publica acá sus eventos de negocio.
# En floci las subnets son de mentira; en AWS real serían las subnets privadas de la VPC.
resource "aws_msk_cluster" "eventos" {
  cluster_name           = "lab-events"
  kafka_version          = "3.6.0"
  number_of_broker_nodes = 1
  broker_node_group_info {
    instance_type   = "kafka.t3.small"
    client_subnets  = ["subnet-lab-a"]
    security_groups = ["sg-lab-kafka"]
  }
}

# ---------- Fase 3: remediación autónoma ----------
# Kill switch: un "interruptor" por red que lee transfers-svc. Lo prende/apaga el remediador (o un humano).
resource "aws_dynamodb_table" "flags" {
  name         = "lab-flags"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "flag"
  attribute {
    name = "flag"
    type = "S"
  }
}

# Tickets de incidentes con formato Jira (en el banco: Jira de verdad).
resource "aws_dynamodb_table" "incidents" {
  name         = "lab-incidents"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "key"
  attribute {
    name = "key"
    type = "S"
  }
}

# ---------- Fase 4: lake (S3 + Glue + Athena) y warehouse (Redshift) ----------
resource "aws_s3_bucket" "lake" {
  bucket        = "lab-lake"
  force_destroy = true
  tags          = { data_classification = "confidencial" } # bronze tiene CBU
}

# Catálogo: "qué tablas hay en el lake y con qué columnas". Las tablas las registra el pipeline (como un Glue Crawler).
resource "aws_glue_catalog_database" "lake" {
  name = "lake"
}

resource "aws_athena_workgroup" "lab" {
  name          = "lab"
  force_destroy = true
  configuration {
    result_configuration {
      output_location = "s3://${aws_s3_bucket.lake.bucket}/athena-results/"
    }
  }
}

resource "random_password" "dwh" {
  length  = 20
  special = false
}

resource "aws_redshift_cluster" "dwh" {
  cluster_identifier  = "lab-dwh"
  database_name       = "dev"
  master_username     = "dwh_admin"
  master_password     = "A${random_password.dwh.result}1"
  node_type           = "dc2.large"
  cluster_type        = "single-node"
  skip_final_snapshot = true
  lifecycle {
    # shortcut: floci 2.6 devuelve otros valores (puerto del proxy, nodos, versión) y el plan nunca queda limpio;
    # en AWS real se saca esta línea para detectar cambios hechos a mano (drift).
    ignore_changes = all
  }
}

resource "aws_secretsmanager_secret" "dwh" {
  name                    = "lab/redshift/db"
  recovery_window_in_days = 0
  kms_key_id              = aws_kms_key.datos.arn
}

resource "aws_secretsmanager_secret_version" "dwh" {
  secret_id = aws_secretsmanager_secret.dwh.id
  secret_string = jsonencode({
    host     = split(":", aws_redshift_cluster.dwh.endpoint)[0]
    port     = aws_redshift_cluster.dwh.port
    dbname   = "dev"
    username = "dwh_admin"
    password = "A${random_password.dwh.result}1"
  })
}

output "kafka_bootstrap" {
  value = aws_msk_cluster.eventos.bootstrap_brokers
}

output "bases" {
  value = { for k, db in aws_db_instance.svc : k => "${db.address}:${db.port}" }
}
