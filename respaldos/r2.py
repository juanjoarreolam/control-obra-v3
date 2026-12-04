"""Respaldo nocturno de la base de datos a Cloudflare R2 (ADR 0004).

Corre como cron job de Render (`render.yaml`) en la imagen de `respaldos/Dockerfile`:

    python -m respaldos respaldar              # pg_dump → R2
    python -m respaldos listar                 # claves de los respaldos guardados
    python -m respaldos bajar CLAVE ARCHIVO    # descarga un respaldo (para restaurar)

Cada noche sube un respaldo a `diarios/`; el primero de cada mes sube además una copia a
`mensuales/`. Nunca borra: los respaldos viven en un bucket propio cuya llave solo escribe, y la
retención (30 días los diarios, 365 los mensuales) la aplican las reglas del bucket en R2. Un
candado de retención impide borrarlos o sobrescribirlos antes de tiempo, y una regla de ciclo de
vida los borra al vencer (docs/respaldos.md). Cómo restaurar: `docs/respaldos.md`.

La base sale de las variables de libpq (`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`,
`PGPASSWORD`) y R2 de `R2_ENDPOINT_URL`, `R2_RESPALDOS_BUCKET`, `R2_RESPALDOS_ACCESS_KEY_ID` y
`R2_RESPALDOS_SECRET_ACCESS_KEY`: una llave distinta de la del servicio web (`R2_*`), que no
alcanza este bucket. No depende de Django ni del resto del repo: la imagen solo lleva esta carpeta.
"""

import argparse
import os
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

DIARIOS = "diarios/"
MENSUALES = "mensuales/"

_FORMATO = "%Y-%m-%dT%H%M%SZ"
_CLAVE = re.compile(r"^(?:diarios|mensuales)/control-obra-(\d{4}-\d{2}-\d{2}T\d{6}Z)\.dump$")


def clave_para(momento: datetime, carpeta: str = DIARIOS) -> str:
    """Clave en R2 del respaldo tomado en `momento` (en UTC, para que ordene igual que la fecha)."""
    return f"{carpeta}control-obra-{momento.astimezone(UTC):{_FORMATO}}.dump"


def fecha_de(clave: str) -> datetime | None:
    """Momento de un respaldo según su clave, o None si la clave no es de un respaldo."""
    coincidencia = _CLAVE.match(clave)
    if not coincidencia:
        return None
    return datetime.strptime(coincidencia.group(1), _FORMATO).replace(tzinfo=UTC)


def _falta_el_mensual(claves: list[str], ahora: datetime) -> bool:
    mes = (ahora.astimezone(UTC).year, ahora.astimezone(UTC).month)
    return not any(
        (fecha := fecha_de(clave)) is not None and (fecha.year, fecha.month) == mes
        for clave in claves
        if clave.startswith(MENSUALES)
    )


class Almacen(Protocol):
    """Dónde viven los respaldos. En Render es un bucket de R2; en las pruebas, un dict."""

    def listar(self) -> list[str]: ...
    def subir(self, archivo: Path, clave: str) -> None: ...
    def bajar(self, clave: str, archivo: Path) -> None: ...


class AlmacenS3:
    """Respaldos en un bucket S3 compatible (Cloudflare R2) que es solo para ellos."""

    def __init__(self, cliente, bucket: str):
        self.cliente = cliente
        self.bucket = bucket

    @classmethod
    def desde_el_entorno(cls) -> "AlmacenS3":
        import boto3  # solo existe en la imagen de respaldos, no en el entorno de la app

        cliente = boto3.client(
            "s3",
            endpoint_url=_requerida("R2_ENDPOINT_URL"),
            aws_access_key_id=_requerida("R2_RESPALDOS_ACCESS_KEY_ID"),
            aws_secret_access_key=_requerida("R2_RESPALDOS_SECRET_ACCESS_KEY"),
            region_name="auto",
        )
        return cls(cliente, _requerida("R2_RESPALDOS_BUCKET"))

    def listar(self) -> list[str]:
        paginas = self.cliente.get_paginator("list_objects_v2").paginate(Bucket=self.bucket)
        return [objeto["Key"] for pagina in paginas for objeto in pagina.get("Contents", [])]

    def subir(self, archivo: Path, clave: str) -> None:
        self.cliente.upload_file(str(archivo), self.bucket, clave)

    def bajar(self, clave: str, archivo: Path) -> None:
        self.cliente.download_file(self.bucket, clave, str(archivo))


def volcar(destino: Path) -> None:
    """`pg_dump` en formato custom, y comprobación de que `pg_restore` puede leerlo."""
    subprocess.run(["pg_dump", "--format=custom", f"--file={destino}"], check=True)
    subprocess.run(["pg_restore", "--list", str(destino)], check=True, stdout=subprocess.DEVNULL)


def respaldar(
    almacen: Almacen,
    volcar: Callable[[Path], None] = volcar,
    ahora: datetime | None = None,
) -> list[str]:
    """Sube el diario y, si es el primero del mes, el mensual. Devuelve las claves subidas."""
    ahora = ahora or datetime.now(UTC)
    claves = [clave_para(ahora, DIARIOS)]
    if _falta_el_mensual(almacen.listar(), ahora):
        claves.append(clave_para(ahora, MENSUALES))

    with TemporaryDirectory() as carpeta:
        archivo = Path(carpeta) / "respaldo.dump"
        volcar(archivo)
        if not archivo.is_file() or archivo.stat().st_size == 0:
            raise RuntimeError("pg_dump no dejó un archivo; no se sube nada.")
        for clave in claves:
            almacen.subir(archivo, clave)

    guardadas = set(almacen.listar())
    if faltan := [clave for clave in claves if clave not in guardadas]:
        raise RuntimeError(f"{', '.join(faltan)} no aparece en el almacén tras subirlo.")
    return claves


def _requerida(nombre: str) -> str:
    valor = os.environ.get(nombre, "")
    if not valor:
        raise SystemExit(f"Falta la variable de entorno {nombre}.")
    return valor


def main(argumentos: list[str] | None = None, almacen: Almacen | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m respaldos", description=__doc__.split("\n")[0])
    ordenes = parser.add_subparsers(dest="orden", required=True)
    ordenes.add_parser("respaldar", help="pg_dump a R2")
    ordenes.add_parser("listar", help="claves de los respaldos guardados, del más viejo al último")
    bajar = ordenes.add_parser("bajar", help="descarga un respaldo")
    bajar.add_argument("clave")
    bajar.add_argument("archivo", type=Path)
    args = parser.parse_args(argumentos)

    almacen = almacen or AlmacenS3.desde_el_entorno()
    if args.orden == "respaldar":
        for clave in respaldar(almacen):
            print(f"Respaldo subido: {clave}")
    elif args.orden == "listar":
        for clave in sorted(almacen.listar(), key=lambda c: (fecha_de(c) is None, fecha_de(c), c)):
            print(clave)
    else:
        almacen.bajar(args.clave, args.archivo)
        print(f"{args.clave} → {args.archivo}")
