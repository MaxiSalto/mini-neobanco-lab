# Fase 6: Kubernetes (kind), o cómo corre y se consume todo en un "EKS"

> Hasta ahora los microservicios corrían en Docker Compose: un contenedor por servicio, y si se caía, se caía. En el banco corren en **EKS** (Kubernetes de AWS), que los mantiene vivos, los multiplica cuando hay carga y los actualiza sin cortar. Acá lo vemos con **kind** (un Kubernetes adentro de Docker).

## Qué cambia (y qué no)
```
                 tu PC: loadgen, navegador (puertos 8001-8003, igual que antes)
                                     │
         ┌───────────────────────────▼──────────── cluster "lab" (kind = el EKS) ──┐
         │  Service transfers ──► pod transfers  pod transfers  (+ las que sume el HPA)
         │  Service cards     ──► pod cards                                          │
         │  Service credits   ──► pod credits                                        │
         └───────────┬──────────────────────────────────────────────────────────────┘
                     │ misma red (en AWS: misma VPC)
   FUERA del cluster ▼ (como en AWS: servicios administrados y SaaS)
   floci (RDS, MSK/Kafka, DynamoDB, Secrets, S3) · COELSA/LINK simulados · OTel → Grafana · remediador · CDC → lake
```
- **Pasan a Kubernetes** los 3 servicios de producto: transfers, cards, credits. Es la capa de aplicación.
- **Quedan afuera** las bases, Kafka y Secrets, que en AWS son servicios administrados (RDS, MSK). También Grafana, que en el banco es Datadog (SaaS), y COELSA/LINK, que son externos. En el banco tampoco viven adentro del cluster.
- **Nada cambia para quien consume:** los mismos puertos, el mismo loadgen, el mismo dashboard y las mismas alertas.

## Los objetos que vas a ver ([k8s/servicios.yaml](../k8s/servicios.yaml))
| Objeto | Qué es | En Compose era |
|---|---|---|
| **Pod** | Una copia corriendo del servicio (uno o más contenedores) | El contenedor |
| **Deployment** | "Quiero N copias de esta imagen, con estos recursos". Si una muere, crea otra | `services:` + `restart:` |
| **Service** | Una dirección fija que **reparte** el tráfico entre las copias sanas | `ports:` |
| **ConfigMap** | Configuración común (endpoints, OTel) | El bloque `x-otel` |
| **Probes** | Cómo sabe Kubernetes si el pod arrancó, si está listo y si está colgado | No había |
| **HPA** | Agrega o saca copias según el consumo de CPU | No había |
| **requests / limits** | CPU y memoria **reservadas** y **máximas** por pod | No había |

---

## Arranque
```powershell
.\lab.ps1 up     # el lab de siempre (~5 min)
.\lab.ps1 k8s    # crea el cluster y mueve los 3 servicios a Kubernetes (~3 min la primera vez)
```
Termina mostrando los pods en `Running`. Para volver al lab sin Kubernetes: `.\lab.ps1 down` (borra también el cluster) y `.\lab.ps1 up`.

**Los 5 comandos de `kubectl` que alcanzan** (todos con `-n neobanco`, el *namespace* del lab):
| Comando | Para qué |
|---|---|
| `kubectl -n neobanco get pods` | Qué copias hay y en qué estado (agregá `-w` para verlo en vivo) |
| `kubectl -n neobanco describe pod <nombre>` | Por qué un pod no arranca (mirá *Events* al final) |
| `kubectl -n neobanco logs deploy/transfers` | Logs de un servicio |
| `kubectl top pods -n neobanco` | Cuánta CPU y memoria consume cada pod **ahora** |
| `kubectl -n neobanco get hpa` | El autoscaler: CPU actual vs objetivo y cuántas copias hay |

---

## Parada 1: el cluster por dentro
```powershell
kubectl get nodes
kubectl -n neobanco get deploy,pods,svc,hpa
```
Vas a ver **2 pods de transfers** y 1 de cards y de credits. Cada pod tiene un nombre como `transfers-656994898d-zlxmm`: el nombre del Deployment, la versión y un sufijo al azar. Los pods son **descartables**: mueren, se reemplazan y nunca guardan nada importante. Por eso los datos viven en la base, afuera.

## Parada 2: cómo se consume un pedido
En otra terminal, tráfico normal:
```powershell
.\.venv\Scripts\python loadgen\run.py --rps 10 --minutos 10
```
El camino de una transferencia:
1. El cliente (el loadgen) llama a `localhost:8001`. En el banco: app → **ALB** → **Kong** (API gateway: autenticación, límites).
2. El **Service** `transfers` elige **una de las copias sanas** y le pasa el pedido.
3. El pod lee la base (RDS), llama a COELSA/LINK, publica en Kafka (MSK), todo **fuera del cluster**.
4. La telemetría sale por OpenTelemetry hacia Grafana, **con el nombre del pod**.

