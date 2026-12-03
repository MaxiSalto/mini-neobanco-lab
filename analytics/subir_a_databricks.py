"""Puente lab -> Databricks: copia el bronze de floci (s3://lab-lake/bronze) al volume de Unity Catalog.

Databricks Free Edition está en la nube y no ve tu localhost, así que los archivos se suben.
En el banco no existe este paso: Databricks lee directo del S3 real (external location).
Solo sube los archivos que faltan; el job de Databricks arranca solo cuando llegan.
Uso:  .\\.venv\\Scripts\\python analytics\\subir_a_databricks.py [catalogo]   (por defecto: workspace)
"""
import io
import sys

import boto3
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound

from labdb import AWS

VOLUME = f"/Volumes/{sys.argv[1] if len(sys.argv) > 1 else 'workspace'}/bronze/landing"

s3 = boto3.client("s3", **AWS)
w = WorkspaceClient(profile="neobanco")


def ya_subidos() -> set[str]:
    try:
        return {f.path for d in w.files.list_directory_contents(VOLUME) if d.is_directory
                for f in w.files.list_directory_contents(d.path)}
    except NotFound:  # el volume existe pero todavía no tiene carpetas dt=...
        return set()


if __name__ == "__main__":
    hay = ya_subidos()
    nuevos = 0
    for pagina in s3.get_paginator("list_objects_v2").paginate(Bucket="lab-lake", Prefix="bronze/"):
        for obj in pagina.get("Contents", []):
            destino = f"{VOLUME}/{obj['Key'].removeprefix('bronze/')}"  # mantiene dt=AAAA-MM-DD/
            if not destino.endswith(".parquet") or destino in hay:
                continue
            cuerpo = s3.get_object(Bucket="lab-lake", Key=obj["Key"])["Body"].read()
            w.files.upload(destino, io.BytesIO(cuerpo), overwrite=False)
            nuevos += 1
    print(f"{nuevos} archivos nuevos -> {VOLUME} ({len(hay)} ya estaban)")
