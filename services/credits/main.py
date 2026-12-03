"""Microservicio de Créditos: evalúa una solicitud con un score de buró simulado y la aprueba o rechaza."""
import hashlib
import random
import time
import uuid

from fastapi import FastAPI
from opentelemetry import metrics, trace
from pydantic import BaseModel, Field

from common import db_pool, kafka_producer, log, publicar

TOPIC = "credits.events"
app = FastAPI(title="credits-svc")
pool = db_pool("credits")
producer = kafka_producer(TOPIC)
tracer = trace.get_tracer("credits")
m_solicitudes = metrics.get_meter("credits").create_counter("credit_applications", description="Solicitudes por resultado")


class Solicitud(BaseModel):
    customer_id: str
    amount: float = Field(gt=0)
    term_months: int = Field(ge=6, le=36)


def consultar_buro(customer_id: str) -> int:
    # Span MANUAL: la auto-instrumentación no sabe que esto es "el buró"; se lo decimos nosotros.
    with tracer.start_as_current_span("consulta_buro") as span:
        time.sleep(random.uniform(0.05, 0.15))
        score = 300 + int(hashlib.sha256(customer_id.encode()).hexdigest(), 16) % 601  # mismo cliente, mismo score
        span.set_attribute("credit.score", score)
        return score


@app.post("/credits/applications")
def solicitar(s: Solicitud):
    score = consultar_buro(s.customer_id)
    aprobada = score >= 550 and s.amount <= score * 8000
    status = "APROBADA" if aprobada else "RECHAZADA"
    app_id = f"S{uuid.uuid4().hex[:10].upper()}"
    with pool.connection() as c:
        c.execute("INSERT INTO credit_applications (application_id, customer_id, amount_requested, term_months, "
                  "score, status, created_at, decided_at) VALUES (%s, %s, %s, %s, %s, %s, now(), now())",
                  (app_id, s.customer_id, s.amount, s.term_months, score, status))
    banda = "<550" if score < 550 else "550-699" if score < 700 else "700+"
    trace.get_current_span().set_attributes({"credit.status": status, "customer.id": s.customer_id})
    m_solicitudes.add(1, {"status": status, "score_band": banda})
    publicar(producer, TOPIC, f"SolicitudCredito{status.capitalize()}", app_id, application_id=app_id,
             customer_id=s.customer_id, amount=s.amount, term_months=s.term_months, score=score, status=status)
    log.info("solicitud %s %s (score %s)", app_id, status, score)
    return {"application_id": app_id, "status": status, "score": score}


@app.get("/health")
def health():
    return {"status": "ok"}
