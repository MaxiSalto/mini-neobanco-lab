# Arquitectura del lab y su equivalente en el banco

## El lab hoy (Fase 1)
```
Tu PC (VS Code / notebooks)
   │  boto3 → http://localhost:4566           psycopg → localhost:700X
   ▼                                            ▼
┌──────────────────────── Docker ───────────────────────────────────────┐
│  floci (emula AWS)                                                    │
│   ├─ Secrets Manager: lab/transfers/db, lab/cards/db, lab/credits/db  │
│   └─ RDS ─┬─ transfers-db (Postgres 16)  ← solo Transferencias        │
│           ├─ cards-db     (Postgres 16)  ← solo Prepaga empresas      │
│           └─ credits-db   (Postgres 16)  ← solo Créditos              │
│  tofu (OpenTofu): crea todo lo de arriba desde infra/tofu/main.tf     │
└───────────────────────────────────────────────────────────────────────┘
```

## El lab completo (Fases 2 a 4)
```
loadgen ─► transfers-svc ─► rails-mock (COELSA/LINK)          ┐
        ─► cards-svc                                          │ OTel SDK → Collector → Grafana (luego Datadog)
        ─► credits-svc                                        ┘
              │ bases propias ──CDC (Debezium)──┐
              │ eventos de negocio ─────────────┼─► Kafka (MSK) ─► lake-ingestor ─► S3 bronze ─► silver ─► Athena / Redshift ─► vos
alerta Grafana ─► remediator ─► ticket "Jira" + kill switch (DynamoDB) ─► transfers-svc deja de usar esa red
```
Guías: [Fase 2](fase2-guia.md) · [Fase 3](fase3-guia.md) · [Fase 4](fase4-guia.md) · [Fase 6](fase6-guia.md) · [Cuestionario respondido](02-respuestas.md)

## Mapeo lab ↔ arquitectura en capas ↔ AWS real

| Capa | En un banco cloud | En el lab | Fase |
|---|---|---|---|
| 1 IaaS | AWS (VPC, IAM, KMS) | floci | 1 |
| 1 IaaS | OpenTofu + Terramate | OpenTofu en contenedor | 1 |
| 1 IaaS | RDS / Aurora Postgres | RDS de floci (Postgres real) | 1 |
| 2 PaaS | Secrets Manager / Vault | Secrets Manager de floci | 1 |
| 2 PaaS | Kafka (MSK) | MSK de floci (Redpanda) | 2 |
| 2 PaaS | OpenTelemetry + Elastic/ECS / Datadog | OTel Collector + Grafana LGTM (+ Datadog) | 2, 5 |
| 2 PaaS | EKS + Helm + Argo CD | Docker Compose → kind ([k8s/](../k8s/servicios.yaml)) | 6 |
| 2 PaaS | Kong / Istio | Explicados; circuit breaker en la app | 3 |
| 3 App | Microservicios Kotlin/Quarkus | Microservicios Python/FastAPI | 2 |
| Transversal | Monitoreo end-to-end + Jira | Alertas Grafana + remediator + ticket mock | 3 |
| Datos | Databricks | S3 + Athena + Redshift (floci) | 4 |
| Datos | Databricks | Databricks Free Edition (nube real), alimentado con el bronze del lab | 7 |

## Dónde encaja tu rol (datos y analítica)
1. **Definir qué se mide**: SLIs de negocio junto al producto ("transferencia acreditada en < 10 s"), no solo técnicos.
2. **Contratos de datos**: qué eventos publica cada servicio y con qué schema. Sin eso, el lake se rompe en cada deploy.
3. **Unir observabilidad y negocio**: con el `trace_id` y el `customer_id`, "¿qué clientes y cuánto dinero afectó el incidente?".
4. **Salud del producto**: funnels, activación, mora y adopción por producto a medida que se suman servicios.
5. **Costo**: costo por transacción y por producto (FinOps), con los tags de la infraestructura.
