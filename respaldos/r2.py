"""Respaldo nocturno de la base de datos a Cloudflare R2 (ADR 0004).

Corre como cron job de Render (`render.yaml`) en la imagen de `respaldos/Dockerfile`:

    python -m respaldos respaldar              # pg_dump → R2
    python -m respaldos listar                 # claves de los respaldos guardados
    python -m respaldos bajar CLAVE ARCHIVO    # descarga un respaldo (para restaurar)

Cada noche sube un respaldo a `diarios/`; el primero de cada mes sube además una copia a
`mensuales/`. Antes de subirlo saca su huella (SHA-256), que dice en el Log, y al terminar la
registra en la tabla `respaldo_huella` de la propia base: al restaurar,
`scripts/restaurar-respaldo.sh` compara con ella el archivo bajado, y deja en la base restaurada
los renglones que tenía. Solo cuenta como el mensual del mes uno que el cron registró. Si la clave
de esa noche ya está ocupada, sube con un sufijo al azar.
Nunca borra: los respaldos viven en un bucket propio cuya llave solo escribe, y la
retención (30 días los diarios, 365 los mensuales) la aplican las reglas del bucket en R2. Un
candado de retención impide borrarlos o sobrescribirlos antes de tiempo, y una regla de ciclo de
vida los borra al vencer (docs/respaldos.md). Cómo restaurar: `docs/respaldos.md`.

La base sale de las variables de libpq (`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`,
`PGPASSWORD`) y R2 de `R2_ENDPOINT_URL`, `R2_RESPALDOS_BUCKET`, `R2_RESPALDOS_ACCESS_KEY_ID` y
`R2_RESPALDOS_SECRET_ACCESS_KEY`: una llave distinta de la del servicio web (`R2_*`), que no
alcanza este bucket. No depende de Django ni del resto del repo: la imagen solo lleva esta carpeta.
"""

import argparse
import hashlib
import os
import re
import secrets
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

DIARIOS = "diarios/"
MENSUALES = "mensuales/"

_FORMATO = "%Y-%m-%dT%H%M%SZ"
# El sufijo, de 8 hex, solo lo lleva el respaldo cuya clave ya estaba ocupada al subirlo.
_CLAVE = re.compile(
    r"^(?:diarios|mensuales)/control-obra-(\d{4}-\d{2}-\d{2}T\d{6}Z)(?:-[0-9a-f]{8})?\.dump$"
)

# La tabla la crea el cron y Django no la conoce. Va en `public` para que el respaldo de la noche
# siguiente la incluya: una base restaurada trae las huellas hasta su fecha, y
# `scripts/restaurar-respaldo.sh`, que la crea igual si falta, le repone las que tenía la base.
CREAR_LA_TABLA = (
    "CREATE TABLE IF NOT EXISTS public.respaldo_huella (nombre text primary key, "
    "sha256 text not null, subido timestamptz not null default now());"
)
LEER_LAS_HUELLAS = "SELECT nombre FROM public.respaldo_huella"


def clave_para(momento: datetime, carpeta: str = DIARIOS) -> str:
    """Clave en R2 del respaldo tomado en `momento` (en UTC, para que ordene igual que la fecha)."""
    return f"{carpeta}control-obra-{momento.astimezone(UTC):{_FORMATO}}.dump"


def fecha_de(clave: str) -> datetime | None:
    """Momento de un respaldo según su clave, o None si la clave no es de un respaldo."""
    coincidencia = _CLAVE.match(clave)
    if not coincidencia:
        return None
    return datetime.strptime(coincidencia.group(1), _FORMATO).replace(tzinfo=UTC)


def huella(archivo: Path) -> str:
    """SHA-256 del archivo, en hex."""
    with archivo.open("rb") as abierto:
        return hashlib.file_digest(abierto, "sha256").hexdigest()


def _falta_el_mensual(claves: list[str], ahora: datetime, registrados: set[str] | None) -> bool:
    """Un mensual cuenta si su clave es la de un respaldo, de este mes y no posterior a `ahora`, y
    el cron lo registró. Sin poder leer el registro (`None`), ninguno cuenta: mejor un mensual de
    más que un mes sin él."""
    if registrados is None:
        return True
    mes = (ahora.astimezone(UTC).year, ahora.astimezone(UTC).month)
    return not any(
        (fecha := fecha_de(clave)) is not None
        and (fecha.year, fecha.month) == mes
        and fecha <= ahora
        and clave in registrados
        for clave in claves
        if clave.startswith(MENSUALES)
    )


def _libre(clave: str, ocupadas: set[str], sufijo: Callable[[], str]) -> str:
    """`clave` o, si ya está en el almacén, la misma con un sufijo: el candado del bucket no deja
    sobrescribir la que hay."""
    libre = clave
    while libre in ocupadas:
        libre = f"{clave.removesuffix('.dump')}-{sufijo()}.dump"
    return libre


def _sufijo_al_azar() -> str:
    return secrets.token_hex(4)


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


class Registro(Protocol):
    """Las huellas de los respaldos que subió el cron. En Render, una tabla de la propia base; en
    las pruebas, un dict."""

    def nombres(self) -> set[str]: ...
    def anotar(self, huellas: dict[str, str]) -> None: ...


