# %% [markdown]
# # Fase 4: el lake (S3 + Athena) y el warehouse (Redshift)
#
# **Antes de correr esto** (ver [docs/fase4-guia.md](../docs/fase4-guia.md)):
# 1. Tráfico con caos: `.\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_caido`
# 2. Esperar ~1 minuto a que el lake-ingestor escriba en S3.
# 3. `.\.venv\Scripts\python analytics\lake_pipeline.py` (bronze -> silver -> Glue -> Redshift)
#
# ```
# Postgres (3 bases) --CDC Debezium--> Kafka --lake-ingestor--> S3 bronze --pipeline--> S3 silver --> Athena
#                                                                                              \--> Redshift
# ```

# %% Preparación: helpers para Athena y Redshift
import json
import time
from urllib.parse import quote

import boto3
import pandas as pd

from labdb import AWS, connect

pd.set_option("display.max_columns", 20, "display.width", 200)
s3 = boto3.client("s3", **AWS)
ath = boto3.client("athena", **AWS)


def numerico(df: pd.DataFrame) -> pd.DataFrame:
    for c in df.columns:
        try:
            df[c] = pd.to_numeric(df[c])
        except (ValueError, TypeError):
            pass
    return df


def athena(sql: str) -> pd.DataFrame:
    """Como en AWS real: Athena es asíncrono. Se lanza la consulta, se espera y se leen los resultados (que quedan en S3)."""
    qid = ath.start_query_execution(QueryString=sql, QueryExecutionContext={"Database": "lake"}, WorkGroup="lab")["QueryExecutionId"]
    while (st := ath.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"])["State"] in ("QUEUED", "RUNNING"):
        time.sleep(0.3)
    if st["State"] != "SUCCEEDED":
        raise RuntimeError(st.get("StateChangeReason"))
    filas = [[c.get("VarCharValue") for c in r["Data"]]
             for pagina in ath.get_paginator("get_query_results").paginate(QueryExecutionId=qid)
             for r in pagina["ResultSet"]["Rows"]]
    return numerico(pd.DataFrame(filas[1:], columns=filas[0]))


def redshift(sql: str) -> pd.DataFrame:
    with connect("redshift") as c:
        cur = c.execute(sql)
        return numerico(pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description]))


def link_traza(trace_id: str) -> str:
    panes = {"a": {"datasource": "tempo", "queries": [{"refId": "A", "datasource": {"type": "tempo", "uid": "tempo"},
                                                        "queryType": "traceql", "query": trace_id}],
                   "range": {"from": "now-24h", "to": "now"}}}
    return "http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=" + quote(json.dumps(panes))


# %% 1) El lake por dentro: qué hay en S3
objetos = [o for p in s3.get_paginator("list_objects_v2").paginate(Bucket="lab-lake") for o in p.get("Contents", [])]
lake = pd.DataFrame([{"capa": o["Key"].split("/")[0], "tabla": o["Key"].split("/")[1], "MB": o["Size"] / 1e6} for o in objetos])
lake.groupby(["capa", "tabla"]).agg(archivos=("MB", "size"), MB=("MB", "sum")).round(2)

# %% [markdown]
# **Leelo así:** `bronze` tiene muchos archivos chicos (uno cada 30 s, con TODO lo que llegó de Kafka);
# `silver` tiene un archivo por tabla, limpio. Parquet comprime mucho: 175k transferencias ocupan pocos MB.
# Athena cobra por **MB leídos**, por eso el formato y las particiones importan (FinOps).

# %% 2) Bronze: lo que llegó de Kafka, crudo, por topic
# Ojo: floci implementa Athena con DuckDB. Algunas funciones cambian de nombre respecto de Athena real (Trino):
#   floci/DuckDB            Athena real
#   json_extract_string     json_extract_scalar
#   quantile_cont           approx_percentile
athena("""
SELECT topic, count(*) AS mensajes, min(kafka_ts) AS primero, max(kafka_ts) AS ultimo
FROM bronze GROUP BY topic ORDER BY mensajes DESC
""")

# %% [markdown]
# - `cdc.<servicio>.public.<tabla>`: los cambios de cada tabla (Debezium). Los primeros son el **snapshot** (`op = r`, read):
#   la copia inicial de lo que ya existía (los datos del seed).
# - `*.events`: los eventos de negocio que publica cada microservicio.

# %% 3) CDC en acción: la historia de UNA transferencia
# El servicio hace INSERT (status INICIADA) y después UPDATE (ACREDITADA / RECHAZADA). CDC captura los dos cambios.
ejemplo = athena("SELECT transfer_id FROM transfer_events WHERE status = 'ACREDITADA' LIMIT 1")
assert len(ejemplo), "No hay eventos en vivo: corré el loadgen, esperá 1 minuto y volvé a correr lake_pipeline.py"
una = ejemplo.transfer_id[0]
athena(f"""
SELECT "offset",
       json_extract_string(value, '$.op')                AS op,      -- c = create (INSERT), u = update, d = delete
       json_extract_string(value, '$.before.status')     AS antes,
       json_extract_string(value, '$.after.status')      AS despues,
       json_extract_string(value, '$.after.credited_at') AS acreditada
FROM bronze WHERE topic = 'cdc.transfers.public.transfers' AND key LIKE '%{una}%'
ORDER BY "offset"
""")

