# El cuestionario, respondido con evidencia del lab

> Cómo responderlo **desde el rol de datos**: no "tenemos Datadog", sino *qué medimos, con qué umbral, qué pasó la última vez y cuánto le costó al cliente*. Cada respuesta tiene **lo que hay en el lab**, **la evidencia** (dónde mirarla) y **lo que falta en un banco real**.
>
> Números de una corrida de referencia: `loadgen --rps 10 --minutos 9 --escenario link_caido` (LINK caído 4 minutos). Los tuyos van a ser parecidos, no iguales.

---

## 1. Observabilidad
**¿Cómo sabés si el sistema está funcionando bien?**
Con **SLOs** sobre lo que le importa al cliente, no con "la CPU está bien":
- **Disponibilidad**: % de transferencias **sin falla técnica**. Meta 99,5 % en 30 días.
- **Latencia**: % de transferencias que responden en **menos de 1 s**. Meta 95 %.
- Los rechazos de negocio (CBU inexistente, sospecha de fraude) **no** son fallas: el sistema funcionó.

Evidencia: [dashboard "Lab - SLO Transferencias"](http://localhost:3030/d/lab-slo). Con tráfico normal da ~100 % en los dos.

**¿Qué métricas, logs, trazas y alertas tenés?**
| Señal | Qué hay | Para qué |
|---|---|---|
| **Métricas** | `transfers_total{rail, status, reject_reason}`, latencia HTTP por servicio, consumos prepaga, créditos por banda de score, estado del circuit breaker y del kill switch | Tendencias y alertas. **Sin `customer_id`** (cardinalidad = costo) |
| **Trazas** | Cada transferencia de punta a punta: servicio → base → COELSA/LINK → Kafka, con atributos de negocio | Saber **dónde** está la demora o la falla. Medido: 176 de 195 ms son espera de la red |
| **Logs** | Un log por operación, con `trace_id` | Detalle y salto a la traza |
| **Eventos de negocio** | `transfers.events` con `trace_id` | El puente entre la observabilidad y el negocio |
| **Alertas** | (1) red con >20 % de fallas técnicas → kill switch + ticket P1; (2) burn rate del SLO >14,4x → ticket P2 | Reaccionar antes de que el cliente llame |

Todo sale con **OpenTelemetry** y el backend se cambia sin tocar el código (Grafana hoy, Datadog mañana: [otel/collector.yaml](../otel/collector.yaml)).

**Falta en un banco real:** sampling de trazas (no se guarda el 100 % a 10M/día), retención y costo por señal, alertas de saturación (pool de conexiones, lag de Kafka, replication slot del CDC).

---

## 2. Confiabilidad
**¿Qué pasa cuando algo falla?** (corrida de referencia, LINK caído durante 4 minutos)
| Tiempo | Qué pasó | Quién |
|---|---|---|
| +0 s | LINK responde 503 → `RED_NO_DISPONIBLE` | — |
| +segundos | 5 fallas seguidas: **se abre el circuit breaker**. Las de LINK se rechazan en ~10 ms en vez de esperar | transfers-svc (solo) |
| +64 s | Alerta "Red con fallas técnicas" (100 % de fallas en LINK) → **ticket OPS-1 (P1) + kill switch: LINK cortada** | Grafana → remediador |
| +1,5 min | Burn rate 42,3x → **ticket OPS-2 (P2)** | Grafana → remediador |
| +4 min | LINK vuelve | — |
| +4 min 25 s | 3 chequeos de salud OK → **LINK re-habilitada y OPS-1 resuelto solo** | remediador |

**COELSA nunca se vio afectada.** Impacto, medido desde el lake (notebook Fase 4, celda 6): **681 transferencias fallidas, 623 clientes, $53,6 M trabados**. Cada cliente tiene su `trace_id` para ver qué le pasó.

**¿Cómo se recupera el servicio?** En capas, de lo más rápido a lo más lento: timeout (3 s) → circuit breaker (segundos, dentro del servicio) → kill switch con ticket (~1 min, automático) → re-habilitación con chequeos de salud (automática) → humano: postmortem y **conciliación de las `ENVIADA`** (las que tuvieron timeout: no sabemos si la red las acreditó).

**¿Tenés un SLO definido?** Sí: 99,5 % de disponibilidad y 95 % en menos de 1 s, en 30 días. Error budget: 0,5 % = **50.000 transferencias por día** a escala real, o **~9 horas de LINK caído por mes** (LINK es el 40 % del tráfico). El incidente de 4 minutos, a escala real, se come **menos del 1 %** del budget mensual (notebook Fase 4, celda 9).

**Falta en un banco real:** el SLO lo **acuerda negocio** (vos aportás el histórico); un SLA con COELSA/LINK y el BCRA; encolar en vez de rechazar cuando una red está cortada; correlacionar alertas (hoy 1 incidente = 2 tickets).

---

## 3. Seguridad
**¿Cómo protegés los datos y permisos de tus usuarios?**
- **Ninguna contraseña en el código**: cada servicio lee la suya de **Secrets Manager** al arrancar. Las contraseñas las genera OpenTofu ([infra/tofu/main.tf](../infra/tofu/main.tf)).
- **Una base por servicio**: si se compromete prepaga, no se leen las transferencias (*blast radius* chico).
- **Minimización de datos**: los CBU **no pasan** a silver; analítica no los necesita ([analytics/lake_pipeline.py](../analytics/lake_pipeline.py)).
- **Montos como texto exacto** en el CDC (`decimal.handling.mode = string`), nunca como float.
- **`customer_id` no va en métricas**. Sí está en trazas y eventos: es dato personal y hay que gobernarlo (quién ve Tempo, cuánto tiempo se guarda).

**¿Qué pasa si se comprometen credenciales?** Se **rota el secreto** en Secrets Manager y se reinician los servicios (leen el secreto al arrancar). Los tags de la infraestructura dicen de quién es cada recurso.

**Falta en un banco real (y el lab no tiene):** IAM con mínimo privilegio por servicio (en el lab todo usa `test/test`), rotación automática sin reinicio, cifrado con KMS, TLS y autenticación en Kafka, mTLS entre servicios (Istio), auditoría de quién consultó qué en el lake, enmascaramiento por rol (Lake Formation / Unity Catalog).

---

## 4. Escalabilidad
**¿Qué pasa con 10x o 100x de tráfico?** Escala real: 10M/día ≈ 116 TPS promedio, **600-1.200 TPS en días de cobro**. 10x = ~10.000 TPS pico.

**¿Dónde estaría el primer cuello de botella?** Candidatos en el lab, en el orden en que probablemente fallarían:
1. **cards-svc: el saldo se calcula sumando todos los movimientos de la tarjeta, sin índice en `card_id`.** Cada consumo lee toda la tabla. Con 100x movimientos, la latencia crece lineal. Solución: índice + saldo materializado.
2. **Pool de conexiones** de 10 por servicio: con más pedidos simultáneos, esperan turno. Se ve como latencia alta con la base tranquila.
3. **COELSA/LINK**: no los controlamos. Con 10x, si la red tiene límite de TPS, el circuit breaker se abre por exceso, no por caída.
4. **Kafka**: más particiones = más consumidores en paralelo.
5. **El pipeline de datos**: silver se recalcula entero (full refresh). A 10M/día hay que pasar a incremental (`MERGE` en Delta).

**Cómo lo mediría (pendiente en el lab):** `loadgen --rps 50`, después 100, y mirar el p95 por servicio en el dashboard. El primero que se dispara es el cuello. Eso es una **prueba de carga**; en el banco se hace antes de cada salida a producción.

---

## 5. Despliegue y recuperación
**Si una nueva versión rompe producción, ¿rollback o roll forward?**
- **Rollback** si el cambio es solo de código y la versión anterior es compatible con los datos: en GitOps (Argo CD) es revertir un commit, en minutos.
- **Roll forward** si hubo **cambio de esquema** (base o contrato de eventos): volver atrás puede romper datos ya escritos. Por eso las migraciones se hacen en dos pasos (*expand/contract*: agregar la columna nueva, migrar, recién después borrar la vieja) y los eventos llevan `schema_version`.
- **Feature flags / kill switch** separan *desplegar* de *activar*: se apaga la funcionalidad sin desplegar (lo mismo que hace el remediador con LINK).
- **Canary**: la versión nueva recibe el 5 % del tráfico; si su burn rate sube, se corta sola.

**Para datos (tu parte):** un cambio de esquema en un servicio rompe el CDC y el lake. Contratos de datos versionados y un *schema registry* avisan **antes** del deploy.

**¿Cuánto tardás en poner una versión nueva en manos del cliente?** En el lab: `docker compose up -d --build`, ~1 minuto. En el banco depende del pipeline de CI/CD: tests, imagen, Argo CD, canary. La métrica a medir es el **lead time** (commit → producción), una de las 4 métricas DORA.

---

## 6. Salud del producto
**¿Cómo sabés si los usuarios consiguen lo que necesitan?** Midiendo el **resultado de negocio** por producto, no solo que el servicio responda:

| Producto | Métrica | Valor en el lab | Lectura |
|---|---|---|---|
| Transferencias | % acreditadas | ~96,8 % (COELSA y LINK) | El resto: rechazos de negocio (~3 %) y técnicos (~0,2 %) |
| Transferencias | Tiempo hasta acreditación p50 / p95 | COELSA 2,7 / 7,3 s · LINK 3,7 / 9,8 s | LINK es más lento: ¿conviene rutear distinto? |
| Transferencias | Rechazos por motivo | CBU inexistente ≈ fraude ≈ saldo ≈ límite | Un salto de CBU_INEXISTENTE = problema de UX (el cliente tipea mal) |
| Transferencias | `ENVIADA` sin conciliar | ~0,2 % del histórico | A escala real: ~20.000 por día para conciliar |
| Prepaga empresas | % de tarjetas activadas | **PYME 62,7 %** vs. corporativa 85,1 % | Las PYMEs no activan: oportunidad de onboarding |
| Prepaga empresas | Saldo ocioso | $1.894 M en corporativas, $372 M en PYMEs | Plata cargada que no se usa |
| Créditos | Funnel | 4.000 solicitudes → 1.593 desembolsadas, 325 abandonadas | ¿Dónde se caen? |
| Créditos | Mora | 725 cuotas vencidas impagas | Por banda de score: la regla de aprobación (score ≥ 550) se valida con esto |

Evidencia: [analytics/02_lake_athena_redshift.py](../analytics/02_lake_athena_redshift.py), celdas 4, 5, 10 y 11, y el mart `mart.prepaga_por_empresa` en Redshift.

**¿Qué métricas de negocio observás?** Las de la tabla, más el **costo del incidente** (clientes y montos afectados, con `trace_id`) y, con los tags de FinOps, el **costo por transacción**.

---

## Resumen para decirlo en una reunión
> "Medimos cada producto con SLOs de negocio (transferencias: 99,5 % sin falla técnica y 95 % en menos de 1 s), instrumentados con OpenTelemetry. Si una red como LINK falla, el circuit breaker la aísla en segundos, una alerta la corta con un kill switch y abre un ticket en un minuto, y se re-habilita sola cuando se recupera, sin afectar a COELSA. Desde el lake, con CDC y eventos de negocio, sabemos en minutos qué clientes y cuánto dinero afectó cada incidente, y seguimos la salud de cada producto: activación de prepaga, funnel y mora de créditos, conciliación de transferencias."
