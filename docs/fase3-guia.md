# Fase 3: SLOs, alertas y remediación autónoma

> "Si un servicio falla, que avise, levante un ticket y se corte solo." Eso es lo que armamos acá, y por qué cada pieza existe.

## Las respuestas a las preguntas de la Fase 2
1. **¿El "CBU inexistente" cuenta para el SLO?** **No.** El sistema funcionó perfecto: le dijo al cliente "ese CBU no existe". El SLO mide si **el sistema** funciona, no si el cliente se equivocó. "COELSA caído" sí cuenta: el cliente quiso transferir y no pudo por un problema nuestro (o de nuestro proveedor; para el cliente da igual).
2. **¿Reintentar un timeout?** Si la red acreditó y no nos enteramos, el reintento **duplica la transferencia** (plata real que sale dos veces). Por eso queda `ENVIADA` y se **concilia** (se le pregunta a la red qué pasó). Solo se puede reintentar si la red también es idempotente (mismo `transfer_id` = misma operación).
3. **Si LINK tarda 30 s**, cada pedido a LINK ocupa un hilo de transfers-svc durante el timeout. Con suficientes pedidos, **se acaban los hilos y también se cae COELSA**, aunque COELSA esté perfecto. Una dependencia lenta es peor que una caída. Eso lo resuelve el **circuit breaker**.
4. **1 % de timeouts con 10M/día = 100.000 transferencias por día en `ENVIADA`.** Eso es un equipo entero conciliando. Por eso el timeout es una métrica de negocio, no solo técnica.

---

## Las piezas
```
                      ┌────────────── segundos ──────────────┐   ┌──────────── minutos ────────────┐
pedido ──► transfers-svc ──► ¿red habilitada? ──► ¿circuito ──► COELSA/LINK
                              (kill switch,        abierto?)
                               DynamoDB)            (en memoria)
                                   ▲
métricas ──► Prometheus ──► Grafana evalúa reglas cada 10 s ──► webhook ──► remediador ──┬─► ticket (formato Jira)
                                                                                        └─► apaga la red (DynamoDB)
                                                         remediador chequea la red cada 10 s ──► 3 OK ──► la prende y cierra el ticket
```

| Pieza | Qué hace | Tiempo de reacción | En el banco |
|---|---|---|---|
| **Timeout** (3 s) | No esperar para siempre a una red | 3 s | Configuración del cliente HTTP / Istio |
| **Circuit breaker** | 5 fallas seguidas = dejar de llamar a esa red por 20 s | segundos | Librería (Resilience4j en Kotlin) o Istio |
| **SLO + alertas** | Medir y avisar cuando la falla es sostenida | 1-2 min | Datadog Monitors / SLOs |
| **Kill switch** | Cortar una red "oficialmente", para todos | minutos | Feature flag (AWS AppConfig, LaunchDarkly) |
| **Remediador** | Ticket + kill switch + chequeo + vuelta atrás | minutos | Datadog Workflow Automation + Jira |
| **Humano** | Postmortem, conciliación, mejoras | horas/días | On-call + equipo |

### Los SLO del lab (transferencias)
| SLI (qué medimos) | SLO (la meta) | Error budget (lo que se permite fallar) |
|---|---|---|
| % de transferencias **sin falla técnica** | 99,5 % en 30 días | 0,5 % = con 10M/día, **50.000 transferencias fallidas por día** |
| % de transferencias que responden en **< 1 s** | 95 % | 5 % lentas |

**Burn rate** = qué tan rápido gastás el error budget. 1x = lo gastás justo en 30 días. **14,4x** = se termina en ~2 días: hay que actuar ya. Es el umbral estándar del libro de SRE de Google para alertas "despertá a alguien".

Las reglas están en [grafana/alerting.yaml](../grafana/alerting.yaml) (**alertas como código**, igual que los Monitors de Datadog en Terraform):
- **Red con fallas técnicas** (P1): más del 20 % de fallas técnicas en una red durante 30 s → **kill switch + ticket**.
- **SLO burn rate alto** (P2): burn rate > 14,4x durante 1 min → **solo ticket** (que alguien mire).

---

