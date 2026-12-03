# ---------- Fase 8: cifrado, bucket endurecido y auditoría ----------
data "aws_caller_identity" "actual" {}

# Una llave propia (CMK) para los datos: el banco controla quién puede descifrar y puede rotarla o revocarla.
resource "aws_kms_key" "datos" {
  description         = "Cifrado de datos del lab (lake, secretos, bases)"
  enable_key_rotation = true
}

resource "aws_kms_alias" "datos" {
  name          = "alias/lab-datos"
  target_key_id = aws_kms_key.datos.key_id
}

# --- lake: cifrado por defecto, versionado (se puede recuperar lo pisado), nada público, solo TLS ---
resource "aws_s3_bucket_versioning" "lake" {
  bucket = aws_s3_bucket.lake.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.datos.arn
    }
    bucket_key_enabled = true # menos llamadas a KMS = menos costo
  }
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# En AWS real esto rechaza cualquier acceso sin HTTPS. floci no lo hace cumplir (el lab usa http://),
# por eso no rompe nada acá; si activás FLOCI_SERVICES_S3_ENFORCE_AUTH, ojo con esta política.
resource "aws_s3_bucket_policy" "lake" {
  bucket = aws_s3_bucket.lake.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "SoloTLS"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.lake.arn, "${aws_s3_bucket.lake.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.lake]
}

# --- auditoría: CloudTrail registra QUIÉN hizo QUÉ (gestión + lecturas/escrituras del lake) ---
resource "aws_s3_bucket" "auditoria" {
  bucket        = "lab-audit-logs" # en el banco vive en la cuenta log-archive
  force_destroy = true
  tags          = { data_classification = "restringida" }
}

resource "aws_s3_bucket_policy" "auditoria" {
  bucket = aws_s3_bucket.auditoria.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "CloudTrailAcl", Effect = "Allow", Principal = { Service = "cloudtrail.amazonaws.com" },
      Action = "s3:GetBucketAcl", Resource = aws_s3_bucket.auditoria.arn },
      { Sid    = "CloudTrailWrite", Effect = "Allow", Principal = { Service = "cloudtrail.amazonaws.com" },
        Action = "s3:PutObject", Resource = "${aws_s3_bucket.auditoria.arn}/AWSLogs/${data.aws_caller_identity.actual.account_id}/*",
      Condition = { StringEquals = { "s3:x-amz-acl" = "bucket-owner-full-control" } } },
    ]
  })
}

resource "aws_cloudtrail" "auditoria" {
  name                          = "lab-auditoria"
  s3_bucket_name                = aws_s3_bucket.auditoria.id
  include_global_service_events = true
  enable_log_file_validation    = true # detecta si alguien modificó un log
  event_selector {
    read_write_type           = "All"
    include_management_events = true
    data_resource {
      type   = "AWS::S3::Object"
      values = ["${aws_s3_bucket.lake.arn}/"] # quién leyó o escribió cada archivo del lake
    }
  }
  depends_on = [aws_s3_bucket_policy.auditoria]
}
