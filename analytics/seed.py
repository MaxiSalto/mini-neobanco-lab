"""Carga datos de ejemplo en las 3 bases (a escala: ~1/2000 del volumen real de transferencias).

Real: ~10M transferencias/día. Lab: ~5.000/día (x3 en días de sueldo) x 30 días = ~175k filas.
Patrón: picos los días 1-5 (cobro de sueldos) y de 9 a 19 hs. Re-ejecutable: limpia y vuelve a cargar.
"""
import random
import uuid
from datetime import datetime, timedelta, timezone
from itertools import accumulate
from pathlib import Path

from labdb import connect

random.seed(42)
ROOT = Path(__file__).resolve().parent.parent
ART = timezone(timedelta(hours=-3))  # Argentina no tiene horario de verano
HOY = datetime.now(ART).replace(hour=0, minute=0, second=0, microsecond=0)
DIAS = 30
CLIENTES = [f"C{n:06d}" for n in range(1, 5001)]
# Pocos clientes concentran muchas transferencias (como en la realidad).
PESOS = list(accumulate(1 / (i + 1) ** 0.6 for i in range(len(CLIENTES))))  # acumulados: sortear es rápido
MOTIVOS = ["CBU_INEXISTENTE", "SALDO_INSUFICIENTE", "LIMITE_DIARIO", "SOSPECHA_FRAUDE"]  # rechazos de negocio


def cbu():
    return "".join(random.choices("0123456789", k=22))


def momento(dia: datetime) -> datetime:
    hora = random.choices(range(24), weights=[1, 1, 1, 1, 1, 2, 4, 6, 9, 12, 12, 12, 11, 11, 12, 12, 11, 10, 9, 7, 5, 4, 2, 1])[0]
    return dia + timedelta(hours=hora, seconds=random.randint(0, 3599))


def aplicar_schema(conn, servicio):
    conn.execute((ROOT / "services" / servicio / "schema.sql").read_text(encoding="utf-8"))


def seed_transfers():
    filas = []
    for d in range(DIAS, 0, -1):
        dia = HOY - timedelta(days=d)
        n = 5000 * (3 if dia.day <= 5 else 1) * random.uniform(0.85, 1.15) * (0.6 if dia.weekday() >= 5 else 1)
        for _ in range(int(n)):
            creada = momento(dia)
            rail = random.choices(["COELSA", "LINK"], weights=[60, 40])[0]
            r = random.random()
            if r < 0.03:
                status, motivo, acreditada = "RECHAZADA", random.choice(MOTIVOS), None
            elif r < 0.032:
                status, motivo, acreditada = "ENVIADA", "TIMEOUT_RED", None  # la red no contestó: pendiente de conciliar
            else:
                segundos = random.lognormvariate(1.0 if rail == "COELSA" else 1.3, 0.6)
                status, motivo, acreditada = "ACREDITADA", None, creada + timedelta(seconds=segundos)
            monto = round(min(random.lognormvariate(10.5, 1.2), 5_000_000), 2)
            filas.append((uuid.uuid4(), str(uuid.uuid4()), random.choices(CLIENTES, cum_weights=PESOS)[0], cbu(), cbu(),
                          monto, rail, status, motivo, creada, acreditada))
    with connect("transfers") as conn:
        aplicar_schema(conn, "transfers")
        conn.execute("TRUNCATE transfers")
        with conn.cursor().copy("COPY transfers (transfer_id, idempotency_key, customer_id, origin_cbu, dest_cbu, "
                                "amount, rail, status, reject_reason, created_at, credited_at) FROM STDIN") as cp:
            for f in filas:
                cp.write_row(f)
    return len(filas)


