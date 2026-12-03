# Databricks notebook source
# MAGIC %md
# MAGIC # Fase 7: el lake en Databricks
# MAGIC
# MAGIC ```
# MAGIC lab local (floci S3 bronze) --subir_a_databricks.py--> Volume landing --Auto Loader--> bronze.mensajes
# MAGIC                                                                     --AUTO CDC--> silver.* --> gold.* (materialized views)
# MAGIC ```
# MAGIC Corré las celdas en orden (Shift+Enter). Usa el cómputo serverless (arriba a la derecha: "Serverless").

# COMMAND ----------

dbutils.widgets.text("catalog", "workspace")
CAT = dbutils.widgets.get("catalog")
spark.sql(f"USE CATALOG {CAT}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1) ¿Llegó lo mismo que en el lab local? (chequeo)
# MAGIC Pegá en `LOCAL` los conteos que imprimió `analytics/lake_pipeline.py` (líneas `silver.X: N filas`),
# MAGIC corriéndolo **sobre el mismo bronze que subiste**. Si no coinciden, algo de la traducción DuckDB → Spark está mal.

# COMMAND ----------

LOCAL = {}  # ej.: {"transfers": 175_432, "companies": 120, ...}
TABLAS = ["transfers", "companies", "cards", "card_movements", "credit_applications", "installments", "transfer_events"]
nube = {t: spark.table(f"silver.{t}").count() for t in TABLAS}
for t in TABLAS:
    print(f"{t:22} databricks={nube[t]:>9,}  local={LOCAL.get(t, '-')}")
assert all(nube[t] == n for t, n in LOCAL.items()), "Los conteos no coinciden"

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2) Delta: cada escritura es una versión
# MAGIC Una tabla Delta son archivos parquet + un **log de transacciones** (`_delta_log`). Eso da historial, time travel y
# MAGIC escrituras atómicas (nadie lee una tabla a medio escribir). Subí más datos, dejá que corra el job y volvé a mirar.

# COMMAND ----------

display(spark.sql("DESCRIBE HISTORY silver.transfers").select("version", "timestamp", "operation", "operationMetrics"))

# COMMAND ----------

# Time travel: la tabla como estaba en la versión 1 vs. ahora. En Athena/Redshift esto no existe sin armarlo a mano.
display(spark.sql("""
    SELECT 'v1' AS version, status, count(*) AS n FROM silver.transfers VERSION AS OF 1 GROUP BY status
    UNION ALL
    SELECT 'hoy', status, count(*) FROM silver.transfers GROUP BY status
    ORDER BY status, version"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3) CDC: de "la historia de cambios" (bronze) a "el último estado" (silver)
# MAGIC Una transferencia nace `INICIADA`, pasa a `ENVIADA` y termina `ACREDITADA` o `RECHAZADA`: en bronze son varias filas, en silver una.

# COMMAND ----------

display(spark.sql("""
    WITH c AS (
        SELECT get_json_object(value, '$.after.transfer_id') AS transfer_id, get_json_object(value, '$.op') AS op,
               get_json_object(value, '$.after.status') AS status, `offset`, kafka_ts
        FROM bronze.mensajes WHERE topic = 'cdc.transfers.public.transfers')
    SELECT * FROM c WHERE transfer_id = (SELECT transfer_id FROM c GROUP BY 1 HAVING count(*) > 2 LIMIT 1)
    ORDER BY `offset`"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4) Calidad de datos: las *expectations* del pipeline
# MAGIC El pipeline anota cuántas filas pasaron o fallaron cada regla (`monto_positivo`, `con_status`). También se ve en la
# MAGIC pantalla del pipeline, clic en la tabla `transfer_events` → pestaña **Data quality**.

# COMMAND ----------

display(spark.sql(f"""
    SELECT timestamp, e.name AS regla, e.passed_records AS pasaron, e.failed_records AS fallaron
    FROM event_log(TABLE({CAT}.silver.transfer_events))
    LATERAL VIEW explode(from_json(details:flow_progress.data_quality.expectations,
        'array<struct<name:string, dataset:string, passed_records:bigint, failed_records:bigint>>')) AS e
    WHERE event_type = 'flow_progress' ORDER BY timestamp DESC LIMIT 20"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5) Gold y la misma pregunta que en Athena/Redshift (Fase 4, celda 12)

# COMMAND ----------

display(spark.sql("SELECT rail, status, count(*) AS n FROM silver.transfers GROUP BY 1, 2 ORDER BY 1, 2"))
display(spark.sql("SELECT * FROM gold.transferencias_diarias ORDER BY fecha DESC, rail, status LIMIT 12"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 6) Unity Catalog: permisos y linaje
# MAGIC - **Permisos**: en el banco, analítica tendría `SELECT` sobre `gold` y no sobre `bronze` (ahí están los CBU).
# MAGIC - **Linaje**: abrí `gold.transferencias_diarias` en **Catalog** (menú izquierdo) → pestaña **Lineage**:
# MAGIC   Databricks dibuja solo de qué tablas sale cada columna.
# MAGIC - **Liquid clustering** (`CLUSTER BY`): ordena los archivos por las columnas que más filtrás, para leer menos.
# MAGIC   En tablas de pipeline se declara en el código (`cluster_by=[...]`), no con `ALTER`.

# COMMAND ----------

display(spark.sql(f"SHOW GRANTS ON SCHEMA {CAT}.gold"))
# Probá: spark.sql(f"GRANT SELECT ON SCHEMA {CAT}.gold TO `account users`")  y volvé a correr la celda.

# COMMAND ----------

# MAGIC %md
# MAGIC | | Athena | Redshift | Databricks |
# MAGIC |---|---|---|---|
# MAGIC | Qué es | SQL sobre archivos en S3 | Warehouse: los datos se **cargan** | Lakehouse: Delta sobre el lake + Spark + SQL |
# MAGIC | Incremental | No (recalcula) | MERGE a mano | Auto Loader + AUTO CDC + materialized views |
# MAGIC | Historial | No | No | Time travel (`VERSION AS OF`) |
# MAGIC | Gobierno | Glue + Lake Formation | GRANTs de la base | Unity Catalog (permisos + linaje en un lugar) |
# MAGIC | En el lab | DuckDB (floci) | Postgres (floci) | Databricks real (Free Edition) |
# MAGIC
# MAGIC ## Ejercicios
# MAGIC 1. Corré el loadgen con `--escenario link_caido`, subí y esperá el job: ¿qué versión nueva aparece en `DESCRIBE HISTORY`?
# MAGIC    ¿La operación es `MERGE`? (eso es AUTO CDC aplicando updates).
# MAGIC 2. Cambiá `stored_as_scd_type=1` a `2` para `transfers` en `pipeline_neobanco.py`, `databricks bundle deploy` y
# MAGIC    full refresh: ¿qué columnas nuevas aparecen? ¿Para qué te sirve tener el historial de estados?
# MAGIC 3. Pasá la regla `monto_positivo` a `expect_or_drop`: ¿dónde ves cuántas filas se descartaron?
# MAGIC 4. En Genie (ver docs/fase7-guia.md) preguntá "¿qué rail tuvo peor p95 de acreditación en días de cobro?"
# MAGIC    y revisá el SQL que generó: ¿está bien?
