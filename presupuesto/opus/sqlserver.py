"""Lectura de un respaldo de Opus en el SQL Server de Docker del equipo del administrador.

Restaura el `.bak` en una base temporal, lee las tablas que necesita el armado y la borra. No
interpreta nada: lo que sale es `TablasOpus`, con los nombres de columna de Opus. Se prueba solo
contra respaldos reales (`presupuesto/tests/test_respaldos_reales.py`); CI no tiene SQL Server.
"""

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from presupuesto.opus.armado import RespaldoInconsistente, TablasOpus

IMAGEN = "mcr.microsoft.com/mssql/server:2022-latest"
_CARPETA_EN_CONTENEDOR = "/var/opt/mssql/respaldos"
_CARPETA_DE_DATOS = "/var/opt/mssql/data"


class ErrorDeSqlServer(Exception):
    """No se pudo preparar o usar el SQL Server de Docker, o SQL Server rechazó una consulta."""


@dataclass(frozen=True)
class ConexionSqlServer:
    """El contenedor de SQL Server y cómo conectarse a él. Ver `desde_entorno()`."""

    contrasena: str
    contenedor: str = "control-obra-v2-mssql"
    puerto: int = 14330
    edicion: str = "Developer"
    acepta_eula: str = ""

    @classmethod
    def desde_entorno(cls) -> "ConexionSqlServer":
        """Lee `MSSQL_SA_PASSWORD`, `MSSQL_PID`, `MSSQL_ACCEPT_EULA`, `OPUS_MSSQL_CONTENEDOR` y
        `OPUS_MSSQL_PUERTO` (las dos últimas son opcionales)."""
        contrasena = os.environ.get("MSSQL_SA_PASSWORD", "").strip()
        if not contrasena:
            raise ErrorDeSqlServer("Falta la variable de entorno MSSQL_SA_PASSWORD.")
        return cls(
            contrasena=contrasena,
            contenedor=os.environ.get("OPUS_MSSQL_CONTENEDOR", cls.contenedor).strip(),
            puerto=int(os.environ.get("OPUS_MSSQL_PUERTO", cls.puerto)),
            edicion=os.environ.get("MSSQL_PID", cls.edicion).strip(),
            acepta_eula=os.environ.get("MSSQL_ACCEPT_EULA", "").strip(),
        )


def leer_respaldo(ruta: Path, conexion: ConexionSqlServer) -> TablasOpus:
    """Las tablas de un respaldo de Opus (`.bak`, o un `.zip` con un solo `.bak`)."""
    import pymssql  # solo en el equipo del administrador (grupo `importador`)

    with _bak_local(ruta) as bak:
        _asegurar_contenedor(conexion)
        en_contenedor = f"{_CARPETA_EN_CONTENEDOR}/{uuid.uuid4().hex}.bak"
        _docker("exec", conexion.contenedor, "mkdir", "-p", _CARPETA_EN_CONTENEDOR)
        _docker("cp", str(bak), f"{conexion.contenedor}:{en_contenedor}")
        base = f"opus_importar_{uuid.uuid4().hex[:12]}"
        try:
            return _leer_restaurado(pymssql, conexion, bak, en_contenedor, base)
        except pymssql.Error as error:
            raise ErrorDeSqlServer(f"SQL Server: {error}") from error
        finally:
            _docker("exec", conexion.contenedor, "rm", "-f", en_contenedor)


def _leer_restaurado(pymssql, conexion, bak: Path, en_contenedor: str, base: str) -> TablasOpus:
    with _conectar(pymssql, conexion) as cursor:
        # La identidad se lee del respaldo: al restaurar, la base recibe un fork nuevo.
        respaldo = _encabezado(cursor, en_contenedor)
        respaldo.update(Archivo=bak.name, Sha256=_sha256(bak))
        _restaurar(cursor, en_contenedor, base)
        try:
            cursor.execute(f"USE [{base}]")
            return TablasOpus(
                respaldo=respaldo,
                proyecto=_proyecto(cursor),
                renglones=_filas(cursor, _RENGLONES),
                recursos=_filas(cursor, _RECURSOS),
                componentes=_filas(cursor, _COMPONENTES),
                mano_de_obra=_filas(cursor, _MANO_DE_OBRA),
            )
        finally:
            cursor.execute("USE [master]")
            cursor.execute(
                f"ALTER DATABASE [{base}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                f"DROP DATABASE [{base}]"
            )