def seed_cards():
    empresas, tarjetas, movs = [], [], []
    for i in range(1, 121):
        seg = random.choices(["PYME", "CORPORATIVA"], weights=[80, 20])[0]
        empresas.append((f"E{i:04d}", f"30-{random.randint(10_000_000, 99_999_999)}-{random.randint(0, 9)}",
                         f"Empresa {i}", seg, HOY - timedelta(days=random.randint(31, 400))))
    mid = 0
    for emp_id, _, _, seg, alta in empresas:
        for j in range(random.randint(50, 400) if seg == "CORPORATIVA" else random.randint(3, 40)):
            creada = alta + timedelta(days=random.randint(0, 20))
            # Las PYMEs activan menos y más tarde: oportunidad de onboarding para el negocio.
            estado = random.choices(["ACTIVA", "PENDIENTE", "BLOQUEADA"],
                                    weights=[62, 33, 5] if seg == "PYME" else [85, 10, 5])[0]
            activada = (creada + timedelta(days=random.randint(0, 20 if seg == "PYME" else 7))
                        if estado != "PENDIENTE" else None)
            card_id = f"{emp_id}-T{j:04d}"
            tarjetas.append((card_id, emp_id, f"EMP-{j:04d}", estado, creada, activada))
            if estado != "ACTIVA":
                continue
            mid += 1  # carga inicial al activar: así el saldo arranca positivo
            movs.append((mid, card_id, "CARGA", round(random.uniform(150_000, 500_000), 2), None, activada))
            for d in range(DIAS, 0, -1):
                dia = HOY - timedelta(days=d)
                if dia.day == 1:  # la empresa carga las tarjetas a principio de mes
                    mid += 1
                    movs.append((mid, card_id, "CARGA", round(random.uniform(50_000, 300_000), 2), None, momento(dia)))
                for _ in range(random.choices([0, 1, 2], weights=[55, 35, 10])[0]):
                    mid += 1
                    movs.append((mid, card_id, "CONSUMO", round(random.lognormvariate(9, 0.8), 2),
                                 random.choice(["COMBUSTIBLE", "VIATICOS", "COMIDA", "TECNOLOGIA", "OTROS"]), momento(dia)))
    with connect("cards") as conn:
        aplicar_schema(conn, "cards")
        conn.execute("TRUNCATE card_movements, cards, companies")
        cur = conn.cursor()
        for tabla, filas in [("companies", empresas), ("cards", tarjetas), ("card_movements", movs)]:
            with cur.copy(f"COPY {tabla} FROM STDIN") as cp:
                for f in filas:
                    cp.write_row(f)
        # Los IDs vinieron del seed: el contador automático sigue desde el último.
        conn.execute("SELECT setval(pg_get_serial_sequence('card_movements', 'movement_id'), max(movement_id)) FROM card_movements")
    return len(empresas), len(tarjetas), len(movs)


def seed_credits():
    solicitudes, cuotas = [], []
    for i in range(1, 4001):
        creada = momento(HOY - timedelta(days=random.randint(1, 365)))  # 1 año: así hay cuotas vencidas (mora)
        score = random.randint(300, 900)
        p_aprob = (score - 300) / 600
        if random.random() < 0.08:
            status, decidida = "SOLICITADA", None  # abandonó o sigue en evaluación
        elif random.random() < p_aprob:
            status = random.choices(["DESEMBOLSADA", "APROBADA"], weights=[85, 15])[0]
            decidida = creada + timedelta(minutes=random.lognormvariate(2, 1))
        else:
            status, decidida = "RECHAZADA", creada + timedelta(minutes=random.lognormvariate(1, 0.5))
        app_id, monto, plazo = f"S{i:06d}", round(random.uniform(100_000, 5_000_000), -3), random.choice([6, 12, 18, 24, 36])
        solicitudes.append((app_id, random.choices(CLIENTES, cum_weights=PESOS)[0], monto, plazo, score, status, creada, decidida))
        if status == "DESEMBOLSADA":
            mora = random.random() < (0.25 if score < 550 else 0.05)
            for n in range(1, plazo + 1):
                venc = (creada + timedelta(days=30 * n)).date()
                pagada = None if venc > HOY.date() or mora else venc - timedelta(days=random.randint(0, 5))
                cuotas.append((app_id, n, venc, round(monto * 1.6 / plazo, 2), pagada))
    with connect("credits") as conn:
        aplicar_schema(conn, "credits")
        conn.execute("TRUNCATE installments, credit_applications")
        cur = conn.cursor()
        for tabla, filas in [("credit_applications", solicitudes), ("installments", cuotas)]:
            with cur.copy(f"COPY {tabla} FROM STDIN") as cp:
                for f in filas:
                    cp.write_row(f)
    return len(solicitudes), len(cuotas)


if __name__ == "__main__":
    print("transfers:", seed_transfers(), "transferencias")
    print("cards: empresas, tarjetas, movimientos =", seed_cards())
    print("credits: solicitudes, cuotas =", seed_credits())
