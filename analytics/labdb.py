"""Conexión a las bases del lab, como lo haría un servicio: credenciales desde Secrets Manager."""
import json
import os

import boto3
import psycopg

AWS = dict(
    endpoint_url=os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566"),
    region_name="us-east-1",
    aws_access_key_id="test",
    aws_secret_access_key="test",
)
SERVICIOS = ["transfers", "cards", "credits"]


def secret(servicio: str) -> dict:
    sm = boto3.client("secretsmanager", **AWS)
    return json.loads(sm.get_secret_value(SecretId=f"lab/{servicio}/db")["SecretString"])


def connect(servicio: str) -> psycopg.Connection:
    s = secret(servicio)
    # El secreto dice "floci" (nombre dentro de Docker); desde tu PC se llega por localhost.
    host = os.getenv("LAB_DB_HOST", "localhost")
    return psycopg.connect(host=host, port=s["port"], dbname=s["dbname"],
                           user=s["username"], password=s["password"], autocommit=True)
