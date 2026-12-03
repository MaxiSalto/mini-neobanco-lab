# Decisiones de arquitectura (ADRs)

Un ADR deja escrita **una** decisión: el contexto, qué se decidió, qué se descartó y qué consecuencias trae.
En un banco sirven para que dentro de dos años alguien entienda *por qué* las cosas son como son, y para auditoría.
Un ADR no se borra: si la decisión cambia, se escribe uno nuevo que lo reemplaza.

| # | Decisión | Estado |
|---|---|---|
| [0001](0001-multi-cuenta.md) | Organización multi-cuenta con SCPs | Aceptada |
| [0002](0002-cdc-debezium.md) | CDC con Debezium (MSK Connect) en vez de DMS | Aceptada |
| [0003](0003-cifrado-kms.md) | Cifrado con una llave KMS propia | Aceptada |
| [0004](0004-minimizacion-pii.md) | Los CBU no pasan de bronze | Aceptada |
| [0005](0005-databricks-consumo.md) | Databricks como capa de consumo analítico | Aceptada |
| [0006](0006-catalogo-por-entorno.md) | Un catálogo de Unity Catalog por entorno | Propuesta (se confirma en Fase 10) |

Plantilla: copiá cualquiera y cambiá el número.