# %% [markdown]
# **Por qué importa:** un batch nocturno con `SELECT *` solo vería la foto final. CDC ve **cada** cambio,
# sin cargar la base productiva (lee el log, no las tablas). `antes` viene vacío porque Postgres por defecto
# solo manda la clave del "antes" (`REPLICA IDENTITY DEFAULT`).

# %% 4) KPIs de transferencias por red (silver, vía Athena)
athena("""
SELECT rail,
       count(*)                                                               AS transferencias,
       round(100.0 * count(*) FILTER (WHERE status = 'ACREDITADA') / count(*), 2) AS pct_acreditadas,
       round(100.0 * count(*) FILTER (WHERE reject_reason IN ('RED_NO_DISPONIBLE','TIMEOUT_RED','CIRCUITO_ABIERTO','RED_DESHABILITADA')) / count(*), 3) AS pct_falla_tecnica,
       round(quantile_cont(date_diff('millisecond', CAST(created_at AS TIMESTAMP), CAST(credited_at AS TIMESTAMP)) / 1000.0, 0.5), 2)  AS p50_seg_acreditacion,
       round(quantile_cont(date_diff('millisecond', CAST(created_at AS TIMESTAMP), CAST(credited_at AS TIMESTAMP)) / 1000.0, 0.95), 2) AS p95_seg_acreditacion,
       round(sum(amount) / 1e9, 2)                                            AS monto_miles_de_millones
FROM transfers GROUP BY rail ORDER BY rail
""")

# %% 5) ¿Por qué se rechazan? (negocio vs técnica)
athena("""
SELECT CASE WHEN reject_reason IN ('RED_NO_DISPONIBLE','TIMEOUT_RED','CIRCUITO_ABIERTO','RED_DESHABILITADA')
            THEN 'TECNICA' ELSE 'NEGOCIO' END AS tipo,
       reject_reason, count(*) AS cantidad
FROM transfers WHERE reject_reason IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 3 DESC
""")

# %% 6) El incidente con datos: ¿qué clientes sufrieron la caída de LINK?
# transfer_events tiene SOLO lo que pasó en vivo (con trace_id). Es la vista "del cliente".
afectadas = athena("""
SELECT customer_id, count(*) AS transferencias_fallidas, sum(amount) AS monto_trabado,
       min(occurred_at) AS primera, max(occurred_at) AS ultima, max(trace_id) AS un_trace_id
FROM transfer_events
WHERE reject_reason IN ('RED_NO_DISPONIBLE','TIMEOUT_RED','CIRCUITO_ABIERTO','RED_DESHABILITADA')
GROUP BY customer_id ORDER BY monto_trabado DESC
""")
print(f"Clientes afectados: {len(afectadas)} | transferencias fallidas: {afectadas.transferencias_fallidas.sum()} | "
      f"monto trabado: $ {afectadas.monto_trabado.sum():,.0f}")
afectadas.head(10)

# %% Abrí la traza técnica de un cliente afectado (el puente negocio -> observabilidad)
if len(afectadas):
    print(link_traza(afectadas.un_trace_id[0]))

# %% 7) Los mismos números, por motivo y minuto: ¿cómo reaccionaron las protecciones?
# Esperado: primero RED_NO_DISPONIBLE (la red falla), enseguida CIRCUITO_ABIERTO (el breaker corta en segundos)
# y ~1-2 minutos después RED_DESHABILITADA (la alerta disparó y el remediador activó el kill switch).
athena("""
SELECT date_trunc('minute', occurred_at) AS minuto, reject_reason, count(*) AS cantidad
FROM transfer_events WHERE rail = 'LINK'
  AND reject_reason IN ('RED_NO_DISPONIBLE','TIMEOUT_RED','CIRCUITO_ABIERTO','RED_DESHABILITADA')
GROUP BY 1, 2 ORDER BY 1, 2
""")

# %% 8) Los tickets que abrió el remediador (DynamoDB lab-incidents, formato Jira)
tickets = [json.loads(i["issue"]) for i in boto3.resource("dynamodb", **AWS).Table("lab-incidents").scan()["Items"]]
pd.DataFrame([{"key": t["key"], "prioridad": t["fields"]["priority"]["name"], "estado": t["fields"]["status"]["name"],
               "creado": t["fields"]["created"], "resumen": t["fields"]["summary"],
               "ultimo_comentario": (t["fields"]["comment"] or [{"body": ""}])[-1]["body"][:90]} for t in tickets])

