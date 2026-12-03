"""Microservicio de Tarjeta prepaga para empresas: autoriza consumos contra el saldo de la tarjeta."""
from fastapi import FastAPI, HTTPException
from opentelemetry import metrics, trace
from pydantic import BaseModel, Field

from common import db_pool, kafka_producer, log, publicar

TOPIC = "cards.events"
app = FastAPI(title="cards-svc")
pool = db_pool("cards")
producer = kafka_producer(TOPIC)
m_consumos = metrics.get_meter("cards").create_counter("card_consumptions", description="Consumos por resultado")


class Consumo(BaseModel):
    amount: float = Field(gt=0)
    merchant_category: str


@app.get("/cards")
def listar_tarjetas(limit: int = 500):
    """Tarjetas activas (lo usa el generador de tráfico para elegir con qué tarjetas comprar)."""
    with pool.connection() as c:
        return [r[0] for r in c.execute("SELECT card_id FROM cards WHERE status = 'ACTIVA' LIMIT %s", (limit,))]


@app.post("/cards/{card_id}/consumos")
def consumir(card_id: str, x: Consumo):
    trace.get_current_span().set_attribute("card.id", card_id)
    with pool.connection() as c:
        tarjeta = c.execute("SELECT company_id, status FROM cards WHERE card_id = %s", (card_id,)).fetchone()
        if not tarjeta:
            raise HTTPException(404, "tarjeta inexistente")
        empresa, estado = tarjeta
        saldo = c.execute("SELECT coalesce(sum(CASE type WHEN 'CARGA' THEN amount ELSE -amount END), 0) "
                          "FROM card_movements WHERE card_id = %s", (card_id,)).fetchone()[0]
        motivo = (f"TARJETA_{estado}" if estado != "ACTIVA"
                  else "SALDO_INSUFICIENTE" if saldo < x.amount else None)
        if not motivo:
            c.execute("INSERT INTO card_movements (card_id, type, amount, merchant_category, created_at) "
                      "VALUES (%s, 'CONSUMO', %s, %s, now())", (card_id, x.amount, x.merchant_category))

    resultado = "RECHAZADO" if motivo else "APROBADO"
    m_consumos.add(1, {"result": resultado, "reject_reason": motivo or "NINGUNO", "merchant_category": x.merchant_category})
    publicar(producer, TOPIC, f"Consumo{resultado.capitalize()}", card_id, card_id=card_id, company_id=empresa,
             amount=x.amount, merchant_category=x.merchant_category, result=resultado, reject_reason=motivo)
    log.info("consumo %s en %s por %.2f (%s)", resultado, card_id, x.amount, motivo or "ok")
    return {"card_id": card_id, "result": resultado, "reject_reason": motivo,
            "saldo_restante": float(saldo) - (0 if motivo else x.amount)}


@app.get("/health")
def health():
    return {"status": "ok"}
