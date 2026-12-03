"""Microservicio de Transferencias: recibe la orden, la envía por COELSA o LINK, guarda y publica el resultado."""
import os
import time
import uuid
from typing import Literal

import boto3
import httpx
from fastapi import FastAPI, HTTPException
from opentelemetry import metrics, trace
from opentelemetry.metrics import Observation
from pydantic import BaseModel, Field

from common import AWS, db_pool, kafka_producer, log, publicar

TOPIC = "transfers.events"
LIMITE_POR_OPERACION = 5_000_000

app = FastAPI(title="transfers-svc")
pool = db_pool("transfers")
producer = kafka_producer(TOPIC)
rails = httpx.Client(base_url=os.environ["RAILS_URL"], timeout=3.0)  # nunca esperar a una red externa para siempre

meter = metrics.get_meter("transfers")
m_transfers = meter.create_counter("transfers", description="Transferencias por red y resultado")
m_monto = meter.create_histogram("transfer_amount_ars", description="Monto de cada transferencia")
REDES = ("COELSA", "LINK")


class CircuitBreaker:
    """Si la red falla N veces seguidas, dejamos de llamarla un rato (no hacemos esperar a nadie 3 s para nada).

    Abierto = rechazamos al instante. Pasado el enfriamiento dejamos pasar pedidos de prueba:
    si uno falla se vuelve a abrir enseguida (las fallas siguen >= umbral); si uno sale bien, se cierra.
    """
    def __init__(self, umbral=5, enfriamiento_s=20):
        self.umbral, self.enfriamiento_s = umbral, enfriamiento_s
        self.fallas_seguidas, self.abierto_hasta = 0, 0.0

    def abierto(self) -> bool:
        return time.time() < self.abierto_hasta

    def registrar(self, ok: bool) -> None:
        # shortcut: contadores sin lock (carreras benignas con hilos); con varias réplicas cada una tiene su breaker.
        if ok:
            self.fallas_seguidas = 0
            return
        self.fallas_seguidas += 1
        if self.fallas_seguidas >= self.umbral:
            self.abierto_hasta = time.time() + self.enfriamiento_s


breakers = {red: CircuitBreaker() for red in REDES}

# Kill switch: lo apaga el remediador (o un humano) en DynamoDB. Se lee con caché de 5 s para no consultar en cada pedido.
flags = boto3.resource("dynamodb", **AWS).Table("lab-flags")
_cache_flags: dict[str, tuple[float, bool]] = {}


def red_habilitada(red: str) -> bool:
    vence, valor = _cache_flags.get(red, (0.0, True))
    if time.time() > vence:
        try:
            item = flags.get_item(Key={"flag": f"rail.{red}"}).get("Item")
            valor = item is None or bool(item["enabled"])  # sin flag = habilitada
        except Exception:
            log.exception("no pude leer el kill switch de %s: mantengo el último valor", red)
        _cache_flags[red] = (time.time() + 5, valor)
    return valor


# Estado de las protecciones como métricas (para el dashboard): 1 = abierto / habilitada.
meter.create_observable_gauge("rail_circuit_open", callbacks=[
    lambda _: [Observation(int(breakers[r].abierto()), {"rail": r}) for r in REDES]])
meter.create_observable_gauge("rail_enabled", callbacks=[
    lambda _: [Observation(int(red_habilitada(r)), {"rail": r}) for r in REDES]])


class Orden(BaseModel):
    idempotency_key: str
    customer_id: str
    origin_cbu: str
    dest_cbu: str
    amount: float = Field(gt=0)
    rail: Literal["COELSA", "LINK"] = "COELSA"


def enviar_a_la_red(o: Orden, tid: uuid.UUID) -> tuple[str, str | None, int]:
    """Devuelve (status, motivo, http_status). Separa rechazos de NEGOCIO (200) de fallas TÉCNICAS (5xx)."""
    if o.amount > LIMITE_POR_OPERACION:
        return "RECHAZADA", "LIMITE_POR_OPERACION", 200
    if not red_habilitada(o.rail):  # kill switch: alguien (el remediador) cortó esta red
        return "RECHAZADA", "RED_DESHABILITADA", 503
    breaker = breakers[o.rail]
    if breaker.abierto():  # circuit breaker: la red viene fallando, ni la llamamos
        return "RECHAZADA", "CIRCUITO_ABIERTO", 503
    try:
        r = rails.post(f"/{o.rail.lower()}/transfers", json={"transfer_id": str(tid), "amount": o.amount})
        r.raise_for_status()
        body = r.json()
        breaker.registrar(ok=True)
        return body["status"], body.get("reject_reason"), 200
    except httpx.TimeoutException:
        breaker.registrar(ok=False)
        # No sabemos si la red la acreditó: queda ENVIADA y se concilia después. Nunca reintentar a ciegas.
        return "ENVIADA", "TIMEOUT_RED", 504
    except httpx.HTTPError:
        breaker.registrar(ok=False)
        return "RECHAZADA", "RED_NO_DISPONIBLE", 503


@app.post("/transfers")
def crear_transferencia(o: Orden):
    span = trace.get_current_span()
    span.set_attributes({"transfer.rail": o.rail, "customer.id": o.customer_id})
    tid = uuid.uuid4()
    with pool.connection() as c:
        insertada = c.execute(
            "INSERT INTO transfers (transfer_id, idempotency_key, customer_id, origin_cbu, dest_cbu, amount, rail, status) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, 'INICIADA') ON CONFLICT (idempotency_key) DO NOTHING RETURNING transfer_id",
            (tid, o.idempotency_key, o.customer_id, o.origin_cbu, o.dest_cbu, o.amount, o.rail)).fetchone()
        if not insertada:  # idempotencia: el cliente reintentó, devolvemos lo que ya pasó sin transferir de nuevo
            previa = c.execute("SELECT transfer_id, status, reject_reason FROM transfers WHERE idempotency_key = %s",
                               (o.idempotency_key,)).fetchone()
            span.set_attribute("transfer.idempotent_replay", True)
            return {"transfer_id": previa[0], "status": previa[1], "reject_reason": previa[2], "replay": True}

        status, motivo, http_status = enviar_a_la_red(o, tid)
        c.execute("UPDATE transfers SET status = %s, reject_reason = %s, "
                  "credited_at = CASE WHEN %s = 'ACREDITADA' THEN now() END WHERE transfer_id = %s",
                  (status, motivo, status, tid))

    span.set_attributes({"transfer.status": status, "transfer.reject_reason": motivo or ""})
    m_transfers.add(1, {"rail": o.rail, "status": status, "reject_reason": motivo or "NINGUNO"})
    m_monto.record(o.amount, {"rail": o.rail})
    publicar(producer, TOPIC, {"ACREDITADA": "TransferenciaAcreditada", "RECHAZADA": "TransferenciaRechazada",
                               "ENVIADA": "TransferenciaPendiente"}[status], str(tid),
             transfer_id=tid, customer_id=o.customer_id, amount=o.amount, rail=o.rail,
             status=status, reject_reason=motivo)
    log.info("transferencia %s %s por %s (%s)", tid, status, o.rail, motivo or "ok")

    if http_status != 200:
        raise HTTPException(http_status, {"transfer_id": str(tid), "status": status, "reject_reason": motivo})
    return {"transfer_id": tid, "status": status, "reject_reason": motivo}


@app.get("/health")
def health():
    return {"status": "ok"}
