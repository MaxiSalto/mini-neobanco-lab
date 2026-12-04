# Arquitectura del lab y su equivalente en el banco

## El lab completo
```
loadgen ─► transfers-svc ─► rails-mock (COELSA/LINK)          ┐
        ─► cards-svc                                          │ OTel SDK → Collector → Grafana
        ─► credits-svc                                        ┘
              │ bases propias ──CDC (Debezium)──┐
              │ eventos de negocio ─────────────┼─► Kafka (MSK) ─► lake-ingestor ─► S3 bronze ─► silver ─► Athena / Redshift ─► vos
              │                                                                        │
              │                                               subir_a_databricks.py ───┴─► Databricks: silver ─► gold ─► SQL / dashboard / Genie
alerta Grafana ─► remediator ─► ticket "Jira" + kill switch (DynamoDB) ─► transfers-svc deja de usar esa red

Todo lo de AWS (floci) lo crea OpenTofu, con cuentas, SCPs, KMS, CloudTrail, roles y presupuesto (Fase 8).
Todo cambio entra por PR a GitHub: CI con plan, revisión y aprobación para prod (Fase 9).
```
Guías: [Fase 2](fase2-guia.md) · [Fase 3](fase3-guia.md) · [Fase 4](fase4-guia.md) · [Fase 6](fase6-guia.md) · [Fase 7](fase7-guia.md) · [Fase 8](fase8-guia.md) · [Operatoria](operatoria.md) · [Cuestionario respondido](02-respuestas.md)

## Mapeo lab ↔ arquitectura en capas ↔ AWS real

| Capa | En un banco cloud | En el lab | Fase |
|---|---|---|---|
| 1 IaaS | AWS (VPC, IAM, KMS) | floci | 1 |
| 1 IaaS | OpenTofu + Terramate | OpenTofu en contenedor | 1 |
| 1 IaaS | RDS / Aurora Postgres | RDS de floci (Postgres real) | 1 |
| 1 IaaS | Organización multi-cuenta, SCPs, KMS, CloudTrail, presupuestos | Lo mismo en floci (las SCP se guardan pero no frenan llamadas) | 8 |
| 2 PaaS | Secrets Manager / Vault | Secrets Manager de floci | 1 |
| 2 PaaS | Kafka (MSK) | MSK de floci (Redpanda) | 2 |
| 2 PaaS | OpenTelemetry + Elastic/ECS / Datadog | OTel Collector + Grafana LGTM | 2 |
| 2 PaaS | EKS + Helm + Argo CD | Docker Compose → kind ([k8s/](../k8s/servicios.yaml)) | 6 |
| 2 PaaS | Kong / Istio | Explicados; circuit breaker en la app | 3 |
| 3 App | Microservicios Kotlin/Quarkus | Microservicios Python/FastAPI | 2 |
| Transversal | Monitoreo end-to-end + Jira | Alertas Grafana + remediator + ticket mock | 3 |
| Transversal | PR + CI/CD + aprobación de cambios + ADRs | GitHub Actions + ruleset + environment `prod` | 9 |
| Datos | Databricks | S3 + Athena + Redshift (floci) | 4 |
| Datos | Databricks | Databricks Free Edition (nube real), alimentado con el bronze del lab | 7 |

## Dónde encaja tu rol (datos y analítica)
1. **Definir qué se mide**: SLIs de negocio junto al producto ("transferencia acreditada en < 10 s"), no solo técnicos.
2. **Contratos de datos**: qué eventos publica cada servicio y con qué schema. Sin eso, el lake se rompe en cada deploy.
3. **Unir observabilidad y negocio**: con el `trace_id` y el `customer_id`, "¿qué clientes y cuánto dinero afectó el incidente?".
4. **Salud del producto**: funnels, activación, mora y adopción por producto a medida que se suman servicios.
5. **Costo**: costo por transacción y por producto (FinOps), con los tags de la infraestructura.
