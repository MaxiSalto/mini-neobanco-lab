"""Generador de tráfico: clientes simulados usando los 3 productos.

Uso:  .\\.venv\\Scripts\\python loadgen\\run.py                 (5 req/s durante 3 minutos)
      .\\.venv\\Scripts\\python loadgen\\run.py --rps 20 --minutos 10
      .\\.venv\\Scripts\\python loadgen\\run.py --minutos 9 --escenario link_caido   (Fase 3)
Mezcla: 70% transferencias, 20% consumos con prepaga, 10% solicitudes de crédito.
Solo usa la librería estándar de Python.
"""
import argparse
import json
import random
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

TRANSFERS, CARDS, CREDITS = "http://localhost:8001", "http://localhost:8002", "http://localhost:8003"
RAILS = "http://localhost:8010"
# Escenarios de caos (Fase 3): 1 minuto normal, después la falla durante --caos-minutos, después vuelve la normalidad.
ESCENARIOS = {"link_caido": ("LINK", {"caida": True}), "link_lento": ("LINK", {"latencia_ms": 4000}),
              "coelsa_caido": ("COELSA", {"caida": True})}
CLIENTES = [f"C{n:06d}" for n in range(1, 5001)]
resultados = Counter()
claves_recientes: list[str] = []


def llamar(metodo: str, url: str, body: dict | None = None):
    req = Request(url, data=json.dumps(body).encode() if body else None, method=metodo,
                  headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except HTTPError as e:
        return e.code, None
    except (URLError, TimeoutError):
        return 0, None  # el servicio ni respondió


def cbu():
    return "".join(random.choices("0123456789", k=22))


def transferencia():
    if claves_recientes and random.random() < 0.02:
        clave = random.choice(claves_recientes)  # el cliente "reintenta" (doble click, mala señal...)
    else:
        clave = str(uuid.uuid4())
        claves_recientes[:] = (claves_recientes + [clave])[-200:]
    monto = round(min(random.lognormvariate(10.5, 1.2), 8_000_000), 2)
    codigo, body = llamar("POST", f"{TRANSFERS}/transfers", {
        "idempotency_key": clave, "customer_id": random.choice(CLIENTES), "origin_cbu": cbu(), "dest_cbu": cbu(),
        "amount": monto, "rail": random.choices(["COELSA", "LINK"], weights=[60, 40])[0]})
    detalle = "replay" if body and body.get("replay") else (body or {}).get("status", "")
    return f"transfer {codigo} {detalle}".strip()


def consumo(tarjetas):
    codigo, body = llamar("POST", f"{CARDS}/cards/{random.choice(tarjetas)}/consumos", {
        "amount": round(random.lognormvariate(9, 0.8), 2),
        "merchant_category": random.choice(["COMBUSTIBLE", "VIATICOS", "COMIDA", "TECNOLOGIA", "OTROS"])})
    return f"consumo {codigo} {(body or {}).get('result', '')}".strip()


def credito():
    codigo, body = llamar("POST", f"{CREDITS}/credits/applications", {
        "customer_id": random.choice(CLIENTES), "amount": round(random.uniform(100_000, 5_000_000), -3),
        "term_months": random.choice([6, 12, 18, 24, 36])})
    return f"credito {codigo} {(body or {}).get('status', '')}".strip()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rps", type=float, default=5, help="requests por segundo")
    p.add_argument("--minutos", type=float, default=3)
    p.add_argument("--escenario", choices=ESCENARIOS, help="inyecta una falla en COELSA/LINK al minuto 1")
    p.add_argument("--caos-minutos", type=float, default=4, help="cuánto dura la falla")
    a = p.parse_args()
    inicio = time.time()
    caos = [(inicio + 60, "inicio"), (inicio + 60 + a.caos_minutos * 60, "fin")] if a.escenario else []

    codigo, tarjetas = llamar("GET", f"{CARDS}/cards?limit=500")
    assert codigo == 200 and tarjetas, "cards-svc no responde: ¿corriste .\\lab.ps1 up?"

    fin, proximo_resumen = time.time() + a.minutos * 60, time.time() + 10
    with ThreadPoolExecutor(max_workers=50) as pool:
        while time.time() < fin:
            op = random.choices([transferencia, lambda: consumo(tarjetas), credito], weights=[70, 20, 10])[0]
            pool.submit(lambda f=op: resultados.update([f()]))
            time.sleep(random.expovariate(a.rps))  # llegadas al azar, como clientes reales
            if caos and time.time() >= caos[0][0]:
                red, cambios = ESCENARIOS[a.escenario]
                if caos.pop(0)[1] == "inicio":
                    llamar("PUT", f"{RAILS}/admin/caos/{red}", cambios)
                    print(f"\n>>> CAOS: {a.escenario} {cambios}. Mirá el dashboard 'Lab - SLO Transferencias'.\n")
                else:
                    llamar("DELETE", f"{RAILS}/admin/caos")
                    print("\n>>> FIN DEL CAOS: la red volvió. El remediador la re-habilita tras 3 chequeos OK.\n")
            if time.time() >= proximo_resumen:
                print(time.strftime("%H:%M:%S"), dict(sorted(resultados.items())))
                proximo_resumen += 10
    if a.escenario:
        llamar("DELETE", f"{RAILS}/admin/caos")  # por si la corrida terminó antes que la falla
    print("\nTotal:", dict(sorted(resultados.items())))


if __name__ == "__main__":
    main()
