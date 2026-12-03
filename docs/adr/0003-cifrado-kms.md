# 0003. Cifrado con una llave KMS propia (CMK)

**Estado:** Aceptada · **Fase:** 8 · **Código:** `infra/tofu/seguridad.tf`

## Contexto
El lake y las bases guardan montos y datos de clientes. Cifrar con la llave por defecto de AWS protege el disco, pero
no permite decidir *quién* puede descifrar.

## Decisión
Una CMK (`alias/lab-datos`) con rotación anual para S3 (SSE-KMS con bucket key), RDS y Secrets Manager. Descifrar
requiere permiso explícito `kms:Decrypt` sobre esa llave.

## Alternativas descartadas
- **SSE-S3 / llave administrada por AWS**: sin control de acceso por llave ni posibilidad de revocar.
- **CloudHSM**: control total del hardware, para firmar mensajes con la red de pagos; excesivo para datos analíticos.

## Consecuencias
- (+) Dos llaves (IAM + KMS) para leer un dato; revocar la llave deja ilegibles los datos.
- (−) Costo por llamada a KMS (mitigado con bucket key); un error en la key policy puede dejar datos inaccesibles.
