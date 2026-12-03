# Fase 8: el lab como lo armaría un banco (patrones oficiales de aws-samples)

Hasta la Fase 7 el lab tenía todo en **una cuenta, sin cifrado propio, sin auditoría y con permisos de sobra**.
Funciona, pero ningún banco lo aprobaría. Esta fase copia los patrones que AWS publica como referencia para
servicios financieros y los aplica en floci, con el mismo OpenTofu que iría a AWS real.

## De dónde sale cada cosa
| Repo oficial (github.com/aws-samples) | Qué copiamos | Dónde está en el lab | Qué NO emula floci |
|---|---|---|---|
| `baseline-environment-on-aws-for-financial-services-institute` (+ Landing Zone Accelerator) | Organización multi-cuenta, OUs, SCPs, cuenta de log-archive | [`infra/tofu/organizacion.tf`](../infra/tofu/organizacion.tf) | Las SCP se guardan y se heredan, pero no frenan llamadas reales |
| Mismo baseline (controles de seguridad) | Llave KMS propia, bucket cifrado/versionado/privado/solo TLS, CloudTrail con data events | [`infra/tofu/seguridad.tf`](../infra/tofu/seguridad.tf) | El cifrado y el "solo TLS" quedan configurados; el lab sigue usando http |
| Patrón EKS Pod Identity + least privilege | Un rol por servicio con solo lo que usa su código; rol de analista; rol para Databricks | [`infra/tofu/iam.tf`](../infra/tofu/iam.tf) | Los servicios siguen entrando con las claves `test`; los roles se validan con reglas propias en `auditoria.py` (el Access Analyzer de floci es básico: no detecta ni acciones inexistentes) |
| `aws-msk-cdc-data-pipeline-with-debezium` | CDC con Debezium sobre MSK Connect → S3 | Ya estaba (Fase 4): Debezium en `docker-compose.yml` cumple el rol de MSK Connect | MSK Connect como servicio administrado |
| Guías de FinOps de AWS | Presupuesto con alerta por proyección + tags de costo y clasificación | [`infra/tofu/finops.tf`](../infra/tofu/finops.tf) y `default_tags` en `main.tf` | No hay facturación real |

> Regla para leer esto: **el código es el real; lo que cambia es quién lo hace cumplir.** Apuntado a una cuenta AWS
> de verdad, este mismo OpenTofu crearía lo mismo y los controles sí frenarían accesos.

## Las cuentas (y por qué)
```
Root (cuenta de management: solo administra la organización)
├── Security        log-archive      logs de auditoría: nadie de producto los puede tocar
├── Infrastructure                   red, DNS, CI/CD compartidos
├── Workloads
│   ├── Prod                         microservicios de producción  (en el lab: la cuenta por defecto)
│   └── NonProd                      dev / QA
└── Data            data-platform    lake, catálogo, Databricks
```
- **Por qué separar**: si roban la credencial de un microservicio, el "radio de explosión" es su cuenta.
  Los logs de auditoría están en otra, así que el atacante no puede borrar sus huellas.
- **SCP** (*Service Control Policy*): un techo que vale para todas las cuentas de una OU, incluso para su admin.
  Pusimos dos: todo en `us-east-1` (residencia de datos) y prohibido apagar CloudTrail.

## Paso a paso
Todo sale con `.\lab.ps1 up` (OpenTofu aplica los archivos nuevos). Para mirar, configurá la CLI como siempre:
```powershell
$env:AWS_ENDPOINT_URL="http://localhost:4566"; $env:AWS_ACCESS_KEY_ID="test"; $env:AWS_SECRET_ACCESS_KEY="test"; $env:AWS_DEFAULT_REGION="us-east-1"
```

**1. La auditoría completa en un comando** (lo que en el banco mira Security Hub / AWS Config):
```powershell
.\.venv\Scripts\python analytics\auditoria.py
```
Cada línea es un control. Si algo dice `FALLA`, el motivo está al lado.

**2. La organización**
```powershell
aws organizations list-accounts --query "Accounts[].[Name,Id,Email]" --output table
$root = aws organizations list-roots --query "Roots[0].Id" --output text
aws organizations list-organizational-units-for-parent --parent-id $root --query "OrganizationalUnits[].Name"
aws organizations list-policies --filter SERVICE_CONTROL_POLICY --query "Policies[].Name"
```

**3. El lake endurecido**
```powershell
aws s3api get-bucket-encryption --bucket lab-lake
aws s3api get-bucket-policy --bucket lab-lake --query Policy --output text
aws s3api list-object-versions --bucket lab-lake --prefix silver/transfers/ --query "Versions[].[Key,VersionId,IsLatest]" --output table
```
Corré `lake_pipeline.py` dos veces y mirá la última consulta: cada corrida deja una **versión** nueva del archivo.
Si alguien pisa o borra un archivo por error, se recupera.

**4. Auditoría: ¿quién tocó el lake?**
```powershell
aws cloudtrail lookup-events --max-results 10 --query "Events[].[EventTime,EventName,Username]" --output table
aws s3 ls s3://lab-audit-logs/ --recursive | Select-Object -Last 5
```
Los archivos en `lab-audit-logs` son lo que pediría un auditor o el regulador: cada acceso, con quién y cuándo.

**5. Mínimo privilegio**
```powershell
aws iam list-roles --query "Roles[].RoleName"
aws iam get-role-policy --role-name analista-datos --policy-name lectura-silver-athena
```
Fijate en `NuncaBronze`: un **Deny explícito gana siempre**, aunque otra política dé acceso por error.
Bronze tiene los CBU; el analista trabaja con silver, que ya los saca (minimización de datos).

**6. El puente con Databricks**: `databricks-uc` es el rol que asumiría Databricks para leer el lake del banco
sin copiar archivos (*storage credential* de Unity Catalog). Se usa en la Fase 10.

## Preguntas para pensar (las conversaciones de verdad)
1. Un equipo de producto pide "acceso a bronze para debuggear". ¿Qué le respondés, y qué alternativa le das?
2. ¿Por qué el bucket de auditoría está en otra cuenta y no en la del lake?
3. La SCP de región: ¿qué pasa si un equipo quiere usar un servicio que solo existe en otra región? ¿Quién decide la excepción?
4. El presupuesto avisa por **proyección** (`FORECASTED`) y no por gasto real: ¿por qué es mejor para un banco?
