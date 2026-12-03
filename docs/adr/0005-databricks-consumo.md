# 0005. Databricks como capa de consumo analítico

**Estado:** Aceptada · **Fase:** 7 y 10 · **Código:** `databricks/`

## Contexto
El lab tiene Athena (SQL sobre S3) y Redshift (warehouse). El banco ya usa Databricks y lo tiene disponible para datos.

## Decisión
Databricks consume el lake: bronze → silver con AUTO CDC (incremental) → gold con materialized views; Unity Catalog
para permisos y linaje; dashboards y Genie para negocio. En el banco lee S3 directo con el rol `databricks-uc`
(storage credential). Athena queda para exploración puntual; Redshift no se amplía.

## Alternativas descartadas
- **Solo nativo AWS (Glue + Athena + Redshift)**: más piezas que integrar, sin incremental CDC "de caja".
- **Copiar los datos a Databricks**: duplica almacenamiento y gobierno; el lake en S3 sigue siendo la fuente.

## Consecuencias
- (+) Un solo lugar para transformar, gobernar y consumir; incremental real a 10M transferencias/día.
- (−) Databricks es un tercero: entra en la evaluación de proveedores y tercerización del regulador.
- (−) Costo por DBU; hay que medirlo por producto (FinOps).
