# 0004. Los CBU no pasan de bronze (minimización de datos)

**Estado:** Aceptada · **Fase:** 4 y 8 · **Código:** `analytics/lake_pipeline.py`, `databricks/src/pipeline_neobanco.py`, `infra/tofu/iam.tf`

## Contexto
Bronze es una copia fiel de Kafka, con CBU de origen y destino. Analítica no necesita el CBU para medir transferencias.

## Decisión
Silver y gold no incluyen CBU. El rol `analista-datos` tiene un **Deny explícito** sobre `bronze/*`. El bucket se
etiqueta `data_classification = confidencial`.

## Alternativas descartadas
- **Enmascarar el CBU en silver** (hash): útil si hiciera falta unir por cuenta; hoy no hace falta, y lo que no se copia
  no se puede filtrar.

## Consecuencias
- (+) Menos superficie de datos personales; cumplimiento más simple (ley de datos personales, auditorías).
- (−) Un análisis futuro por cuenta destino requerirá un pedido formal y probablemente un hash en silver (nuevo ADR).
