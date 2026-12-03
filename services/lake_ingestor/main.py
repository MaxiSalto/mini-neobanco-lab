"""Lake ingestor: Kafka -> S3 (capa BRONZE), en archivos parquet.

Lee TODOS los topics de eventos de negocio (*.events) y de CDC (cdc.*) y los guarda tal cual llegaron,
sin interpretar el JSON: bronze = "copia cruda y fiel", para poder reprocesar si mañana cambia una regla.
Cada 30 s (o 50.000 mensajes) escribe un archivo en s3://lab-lake/bronze/dt=AAAA-MM-DD/.

En el banco esto lo hace un conector administrado (Kafka Connect S3 sink, Firehose, o Databricks Auto Loader).
"""
import io
import threading
import time
from datetime import datetime, timedelta, timezone

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from confluent_kafka import Consumer
from fastapi import FastAPI
from opentelemetry import metrics

from common import AWS, log

BUCKET, CADA_S, MAX_MSGS = "lab-lake", 30, 50_000
ART = timezone(timedelta(hours=-3))
app = FastAPI(title="lake-ingestor")
s3 = boto3.client("s3", **AWS)
m_escritos = metrics.get_meter("lake").create_counter("lake_records_written", description="Mensajes escritos en bronze")
estado = {"archivos": 0, "mensajes": 0, "ultimo_archivo": None}

ESQUEMA = pa.schema([("topic", pa.string()), ("partition", pa.int32()), ("offset", pa.int64()),
                     ("key", pa.string()), ("value", pa.string()), ("kafka_ts", pa.timestamp("ms", tz="UTC")),
                     ("ingested_at", pa.timestamp("ms", tz="UTC"))])


def bootstrap() -> str:
    msk = boto3.client("kafka", **AWS)
    arn = next(c["ClusterArn"] for c in msk.list_clusters()["ClusterInfoList"] if c["ClusterName"] == "lab-events")
    return msk.get_bootstrap_brokers(ClusterArn=arn)["BootstrapBrokerString"].split(",")[0]


def escribir(filas: list[dict]) -> None:
    ahora = datetime.now(timezone.utc)
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(filas, schema=ESQUEMA), buf, compression="zstd")
    clave = f"bronze/dt={ahora.astimezone(ART):%Y-%m-%d}/{ahora:%H%M%S}-{estado['archivos']:06d}.parquet"
    s3.put_object(Bucket=BUCKET, Key=clave, Body=buf.getvalue())
    estado.update(archivos=estado["archivos"] + 1, mensajes=estado["mensajes"] + len(filas), ultimo_archivo=clave)
    for topic in {f["topic"] for f in filas}:
        m_escritos.add(sum(f["topic"] == topic for f in filas), {"topic": topic})
    log.info("bronze: %d mensajes -> s3://%s/%s", len(filas), BUCKET, clave)


def consumir() -> None:
    consumer = Consumer({"bootstrap.servers": bootstrap(), "group.id": "lake-ingestor",
                         "auto.offset.reset": "earliest", "enable.auto.commit": False,
                         "topic.metadata.refresh.interval.ms": 10_000})  # detectar topics nuevos rápido
    consumer.subscribe(["^cdc\\..*", "^.*\\.events$"])  # regex: todos los de CDC y todos los de negocio
    filas, desde = [], time.time()
    while True:
        try:
            for m in consumer.consume(5_000, timeout=1.0):
                if m.error():
                    continue
                filas.append({"topic": m.topic(), "partition": m.partition(), "offset": m.offset(),
                              "key": m.key().decode() if m.key() else None,
                              "value": m.value().decode() if m.value() else None,  # None = "tombstone" de un DELETE
                              "kafka_ts": datetime.fromtimestamp(m.timestamp()[1] / 1000, timezone.utc),
                              "ingested_at": datetime.now(timezone.utc)})
            if filas and (len(filas) >= MAX_MSGS or time.time() - desde >= CADA_S):
                escribir(filas)
                # Recién con el archivo en S3 confirmamos el offset: si se cae antes, relee (puede duplicar, nunca perder).
                consumer.commit(asynchronous=False)
                filas, desde = [], time.time()
        except Exception:
            log.exception("error en el ingestor; reintento en 5 s")
            time.sleep(5)


threading.Thread(target=consumir, daemon=True).start()


@app.get("/health")
def health():
    return {"status": "ok", **estado}
