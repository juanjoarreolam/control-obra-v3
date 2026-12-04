"""Crea el bucket de fotos en el S3 local de Docker (`docker compose --profile fotos up -d s3`).

    uv run python scripts/preparar-s3-local.py

Lee `R2_*` del `.env` del worktree. Se niega a tocar un endpoint que no sea local: R2 se
configura en el panel de Cloudflare (scripts/asistente-despliegue.sh).
"""

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

endpoint = os.environ.get("R2_ENDPOINT_URL", "")
if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost"}:
    sys.exit(f"R2_ENDPOINT_URL no es local ({endpoint or 'vacía'}): no toco nada.")

bucket = os.environ["R2_BUCKET"]
s3 = boto3.client(
    "s3",
    endpoint_url=endpoint,
    aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    region_name="auto",
)
try:
    s3.head_bucket(Bucket=bucket)
    print(f"El bucket {bucket} ya existe en {endpoint}.")
except ClientError:
    s3.create_bucket(Bucket=bucket)
    print(f"Bucket {bucket} creado en {endpoint}.")