_RENGLONES = """
SELECT RenglonDePresupuestoId, RenglonPadreId, Indice, Nivel, TipoRenglonPresupuesto,
       ClaveDeRenglon, CAST(Descripcion AS nvarchar(max)) AS Descripcion, UnidadMedida,
       RecursoConceptoId, Cantidad, PrecioUnitario, Total
FROM RenglonDePresupuesto
"""

_RECURSOS = """
SELECT r.RecursoId, r.Clave, CAST(r.Descripcion AS nvarchar(max)) AS Descripcion, r.UnidadMedida,
       r.TipoRecurso, r.Composicion, r.CostoUnitario, n.Alias AS Naturaleza
FROM Recurso r LEFT JOIN NaturalezaDeRecurso n ON n.NaturalezaDeRecursoId = r.NaturalezaDeRecursoId
"""

_COMPONENTES = """
SELECT MatrizDeRecursosId, RecursoId, Cantidad, Total FROM RecursoComponente
"""

_MANO_DE_OBRA = """
SELECT RecursoId, SalarioBase, FactorDeSalarioReal FROM ManoDeObra
"""

_PROYECTO = """
SELECT p.ProyectoPropuestaId, CAST(p.Nombre AS nvarchar(max)) AS Nombre, h.HojaDePresupuestoId,
       h.RenglonRaizId, h.ImporteTotal,
       (SELECT TOP 1 CAST(Version AS nvarchar(50)) FROM DataBaseConfig) AS Version
FROM ProyectoPropuesta p JOIN HojaDePresupuesto h ON h.HojaDePresupuestoId = p.HojaDePresupuestoId
"""


def _proyecto(cursor) -> dict:
    filas = _filas(cursor, _PROYECTO)
    if len(filas) != 1:
        raise RespaldoInconsistente(
            f"El respaldo trae {len(filas)} proyectos con hoja de presupuesto; se esperaba uno."
        )
    return filas[0]


def _encabezado(cursor, bak: str) -> dict:
    filas = _filas(cursor, f"RESTORE HEADERONLY FROM DISK = N'{bak}'")
    if len(filas) != 1:
        raise RespaldoInconsistente(f"El .bak trae {len(filas)} respaldos; se esperaba uno.")
    campos = (
        "FamilyGUID",
        "RecoveryForkID",
        "BindingID",
        "DatabaseName",
        "DatabaseCreationDate",
        "BackupFinishDate",
    )
    return {campo: filas[0][campo] for campo in campos}


def _restaurar(cursor, bak: str, base: str) -> None:
    """RESTORE con MOVE de cada archivo lógico (Opus usa los mismos nombres en todas sus bases)."""
    mover = []
    for archivo in _filas(cursor, f"RESTORE FILELISTONLY FROM DISK = N'{bak}'"):
        sufijo = "ldf" if archivo["Type"] == "L" else "mdf"
        destino = f"{_CARPETA_DE_DATOS}/{base}_{archivo['FileId']}.{sufijo}"
        nombre = archivo["LogicalName"].replace("'", "''")
        mover.append(f"MOVE N'{nombre}' TO N'{destino}'")
    cursor.execute(f"RESTORE DATABASE [{base}] FROM DISK = N'{bak}' WITH {', '.join(mover)}")
    # RESTORE manda ~160 mensajes de actualización de versión; hay que agotarlos para que termine.
    while cursor.nextset():
        pass


def _filas(cursor, sql: str) -> list[dict]:
    cursor.execute(sql)
    filas = cursor.fetchall()
    while cursor.nextset():
        pass
    return filas


