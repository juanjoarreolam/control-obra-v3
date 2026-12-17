"""Archivos en un bucket S3 compatible: Cloudflare R2 en producción, un S3 en Docker en local.

Las URL van con estilo de ruta (`{endpoint}/{bucket}/{clave}`): así su origen es el del endpoint,
que es el que la CSP permite. La subida firma `Content-Type` y `Content-Length`: el bucket
rechaza un archivo de otro tipo o tamaño.

El cliente espera a lo más 5 s para conectar y 10 s por respuesta, con dos intentos en total:
así una petición al bucket que no contesta se corta pronto (gunicorn, con hilos, no la cortaría:
`gunicorn.conf.py`), y la app muestra el «intenta de nuevo» de `archivos`.
"""

import contextlib

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError


class S3:
    def __init__(self, endpoint: str, llave: str, secreto: str, bucket: str):
        self.bucket = bucket
        # Sesión propia: la compartida de boto3 no se puede usar desde varios hilos a la vez.
        self.cliente = boto3.session.Session().client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=llave,
            aws_secret_access_key=secreto,
            region_name="auto",
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=10,
                retries={"total_max_attempts": 2},
            ),
        )

    def url_de_subida(self, clave: str, tipo: str, tamano: int, vigencia: int) -> str:
        return self.cliente.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket,
                "Key": clave,
                "ContentType": tipo,
                "ContentLength": tamano,
            },
            ExpiresIn=vigencia,
        )

    def url_de_descarga(self, clave: str, vigencia: int) -> str:
        return self.cliente.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": clave}, ExpiresIn=vigencia
        )

    def existe(self, clave: str) -> bool:
        try:
            self.tamano(clave)
        except FileNotFoundError:
            return False
        return True

    def tamano(self, clave: str) -> int:
        with _si_no_esta(clave):
            return self.cliente.head_object(Bucket=self.bucket, Key=clave)["ContentLength"]

    def leer(self, clave: str) -> bytes:
        with _si_no_esta(clave):
            return self.cliente.get_object(Bucket=self.bucket, Key=clave)["Body"].read()

    def guardar(self, clave: str, datos: bytes, tipo: str) -> None:
        self.cliente.put_object(Bucket=self.bucket, Key=clave, Body=datos, ContentType=tipo)

    def borrar(self, clave: str) -> None:
        # S3 contesta 204 también si la clave no existe: no hay «no está» que traducir.
        self.cliente.delete_object(Bucket=self.bucket, Key=clave)


@contextlib.contextmanager
def _si_no_esta(clave: str):
    """El «no existe» de S3 (404 en HEAD, NoSuchKey en GET) como FileNotFoundError."""
    try:
        yield
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            raise FileNotFoundError(clave) from None
        raise
