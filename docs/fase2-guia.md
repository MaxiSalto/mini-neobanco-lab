# Fase 2: microservicios funcionando + OpenTelemetry + Grafana

## Qué hay de nuevo
```
loadgen (tu PC) ──► transfers-svc :8001 ──► rails-mock :8010 (COELSA / LINK simulados)
                │         ├─► su Postgres (RDS)
                │         └─► Kafka topic transfers.events
                ├─► cards-svc   :8002 ──► su Postgres + Kafka cards.events
                └─► credits-svc :8003 ──► "buró" + su Postgres + Kafka credits.events

Cada servicio ── OTel (trazas, métricas, logs) ──► otel-collector ──► Grafana :3030
                                                                       (Tempo / Prometheus / Loki)
```
- **Auto-instrumentación:** no escribimos código para trazar HTTP, SQL o Kafka. `opentelemetry-instrument` lo hace solo.
- **Métricas de negocio:** sí las escribimos a mano (`transfers_total`, `card_consumptions_total`, `credit_applications_total`), porque OTel no sabe qué es "una transferencia rechazada".
- **Collector:** [otel/collector.yaml](../otel/collector.yaml). Para mandar a otro backend (Datadog, Elastic) se cambia el exporter; los servicios no se tocan.

---

## Parada 1: generar tráfico
1. `.\lab.ps1 up` (si no está levantado).
2. En una **segunda terminal** dejá corriendo clientes simulados durante 10 minutos:
   ```powershell
   .\.venv\Scripts\python loadgen\run.py --rps 10 --minutos 10
   ```
   Cada 10 segundos imprime un resumen: `transfer 200 ACREDITADA`, `consumo 200 APROBADO`, etc.

---

## Parada 2: usar un microservicio "a mano" (Swagger)
Cada servicio FastAPI trae una página para probar su API sin escribir código.

1. Abrí http://localhost:8001/docs
2. `POST /transfers`, después **Try it out**, pegá esto y hacé **Execute**:
   ```json
   {"idempotency_key": "mi-prueba-1", "customer_id": "C000042", "origin_cbu": "0000000000000000000000",
    "dest_cbu": "1111111111111111111111", "amount": 150000, "rail": "LINK"}
   ```
3. **Execute otra vez, sin cambiar nada.** La respuesta trae `"replay": true` y el **mismo** `transfer_id`. Eso es **idempotencia**: el reintento no generó una segunda transferencia.
4. Lo mismo en http://localhost:8003/docs con `POST /credits/applications`.

---

## Parada 3: la traza (lo más importante de la fase)
1. Abrí Grafana en http://localhost:3030. Si te pide usuario, es `admin` / `admin`.
2. **Atajo:** [abrí este link](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22tempo%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22tempo%22%2C%22uid%22%3A%22tempo%22%7D%2C%22queryType%22%3A%22traceql%22%2C%22query%22%3A%22%7Bresource.service.name%3D%5C%22transfers-svc%5C%22%7D%22%2C%22limit%22%3A20%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D). Abre *Explore* con Tempo y la consulta ya cargada.
   Si no aparece nada, apretá el botón azul **Run query** (arriba a la derecha) y revisá que el `loadgen` esté corriendo: solo se ven las trazas de los últimos 30 minutos.
3. Abajo aparece una tabla *Traces* con una fila por transferencia.
4. Hacé clic en un **Trace ID**, en azul a la izquierda. Vas a ver la **cascada** (*waterfall*):
   ```
   transfers-svc  POST /transfers                ████████████████████  195 ms
   transfers-svc    INSERT (Postgres)            █                       5 ms
   transfers-svc    POST → rails-mock            ██████████████████    176 ms
   rails-mock         POST /{red}/transfers      ██████████████████    174 ms
   transfers-svc    UPDATE (Postgres)            █                       6 ms
   transfers-svc    transfers.events send        ▏                     0.2 ms
   ```
   **Leelo así:** la transferencia tardó 195 ms y **176 de esos ms fueron esperando a la red** (COELSA/LINK). La base y Kafka son casi nada. Si mañana las transferencias están lentas, la traza te dice **dónde** está el problema sin adivinar.
5. Hacé clic en un span y mirá sus **atributos**: `transfer.rail`, `transfer.status` y `customer.id`. Esos atributos los agregamos nosotros.
6. Probá con [credits-svc](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22tempo%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22tempo%22%2C%22uid%22%3A%22tempo%22%7D%2C%22queryType%22%3A%22traceql%22%2C%22query%22%3A%22%7Bresource.service.name%3D%5C%22credits-svc%5C%22%7D%22%2C%22limit%22%3A20%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D): vas a ver el span **`consulta_buro`**, un span *manual* que marca la consulta al buró.

---

## Parada 4: las métricas (Prometheus)
Cada link abre Grafana con la consulta ya escrita y el gráfico dibujado. Si no se dibuja, apretá el botón azul **Run query**, arriba a la derecha.
Para escribir una consulta propia, pegala en el recuadro de texto que está debajo de *Metrics browser* y después apretá **Run query**.

