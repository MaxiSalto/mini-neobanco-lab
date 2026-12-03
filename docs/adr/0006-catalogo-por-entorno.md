# 0006. Un catálogo de Unity Catalog por entorno

**Estado:** Propuesta · **Fase:** 10 · **Código:** `databricks/databricks.yml`

## Contexto
El mismo pipeline tiene que correr en dev (para probar cambios) y en prod (lo que mira negocio), sin pisarse.

## Decisión
`neobanco_dev` y `neobanco_prod`, cada uno con schemas `bronze`, `silver` y `gold`. El código usa `${catalog}` y no
cambia entre entornos; los permisos se dan por catálogo (analistas: solo `SELECT` en `neobanco_prod.gold`).

## Alternativas descartadas
- **Prefijo en el schema** (`dev_silver`): funciona en una sola cuenta, pero mezcla permisos y es fácil equivocarse.
- **Un workspace por entorno**: lo más aislado (lo usual en el banco), pero Free Edition tiene un solo workspace.

## Consecuencias
- Si Free Edition no permite crear catálogos, se usa la alternativa de prefijo y este ADR pasa a "Reemplazado".
