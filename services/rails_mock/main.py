"""Simula las redes interbancarias COELSA y Red LINK.

En la realidad son sistemas EXTERNOS que el banco no controla. Acá se les puede inyectar caos:
  PUT /admin/caos/LINK  {"latencia_ms": 2000}     -> LINK lento
  PUT /admin/caos/COELSA {"caida": true}          -> COELSA caído (responde 503)
  PUT /admin/caos/LINK  {"error_rate": 0.3}       -> 30% de errores internos (500)
"""
import random
import time

from fastapi import FastAPI, HTTPException

app = FastAPI(title="rails-mock (COELSA / LINK)")
NORMAL = {"latencia_ms": 0, "error_rate": 0.0, "caida": False}
CAOS = {"COELSA": dict(NORMAL), "LINK": dict(NORMAL)}
BASE_MS = {"COELSA": 250, "LINK": 400}  # LINK es algo más lento "de fábrica"
MOTIVOS = ["CBU_INEXISTENTE", "CUENTA_DESTINO_CERRADA", "SOSPECHA_FRAUDE"]


def red_valida(red: str) -> str:
    if red.upper() not in CAOS:
        raise HTTPException(404, f"red desconocida: {red}")
    return red.upper()


@app.post("/{red}/transfers")
def transferir(red: str, body: dict):
    red = red_valida(red)
    caos = CAOS[red]
    if caos["caida"]:
        raise HTTPException(503, f"{red} no disponible")
    time.sleep((random.lognormvariate(0, 0.4) * BASE_MS[red] + caos["latencia_ms"]) / 1000)
    if random.random() < caos["error_rate"]:
        raise HTTPException(500, f"error interno de {red}")
    if random.random() < 0.025:  # rechazo de NEGOCIO: la red respondió bien, pero dijo que no
        return {"status": "RECHAZADA", "reject_reason": random.choice(MOTIVOS)}
    return {"status": "ACREDITADA"}


@app.get("/{red}/health")
def salud_red(red: str):
    """Chequeo de salud de la red (lo usa el remediador para saber cuándo volver a habilitarla)."""
    red = red_valida(red)
    if CAOS[red]["caida"]:
        raise HTTPException(503, f"{red} no disponible")
    time.sleep(CAOS[red]["latencia_ms"] / 1000)
    return {"red": red, "status": "ok"}


@app.get("/admin/caos")
def ver_caos():
    return CAOS


@app.put("/admin/caos/{red}")
def poner_caos(red: str, cambios: dict):
    red = red_valida(red)
    CAOS[red].update({k: v for k, v in cambios.items() if k in NORMAL})
    return CAOS


@app.delete("/admin/caos")
def normalizar():
    for red in CAOS:
        CAOS[red] = dict(NORMAL)
    return CAOS


@app.get("/health")
def health():
    return {"status": "ok"}