def sql_para_anotar(huellas: dict[str, str]) -> tuple[str, dict[str, str]]:
    """El SQL que crea la tabla si falta y anota un renglón por respaldo, con sus valores como
    variables de psql (`:'nombre0'`) para que psql los cite."""
    variables, renglones = {}, []
    for i, (nombre, sha256) in enumerate(huellas.items()):
        variables[f"nombre{i}"], variables[f"sha256_{i}"] = nombre, sha256
        renglones.append(f"(:'nombre{i}', :'sha256_{i}')")
    insertar = f"INSERT INTO public.respaldo_huella (nombre, sha256) VALUES {', '.join(renglones)};"
    return f"{CREAR_LA_TABLA}\n{insertar}\n", variables


class RegistroEnLaBase:
    """La tabla `respaldo_huella` de la base que se respalda, con el psql de la imagen. Conecta con
    las mismas variables de libpq que `pg_dump`."""

    def __init__(self, psql: Sequence[str] = ("psql",)):
        self.psql = list(psql)

    def _psql(self, *opciones: str, entrada: str | None = None) -> str:
        # Sin capturar stderr: si psql falla, su mensaje queda en el Log del cron.
        return subprocess.run(
            [*self.psql, "--no-psqlrc", "--quiet", "--set=ON_ERROR_STOP=1", *opciones],
            input=entrada,
            stdout=subprocess.PIPE,
            text=True,
            check=True,
        ).stdout

    def nombres(self) -> set[str]:
        salida = self._psql("--tuples-only", "--no-align", f"--command={LEER_LAS_HUELLAS}")
        return {nombre for nombre in salida.splitlines() if nombre}

    def anotar(self, huellas: dict[str, str]) -> None:
        sql, variables = sql_para_anotar(huellas)
        opciones = [f"--set={nombre}={valor}" for nombre, valor in variables.items()]
        self._psql("--single-transaction", *opciones, "--file=-", entrada=sql)


def _registrados(registro: Registro) -> set[str] | None:
    try:
        return registro.nombres()
    except (subprocess.CalledProcessError, OSError) as error:
        print(
            f"No pude leer las huellas registradas ({error}): subo el mensual de todas formas.",
            file=sys.stderr,
        )
        return None


def volcar(destino: Path) -> None:
    """`pg_dump` en formato custom, y comprobación de que `pg_restore` puede leerlo."""
    subprocess.run(["pg_dump", "--format=custom", f"--file={destino}"], check=True)
    subprocess.run(["pg_restore", "--list", str(destino)], check=True, stdout=subprocess.DEVNULL)


def _ahora() -> datetime:
    return datetime.now(UTC)


def respaldar(
    almacen: Almacen,
    volcar: Callable[[Path], None] = volcar,
    ahora: datetime | None = None,
    *,
    registro: Registro,
    sufijo: Callable[[], str] = _sufijo_al_azar,
) -> dict[str, str]:
    """Sube el diario y, si es el primero del mes, el mensual, y registra su huella. Devuelve la
    huella de cada clave subida: el diario y el mensual comparten archivo, y la suya."""
    ahora = ahora or _ahora()
    ocupadas = set(almacen.listar())
    claves = [_libre(clave_para(ahora, DIARIOS), ocupadas, sufijo)]
    if _falta_el_mensual(sorted(ocupadas), ahora, _registrados(registro)):
        claves.append(_libre(clave_para(ahora, MENSUALES), ocupadas, sufijo))

    with TemporaryDirectory() as carpeta:
        archivo = Path(carpeta) / "respaldo.dump"
        volcar(archivo)
        if not archivo.is_file() or archivo.stat().st_size == 0:
            raise RuntimeError("pg_dump no dejó un archivo; no se sube nada.")
        sha256 = huella(archivo)
        for clave in claves:
            almacen.subir(archivo, clave)

    guardadas = set(almacen.listar())
    if faltan := [clave for clave in claves if clave not in guardadas]:
        raise RuntimeError(f"{', '.join(faltan)} no aparece en el almacén tras subirlo.")
    # Después de subir: el volcado no lleva su propio renglón, lo lleva el de la noche siguiente.
    huellas = dict.fromkeys(claves, sha256)
    registro.anotar(huellas)
    return huellas


def _requerida(nombre: str) -> str:
    valor = os.environ.get(nombre, "")
    if not valor:
        raise SystemExit(f"Falta la variable de entorno {nombre}.")
    return valor


def main(
    argumentos: list[str] | None = None,
    almacen: Almacen | None = None,
    registro: Registro | None = None,
) -> None:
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
        huellas = respaldar(almacen, volcar, registro=registro or RegistroEnLaBase())
        for clave, sha256 in huellas.items():
            print(f"Respaldo subido: {clave} sha256={sha256}")
    elif args.orden == "listar":
        for clave in sorted(almacen.listar(), key=lambda c: (fecha_de(c) is None, fecha_de(c), c)):
            print(clave)
    else:
        almacen.bajar(args.clave, args.archivo)
        print(f"{args.clave} → {args.archivo}")
