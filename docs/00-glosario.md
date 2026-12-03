# Glosario: arquitectura bancaria cloud en capas y el lab, en criollo

Cada término tiene **qué es**, una **analogía** si ayuda y **por qué te importa a vos (datos)**.

## Capa 1: IaaS (infraestructura)

| Término | Qué es | Por qué te importa |
|---|---|---|
| **AWS** | El proveedor de nube: alquilás servidores, bases y redes por uso. | Todo lo que hoy está "en el datacenter" pasa a ser un servicio con API. |
| **Región / AZ** | Región = ubicación geográfica (us-east-1, sa-east-1). AZ (*Availability Zone*) = datacenter independiente dentro de la región. | Si una AZ cae, el servicio sigue en otra. Define latencias y la residencia del dato (regulación). |
| **VPC, subnets, SG, NAT** | Tu red privada en AWS. Subnets = segmentos. *Security Group* = firewall por recurso. NAT = salida a internet sin exponerte. | Las bases quedan en subnets privadas: para analizar no te conectás "directo"; el dato te llega por pipelines. |
| **IAM / roles** | Quién puede hacer qué sobre qué recurso. Los servicios usan *roles*, no usuarios con contraseña. | Tu acceso a datos va a ser por rol, con **mínimo privilegio**. Auditable. |
| **OIDC con GitLab** | GitLab CI obtiene credenciales temporales de AWS sin guardar claves. | Seguridad: ninguna clave "eterna" puede filtrarse. |
| **KMS** | Servicio de llaves de cifrado. | Datos cifrados en reposo; quién puede descifrar es un permiso más. |
| **Secrets Manager / Vault** | Caja fuerte de credenciales. El servicio pide la contraseña al arrancar. | En el lab: `lab/<servicio>/db`. Si se compromete una credencial, se **rota** sin tocar código. |
| **ECR / CodeArtifact** | Registros de imágenes Docker y de librerías (Maven, npm). | — |
| **IaC (OpenTofu + Terramate)** | *Infrastructure as Code*: la infraestructura se describe en archivos y una herramienta la crea. OpenTofu es el fork libre de Terraform; Terramate orquesta muchos "stacks". | En el lab: `infra/tofu/main.tf`. Todo cambio de infraestructura queda versionado y revisado. |
| **FinOps / tagging** | Gestión del costo cloud. Cada recurso lleva tags (`service`, `env`, `owner`) para saber cuánto cuesta cada producto. | El costo por transacción es una **métrica de negocio** que vas a poder calcular. |
| **Snapshots / backups** | Copias de las bases en un momento dado. | Ligado a RPO (cuánto dato podés perder). |

## Capa 2: PaaS (plataforma)

| Término | Qué es | Analogía / por qué te importa |
|---|---|---|
| **Contenedor / Docker** | Empaqueta una app con todo lo que necesita y corre igual en cualquier lado. | Un "tupper" con la app adentro. |
| **Kubernetes (EKS)** | Orquestador de contenedores: decide dónde corren, los reinicia si mueren y los escala. EKS = Kubernetes administrado por AWS. | Hace gran parte de la "autonomía": reinicia lo que falla sin que nadie intervenga. |
| **Pod / Deployment / Node** | Pod = una o más instancias de contenedor. Deployment = "quiero 3 pods de transfers v1.4". Node = máquina donde corren. | La métrica `version` en tus datos sale del Deployment. |
| **Liveness / readiness probe** | Kubernetes pregunta "¿estás vivo?" (si no, reinicia) y "¿estás listo?" (si no, no te manda tráfico). | Explica por qué un servicio "se reinició solo". |
| **HPA** | *Horizontal Pod Autoscaler*: agrega pods cuando sube la carga. | Responde "¿qué pasa con 10x tráfico?". |
| **Helm** | Plantillas parametrizadas para desplegar en Kubernetes. | — |
| **Argo CD / GitOps** | El estado deseado vive en Git; Argo CD hace que el cluster coincida. Rollback = revertir un commit. | Cada deploy queda registrado: podés cruzar **deploys vs. incidentes**. |
| **Kong (API Gateway / Ingress)** | Puerta de entrada de las APIs: autenticación, rate limiting, ruteo. | Primeras métricas de tráfico por API y por cliente. |
| **Istio (Service Mesh)** | Capa de red entre servicios: cifrado mTLS, retries, timeouts, circuit breaking, *traffic management* (canary). | Parte de la remediación ocurre acá, en milisegundos. |
| **Kafka (MSK)** | Log de eventos distribuido: los servicios publican lo que pasó (`TransferenciaAcreditada`) y otros lo consumen. | **Tu fuente principal de datos** en el mundo de microservicios. |
| **OpenTelemetry (OTel)** | Estándar abierto para emitir **trazas, métricas y logs**. SDK en la app + protocolo OTLP + Collector. **No guarda nada**: transporta. | Instrumentás una vez y mandás a Datadog, Grafana o Elastic sin cambiar código. |
| **OTel Collector** | Pipeline que recibe telemetría, la procesa (filtra, muestrea, enriquece) y la exporta. | Donde se decide qué se guarda y cuánto cuesta. |
| **Elastic / ECS** | Backend de búsqueda y logs. ECS acá = *Elastic Common Schema* (formato estándar de logs), no el ECS de AWS. | Confirmar si convive con Datadog. |
| **Cluster de workloads vs. de observabilidad** | Separan dónde corren los servicios de dónde corre el monitoreo. | Si se cae el cluster de negocio, el monitoreo sigue viendo. |

