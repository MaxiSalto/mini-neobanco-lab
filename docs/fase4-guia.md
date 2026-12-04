# Fase 4: CDC + lake (S3) + Athena + Redshift (tu zona)

## El recorrido de un dato
```
transfers-svc ──INSERT/UPDATE──► Postgres (RDS) ──WAL──► Debezium (CDC) ──► Kafka  cdc.transfers.public.transfers ─┐
transfers-svc ──evento de negocio──────────────────────────────────────────► Kafka  transfers.events ───────────────┤
                                                                                                                     ▼
                                                                         lake-ingestor ──► S3 bronze (parquet crudo, cada 30 s)
                                                                                                                     │
                                                       lake_pipeline.py (un "job" programado, como Databricks/Glue)   ▼
                                                       S3 silver (tablas limpias) ──► catálogo Glue ──► Athena (SQL sobre S3)
                                                                                └──────────────────────► Redshift (warehouse + marts)
```

| Pieza | Qué es | En el lab | En el banco |
|---|---|---|---|
| **CDC** | Captura cada INSERT/UPDATE/DELETE leyendo el log de la base (WAL) | Debezium en Kafka Connect | MSK Connect + Debezium, o AWS DMS |
| **Bronze** | Copia cruda y fiel de lo que llegó, para poder reprocesar | `s3://lab-lake/bronze/dt=.../` | S3 / Delta "bronze" en Databricks |
| **Silver** | Una tabla por entidad: tipada, sin duplicados, al último estado | `s3://lab-lake/silver/<tabla>/` | Delta "silver" |
| **Catálogo** | La lista de tablas y columnas del lake | Glue (base `lake`) | Glue Data Catalog / Unity Catalog |
| **Athena** | SQL directo sobre los archivos de S3 (pagás por MB leídos) | DuckDB dentro de floci | Athena (Trino) |
| **Redshift** | Warehouse: los datos se cargan adentro, consultas rápidas y repetidas | Postgres dentro de floci | Redshift / Databricks SQL |

### CDC vs eventos de negocio: ¿por qué los dos?
| | CDC (Debezium) | Evento de negocio (`transfers.events`) |
|---|---|---|
| Quién lo produce | La base, sin tocar el código del servicio | El microservicio, a propósito |
| Qué dice | "La fila X cambió de A a B" | "Se acreditó una transferencia" (con significado) |
| Contrato | El esquema de la tabla (si el equipo cambia una columna, se te rompe) | `schema_version` + campos acordados |
| Trae `trace_id` | No | **Sí**: el puente con la observabilidad |
| Bueno para | Tener **todas** las tablas sin pedirle nada a nadie, incluyendo históricos (snapshot) | Analítica de negocio estable y en tiempo real |

**Conclusión práctica para tu rol:** CDC para "tener todo", eventos para "lo importante con contrato". En los dos casos el **contrato de datos** con el equipo dueño del servicio es tuyo.

---

## Parada 1: ver el CDC funcionando
1. [Conectores de Kafka Connect](http://localhost:8083/connectors?expand=status): tres conectores `cdc-transfers`, `cdc-cards` y `cdc-credits` en `RUNNING`.
2. Mirá un cambio en vivo:
   ```powershell
   $msk = docker ps --filter name=floci-aws-msk --format '{{.Names}}'
   docker exec $msk rpk topic list
   docker exec $msk rpk topic consume cdc.transfers.public.transfers -o -2 -n 2 -f '%v\n'
   ```
   Cada mensaje tiene `before` (cómo estaba), `after` (cómo quedó), `op` (`r` snapshot, `c` insert, `u` update, `d` delete) y `source` (de qué base, tabla y posición del WAL vino).

## Parada 2: el lake en S3
1. [Estado del lake-ingestor](http://localhost:8030/health): cuántos archivos y mensajes escribió.
2. [Consola de floci](http://localhost:4566/_floci/ui) → S3 → `lab-lake` → `bronze/`. Un archivo cada 30 s.

## Parada 3: correr el pipeline
Generá tráfico con un incidente (si no lo hiciste en la Fase 3) y después el pipeline:
```powershell
.\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_caido
.\.venv\Scripts\python analytics\lake_pipeline.py
```
Imprime cuántas filas tiene cada tabla silver, cuántas tablas registró en Glue y que cargó Redshift.

## Parada 4: el notebook
Abrí [analytics/02_lake_athena_redshift.py](../analytics/02_lake_athena_redshift.py) y corré las celdas en orden (kernel `.venv`, igual que en la Fase 1). Las más importantes:
- **Celda 3**: la historia de **una** transferencia en el CDC (INSERT y después UPDATE).
- **Celda 6**: **qué clientes sufrieron la caída de LINK**, con cuánta plata trabada, y el link a la traza técnica de uno de ellos.
- **Celda 7**: minuto a minuto, cómo actuaron el circuit breaker y el kill switch. Medido con datos de negocio, no con métricas.
- **Celda 9**: el SLO calculado desde el lake.

## Parada 5: Redshift con DBeaver (opcional)
`.\.venv\Scripts\python analytics\conexiones.py` ahora también muestra Redshift. Mirá los schemas `silver` y `mart`.

---

## Las diferencias con AWS real (para que no te sorprendan)
- **Athena de floci habla SQL de DuckDB**, no de Trino. Ejemplos: `json_extract_string` en vez de `json_extract_scalar`, `quantile_cont` en vez de `approx_percentile`.
- **Redshift de floci es Postgres**: no tiene `COPY ... FROM 's3://...'`. El pipeline carga con DuckDB. En AWS real la carga es una sola sentencia:
  ```sql
  COPY silver.transfers FROM 's3://lab-lake/silver/transfers/' IAM_ROLE 'arn:aws:iam::...:role/redshift-lake' FORMAT AS PARQUET;
  ```
- **Permiso de replicación**: el WAL `logical` lo activa el parameter group (`rds.logical_replication = 1`, en [infra/tofu/main.tf](../infra/tofu/main.tf)), igual que en RDS. El usuario de Debezium además necesita `GRANT rds_replication`: lo hace `lab.ps1`; en el banco, el equipo de bases.
- **Silver se recalcula entero en cada corrida** (full refresh). Con 10M/día eso no escala: en Databricks se usa `MERGE` incremental sobre Delta.

## Para pensar
1. Si el equipo de transferencias renombra la columna `amount` a `monto`, ¿qué se rompe primero: el CDC o los eventos? ¿Cómo te enterás antes de que se rompa? (pista: **contratos de datos** y un *schema registry*).
2. Bronze guarda el JSON crudo y ocupa más. ¿Por qué no ir directo a silver? (pista: un bug en la lógica de silver de hace 3 meses).
3. Los CBU no pasan a silver. ¿Qué otros campos sacarías o enmascararías? ¿Quién debería poder ver bronze?
4. Athena cobra por MB leídos. ¿Cómo particionarías `transfers` para que "las transferencias de ayer" lea lo mínimo?
