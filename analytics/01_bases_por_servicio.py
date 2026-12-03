# %% [markdown]
# # Fase 1 — Una base por microservicio
# Cada producto del MVP (Transferencias, Prepaga empresas, Créditos) es un microservicio con **su propia base**.
# Objetivos:
# 1. Ver dónde viven las credenciales (Secrets Manager) y cómo se conecta un servicio.
# 2. Explorar cada base.
# 3. Chocar con el problema de analítica: **no hay JOIN entre bases**.
# 4. Hacer las primeras métricas de negocio.
#
# En VS Code: "Run Cell" arriba de cada bloque y elegí el kernel `.venv`.

# %%
import boto3, duckdb
from labdb import AWS, SERVICIOS, connect, secret

# Qué secretos existen. En AWS real: la consola de Secrets Manager.
sm = boto3.client("secretsmanager", **AWS)
[s["Name"] for s in sm.list_secrets()["SecretList"]]

# %%
# El contenido de un secreto, sin la contraseña. Fijate que "host" es floci: la dirección DENTRO de la red de Docker.
{k: v for k, v in secret("transfers").items() if k != "password"}

# %%
# Las bases como las ve AWS (RDS). Equivale a: aws rds describe-db-instances
rds = boto3.client("rds", **AWS)
[(d["DBInstanceIdentifier"], d["Engine"], d["EngineVersion"], d["Endpoint"]["Port"], d["DBInstanceStatus"])
 for d in rds.describe_db_instances()["DBInstances"]]

# %%
# Qué tablas tiene cada base: cada servicio solo conoce lo suyo.
for s in SERVICIOS:
    with connect(s) as c:
        print(s, "->", [r[0] for r in c.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1")])

# %% [markdown]
# ## El problema: no hay JOIN entre servicios
# Pregunta de negocio: *"¿Los clientes con crédito desembolsado transfieren más?"*
# Necesita `transfers` (base de Transferencias) y `credit_applications` (base de Créditos).

# %%
try:
    with connect("transfers") as c:
        c.execute("SELECT * FROM credit_applications LIMIT 1")
except Exception as e:
    print("ERROR esperado:", e)

# %% [markdown]
# **Lección:** con *database per service* el dato analítico **no se consulta en las bases productivas**.
# En producción llega a un lake (S3 → Athena/Redshift/Databricks) por **eventos o CDC** (Fase 4).
# Solo en el lab hacemos un atajo: DuckDB se conecta a las 3 bases a la vez para cruzarlas.

# %%
db = duckdb.connect()
db.execute("INSTALL postgres; LOAD postgres; SET TimeZone = 'America/Argentina/Buenos_Aires';")
for s in SERVICIOS:
    x = secret(s)
    db.execute(f"ATTACH 'host=localhost port={x['port']} dbname={x['dbname']} user={x['username']} "
               f"password={x['password']}' AS {s} (TYPE postgres, READ_ONLY)")

db.sql("""
WITH tx AS (
  SELECT customer_id, count(*) AS transferencias, sum(amount) AS monto
  FROM transfers.public.transfers GROUP BY 1
), cr AS (
  SELECT DISTINCT customer_id FROM credits.public.credit_applications WHERE status = 'DESEMBOLSADA'
)
SELECT (cr.customer_id IS NOT NULL) AS tiene_credito,
       count(*) AS clientes,
       round(avg(transferencias), 1) AS transf_promedio,
       round(median(monto)) AS monto_mediano
FROM tx LEFT JOIN cr USING (customer_id)
GROUP BY 1
""")

# %% [markdown]
# ## Primeras métricas de negocio — Transferencias

# %%
# Volumen por día y red. ¿Se ven los picos del cobro de sueldos (días 1 a 5)?
db.sql("""
SELECT created_at::date AS dia, rail, count(*) AS cantidad, round(sum(amount)/1e6, 1) AS millones_ars
FROM transfers.public.transfers GROUP BY ALL ORDER BY dia, rail
""").df()

# %%
# Tasa de éxito y de rechazo por red, y los motivos de rechazo.
db.sql("""
SELECT rail,
       round(100 * avg((status = 'ACREDITADA')::int), 2) AS pct_exito,
       round(100 * avg((status = 'RECHAZADA')::int), 2) AS pct_rechazo,
       count(*) FILTER (WHERE status = 'ENVIADA') AS colgadas
FROM transfers.public.transfers GROUP BY 1
""")

# %%
db.sql("""SELECT reject_reason, count(*) AS n FROM transfers.public.transfers
          WHERE status = 'RECHAZADA' GROUP BY 1 ORDER BY 2 DESC""")

# %%
# Tiempo hasta la acreditación: los percentiles importan más que el promedio (de acá salen los SLO).
db.sql("""
SELECT rail,
       round(quantile_cont(epoch(credited_at - created_at), 0.50), 2) AS p50_seg,
       round(quantile_cont(epoch(credited_at - created_at), 0.95), 2) AS p95_seg,
       round(quantile_cont(epoch(credited_at - created_at), 0.99), 2) AS p99_seg
FROM transfers.public.transfers WHERE status = 'ACREDITADA' GROUP BY 1
""")

# %% [markdown]
# ## Prepaga empresas y Créditos

# %%
# Activación de tarjetas por segmento: % de tarjetas emitidas que la empresa realmente activó.
db.sql("""
SELECT co.segment, count(*) AS tarjetas,
       round(100 * avg((ca.status = 'ACTIVA')::int), 1) AS pct_activas,
       round(avg(epoch(ca.activated_at - ca.created_at) / 86400), 1) AS dias_hasta_activar
FROM cards.public.cards ca JOIN cards.public.companies co USING (company_id)
GROUP BY 1
""")

# %%
# Funnel de créditos y mora (cuotas vencidas sin pagar) por rango de score.
db.sql("""
SELECT CASE WHEN score < 550 THEN '1. <550' WHEN score < 700 THEN '2. 550-699' ELSE '3. 700+' END AS score,
       count(*) AS solicitudes,
       round(100 * avg((status IN ('APROBADA','DESEMBOLSADA'))::int), 1) AS pct_aprobado,
       round(100 * avg((status = 'DESEMBOLSADA')::int), 1) AS pct_desembolsado
FROM credits.public.credit_applications GROUP BY 1 ORDER BY 1
""")

# %%
db.sql("""
SELECT CASE WHEN a.score < 550 THEN '1. <550' WHEN a.score < 700 THEN '2. 550-699' ELSE '3. 700+' END AS score,
       round(100 * avg((i.paid_at IS NULL)::int), 1) AS pct_cuotas_vencidas_impagas
FROM credits.public.installments i JOIN credits.public.credit_applications a USING (application_id)
WHERE i.due_date < current_date GROUP BY 1 ORDER BY 1
""")

# %% [markdown]
# ## Ejercicios
# 1. ¿Qué hora del día tiene más transferencias? ¿Cuántas TPS serían en el banco real? (lab x 2000 / 3600)
# 2. ¿Qué empresas tienen saldo "ocioso"? (cargas − consumos alto)
# 3. ¿Cuántas transferencias están ENVIADA hace más de 1 hora? En producción, ¿quién debería enterarse y cómo?
# 4. Pensá: si mañana Créditos quiere usar "cuánto transfiere el cliente" para el score,
#    ¿debería consultar la base de Transferencias? (respuesta en la Fase 4: eventos/CDC)