## Capa 3: aplicación (microservicios)

| Término | Qué es | Por qué te importa |
|---|---|---|
| **Microservicio** | Servicio chico, dueño de **un dominio** (Transferencias), que se despliega solo. | Un servicio = un producto/capacidad = una unidad de análisis. |
| **Dominio propio (DDD)** | Cada servicio modela su parte del negocio con su lenguaje. | Los mismos conceptos ("cliente") pueden significar distinto en cada dominio. |
| **Persistencia propia (*database per service*)** | Cada servicio tiene su base y nadie más la toca. | **No hay JOIN entre servicios.** Lo viste en el notebook 01. |
| **API First / OpenAPI** | Primero se diseña el contrato de la API (OpenAPI v3), después se programa. | El equivalente para eventos es el **contrato de datos** (schema). |
| **Idempotencia** | Ejecutar la misma operación 2 veces da el mismo resultado (no duplica). | Clave en transferencias: los reintentos no deben duplicar. En el lab: `idempotency_key`. |
| **Cache (Redis)** | Memoria rápida para no ir a la base cada vez. | Fuente de inconsistencias temporales a tener en cuenta en las métricas. |
| **Keycloak / SpiceDB** | Keycloak = autenticación (quién sos, login, tokens). SpiceDB = autorización fina (qué podés hacer sobre qué recurso). | Datos de seguridad y de acceso. |
| **Circuit breaker** | Si una dependencia falla mucho, se "abre el circuito": se deja de llamarla un rato y se responde rápido con un error controlado. | Evita que un COELSA lento tumbe todo el banco. |
| **Kill switch / feature flag** | Interruptor para apagar una funcionalidad sin desplegar. | La acción "cortar el servicio" de la remediación autónoma. |
| **Stack Kotlin / Quarkus / Java 21** | Lenguaje y framework del banco. | En el lab usamos Python: los conceptos son los mismos. |

## Capa 4: experiencia

| Término | Qué es |
|---|---|
| **BFF / BFM** | *Backend for Frontend / for Mobile*: un backend a medida de cada canal (web, app) que junta varios microservicios. |
| **Microfrontends (Module Federation)** | La web se arma con piezas de distintos equipos, cada una desplegable sola. |
| **Design System** | Componentes de UI estándar. |

## Observabilidad y confiabilidad (lo que vas a medir)

