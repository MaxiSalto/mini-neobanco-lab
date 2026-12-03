"""Registra un conector CDC (Debezium) por cada base de microservicio.

CDC = Change Data Capture: Debezium lee el log de transacciones de Postgres (WAL) y publica cada
INSERT / UPDATE / DELETE como un evento en Kafka, en el topic cdc.<servicio>.public.<tabla>.
Al arrancar hace un SNAPSHOT (copia todo lo que ya existe) y después sigue con los cambios en vivo.

En el banco: esto lo configura plataforma en MSK Connect (mismo Debezium) o en AWS DMS.
Uso:  .\\.venv\\Scripts\\python analytics\\cdc_conectores.py        (lo corre lab.ps1 up)
"""
import json
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from labdb import SERVICIOS, secret

CONNECT = "http://localhost:8083"


def conector(servicio: str) -> dict:
    s = secret(servicio)  # mismas credenciales que el servicio, desde Secrets Manager
    return {
        "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
        "database.hostname": s["host"], "database.port": str(s["port"]),
        "database.user": s["username"], "database.password": s["password"], "database.dbname": s["dbname"],
        "topic.prefix": f"cdc.{servicio}",            # topics: cdc.transfers.public.transfers, ...
        "plugin.name": "pgoutput",                     # decodificador nativo de Postgres (el de RDS)
        "slot.name": f"debezium_{servicio}",           # "marcador" en el WAL: hasta dónde leyó Debezium
        "publication.autocreate.mode": "filtered",     # solo las tablas capturadas: alcanza con ser dueño (como en RDS, sin superusuario)
        "schema.include.list": "public",
        "snapshot.mode": "initial",                    # primero copia lo existente, después los cambios
        "decimal.handling.mode": "string",             # montos como texto exacto (nunca float para plata)
        "key.converter": "org.apache.kafka.connect.json.JsonConverter", "key.converter.schemas.enable": "false",
        "value.converter": "org.apache.kafka.connect.json.JsonConverter", "value.converter.schemas.enable": "false",
        "topic.creation.default.replication.factor": "1", "topic.creation.default.partitions": "1",
    }


def llamar(metodo: str, ruta: str, body: dict | None = None):
    req = Request(CONNECT + ruta, data=json.dumps(body).encode() if body else None, method=metodo,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=30) as r:
        return json.loads(r.read() or "null")


if __name__ == "__main__":
    for _ in range(90):  # Kafka Connect tarda en arrancar (es Java)
        try:
            llamar("GET", "/connectors")
            break
        except (URLError, ConnectionError):
            time.sleep(2)
    for svc in SERVICIOS:
        llamar("PUT", f"/connectors/cdc-{svc}/config", conector(svc))  # PUT = crear o actualizar (idempotente)
    time.sleep(5)
    for svc in SERVICIOS:
        st = llamar("GET", f"/connectors/cdc-{svc}/status")
        print(f"cdc-{svc}:", st["connector"]["state"], [t["state"] for t in st["tasks"]])
