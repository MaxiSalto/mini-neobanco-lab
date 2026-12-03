"""Pipeline del lake: BRONZE (crudo) -> SILVER (limpio) -> catálogo Glue -> Redshift.

  bronze  s3://lab-lake/bronze/   lo que llegó de Kafka, tal cual (lo escribe el lake-ingestor)
  silver  s3://lab-lake/silver/   una tabla por entidad: tipada, sin duplicados, "foto" al último cambio
  Glue    catálogo "lake"         registra las tablas para que Athena las vea (lo que haría un Glue Crawler)
  Redshift schema silver + mart   el warehouse: tablas cargadas + agregados listos para BI

En el banco: esto es un job de Databricks / Glue que corre programado (por ejemplo cada hora).
Uso:  .\\.venv\\Scripts\\python analytics\\lake_pipeline.py
"""
import time

import boto3
import duckdb

from labdb import AWS, secret

LAKE = "s3://lab-lake"

# CDC: tabla silver -> (topic de Debezium, clave primaria, columnas y tipos).
# Los CBU no pasan a silver: minimización de datos (si analítica no los necesita, no se copian).
CDC = {
    "transfers": ("cdc.transfers.public.transfers", ["transfer_id"], {
        "transfer_id": "VARCHAR", "customer_id": "VARCHAR", "amount": "DECIMAL(18,2)", "currency": "VARCHAR",
        "rail": "VARCHAR", "status": "VARCHAR", "reject_reason": "VARCHAR",
        "created_at": "TIMESTAMPTZ", "credited_at": "TIMESTAMPTZ"}),
    "companies": ("cdc.cards.public.companies", ["company_id"], {
        "company_id": "VARCHAR", "cuit": "VARCHAR", "name": "VARCHAR", "segment": "VARCHAR", "created_at": "TIMESTAMPTZ"}),
    "cards": ("cdc.cards.public.cards", ["card_id"], {
        "card_id": "VARCHAR", "company_id": "VARCHAR", "status": "VARCHAR",
        "created_at": "TIMESTAMPTZ", "activated_at": "TIMESTAMPTZ"}),
    "card_movements": ("cdc.cards.public.card_movements", ["movement_id"], {
        "movement_id": "BIGINT", "card_id": "VARCHAR", "type": "VARCHAR", "amount": "DECIMAL(18,2)",
        "merchant_category": "VARCHAR", "created_at": "TIMESTAMPTZ"}),
    "credit_applications": ("cdc.credits.public.credit_applications", ["application_id"], {
        "application_id": "VARCHAR", "customer_id": "VARCHAR", "amount_requested": "DECIMAL(18,2)",
        "term_months": "INTEGER", "score": "INTEGER", "status": "VARCHAR",
        "created_at": "TIMESTAMPTZ", "decided_at": "TIMESTAMPTZ"}),
    "installments": ("cdc.credits.public.installments", ["application_id", "n"], {
        "application_id": "VARCHAR", "n": "INTEGER", "due_date": "FECHA", "amount": "DECIMAL(18,2)", "paid_at": "FECHA"}),
}
# Eventos de negocio (los publica el microservicio, no CDC). Traen el trace_id: el puente con la observabilidad.
EVENTOS = {"transfer_events": ("transfers.events", {
    "event_id": "VARCHAR", "event_type": "VARCHAR", "schema_version": "INTEGER", "occurred_at": "TIMESTAMPTZ",
    "trace_id": "VARCHAR", "transfer_id": "VARCHAR", "customer_id": "VARCHAR", "amount": "DECIMAL(18,2)",
    "rail": "VARCHAR", "status": "VARCHAR", "reject_reason": "VARCHAR"})}
HIVE = {"VARCHAR": "string", "BIGINT": "bigint", "INTEGER": "int", "DOUBLE": "double", "DATE": "date",
        "BOOLEAN": "boolean", "TIMESTAMP WITH TIME ZONE": "timestamp", "TIMESTAMP": "timestamp"}


def columna(origen: str, nombre: str, tipo: str) -> str:
    valor = f"{origen}->>'{nombre}'"
    if tipo == "FECHA":  # Debezium manda las fechas como "días desde 1970-01-01"
        return f"DATE '1970-01-01' + CAST({valor} AS INTEGER) AS {nombre}"
    return f"CAST({valor} AS {tipo}) AS {nombre}"


def duck() -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    db.execute("INSTALL httpfs; LOAD httpfs; SET TimeZone = 'America/Argentina/Buenos_Aires'")
    db.execute(f"CREATE SECRET (TYPE S3, KEY_ID 'test', SECRET 'test', REGION 'us-east-1', "
               f"ENDPOINT '{AWS['endpoint_url'].split('//')[1]}', URL_STYLE 'path', USE_SSL false)")
    db.execute(f"CREATE VIEW bronze AS SELECT * FROM read_parquet('{LAKE}/bronze/*/*.parquet', hive_partitioning = true)")
    return db


