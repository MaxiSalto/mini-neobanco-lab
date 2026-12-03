# Operatoria: cómo se trabaja en un banco digital (y cómo lo practicás en el lab)

Las fases 0–8 armaron **qué** hay. Esto es **cómo se cambia y se opera** sin romper nada ni saltear controles.
Regla de oro: **nadie toca producción a mano**. Todo cambio entra por un PR, se revisa, lo despliega un pipeline y queda registrado.

## El ciclo de un cambio
```
 ticket ─► rama ─► PR ─► CI (plan + checks) ─► revisión ─► merge ─► deploy dev ─► aprobación ─► deploy prod
   │                                                                                               │
   └──────────── postmortem ◄── incidente ◄── alertas (SLO) ◄── observar ◄── consumir (Databricks) ◄┘
```

| Paso | En el banco | En el lab |
|---|---|---|
| **Ticket** | Jira: qué, por qué, quién lo pidió | Una línea en el PR (`LAB-123`) |
| **Rama** | `feature/LAB-123-...` desde `main` | `git switch -c feature/LAB-123-tag-costos` |
| **PR** | Plantilla con riesgo, datos personales, rollback | [`.github/pull_request_template.md`](../.github/pull_request_template.md) |
| **CI** | `plan` contra la cuenta real con rol de solo lectura, tests, escaneo de seguridad | [`ci.yml`](../.github/workflows/ci.yml): `tofu fmt/validate/plan` contra floci, compila Python, `bundle validate` |
| **Revisión** | CODEOWNERS: plataforma para infra, seguridad para IAM, datos para pipelines | [`CODEOWNERS`](../.github/CODEOWNERS) + ruleset: no se mergea sin PR ni con CI en rojo |
| **Deploy dev** | Automático al mergear | [`deploy.yml`](../.github/workflows/deploy.yml): `databricks bundle deploy -t dev` |
| **Aprobación** | Ventana de cambios / CAB para lo de alto riesgo | Environment `prod` con revisor obligatorio: el workflow se frena hasta que aprobás |
| **Deploy prod** | El pipeline, con un rol que solo él puede asumir | `databricks bundle deploy -t prod` (la infra se aplica local con `lab.ps1 up`) |
| **Observar** | Datadog / dashboards de SLO | Grafana (Fase 2-3) |
| **Consumir** | Databricks: dashboards, Genie, notebooks | Fase 7 y 10 |
| **Incidente** | Alerta → guardia → ticket automático → mitigación | Fase 3: alerta de SLO → remediator → kill switch + ticket |
| **Postmortem** | Sin culpables: qué pasó, por qué, qué cambiamos | Un ADR o un PR que arregla la causa |

## Practicalo: tu primer cambio "de banco"
1. `git switch -c feature/LAB-001-clasificacion-auditoria`
2. Editá `infra/tofu/seguridad.tf`: cambiá el tag del bucket de auditoría a otro valor.
3. `git commit -am "LAB-001: reclasificar logs de auditoría"` y `git push -u origin HEAD`
4. `gh pr create --fill` → abrí el PR en GitHub y mirá el resumen del job **infra**: el `plan` tiene que decir
   `1 to change` y nada más. Si dice `destroy`, frená: eso es lo que se revisa en un banco.
5. Mergeá (el ruleset no te deja si el CI falló). Después `.\lab.ps1 up` aplica en tu floci.

## Las conversaciones de alto nivel y dónde quedaron
| Conversación | Pregunta típica en la reunión | Dónde lo ves en el lab |
|---|---|---|
| Cuentas y guardrails | "¿En qué cuenta vive esto y qué le impide salirse?" | [ADR 0001](adr/0001-multi-cuenta.md), Fase 8 |
| Regulación | "¿Esto cumple con las normas de riesgo tecnológico y tercerización del BCRA? ¿Dónde están los datos?" | SCP de región, [ADR 0005](adr/0005-databricks-consumo.md) (Databricks como tercero) |
| Resiliencia | "¿Cuál es el RTO/RPO? ¿Lo probamos?" | Fase 3 (breaker, kill switch), versionado del lake (Fase 8) |
| Seguridad de conexión con la red | "¿Cómo firmamos y ciframos los mensajes a COELSA/LINK?" | Pendiente: patrón `pix-proxy-samples` (mTLS + KMS/CloudHSM) |
| Datos y gobierno | "¿Quién es dueño de este dato? ¿Quién puede verlo?" | [ADR 0004](adr/0004-minimizacion-pii.md), rol `analista-datos`, Unity Catalog |
| Cambios y separación de funciones | "¿Quién aprobó este cambio en prod?" | Este documento: PR + CI + environment `prod` |
| FinOps | "¿Cuánto cuesta una transferencia? ¿Quién paga Databricks?" | Tags `cost_center`, presupuesto (Fase 8) |
| Operación | "¿Cómo nos enteramos antes que el cliente?" | SLOs y alertas (Fase 3) |

Cada vez que en el lab tomes una decisión que alguien podría discutir, escribí un ADR en [`docs/adr/`](adr/README.md).