@contextmanager
def _conectar(pymssql, conexion: ConexionSqlServer) -> Iterator:
    limite = time.monotonic() + 60
    while True:
        try:
            # RESTORE no corre dentro de una transacción: autocommit.
            enlace = pymssql.connect(
                server="127.0.0.1",
                port=conexion.puerto,
                user="sa",
                password=conexion.contrasena,
                autocommit=True,
                login_timeout=5,
            )
            break
        except pymssql.OperationalError as error:
            if time.monotonic() > limite:
                raise ErrorDeSqlServer(
                    f"SQL Server no acepta conexiones en 127.0.0.1:{conexion.puerto}."
                ) from error
            time.sleep(2)
    try:
        yield enlace.cursor(as_dict=True)
    finally:
        enlace.close()


def _asegurar_contenedor(conexion: ConexionSqlServer) -> None:
    """Arranca el contenedor de SQL Server; si no existe, lo crea (sin volumen: no guarda nada)."""
    estado = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", conexion.contenedor],
        capture_output=True,
        text=True,
        check=False,
    )
    if estado.returncode == 0:
        if estado.stdout.strip() != "true":
            _docker("start", conexion.contenedor)
        return
    if conexion.acepta_eula.upper() != "Y":
        raise ErrorDeSqlServer(
            f"No existe el contenedor {conexion.contenedor}. Para crearlo hay que aceptar la "
            "licencia de SQL Server con MSSQL_ACCEPT_EULA=Y."
        )
    # La contraseña va por el ambiente del proceso, no en la línea de comandos.
    _docker(
        "run",
        "-d",
        "--name",
        conexion.contenedor,
        "-e",
        "ACCEPT_EULA=Y",
        "-e",
        f"MSSQL_PID={conexion.edicion}",
        "-e",
        "MSSQL_SA_PASSWORD",
        "-p",
        f"127.0.0.1:{conexion.puerto}:1433",
        "--memory",
        "2g",
        IMAGEN,
        ambiente={**os.environ, "MSSQL_SA_PASSWORD": conexion.contrasena},
    )


def _docker(*argumentos: str, ambiente: dict | None = None) -> None:
    if shutil.which("docker") is None:
        raise ErrorDeSqlServer("No se encontró docker; ¿está instalado Docker Desktop?")
    resultado = subprocess.run(
        ["docker", *argumentos], capture_output=True, text=True, check=False, env=ambiente
    )
    if resultado.returncode != 0:
        raise ErrorDeSqlServer(
            f"Falló `docker {argumentos[0]}`: {resultado.stderr.strip() or resultado.stdout}"
        )


@contextmanager
def _bak_local(ruta: Path) -> Iterator[Path]:
    """El `.bak` en disco: el mismo archivo, o el único `.bak` del zip en una carpeta temporal."""
    if ruta.suffix.lower() == ".bak":
        yield ruta
        return
    if not zipfile.is_zipfile(ruta):
        raise RespaldoInconsistente(f"{ruta.name} no es un .bak ni un .zip.")
    with zipfile.ZipFile(ruta) as comprimido:
        baks = [n for n in comprimido.namelist() if n.lower().endswith(".bak")]
        if len(baks) != 1:
            raise RespaldoInconsistente(
                f"{ruta.name} trae {len(baks)} archivos .bak; se esperaba uno."
            )
        with tempfile.TemporaryDirectory(prefix="opus-") as carpeta:
            destino = Path(carpeta) / Path(baks[0]).name
            with comprimido.open(baks[0]) as origen, destino.open("wb") as salida:
                shutil.copyfileobj(origen, salida, 1 << 20)
            yield destino


def _sha256(ruta: Path) -> str:
    resumen = hashlib.sha256()
    with ruta.open("rb") as archivo:
        for bloque in iter(lambda: archivo.read(1 << 20), b""):
            resumen.update(bloque)
    return resumen.hexdigest()
