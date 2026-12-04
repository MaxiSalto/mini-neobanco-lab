# Lab Mini-Neobanco: AWS (floci) + microservicios + OpenTelemetry + datos

Lab personal para aprender cómo funciona un banco cloud-native (AWS, microservicios, observabilidad) **desde el rol de datos**.
Productos del MVP: **Transferencias**, **Tarjeta prepaga para empresas** y **Créditos**.

- Glosario: [docs/00-glosario.md](docs/00-glosario.md). Empezá por acá.
- Arquitectura y mapeo con el banco: [docs/01-arquitectura.md](docs/01-arquitectura.md).

## Requisitos
Docker Desktop, Python 3.12 y la extensión Jupyter de VS Code. AWS CLI es opcional, para explorar.

## Uso
```powershell
.\lab.ps1 up       # ~5 min: floci, bases, Kafka, Redshift, lake (OpenTofu), datos de ejemplo, microservicios, Grafana y CDC
.\lab.ps1 k8s      # Fase 6: pasa transfers, cards y credits a Kubernetes (kind), después de up
.\lab.ps1 status   # qué está corriendo
.\lab.ps1 down     # apaga y borra todo, incluido el cluster (los datos son de ejemplo, se regeneran con up)
```
Si PowerShell bloquea el script, usá: `powershell -ExecutionPolicy Bypass -File .\lab.ps1 up`

Después abrí [analytics/01_bases_por_servicio.py](analytics/01_bases_por_servicio.py) en VS Code, elegí el kernel `.venv` y corré las celdas.

Para explorar con AWS CLI como si fuera AWS real:
```powershell
$env:AWS_ENDPOINT_URL="http://localhost:4566"; $env:AWS_ACCESS_KEY_ID="test"; $env:AWS_SECRET_ACCESS_KEY="test"; $env:AWS_DEFAULT_REGION="us-east-1"
aws rds describe-db-instances --query "DBInstances[].[DBInstanceIdentifier,Endpoint.Port]" --output table
aws secretsmanager list-secrets --query "SecretList[].Name"
```
Consola web de floci: http://localhost:4566/_floci/ui

## Direcciones
| Qué | Dónde |
|---|---|
| Grafana (trazas, métricas, logs) | http://localhost:3030 (admin / admin) |
| transfers-svc (Swagger) | http://localhost:8001/docs |
| cards-svc | http://localhost:8002/docs |
| credits-svc | http://localhost:8003/docs |
| COELSA/LINK simulados + caos | http://localhost:8010/docs |
| Dashboard de SLO (Fase 3) | http://localhost:3030/d/lab-slo |
| Remediador: tickets y kill switch (Fase 3) | http://localhost:8020/tickets · http://localhost:8020/flags |
| Conectores CDC (Fase 4) | http://localhost:8083/connectors?expand=status |
| Lake ingestor (Fase 4) | http://localhost:8030/health |

Generar tráfico: `.\.venv\Scripts\python loadgen\run.py --rps 10 --minutos 10`
Incidente completo (Fase 3): `.\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_caido`
Pipeline del lake (Fase 4): `.\.venv\Scripts\python analytics\lake_pipeline.py`

**Para practicar todo junto: [Práctica integral](docs/practica-integral.md).** Recorridos guiados: [Fase 2](docs/fase2-guia.md) · [Fase 3](docs/fase3-guia.md) · [Fase 4](docs/fase4-guia.md) · [Fase 6](docs/fase6-guia.md) · [Fase 7](docs/fase7-guia.md) · [Fase 8](docs/fase8-guia.md) · [Operatoria (Fase 9)](docs/operatoria.md) · [Cuestionario respondido](docs/02-respuestas.md)

## Datos de ejemplo (a escala)
Real: ~10M transferencias/día. Lab: ~5.000/día, x3 en días de cobro de sueldos (1 a 5 de cada mes), 30 días ≈ 175k transferencias.
También hay 120 empresas con ~9k tarjetas prepagas y ~130k movimientos, y 4.000 solicitudes de crédito con sus cuotas.
Generador: [analytics/seed.py](analytics/seed.py).

## Fases
| # | Tema | Estado |
|---|---|---|
| 0 | Instalaciones + glosario | ✅ |
| 1 | floci + una base por servicio + Secrets Manager + IaC | ✅ |
| 2 | Microservicios + COELSA/LINK simulados + Kafka + OpenTelemetry + Grafana | ✅ |
| 3 | SLOs, alertas, circuit breaker, remediación autónoma (ticket + kill switch) | ✅ |
| 4 | CDC + Kafka + lake en S3 + Athena + Redshift + cuestionario respondido | ✅ |
| 5 | Datadog | Pospuesta: Grafana cubre lo mismo y OTel permite cambiar sin tocar código |
| 6 | Kubernetes con kind: pods, probes, autoscaling, rollback, consumo de recursos | ✅ |
| 7 | Databricks (Free Edition): Auto Loader, AUTO CDC, Delta, Unity Catalog, Jobs, Genie | En curso: [guía](docs/fase7-guia.md) |
| 8 | Banco real: multi-cuenta, SCPs, KMS, CloudTrail, mínimo privilegio, FinOps (patrones aws-samples) | [guía](docs/fase8-guia.md) |
| 9 | Operatoria de banco: PR + CI + aprobación para prod, ADRs ([docs/adr](docs/adr/README.md)) | [guía](docs/operatoria.md) |
