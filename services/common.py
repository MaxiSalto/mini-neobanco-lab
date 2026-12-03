"""Código compartido por los microservicios: AWS (floci), base de datos propia, Kafka y formato de eventos."""
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import boto3
from confluent_kafka import KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewTopic
from opentelemetry import trace
from psycopg_pool import ConnectionPool

AWS = dict(endpoint_url=os.environ["AWS_ENDPOINT_URL"], region_name="us-east-1",
           aws_access_key_id="test", aws_secret_access_key="test")

# Los logs salen por OpenTelemetry hacia Loki, con el trace_id pegado automáticamente.
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("lab")


def db_pool(servicio: str) -> ConnectionPool:
    """Pool de conexiones a la base PROPIA del servicio. Credenciales: Secrets Manager."""
    sm = boto3.client("secretsmanager", **AWS)
    s = json.loads(sm.get_secret_value(SecretId=f"lab/{servicio}/db")["SecretString"])
    # max_size: cuántas consultas simultáneas aguanta el servicio. Suele ser el primer cuello de botella.
    pool = ConnectionPool(f"host={s['host']} port={s['port']} dbname={s['dbname']} user={s['username']} "
                          f"password={s['password']}", min_size=2, max_size=10, kwargs={"autocommit": True})
    with pool.connection() as c:  # el servicio es dueño de su schema: lo aplica al arrancar
        c.execute((Path(__file__).parent / servicio / "schema.sql").read_text(encoding="utf-8"))
    return pool


def kafka_producer(topic: str) -> Producer:
    """Busca el cluster MSK por nombre (como en AWS real), crea el topic si falta y devuelve un productor."""
    msk = boto3.client("kafka", **AWS)
    arn = next(c["ClusterArn"] for c in msk.list_clusters()["ClusterInfoList"] if c["ClusterName"] == "lab-events")
    bootstrap = msk.get_bootstrap_brokers(ClusterArn=arn)["BootstrapBrokerString"].split(",")[0]
    admin = AdminClient({"bootstrap.servers": bootstrap})  # en una variable: si se destruye antes, f.result() no vuelve nunca
    for f in admin.create_topics([NewTopic(topic, 3, 1)]).values():
        try:
            f.result(timeout=30)
        except KafkaException:
            pass  # el topic ya existe
    return Producer({"bootstrap.servers": bootstrap})


def publicar(producer: Producer, topic: str, tipo: str, clave: str, **datos) -> None:
    """Publica un evento de negocio. Este formato es el CONTRATO que leen los consumidores (y el lake)."""
    evento = {
        "event_id": str(uuid.uuid4()),
        "event_type": tipo,
        "schema_version": 1,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        # Puente observabilidad ↔ negocio: con este ID se encuentra la traza de cualquier evento.
        "trace_id": format(trace.get_current_span().get_span_context().trace_id, "032x"),
        **datos,
    }
    producer.produce(topic, key=clave, value=json.dumps(evento, default=str))
    producer.poll(0)