Míralo en Grafana:
- [Transferencias por segundo, **por pod**](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28instance%29%20%28rate%28transfers_total%5B1m%5D%29%29%22%2C%22range%22%3Atrue%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D): una línea por copia, repartidas parejo.
- [Trazas de transfers con el pod que las atendió](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22tempo%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22tempo%22%2C%22uid%22%3A%22tempo%22%7D%2C%22queryType%22%3A%22traceql%22%2C%22query%22%3A%22%7Bresource.service.name%3D%5C%22transfers-svc%5C%22%20%26%26%20name%3D%5C%22POST%20/transfers%5C%22%7D%20%7C%20select%28resource.k8s.pod.name%29%22%2C%22limit%22%3A20%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D): la columna `k8s.pod.name` dice qué copia atendió cada transferencia.

## Parada 3: cuánto consume (y cuánto cuesta)
```powershell
kubectl top pods -n neobanco
```
Medido en el lab con 10 pedidos por segundo: cada pod usa **~80 MB de memoria** y **30-70 milésimas de CPU** (`70m` = 7 % de un core).

En [k8s/servicios.yaml](../k8s/servicios.yaml) cada pod tiene:
- **`requests`** (100m de CPU, 128 MB): lo que se le **reserva**. Kubernetes ubica los pods en los nodos según esto, y en EKS **pagás los nodos** que hagan falta para cubrir los requests. Es tu número de costo.
- **`limits`** (1 CPU, 384 MB): el techo. Si un pod pasa la memoria, Kubernetes lo mata (`OOMKilled`).

Los requests se **dimensionaron con datos**: en Docker los servicios usaban 80-110 MB, así que se reservaron 128 MB. Si reservás de más, pagás nodos vacíos. Si reservás de menos, los pods se pisan entre sí.

> **Cuenta para el banco (capacity planning):** en la Parada 5, ~40 transferencias por segundo usaron ~300m de CPU en total, o sea **~8m por transferencia/segundo**. Un pico de **1.200 TPS** necesitaría ~10 cores solo para transfers. El servicio real del banco (otro lenguaje, otro código) rinde distinto; lo que se lleva es el **método**: medir pedidos/segundo por pod con una prueba de carga y dividir.

## Parada 4: matar un pod (self-healing)
Con el tráfico de la Parada 2 corriendo, en otra terminal:
```powershell
kubectl -n neobanco get pods -w
```
Y en una tercera, matá **una** de las copias de transfers:
```powershell
kubectl -n neobanco delete (kubectl -n neobanco get pods -l app=transfers -o name | Select-Object -First 1)
```
Kubernetes crea otra en segundos: aparece con otro sufijo en el nombre y un `AGE` de pocos segundos.

Mirá el loadgen: en la prueba de referencia se mató una copia en plena carga y **no hubo ni un error** en 13.900 pedidos. Mientras una copia muere, el Service manda todo a la otra. Por eso transfers tiene `replicas: 2`.

¿Y si matás las dos a la vez (`delete pod -l app=transfers`)? Probalo y mirá el loadgen: unos segundos sin nadie que atienda. En el banco, además, las copias se reparten en **zonas de disponibilidad** distintas para que no caigan juntas.

## Parada 5: autoscaling (HPA)
Cortá el tráfico anterior (Ctrl+C) y largá carga alta:
```powershell
.\.venv\Scripts\python loadgen\run.py --rps 60 --minutos 4
```
En otra terminal:
```powershell
kubectl -n neobanco get hpa transfers -w
```
Corrida de referencia:

| Tiempo | CPU (vs. lo reservado) | Copias |
|---|---|---|
| +30 s | 142 % / 60 % | 2 → **4** |
| +45 s | 122 % / 60 % | **5** |
| +1 min en adelante | ~60 % / 60 % | 5 (estable) |
| Termina la carga | ~10 % | 5 durante **5 minutos**, y después baja a 2 |

¿Por qué tarda 5 minutos en bajar? Para no subir y bajar a cada rato (*flapping*): agregar copias es urgente, sacarlas no.

En el banco el HPA también puede escalar por **métricas de negocio**, por ejemplo el lag de Kafka o los pedidos por segundo (con KEDA), y no solo por CPU.

## Parada 6: una versión rota y el rollback
Simulá un deploy malo de cards (un error de configuración que no lo deja arrancar):
```powershell
kubectl -n neobanco set env deployment/cards SERVICE=cards_v2
kubectl -n neobanco get pods -l app=cards -w
```
El pod nuevo entra en `CrashLoopBackOff` (arranca, falla, Kubernetes espera y reintenta).