| Término | Qué es | Ejemplo en el lab |
|---|---|---|
| **Métrica** | Número agregado en el tiempo. | `transfers_total{rail="COELSA",status="RECHAZADA"}` |
| **Log** | Evento de texto o JSON con contexto. | "transferencia X rechazada: CBU_INEXISTENTE" |
| **Traza / span** | El recorrido de **una** request por todos los servicios. Cada tramo es un *span*. | transfers → COELSA → base → Kafka, con cuánto tardó cada tramo. |
| **trace_id** | ID que une logs, spans y eventos de una misma operación. | **Tu puente entre observabilidad y negocio** (Fase 4). |
| **SLI** | *Service Level Indicator*: lo que medís. | % de transferencias acreditadas en < 10 s. |
| **SLO** | *Objective*: la meta interna. | 99,9 % en 30 días. |
| **SLA** | *Agreement*: el compromiso contractual (con penalidad). | Lo que exige COELSA o el BCRA. |
| **Error budget** | Lo que te "podés permitir" fallar: 100 % − SLO. | 99,9 % → 0,1 % ≈ 43 min/mes. Si se agota, se frenan los deploys. |
| **Burn rate** | Qué tan rápido gastás el error budget. | Alerta si en 1 h gastaste el 2 % del mes. |
| **p50 / p95 / p99** | Percentiles de latencia. p99 = el 1 % más lento. | Lo viste en el notebook: p99 de LINK ≈ 15 s. |
| **Cardinalidad** | Cantidad de combinaciones únicas de etiquetas de una métrica. | Poner `customer_id` como tag en Datadog = millones de series = factura enorme. Eso va a logs, trazas o lake, no a métricas. |
| **MTTD / MTTR** | Tiempo medio hasta **detectar** / hasta **recuperar**. | KPIs de cada incidente. |
| **RTO / RPO** | RTO = cuánto podés estar caído. RPO = cuánto dato podés perder. | Definidos por el negocio y el regulador. |
| **Rollback vs. roll forward** | Volver a la versión anterior vs. corregir con una versión nueva hacia adelante. | — |
| **Canary / blue-green** | Desplegar a un % chico del tráfico primero / tener dos ambientes y cambiar de uno al otro. | Comparás métricas canary vs. estable. |
| **Postmortem** | Análisis sin culpables de un incidente: qué pasó, impacto, acciones. | Vos aportás el **impacto en clientes y montos**. |

## Gobierno y seguridad en la nube (Fase 8)

| Término | Qué es |
|---|---|
| **Landing zone** | La base multi-cuenta de una empresa en AWS: cuentas, OUs, guardrails, logs y red, armada antes que cualquier aplicación. |
| **OU (*Organizational Unit*)** | Carpeta de cuentas dentro de AWS Organizations (Security, Workloads/Prod, Data...). Las reglas se aplican por OU. |
| **SCP (*Service Control Policy*)** | Techo de permisos para todas las cuentas de una OU, incluso su admin. Ej.: "nada fuera de us-east-1". |
| **KMS / CMK** | Servicio de llaves de cifrado. Una CMK (*customer managed key*) es una llave propia del banco: decide quién descifra, la rota y la puede revocar. |
| **CloudTrail** | Registro de cada llamada a AWS: quién, qué, cuándo, desde dónde. Los *data events* agregan lecturas/escrituras de archivos en S3. |
| **Mínimo privilegio** | Cada identidad tiene solo los permisos que usa. Un Deny explícito gana siempre sobre cualquier Allow. |
| **EKS Pod Identity** | Forma en que un pod de Kubernetes asume un rol IAM sin guardar claves. |
| **Storage credential** | En Unity Catalog, el rol IAM que Databricks asume para leer el S3 del banco sin copiar datos. |
| **ADR** | *Architecture Decision Record*: una página corta que deja escrita una decisión (contexto, decisión, alternativas, consecuencias). |

## Datos en el mundo cloud