def silver(db) -> None:
    for tabla, (topic, pk, cols) in CDC.items():
        # Para cada clave nos quedamos con el ÚLTIMO cambio (mayor offset: Kafka mantiene el orden por clave).
        # Si el último cambio fue un DELETE ('d'), la fila ya no existe.
        db.execute(f"""
            CREATE OR REPLACE TABLE {tabla} AS
            WITH cambios AS (
                SELECT value::JSON AS j, "offset" FROM bronze WHERE topic = '{topic}' AND value IS NOT NULL
            ), ultimo AS (
                SELECT j->>'op' AS op, coalesce(j->'after', j->'before') AS r,
                       row_number() OVER (PARTITION BY {', '.join(f"coalesce(j->'after', j->'before')->>'{k}'" for k in pk)}
                                          ORDER BY "offset" DESC) AS rn
                FROM cambios
            )
            SELECT {', '.join(columna('r', c, t) for c, t in cols.items())} FROM ultimo WHERE rn = 1 AND op <> 'd'""")
    for tabla, (topic, cols) in EVENTOS.items():
        # Eventos: son hechos que ya pasaron (no se actualizan). Solo sacamos duplicados por event_id.
        db.execute(f"""
            CREATE OR REPLACE TABLE {tabla} AS
            SELECT {', '.join(columna('j', c, t) for c, t in cols.items())}
            FROM (SELECT value::JSON AS j FROM bronze WHERE topic = '{topic}')
            QUALIFY row_number() OVER (PARTITION BY j->>'event_id') = 1""")
    for tabla in [*CDC, *EVENTOS]:
        db.execute(f"COPY {tabla} TO '{LAKE}/silver/{tabla}/data.parquet' (FORMAT parquet, COMPRESSION zstd)")
        print(f"  silver.{tabla}: {db.execute(f'SELECT count(*) FROM {tabla}').fetchone()[0]:,} filas")


def catalogo(db) -> None:
    """Registra/actualiza las tablas en Glue (lo que hace un Glue Crawler: mira los archivos y anota el esquema)."""
    glue = boto3.client("glue", **AWS)
    parquet = {"InputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat",
               "OutputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat",
               "SerdeInfo": {"SerializationLibrary": "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"}}

    def registrar(nombre, ubicacion, columnas, particiones=()):
        tabla = {"Name": nombre, "TableType": "EXTERNAL_TABLE", "Parameters": {"classification": "parquet"},
                 "PartitionKeys": [{"Name": p, "Type": "string"} for p in particiones],
                 "StorageDescriptor": {**parquet, "Location": ubicacion,
                                       "Columns": [{"Name": c, "Type": t} for c, t in columnas]}}
        try:
            glue.update_table(DatabaseName="lake", TableInput=tabla)
        except glue.exceptions.EntityNotFoundException:
            glue.create_table(DatabaseName="lake", TableInput=tabla)

    for tabla in [*CDC, *EVENTOS]:
        cols = [(c, HIVE.get(t, t.lower())) for c, t, *_ in db.execute(f"DESCRIBE {tabla}").fetchall()]
        registrar(tabla, f"{LAKE}/silver/{tabla}/", cols)
    registrar("bronze", f"{LAKE}/bronze/", [("topic", "string"), ("partition", "int"), ("offset", "bigint"),
              ("key", "string"), ("value", "string"), ("kafka_ts", "timestamp"), ("ingested_at", "timestamp")], ["dt"])
    print("  Glue: base 'lake' con", len(glue.get_tables(DatabaseName="lake")["TableList"]), "tablas")


MART = """
CREATE SCHEMA IF NOT EXISTS mart;
DROP TABLE IF EXISTS mart.transferencias_diarias;
CREATE TABLE mart.transferencias_diarias AS
SELECT (created_at AT TIME ZONE 'America/Argentina/Buenos_Aires')::date AS fecha, rail, status,
       count(*) AS cantidad, sum(amount) AS monto,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM credited_at - created_at)) AS p95_seg_acreditacion
FROM silver.transfers GROUP BY 1, 2, 3;
DROP TABLE IF EXISTS mart.prepaga_por_empresa;
CREATE TABLE mart.prepaga_por_empresa AS
WITH saldos AS (  -- primero por tarjeta: si no, el JOIN con movimientos repite cada tarjeta N veces
    SELECT card_id, sum(CASE type WHEN 'CARGA' THEN amount ELSE -amount END) AS saldo
    FROM silver.card_movements GROUP BY card_id
)
SELECT e.company_id, e.segment, count(*) AS tarjetas,
       avg(CASE WHEN t.status = 'ACTIVA' THEN 1.0 ELSE 0 END) AS tasa_activacion,
       coalesce(sum(s.saldo), 0) AS saldo_ocioso
FROM silver.companies e JOIN silver.cards t USING (company_id) LEFT JOIN saldos s USING (card_id)
GROUP BY 1, 2;
"""


def redshift(db) -> None:
    """Carga silver al warehouse y arma los marts.

    En Redshift real la carga es UNA sentencia que lee directo de S3:
        COPY silver.transfers FROM 's3://lab-lake/silver/transfers/' IAM_ROLE 'arn:...' FORMAT AS PARQUET;
    floci emula Redshift con Postgres (sin COPY desde S3), así que acá la hace DuckDB.
    """
    s = secret("redshift")  # mismo patrón que las bases: lab/redshift/db
    db.execute("INSTALL postgres; LOAD postgres")
    db.execute(f"ATTACH 'host=localhost port={s['port']} dbname={s['dbname']} user={s['username']} "
               f"password={s['password']}' AS dwh (TYPE postgres)")
    db.execute("CALL postgres_execute('dwh', 'CREATE SCHEMA IF NOT EXISTS silver')")
    for tabla in [*CDC, *EVENTOS]:
        db.execute(f"DROP TABLE IF EXISTS dwh.silver.{tabla}")
        db.execute(f"CREATE TABLE dwh.silver.{tabla} AS SELECT * FROM {tabla}")
    db.execute(f"CALL postgres_execute('dwh', $${MART}$$)")
    db.execute("DETACH dwh")
    print("  Redshift: schema silver cargado + mart.transferencias_diarias + mart.prepaga_por_empresa")


if __name__ == "__main__":
    t0 = time.time()
    db = duck()
    print("bronze:", f"{db.execute('SELECT count(*) FROM bronze').fetchone()[0]:,}", "mensajes")
    silver(db)
    catalogo(db)
    redshift(db)
    print(f"Listo en {time.time() - t0:.0f} s")
