## Qué cambia y por qué
<!-- Ticket: LAB-123 (en el banco, el link a Jira) -->

## Riesgo
- [ ] Bajo (docs, tags)  - [ ] Medio (pipeline, permisos de lectura)  - [ ] Alto (red, cifrado, borrado de datos, prod)

## ¿Toca datos personales (CBU, CUIT, montos por cliente)?
- [ ] No  - [ ] Sí → ¿quién lo aprobó y con qué base?

## Plan de vuelta atrás (rollback)
<!-- ¿Cómo se deshace si sale mal? revert del PR + tofu apply / bundle deploy -->

## Evidencia
- [ ] CI en verde (el `tofu plan` está en el resumen del job: revisá que solo cambie lo esperado)
- [ ] Si cambia datos: conteos antes/después