| Pregunta | Consulta | |
|---|---|---|
| ¿Cuántas transferencias por segundo, por red y resultado? | `sum by (rail, status) (rate(transfers_total[1m]))` | [abrir](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28rail%2C%20status%29%20%28rate%28transfers_total%5B1m%5D%29%29%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D) |
| ¿Por qué se rechazan? | `sum by (reject_reason) (increase(transfers_total{status!="ACREDITADA"}[5m]))` | [abrir](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28reject_reason%29%20%28increase%28transfers_total%7Bstatus%21%3D%5C%22ACREDITADA%5C%22%7D%5B5m%5D%29%29%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D) |
| ¿Cuánto tarda cada servicio? (p95, en ms) | `histogram_quantile(0.95, sum by (le, job) (rate(http_server_duration_milliseconds_bucket[5m])))` | [abrir](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22histogram_quantile%280.95%2C%20sum%20by%20%28le%2C%20job%29%20%28rate%28http_server_duration_milliseconds_bucket%5B5m%5D%29%29%29%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D) |
| ¿Hay errores técnicos (5xx)? | `sum by (job, http_status_code) (rate(http_server_duration_milliseconds_count{http_status_code=~"5.."}[1m]))` | [abrir](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28job%2C%20http_status_code%29%20%28rate%28http_server_duration_milliseconds_count%7Bhttp_status_code%3D~%5C%225..%5C%22%7D%5B1m%5D%29%29%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D) |
| Créditos por banda de score | `sum by (score_band, status) (credit_applications_total)` | [abrir](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28score_band%2C%20status%29%20%28credit_applications_total%29%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D) |
| Consumos prepaga por rubro | `sum by (merchant_category) (rate(card_consumptions_total{result="APROBADO"}[5m]))` | [abrir](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28merchant_category%29%20%28rate%28card_consumptions_total%7Bresult%3D%5C%22APROBADO%5C%22%7D%5B5m%5D%29%29%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D) |

Esto es el equivalente a un **dashboard de Datadog**: números agregados en el tiempo.

> **Cardinalidad:** fijate que las métricas tienen `rail`, `status` y `reject_reason`, pero **no** `customer_id`. Con 5 millones de clientes serían millones de series y una factura enorme. El cliente va en la **traza** y en el **evento de Kafka**, no en la métrica.

---

## Parada 5: los logs (Loki) y el salto a la traza
1. [Abrí este link](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22loki%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22loki%22%2C%22uid%22%3A%22loki%22%7D%2C%22expr%22%3A%22%7Bservice_name%3D%5C%22transfers-svc%5C%22%7D%22%2C%22editorMode%22%3A%22code%22%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D). Abre Loki con la consulta `{service_name="transfers-svc"}`.
2. Abrí un log `transferencia ... ACREDITADA por COELSA`. En los detalles aparece el **trace_id**: logs y trazas están unidos.

---

## Parada 6: los eventos de Kafka (lo que va a leer tu lake)
```powershell
$msk = docker ps --filter name=floci-aws-msk --format '{{.Names}}'
docker exec $msk rpk topic consume transfers.events -n 3 -f '%v\n'
```
Vas a ver eventos como este:
```json
{"event_type": "TransferenciaAcreditada", "schema_version": 1, "trace_id": "e5884b23...",
 "transfer_id": "...", "customer_id": "C000042", "amount": 150000.0, "rail": "LINK", "status": "ACREDITADA"}
```
- `schema_version` y la lista de campos son el **contrato de datos**.
- **El puente:** copiá el `trace_id` de un evento, andá a Tempo, pestaña **TraceQL**, pegalo y Run query. Vas a ver la traza técnica de esa transferencia de negocio. En la Fase 4 hacemos lo mismo masivamente: *"¿qué clientes sufrieron el incidente?"*.

---

## Parada 7: romper cosas (caos)
Con el `loadgen` corriendo, abrí http://localhost:8010/docs (es el COELSA/LINK simulado):

| Escenario | En Swagger | Qué mirar |
|---|---|---|
| **LINK lento** | `PUT /admin/caos/{red}`, red=`LINK`, body `{"latencia_ms": 2000}` | p95 de transfers-svc sube (Parada 4). Trazas de LINK con el span de la red enorme. Algunas pasan 3 s y quedan `ENVIADA` + **504** |
| **COELSA caído** | red=`COELSA`, body `{"caida": true}` | 5xx en la consulta de errores técnicos. En el loadgen aparece `transfer 503`. Las de LINK siguen funcionando. |
| **Volver a la normalidad** | `DELETE /admin/caos` | Todo se recupera |

---

## Para pensar (es lo que vas a responder con datos en la Fase 3)
1. **Rechazo de negocio vs. falla técnica:** "CBU inexistente" devuelve **200** con `RECHAZADA`; "COELSA caído" devuelve **503**. ¿Cuál de los dos debería contar para el **SLO** del servicio? ¿Por qué?
2. **Timeout = ENVIADA, no RECHAZADA:** si la red no contesta a tiempo, no sabemos si acreditó. ¿Qué pasaría si el banco reintenta automáticamente? (pista: idempotencia **del lado de la red**).
3. Con LINK lento, ¿se afecta también COELSA? ¿Por qué no? ¿Qué pasaría si LINK tardara 30 s y **todos** los hilos de transfers-svc quedaran esperándolo? (pista: **circuit breaker**, Fase 3).
4. Con 10 millones de transferencias por día, ¿cuántas quedarían `ENVIADA` con un 1 % de timeouts? ¿Quién las concilia?
