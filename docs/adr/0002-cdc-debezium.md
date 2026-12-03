# 0002. CDC con Debezium (MSK Connect) en vez de AWS DMS

**Estado:** Aceptada · **Fase:** 4 · **Código:** `analytics/cdc_conectores.py`

## Contexto
Analítica necesita cada INSERT/UPDATE/DELETE de las bases de los microservicios, casi en tiempo real, sin cargar la base
productiva con `SELECT *` nocturnos.

## Decisión
Debezium leyendo el WAL de Postgres y publicando en Kafka (`cdc.<servicio>.public.<tabla>`). En AWS corre como
**MSK Connect** (patrón del ejemplo oficial `aws-msk-cdc-data-pipeline-with-debezium`). Montos como texto exacto
(`decimal.handling.mode=string`).

## Alternativas descartadas
- **AWS DMS**: administrado y simple, pero escribe directo a S3/Redshift; perdemos Kafka como punto único donde
  cualquier consumidor (lake, fraude, notificaciones) se suscribe.
- **Batch nocturno**: datos de ayer; no sirve para fraude ni monitoreo.

## Consecuencias
- (+) Un mismo flujo de cambios para muchos consumidores; ya tenemos Kafka.
- (−) Hay que operar replication slots (si el conector se cae, Postgres acumula WAL y puede llenar el disco).
- (−) El esquema de la tabla pasa a ser un contrato: un cambio de columna rompe silver.
