# 0001. Organización multi-cuenta con SCPs

**Estado:** Aceptada · **Fase:** 8 · **Código:** `infra/tofu/organizacion.tf`

## Contexto
Todo vivía en una sola cuenta AWS. Una credencial filtrada o un error de un equipo podía afectar a todos los productos y,
peor, borrar los logs que permiten investigarlo.

## Decisión
AWS Organizations con OUs `Security`, `Infrastructure`, `Workloads/{Prod,NonProd}` y `Data`, siguiendo el baseline
para servicios financieros de aws-samples. Logs de auditoría en una cuenta `log-archive` aparte. Dos SCPs en Workloads
y Data: solo `us-east-1` y prohibido tocar CloudTrail.

## Alternativas descartadas
- **Una cuenta con IAM muy estricto**: un solo error de IAM expone todo; no hay límite duro.
- **Una cuenta por microservicio**: aislamiento máximo, pero demasiado costo operativo para el tamaño actual.

## Consecuencias
- (+) "Radio de explosión" acotado; auditoría que producto no puede tocar; requisito típico del regulador.
- (−) Acceso entre cuentas requiere roles y trust policies (más IAM que mantener).
- En el lab los servicios siguen en la cuenta por defecto; floci guarda las SCP pero no las hace cumplir.
