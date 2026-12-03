# Práctica integral: un incidente de punta a punta

> Un solo recorrido por todo el lab, contado como **un día en el banco**: arranca normal, LINK se cae, el sistema se defiende solo y después vos, desde datos, medís el impacto y respondés el cuestionario.
> Duración: **~3 horas** (se puede cortar entre bloques). Cada bloque remite a las paradas de las guías de cada fase; acá está el orden y lo que tenés que anotar.

**Regla de oro:** no abras [02-respuestas.md](02-respuestas.md) hasta el Bloque 5. Primero respondés vos con tus números.

| Bloque | Qué | Tiempo | Guía |
|---|---|---|---|
| 0 | Levantar el lab limpio | 10 min | — |
| 1 | Fundamentos: capas y una base por servicio | 20 min | [glosario](00-glosario.md), [arquitectura](01-arquitectura.md), notebook Fase 1 |
| 2 | Un día normal: trazas, métricas, logs, eventos | 30 min | [Fase 2](fase2-guia.md) |
| 3 | El incidente: LINK se cae | 30 min | [Fase 3](fase3-guia.md) |
| 4 | El post-incidente con datos: CDC, lake, Athena, Redshift | 45 min | [Fase 4](fase4-guia.md) |
| 5 | El cuestionario, con tus números | 30 min | [02-respuestas.md](02-respuestas.md) (recién al final) |

---

## Bloque 0: arrancar limpio (10 min)
1. Abrí **Docker Desktop** y esperá a que diga *Engine running*.
2. En la terminal de VS Code:
   ```powershell
   .\lab.ps1 down
   .\lab.ps1 up
   ```
3. Listo cuando: termina con `Listo.` y **sin** avisos amarillos de "no responde".
4. Dejá abiertas estas pestañas: [Grafana](http://localhost:3030), [dashboard SLO](http://localhost:3030/d/lab-slo), [tickets](http://localhost:8020/tickets), [conectores CDC](http://localhost:8083/connectors?expand=status).

## Bloque 1: fundamentos (20 min)
1. Releé el diagrama "El lab completo" en [01-arquitectura.md](01-arquitectura.md). Ubicá cada caja en una de las 4 capas.
2. Corré entero [analytics/01_bases_por_servicio.py](../analytics/01_bases_por_servicio.py) (kernel `.venv`).
3. **Anotá:** ¿por qué no podés hacer un JOIN entre transferencias y créditos? ¿Cómo lo resuelve el banco? (pista: Bloque 4).

## Bloque 2: un día normal (30 min)
1. En una **segunda terminal**, tráfico normal durante todo el bloque:
   ```powershell
   .\.venv\Scripts\python loadgen\run.py --rps 10 --minutos 15
   ```
2. Hacé las paradas 2 a 6 de la [Fase 2](fase2-guia.md): Swagger, una traza, métricas, logs y eventos de Kafka.
3. **Anotá (es tu línea de base):**
   - De los ~195 ms de una transferencia, ¿cuánto es espera de la red?
   - % de transferencias acreditadas por red, mirando [el dashboard SLO](http://localhost:3030/d/lab-slo).

## Bloque 3: el incidente (30 min)
1. **Antes de arrancar, escribí tu predicción:** qué se va a ver, en qué orden y cuánto va a tardar cada cosa (breaker, alerta, ticket, kill switch, recuperación).
2. Esperá a que termine el tráfico del Bloque 2 y largá el incidente (dura 9 min; LINK cae en el minuto 1 y vuelve en el 5):
   ```powershell
   .\.venv\Scripts\python loadgen\run.py --minutos 9 --escenario link_caido
   ```
3. Mientras corre, hacé las paradas 1 a 4 de la [Fase 3](fase3-guia.md) y **completá esta línea de tiempo** con la hora real:

   | Evento | Hora | Dónde lo viste |
   |---|---|---|
   | `>>> CAOS` en la terminal | | |
   | Se abre el circuito de LINK | | |
   | Alerta P1 en *Firing* | | |
   | Ticket OPS-1 + LINK cortada | | |
   | Ticket OPS-2 (burn rate) | | |
   | `>>> FIN DEL CAOS` | | |
   | LINK re-habilitada, OPS-1 resuelto | | |

4. **Compará con tu predicción.** ¿Qué tardó más de lo que pensabas? ¿Por qué? (pista: los `for:` de [grafana/alerting.yaml](../grafana/alerting.yaml)).

## Bloque 4: el post-incidente, desde datos (45 min)
1. Paradas 1 y 2 de la [Fase 4](fase4-guia.md): CDC en vivo y el lake en S3.
2. Esperá **30 segundos** después de que termine el loadgen (el ingestor escribe cada 30 s) y corré el pipeline:
   ```powershell
   .\.venv\Scripts\python analytics\lake_pipeline.py
   ```
3. Corré entero [analytics/02_lake_athena_redshift.py](../analytics/02_lake_athena_redshift.py).
4. **Anotá (es tu informe del incidente):**
   - Clientes afectados, transferencias fallidas y plata trabada (celda 6).
   - Minuto a minuto: ¿coincide con tu línea de tiempo del Bloque 3? (celda 7).
   - Cuánto error budget se comió, en el lab y a escala real (celda 9).
   - Activación de prepaga por segmento y mora de créditos (celdas 10 y 11).

## Bloque 5: el cuestionario (30 min)
1. Respondé las 6 secciones con **tus** números, en un archivo propio (por ejemplo `docs/mis-respuestas.md`): Observabilidad, Confiabilidad, Seguridad, Escalabilidad, Despliegue y recuperación, Salud del producto.
2. Recién ahora abrí [02-respuestas.md](02-respuestas.md) y compará. Marcá lo que te faltó.
3. Cierre: decí en voz alta, en 1 minuto, el "Resumen para decirlo en una reunión" **con tus palabras**.

---

## Bloque 6 (otro día): lo mismo, corriendo en Kubernetes
`.\lab.ps1 k8s` y la [guía de la Fase 6](fase6-guia.md) (~1 h 30 min). Los servicios pasan a un cluster: matás pods, el autoscaler suma copias con carga, desplegás una versión rota y hacés rollback. Al final repetís el incidente del Bloque 3 y ves cómo reacciona cada copia.

## Opcionales (si sobra tiempo)
- Parada 5 de la Fase 3: `--escenario link_lento`. ¿Por qué ahora cae el SLI de **latencia** y no el de disponibilidad?
- Parada 5 de la Fase 4: Redshift desde DBeaver.
- Los ejercicios al final del notebook de la Fase 4 y los "Para pensar" de cada guía.

## Si algo falla
| Síntoma | Qué hacer |
|---|---|
| `docker` no se reconoce | Cerrá y abrí la terminal (o VS Code) |
| Aviso "El servicio del puerto X no responde" | `docker compose logs <servicio> --tail 50`; si no se entiende, `.\lab.ps1 down` + `up` |
| Dashboard vacío | Falta tráfico: corré el loadgen |
| La celda 3 del notebook falla con un `assert` | No hubo tráfico desde el `up`: corré el loadgen y el pipeline de nuevo |
| El pipeline no ve el incidente | Esperá 30 s y corrélo de nuevo (el ingestor escribe cada 30 s) |
| Querés repetir el incidente desde cero | `.\lab.ps1 down` + `up` y volvés al Bloque 3 |

**Al terminar:** `.\lab.ps1 down`. Libera la RAM; floci guarda en memoria, así que se borra todo.
