# Fase 7: el mismo lake, en Databricks (Free Edition)

## El recorrido
```
lab local (igual que Fase 4)                               Databricks Free Edition (nube real)
Postgres ─CDC─► Kafka ─► lake-ingestor ─► floci S3 bronze ──subir_a_databricks.py──► Volume bronze/landing
                                                                                        │ Auto Loader (solo archivos nuevos)
                                                                                        ▼
                                                                      bronze.mensajes ──AUTO CDC──► silver.* ──► gold.* (materialized views)
                                                                                        ▲                          │
                                                          Job: arranca solo cuando llegan archivos       SQL · dashboard · Genie
```

| Pieza | En el lab local (Fase 4) | En Databricks |
|---|---|---|
| Ingesta a bronze | `lake-ingestor` (código propio) | **Auto Loader** sobre un **Volume** |
| Bronze → silver | `row_number()` + recalcular todo (DuckDB) | **AUTO CDC**: aplica cada cambio por clave (MERGE incremental) |
| Gold / marts | Tablas en Redshift | **Materialized views** |
| Catálogo y permisos | Glue | **Unity Catalog** (+ linaje) |
| Programación | Correr `lake_pipeline.py` a mano | **Job** con disparador por llegada de archivos |
| Definido en | Scripts + OpenTofu | **Asset Bundle** (`databricks/`): YAML en el repo |

Free Edition es gratis y no vence (no es un trial). Límites que te pueden aparecer: solo serverless, 1 pipeline activo
por tipo, 5 tareas en paralelo y una cuota diaria de cómputo. Si un día dice "quota exceeded", esperá al día siguiente.

## Paso 1: cuenta y CLI (una sola vez)
1. Creá la cuenta en https://www.databricks.com/learn/free-edition. Al entrar, copiá la URL del navegador hasta
   `.com` (algo como `https://dbc-1234abcd-5678.cloud.databricks.com`): es tu **workspace**.
2. En PowerShell:
   ```powershell
   winget install Databricks.DatabricksCLI          # cerrá y abrí la terminal después
   databricks auth login --host <URL-del-workspace> --profile neobanco   # abre el navegador para loguearte
   .\.venv\Scripts\pip install -r requirements-lab.txt                  # agrega databricks-sdk
   ```
3. Probá: `databricks current-user me --profile neobanco` tiene que mostrar tu mail.

## Paso 2: desplegar el bundle
```powershell
cd databricks
databricks bundle validate     # revisa los YAML antes de tocar nada
databricks bundle deploy       # crea schemas bronze/silver/gold, el volume landing, el pipeline y el job
databricks bundle summary      # lista lo creado, con el link a cada cosa
cd ..
```
Mirá `databricks/resources/*.yml`: cada recurso es un bloque. Cambiar algo = editar el YAML + `deploy` de nuevo.

## Paso 3: datos del lab → Databricks
```powershell
.\lab.ps1 up
.\.venv\Scripts\python loadgen\run.py --minutos 5
# esperar ~1 min a que el lake-ingestor escriba bronze
.\.venv\Scripts\python analytics\lake_pipeline.py       # anotá los conteos "silver.X: N filas" (para comparar)
.\.venv\Scripts\python analytics\subir_a_databricks.py  # "N archivos nuevos -> /Volumes/workspace/bronze/landing"
```
Al llegar los archivos, el job arranca solo (puede tardar ~1 minuto en darse cuenta). Para verlo:
`cd databricks; databricks bundle open neobanco_job` (abre la página del job en el navegador).
Si no arrancó, correlo a mano: `databricks bundle run neobanco_pipeline`.

## Paso 4: mirar el pipeline
`databricks bundle open neobanco_pipeline` abre el **grafo**: bronze.mensajes → 6 tablas silver + transfer_events → 2 gold.
Hacé clic en una tabla para ver filas escritas y, en `transfer_events`, la pestaña de calidad (expectations).

## Paso 5: explorar
En el workspace, menú izquierdo **Workspace** → `Users` → tu mail → `.bundle/neobanco/dev/files/src/explorar`.
Pegá tus conteos en la primera celda y corré todo. Ahí están: chequeo contra el lab, historial y time travel de Delta,
CDC paso a paso, calidad de datos, permisos y linaje, y los ejercicios.

## Paso 6: consumo (SQL, dashboard, Genie)
- **SQL**: `<workspace>/sql/editor` → pegá `SELECT * FROM workspace.gold.transferencias_diarias ORDER BY fecha DESC`.
  Abajo del resultado, **+** → *Visualization* para un gráfico rápido.
- **Dashboard**: `<workspace>/dashboardsv3` → *Create dashboard* → *Data* → agregá `gold.transferencias_diarias`
  y `gold.prepaga_por_empresa`. Lo mismo que hiciste en Grafana, pero para negocio.
- **Genie** (la IA integrada): `<workspace>/genie` → *New* → elegí las 2 tablas de gold y `silver.transfers`.
  Preguntá en castellano ("¿qué rail tuvo más rechazos la última semana?") y **siempre** abrí "Show code":
  Genie escribe SQL, y vos sos el que sabe si está bien.

## Lo que no es igual al banco
- **El paso de subir archivos no existe allá**: Databricks lee directo del S3 de la cuenta (una *external location*
  de Unity Catalog). Free Edition no permite conectar un S3 propio.
- **Cómputo**: acá todo es serverless; en el banco puede haber clusters con políticas, tamaños y costos por equipo.
- **Entornos**: un bundle tiene `targets` (dev, prod). Acá solo `dev`; en el banco el deploy a prod lo hace CI/CD.

## Para apagar
`cd databricks; databricks bundle destroy` borra pipeline, job, schemas y datos en Databricks (se recrean con `deploy`
+ subir de nuevo). El lab local se apaga como siempre con `.\lab.ps1 down`.