Pero **la versión vieja sigue atendiendo**: Kubernetes no la saca hasta que la nueva esté sana (*rolling update* + *readiness probe*). Probalo: [cards sigue respondiendo](http://localhost:8002/docs).

Rollback:
```powershell
kubectl -n neobanco rollout undo deployment/cards
```
Vas a ver un aviso de `kubectl apply`. En el banco el rollback **no se hace a mano**: se revierte el commit en Git y **Argo CD** vuelve a aplicar la versión anterior (*GitOps*). Así Git siempre dice qué está corriendo.

## Parada 7: el incidente de la Fase 3, ahora en Kubernetes
```powershell
.\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_caido
```
Mirá el [dashboard SLO](http://localhost:3030/d/lab-slo) y los [tickets](http://localhost:8020/tickets) como en la Fase 3.

Funciona igual que en la Fase 3: ticket OPS-1 con kill switch, OPS-2 por burn rate, y LINK se re-habilita sola cuando vuelve. Lo nuevo es cómo reacciona **cada copia**. En la corrida de referencia había 5 pods de transfers, porque el HPA venía de escalar en la Parada 5. Rechazos de LINK por pod:

| Pod | Fallas reales (`RED_NO_DISPONIBLE`) | Circuito abierto | Kill switch (`RED_DESHABILITADA`) |
|---|---|---|---|
| …576xn | ~3 | 26 | 74 |
| …7nf8z | ~3 | 28 | 93 |
| …8wmc7 | ~6 | 20 | 77 |
| …nl4p6 | ~3 | 29 | 76 |
| …zlxmm | ~5 | 30 | 84 |

- El **circuit breaker** vive en la memoria de cada pod: **cada copia tuvo que fallar por su cuenta** antes de abrir su circuito. Con 1 pod, a LINK le llegaban ~5 pedidos fallidos; con 5 pods le llegaron ~20.
- El **kill switch** vive en DynamoDB, **compartido**: cortó LINK en las 5 copias a la vez.

Míralo vos: [rechazos de LINK por pod y motivo](http://localhost:3030/explore?schemaVersion=1&orgId=1&panes=%7B%22a%22%3A%7B%22datasource%22%3A%22prometheus%22%2C%22queries%22%3A%5B%7B%22refId%22%3A%22A%22%2C%22datasource%22%3A%7B%22type%22%3A%22prometheus%22%2C%22uid%22%3A%22prometheus%22%7D%2C%22expr%22%3A%22sum%20by%20%28instance%2C%20reject_reason%29%20%28increase%28transfers_total%7Brail%3D%5C%22LINK%5C%22%2Creject_reason%3D~%5C%22RED_NO_DISPONIBLE%7CCIRCUITO_ABIERTO%7CRED_DESHABILITADA%5C%22%7D%5B1m%5D%29%29%22%2C%22range%22%3Atrue%7D%5D%2C%22range%22%3A%7B%22from%22%3A%22now-30m%22%2C%22to%22%3A%22now%22%7D%7D%7D).

---

## Para pensar
1. En la Parada 7, cada copia tuvo su propio circuit breaker. ¿Es un problema con 5 copias? ¿Y con 50? En el banco, **Istio** puede hacer de circuit breaker *afuera* de la app. ¿Qué ganarías? ¿Qué otro estado guardado en memoria se rompería con varias copias?
2. La Parada 3 mide CPU por transferencia. ¿Qué datos le pedirías al equipo de plataforma para estimar el **costo por transferencia** en EKS?
3. Si el HPA escala transfers a 20 copias y cada una abre 10 conexiones a la base, son 200 conexiones. ¿Qué pasa con RDS? (pista: el pool de conexiones era el cuello número 2 del cuestionario).
4. ¿Cuándo preferís escalar por CPU y cuándo por pedidos por segundo o lag de Kafka?

## Mapa al banco (EKS)
| Lab | EKS en el banco |
|---|---|
| kind (1 nodo en Docker) | EKS con *node groups* de EC2 (o Fargate), en varias zonas de disponibilidad |
| `kind load docker-image` | La imagen se sube a **ECR** y el cluster la descarga |
| NodePort + puertos 8001-8003 | **ALB / Ingress** + **Kong** (API gateway) |
| `kubectl apply -f` | **Argo CD** aplica lo que está en Git (GitOps), con **Helm** como plantilla |
| `rollout undo` | `git revert` y Argo CD sincroniza |
| ConfigMap con endpoints | ConfigMap / AWS AppConfig |
| Secrets Manager leído al arrancar | Lo mismo, con permisos por pod (**IRSA**) o External Secrets |
| Red de Docker compartida | VPC y *security groups* |
| metrics-server + `kubectl top` | Lo mismo + **agente de Datadog** como DaemonSet (uno por nodo) |
| HPA por CPU | HPA o **KEDA** (por lag de Kafka, por pedidos) |
| Probes | Lo mismo, y además **Istio** (reintentos, mTLS) |
