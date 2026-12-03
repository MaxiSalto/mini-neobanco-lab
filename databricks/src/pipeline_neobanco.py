"""Pipeline Lakeflow: BRONZE (Auto Loader) -> SILVER (AUTO CDC). Gold está en gold.sql.

Es la versión Databricks de analytics/lake_pipeline.py. Las diferencias que importan:
  - bronze: Auto Loader recuerda qué archivos ya leyó; solo procesa los nuevos (no hace falta el lake-ingestor).
  - silver: AUTO CDC aplica cada INSERT/UPDATE/DELETE sobre la tabla (MERGE incremental),
    en vez de recalcular todo con row_number() como hace DuckDB en el lab local.
"""
from pyspark import pipelines as dp
from pyspark.sql import functions as F

CAT = spark.conf.get("catalog")  # noqa: F821 (spark lo inyecta el pipeline)
LANDING = spark.conf.get("landing")  # noqa: F821
BRONZE = f"{CAT}.bronze.mensajes"

# Mismo contrato que CDC en analytics/lake_pipeline.py, con tipos de Spark (STRING en vez de VARCHAR,
# TIMESTAMP en vez de TIMESTAMPTZ: Spark guarda los timestamps en UTC). Los CBU tampoco pasan a silver.
CDC = {
    "transfers": ("cdc.transfers.public.transfers", ["transfer_id"], {
        "transfer_id": "STRING", "customer_id": "STRING", "amount": "DECIMAL(18,2)", "currency": "STRING",
        "rail": "STRING", "status": "STRING", "reject_reason": "STRING",
        "created_at": "TIMESTAMP", "credited_at": "TIMESTAMP"}),
    "companies": ("cdc.cards.public.companies", ["company_id"], {
        "company_id": "STRING", "cuit": "STRING", "name": "STRING", "segment": "STRING", "created_at": "TIMESTAMP"}),
    "cards": ("cdc.cards.public.cards", ["card_id"], {
        "card_id": "STRING", "company_id": "STRING", "status": "STRING",
        "created_at": "TIMESTAMP", "activated_at": "TIMESTAMP"}),
    "card_movements": ("cdc.cards.public.card_movements", ["movement_id"], {
        "movement_id": "BIGINT", "card_id": "STRING", "type": "STRING", "amount": "DECIMAL(18,2)",
        "merchant_category": "STRING", "created_at": "TIMESTAMP"}),
    "credit_applications": ("cdc.credits.public.credit_applications", ["application_id"], {
        "application_id": "STRING", "customer_id": "STRING", "amount_requested": "DECIMAL(18,2)",
        "term_months": "INT", "score": "INT", "status": "STRING",
        "created_at": "TIMESTAMP", "decided_at": "TIMESTAMP"}),
    "installments": ("cdc.credits.public.installments", ["application_id", "n"], {
        "application_id": "STRING", "n": "INT", "due_date": "FECHA", "amount": "DECIMAL(18,2)", "paid_at": "FECHA"}),
}
EVENTOS = {
    "event_id": "STRING", "event_type": "STRING", "schema_version": "INT", "occurred_at": "TIMESTAMP",
    "trace_id": "STRING", "transfer_id": "STRING", "customer_id": "STRING", "amount": "DECIMAL(18,2)",
    "rail": "STRING", "status": "STRING", "reject_reason": "STRING"}


def columna(origen: str, nombre: str, tipo: str) -> str:
    valor = f"get_json_object({origen}, '$.{nombre}')"
    if tipo == "FECHA":  # Debezium manda las fechas como "días desde 1970-01-01"
        return f"date_add(DATE '1970-01-01', CAST({valor} AS INT)) AS {nombre}"
    return f"CAST({valor} AS {tipo}) AS {nombre}"


@dp.table(name=BRONZE, comment="Mensajes de Kafka tal cual llegaron (Auto Loader sobre el volume landing)")
def mensajes():
    return (spark.readStream.format("cloudFiles")  # noqa: F821
            .option("cloudFiles.format", "parquet")
            .load(LANDING)
            .withColumn("archivo", F.col("_metadata.file_path")))  # de qué archivo vino cada fila (linaje)


def cambios(topic: str, cols: dict):
    def leer():
        return (spark.readStream.table(BRONZE)  # noqa: F821
                .where(f"topic = '{topic}' AND value IS NOT NULL")  # value NULL = tombstone de Kafka
                .selectExpr("get_json_object(value, '$.op') AS op", "`offset` AS kafka_offset",
                            "coalesce(get_json_object(value, '$.after'), get_json_object(value, '$.before')) AS r")
                .selectExpr("op", "kafka_offset", *[columna("r", c, t) for c, t in cols.items()]))
    return leer


for tabla, (topic, pk, cols) in CDC.items():
    dp.temporary_view(name=f"cambios_{tabla}")(cambios(topic, cols))  # vista interna, no se publica
    dp.create_streaming_table(name=f"{CAT}.silver.{tabla}")
    dp.create_auto_cdc_flow(
        target=f"{CAT}.silver.{tabla}", source=f"cambios_{tabla}",
        keys=pk,
        sequence_by="kafka_offset",              # el último cambio por clave gana (Kafka ordena por clave)
        apply_as_deletes=F.expr("op = 'd'"),     # un DELETE en Postgres borra la fila en silver
        except_column_list=["op", "kafka_offset"],
        stored_as_scd_type=1,                    # 1 = solo el último estado; 2 = historial con vigencias
    )


@dp.table(name=f"{CAT}.silver.transfer_events", comment="Eventos de negocio (traen trace_id)")
@dp.expect("monto_positivo", "amount > 0")          # expectations: calidad de datos visible en la UI
@dp.expect("con_status", "status IS NOT NULL")      # (expect = avisa; expect_or_drop = descarta la fila)
def transfer_events():
    # shortcut: dropDuplicates sin watermark guarda todos los event_id en memoria; a escala real usar
    # withWatermark("occurred_at", ...) + dropDuplicatesWithinWatermark.
    return (spark.readStream.table(BRONZE)  # noqa: F821
            .where("topic = 'transfers.events'")
            .selectExpr(*[columna("value", c, t) for c, t in EVENTOS.items()])
            .dropDuplicates(["event_id"]))