# %% 9) SLO medido con datos de negocio (no con métricas): disponibilidad de la corrida en vivo
slo = athena("""
SELECT count(*) AS total,
       count(*) FILTER (WHERE reject_reason IN ('RED_NO_DISPONIBLE','TIMEOUT_RED','CIRCUITO_ABIERTO','RED_DESHABILITADA')) AS fallas
FROM transfer_events
""")
total, fallas = int(slo.total[0]), int(slo.fallas[0])
disp = 1 - fallas / total
print(f"Disponibilidad: {disp:.3%}  (SLO 99,5 %)  ->  error budget consumido: {(fallas / total) / 0.005:.0%}")
print(f"Si un incidente así durara un día entero a escala real (10M/día): ~{10_000_000 * fallas / total:,.0f} transferencias fallidas.")

# El SLO real se mide en 30 días: el incidente se "diluye" entre todas las transferencias del mes (seed + en vivo).
mes = athena("""
SELECT count(*) AS total,
       count(*) FILTER (WHERE reject_reason IN ('RED_NO_DISPONIBLE','TIMEOUT_RED','CIRCUITO_ABIERTO','RED_DESHABILITADA')) AS fallas
FROM transfers
""")
f30 = int(mes.fallas[0]) / int(mes.total[0])
print(f"En 30 días (lab): disponibilidad {1 - f30:.3%} -> error budget consumido {f30 / 0.005:.0%} (más de 100 % = SLO roto)")
# Ojo con la escala: el loadgen manda ~10 transferencias/s y el seed ~0,06/s, así que en el lab el incidente pesa de más.
# A escala real: LINK (40 % del tráfico) caída 4 minutos, con 10M/día y un mes de 300M transferencias:
fallidas_reales = 10_000_000 / 1440 * 0.40 * 4
print(f"A escala real: ~{fallidas_reales:,.0f} fallidas = {fallidas_reales / 300_000_000 / 0.005:.1%} del error budget del mes")

# %% 10) Prepaga empresas: activación y saldo ocioso (mart en Redshift)
redshift("""
SELECT segment, count(*) AS empresas, round(avg(tasa_activacion) * 100, 1) AS pct_tarjetas_activas,
       round(sum(saldo_ocioso) / 1e6, 1) AS saldo_ocioso_millones
FROM mart.prepaga_por_empresa GROUP BY segment
""")

# %% 11) Créditos: funnel y mora (Athena, cruzando dos tablas del MISMO servicio)
athena("""
SELECT a.status, count(DISTINCT a.application_id) AS solicitudes,
       count(i.n) FILTER (WHERE i.paid_at IS NULL AND i.due_date < current_date) AS cuotas_vencidas_impagas
FROM credit_applications a LEFT JOIN installments i USING (application_id)
GROUP BY a.status ORDER BY solicitudes DESC
""")

# %% 12) Redshift vs Athena: la misma pregunta en los dos
q = "SELECT rail, status, count(*) AS n FROM {t} GROUP BY 1, 2 ORDER BY 1, 2"
t0 = time.time(); a = athena(q.format(t="transfers")); ta = time.time() - t0
t0 = time.time(); r = redshift(q.format(t="silver.transfers")); tr = time.time() - t0
print(f"Athena: {ta:.2f} s | Redshift: {tr:.2f} s | mismos resultados: {a.n.tolist() == r.n.tolist()}")
redshift("SELECT * FROM mart.transferencias_diarias ORDER BY fecha DESC, rail, status LIMIT 12")

# %% [markdown]
# | | Athena | Redshift | Databricks (lo que tiene el banco) |
# |---|---|---|---|
# | Qué es | SQL directo sobre archivos en S3 | Warehouse: los datos se **cargan** en él | Lakehouse: Spark + SQL sobre el lake (Delta) |
# | Cobra por | MB escaneados | Cluster encendido (o serverless por uso) | Cómputo (DBUs) |
# | Bueno para | Exploración, consultas esporádicas, el lake crudo | Dashboards con muchos usuarios, consultas repetidas y rápidas | Transformaciones pesadas, ML, todo junto |
# | En el lab | DuckDB (floci) | Postgres (floci) | — |
#
# ## Ejercicios
# 1. ¿Cuántas transferencias quedaron `ENVIADA` (timeout) y nunca se conciliaron? ¿Qué monto suman? (pista: `transfers`, status).
# 2. Del incidente: ¿cuál fue el cliente con más monto trabado? Abrí su traza con `link_traza`.
# 3. Prepaga: ¿qué empresas PYME tienen menos del 50 % de tarjetas activas? Eso es una lista para el equipo comercial.
# 4. Volvé a correr el loadgen con `--escenario link_lento` y después `lake_pipeline.py`: ¿cambian los motivos? ¿Por qué aparece `TIMEOUT_RED`?