| Término | Qué es |
|---|---|
| **Evento de negocio** | Mensaje que un servicio publica cuando pasa algo relevante (`TransferenciaAcreditada`). Diseñado para ser consumido. |
| **CDC (*Change Data Capture*)** | En lugar de un `SELECT *` nocturno, una herramienta (Debezium, AWS DMS) lee el **log de transacciones** de la base (en Postgres, el WAL) y publica cada INSERT, UPDATE o DELETE como evento en Kafka, casi en tiempo real. No carga la base productiva y captura también updates y deletes. **Eventos de negocio** = lo que el servicio *decide* contar. **CDC** = *todo* cambio de la tabla, tal cual. |
| **Snapshot + streaming** | Al arrancar, el CDC copia todo lo que ya existe (*snapshot*, `op = r`) y después sigue con cada cambio nuevo. Así no se pierde el histórico. |
| **Replication slot** | El "marcador" que deja Debezium en Postgres: hasta dónde leyó el WAL. Si el CDC se cae, Postgres guarda el WAL pendiente (ojo: puede llenar el disco). |
| **Kafka Connect** | Plataforma para mover datos desde/hacia Kafka con conectores configurables (Debezium es uno). En AWS: MSK Connect. |
| **Full refresh vs. MERGE** | Recalcular una tabla entera en cada corrida vs. aplicar solo los cambios (incremental). El lab hace full refresh; a 10M/día se necesita MERGE (Delta en Databricks). |
| **Data lake (S3)** | Archivos (parquet) en almacenamiento barato. Capas típicas: *bronze* (crudo), *silver* (limpio), *gold* (métricas de negocio). |
| **Athena** | SQL *serverless* sobre archivos en S3. Pagás por dato escaneado. Ideal para exploración. |
| **Redshift** | Data warehouse columnar de AWS (base para analítica). Rápido para BI recurrente. |
| **Databricks** | Plataforma lakehouse (Spark + Delta) que usa hoy el banco. Lee el mismo S3. |
| **Glue Data Catalog** | El "diccionario" que dice qué tablas hay en S3 y con qué schema. Athena y Redshift lo usan. |
| **Delta Lake** | Formato de tabla de Databricks: parquet + un log de transacciones. Da escrituras atómicas, `MERGE`, historial y *time travel*. |
| **Unity Catalog** | El catálogo y gobierno de Databricks: `catalogo.schema.tabla`, permisos (`GRANT`) y linaje en un solo lugar. Cumple el rol de Glue + Lake Formation. |
| **Volume** | Carpeta de archivos gobernada por Unity Catalog (`/Volumes/cat/schema/vol/`). Ahí caen los archivos crudos antes de ser tablas. |
| **Auto Loader** | Lector de Databricks que detecta archivos nuevos en una carpeta y procesa solo esos (recuerda cuáles ya leyó). |
| **Lakeflow Declarative Pipelines** | (ex Delta Live Tables) Declarás qué tablas querés y de dónde salen; Databricks ordena, reintenta y hace lo incremental. |
| **AUTO CDC** | (ex `APPLY CHANGES`) Aplica un flujo de cambios CDC sobre una tabla: inserta, actualiza o borra por clave, en orden. SCD tipo 1 = último estado; tipo 2 = historial con vigencias. |
| **Expectations** | Reglas de calidad dentro del pipeline (`amount > 0`): avisan, descartan la fila o frenan el pipeline. |
| **Materialized view** | Resultado de una consulta guardado como tabla, que el pipeline refresca (incremental cuando puede). Lo usamos para gold. |
| **Asset Bundle** | Todo lo de Databricks (pipelines, jobs, schemas) definido en YAML dentro del repo y desplegado con `databricks bundle deploy`. El "OpenTofu" de Databricks. |
| **Serverless** | Cómputo que Databricks prende y apaga por vos: no administrás clusters. Free Edition es solo serverless. |
| **Genie** | Espacio de Databricks para preguntar en lenguaje natural sobre tablas elegidas; genera el SQL (que hay que revisar). |
| **Contrato de datos** | Acuerdo versionado entre productor y consumidor del evento: campos, tipos, semántica, SLA de frescura. |

## Pagos en Argentina (contexto de negocio)

| Término | Qué es |
|---|---|
| **COELSA** | Cámara compensadora electrónica. Por ahí pasan las transferencias inmediatas entre bancos. |
| **Red LINK** | Red interbancaria (cajeros, home banking, transferencias). |
| **CBU / CVU / alias** | Identificadores de cuenta bancaria / virtual (billeteras) / alias legible. |
| **Transferencias 3.0** | Esquema del BCRA de pagos interoperables (QR, pagos con transferencia). |