## Parada 1: el dashboard del SLO
[Abrí el dashboard "Lab - SLO Transferencias"](http://localhost:3030/d/lab-slo). Con tráfico normal:
- **Disponibilidad** cerca de 100 % (verde), **error budget restante** cerca de 100 %.
- **Fallas técnicas por red**: en 0. **Protecciones**: todo en 0 (nada cortado).
- **Alertas**: las dos en *Normal*.

Si está vacío: corré tráfico (`.\.venv\Scripts\python loadgen\run.py --rps 10 --minutos 3`).

## Parada 2: el incidente completo, sin tocar nada
En una terminal (dura 9 minutos):
```powershell
.\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_caido
```
Minuto 1: LINK se cae. Minuto 5: LINK vuelve. Mirá el dashboard mientras pasa:

| Cuándo | Qué pasa | Dónde se ve |
|---|---|---|
| min 1:00 | LINK responde 503 | *Transferencias por segundo*: aparece `LINK RED_NO_DISPONIBLE` |
| +segundos | 5 fallas seguidas: **se abre el circuito** | *Protecciones*: `LINK circuito abierto` = 1. Aparece `LINK CIRCUITO_ABIERTO` |
| +30-60 s | La regla P1 se cumple 30 s → **alerta** | *Alertas*: "Red con fallas tecnicas" en Firing |
| +segundos | Remediador: **ticket OPS-1 + kill switch** | *Protecciones*: `LINK cortada` = 1. Aparece `LINK RED_DESHABILITADA` |
| +1-2 min | Burn rate > 14,4x → **ticket OPS-2** (P2) | *Burn rate* sobre la línea roja |
| min 5:00 | LINK vuelve (fin del caos) | — |
| +30 s | 3 chequeos de salud OK → **la prende y resuelve OPS-1** | *Protecciones*: todo en 0. LINK vuelve a `NINGUNO` (acreditadas) |

**COELSA nunca se entera**: sus transferencias siguen acreditándose todo el tiempo. Eso es **aislar la falla**.

> **¿Por qué el error budget da -5000 %?** Los números de arriba del dashboard se calculan sobre el **rango elegido** (30 minutos), no sobre 30 días. En media hora con un incidente, fallaste 50 veces más de lo permitido. En la vida real el SLO se mide sobre 30 días: un incidente de 4 minutos se "diluye" (ver el cálculo en el notebook de la Fase 4). Probá cambiar el rango a *Last 6 hours* y mirá cómo cambia.

## Parada 3: los tickets y el kill switch
- [Tickets (formato Jira)](http://localhost:8020/tickets): leé los `comment` de OPS-1, cuentan la historia del incidente.
- [Estado del kill switch](http://localhost:8020/flags).
- Lo mismo desde AWS CLI (como en AWS real):
  ```powershell
  $env:AWS_ENDPOINT_URL="http://localhost:4566"; $env:AWS_ACCESS_KEY_ID="test"; $env:AWS_SECRET_ACCESS_KEY="test"; $env:AWS_DEFAULT_REGION="us-east-1"
  aws dynamodb scan --table-name lab-flags
  ```
- Un humano siempre puede intervenir: en http://localhost:8020/docs, `PUT /flags/{red}` con `habilitada=false` corta COELSA a mano.

## Parada 4: la traza de cada protección
[Trazas de transfers-svc](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22tempo%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22tempo%22%2C%22uid%22%3A%22tempo%22%7D%2C%22queryType%22%3A%22traceql%22%2C%22query%22%3A%22%7Bspan.transfer.reject_reason%3D~%5C%22CIRCUITO_ABIERTO%7CRED_DESHABILITADA%7CRED_NO_DISPONIBLE%5C%22%7D%22%2C%22limit%22%3A20%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-1h%22%2C%22to%22%3A%22now%22%7D%7D%7D) que fallaron. Compará:
- `RED_NO_DISPONIBLE`: tiene el span de la llamada a rails-mock (fue a la red y falló).
- `CIRCUITO_ABIERTO` y `RED_DESHABILITADA`: **no** hay llamada a la red y la traza dura pocos ms. El cliente recibe la respuesta al instante en vez de esperar.

## Parada 5 (opcional): LINK lento
`.\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_lento`. Ahora el motivo es `TIMEOUT_RED`
(status `ENVIADA`): la red no contestó en 3 s. Mirá cómo baja el **SLI de latencia** del dashboard.

---

## Para pensar
1. El kill switch rechaza las transferencias por LINK al instante. ¿Sería mejor **encolarlas** y mandarlas cuando LINK vuelva? ¿Qué le dirías al cliente? ¿Qué riesgo tiene?
2. El remediador re-habilita la red solo. ¿Cuándo preferirías que lo decida un humano?
3. Se abrieron **dos tickets para un mismo incidente** (OPS-1 y OPS-2). En Datadog/Jira eso se resuelve **correlacionando** alertas. ¿Con qué criterio las agruparías?
4. En el banco, ¿quién define el umbral del 20 %? ¿Con qué datos? (pista: el histórico de fallas por red, que es tu trabajo en la Fase 4).

## Mapa a Datadog (lo que usaría el banco)
| Lab | Datadog |
|---|---|
| Regla de alerta en `alerting.yaml` | Monitor (metric / SLO burn rate) |
| Dashboard "Lab - SLO Transferencias" | Dashboard + objeto **SLO** nativo (calcula el error budget solo) |
| Contact point webhook | Notificación `@webhook-remediador` o `@workflow-...` |
| Remediador | **Workflow Automation**: acciones "Create Jira issue", "Update feature flag", "HTTP request" |
| Ticket formato Jira | Integración Jira (el ticket se crea de verdad) |
