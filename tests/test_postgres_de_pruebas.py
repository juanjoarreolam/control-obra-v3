"""`scripts/postgres-de-pruebas.ps1` compara el zip de Postgres con la huella que guarda el repo
antes de descomprimirlo, y las pruebas entran con un rol propio que no es superusuario: la clave
del superusuario es al azar y solo la guarda un archivo del administrador, y la del rol solo vive en
los `.env`."""

import hashlib
import re
import uuid
from pathlib import Path

import psycopg
import pytest
from django.conf import settings

from tests.en_powershell import correr_en_powershell, funcion_de_powershell

GUION = Path(settings.BASE_DIR) / "scripts" / "postgres-de-pruebas.ps1"
TEXTO = GUION.read_text(encoding="utf-8-sig")
ROL = "control_obra_pruebas"


def _orden(nombre: str) -> str:
    """El cuerpo de una orden del `switch` del guion."""
    inicio = TEXTO.index(f"\n  '{nombre}' {{\n") + 1
    return TEXTO[inicio : TEXTO.index("\n  }\n", inicio) + 5]


def _funciones(*nombres: str) -> str:
    return "\n".join(funcion_de_powershell(TEXTO, nombre) for nombre in nombres)


@pytest.mark.parametrize(
    ("contenido", "sigue"), [("el zip de Postgres", True), ("otro zip", False)]
)
def test_un_zip_con_otra_huella_detiene_la_instalacion(tmp_path, contenido, sigue):
    zip_bajado = tmp_path / "postgres.zip"
    zip_bajado.write_text(contenido, encoding="utf-8")
    huella = hashlib.sha256(b"el zip de Postgres").hexdigest()

    resultado = correr_en_powershell(
        tmp_path,
        "$ErrorActionPreference = 'Stop'",
        funcion_de_powershell(GUION.read_text(encoding="utf-8-sig"), "Exigir-Huella"),
        f"Exigir-Huella '{zip_bajado}' '{huella}'",
        "Write-Host 'descomprime'",
    )

    assert ("descomprime" in resultado.stdout) is sigue, resultado.stdout + resultado.stderr
    assert (resultado.returncode == 0) is sigue


def test_instalar_compara_siempre_antes_de_descomprimir():
    texto = GUION.read_text(encoding="utf-8-sig")
    instalar = texto[texto.index("\n  'instalar' {") :]

    assert re.search(r"^\$HUELLA = '[0-9a-f]{64}'$", texto, re.MULTILINE)
    assert instalar.index("\n    Exigir-Huella $Zip $HUELLA\n") < instalar.index("tar.exe")


def test_cada_clave_nueva_es_al_azar_y_de_64_hex(tmp_path):
    resultado = correr_en_powershell(
        tmp_path, _funciones("Nueva-Clave"), "Nueva-Clave", "Nueva-Clave"
    )

    claves = resultado.stdout.split()
    assert len(claves) == 2, resultado.stdout + resultado.stderr
    assert all(re.fullmatch(r"[0-9a-f]{64}", clave) for clave in claves)
    assert claves[0] != claves[1]


def test_instalar_no_usa_la_clave_publicada():
    instalar = _orden("instalar")
    guarda = instalar.index("Guardar-Clave $CLAVE_DEL_SUPERUSUARIO (Nueva-Clave)")
    initdb = instalar.index("initdb.exe")

    assert guarda < initdb
    assert "--pwfile=$CLAVE_DEL_SUPERUSUARIO " in instalar[initdb:]
    assert "'control_obra' |" not in TEXTO
    # La de antes solo sirve para cambiarla en un cluster que ya existía.
    assert "CLAVE_DE_ANTES" not in instalar
    assert "$CLAVE_DE_ANTES" in _orden("rotar")
    # Y crea el rol de las pruebas en cuanto el cluster arranca.
    assert instalar.index("Sql-Del-Rol") > instalar.index("Arrancar")


def test_el_rol_de_las_pruebas_no_es_superusuario_ni_tiene_roles_del_servidor(tmp_path):
    resultado = correr_en_powershell(
        tmp_path, f"$ROL = '{ROL}'", _funciones("Sql-Del-Rol"), "Sql-Del-Rol 'abc123'"
    )

    sql = resultado.stdout
    assert (
        f"ALTER ROLE {ROL} LOGIN CREATEDB CREATEROLE NOSUPERUSER NOREPLICATION NOBYPASSRLS" in sql
    )
    assert "PASSWORD 'abc123'" in sql
    assert f"ALTER ROLE {ROL} SET createrole_self_grant = 'set, inherit';" in sql
    assert "DO $$ BEGIN" in sql and "END $$;" in sql
    assert not re.search(r"\bGRANT\b", sql, re.IGNORECASE)
    assert "pg_" not in sql.replace("pg_roles", "")


@pytest.fixture
def env_con_dobles(tmp_path):
    """La orden `env` con dobles de psql y de git: dos worktrees, uno con el settings de antes."""
    nuevo, viejo, sin_env = (tmp_path / n for n in ("nuevo", "viejo", "sin-env"))
    for carpeta, settings_py in [
        (nuevo, 'os.environ.get("POSTGRES_PRUEBAS_USER")'),
        (viejo, 'os.environ.get("POSTGRES_USER")'),
        (sin_env, ""),
    ]:
        (carpeta / "config").mkdir(parents=True)
        (carpeta / "config" / "settings.py").write_text(settings_py, encoding="utf-8")
    (nuevo / ".env").write_bytes(
        b"POSTGRES_DB=co_t29\r\nPOSTGRES_USER=control_obra\r\nPOSTGRES_PASSWORD=control_obra\r\n"
        b"POSTGRES_PRUEBAS_PORT=5433\r\nPOSTGRES_PRUEBAS_PASSWORD=la-de-antes\r\n"
    )
    (viejo / ".env").write_bytes(b"POSTGRES_DB=co_t30\nPOSTGRES_PRUEBAS_PORT=5433")
    sql = tmp_path / "sql.txt"

    def correr():
        return correr_en_powershell(
            tmp_path,
            "$ErrorActionPreference = 'Stop'",
            f"$ROL = '{ROL}'",
            _funciones("Nueva-Clave", "Poner-Variables"),
            "function Clave-Del-Superusuario { 'clave-del-superusuario' }",
            "function Correr-Sql([string]$clave, [string]$sql) {"
            f" Add-Content -LiteralPath '{sql}' \"$clave|$sql\" }}",
            f"function Worktrees {{ @('{nuevo}', '{viejo}', '{sin_env}') }}",
            "switch ('env') {",
            _orden("env"),
            "}",
        )

    class Dobles:
        pass

    dobles = Dobles()
    dobles.nuevo, dobles.viejo, dobles.sin_env, dobles.sql, dobles.correr = (
        nuevo,
        viejo,
        sin_env,
        sql,
        correr,
    )
    return dobles


def test_env_pone_el_rol_de_pruebas_en_cada_env_sin_mostrar_su_clave(env_con_dobles):
    resultado = env_con_dobles.correr()
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    [cambio] = env_con_dobles.sql.read_text(encoding="utf-8").splitlines()
    clave_del_super, _, sentencia = cambio.partition("|")
    [clave] = re.findall(rf"^ALTER ROLE {ROL} PASSWORD '([0-9a-f]{{64}})';$", sentencia)
    assert clave_del_super == "clave-del-superusuario"  # entra como el superusuario a cambiarla

    nuevo = (env_con_dobles.nuevo / ".env").read_bytes()
    assert nuevo == (
        b"POSTGRES_DB=co_t29\r\nPOSTGRES_USER=control_obra\r\nPOSTGRES_PASSWORD=control_obra\r\n"
        b"POSTGRES_PRUEBAS_PORT=5433\r\nPOSTGRES_PRUEBAS_PASSWORD=" + clave.encode() + b"\r\n"
        b"POSTGRES_PRUEBAS_USER=" + ROL.encode() + b"\r\n"
    )
    viejo = (env_con_dobles.viejo / ".env").read_bytes()
    assert viejo == (
        b"POSTGRES_DB=co_t30\nPOSTGRES_PRUEBAS_PORT=5433\n"
        b"POSTGRES_PRUEBAS_USER="
        + ROL.encode()
        + b"\nPOSTGRES_PRUEBAS_PASSWORD="
        + clave.encode()
        + b"\n"
    )
    # Ni la clave nueva ni la del superusuario salen en la consola ni en un .env.
    assert clave not in resultado.stdout + resultado.stderr
    assert b"clave-del-superusuario" not in nuevo + viejo
    assert str(env_con_dobles.nuevo) in resultado.stdout  # control: sí dice a cuáles se la puso


def test_env_avisa_de_la_rama_con_el_settings_de_antes(env_con_dobles):
    resultado = env_con_dobles.correr()

    avisos = [r for r in resultado.stdout.splitlines() if "no lee POSTGRES_PRUEBAS_USER" in r]
    assert len(avisos) == 1, resultado.stdout + resultado.stderr
    salida = resultado.stdout
    assert salida.index(str(env_con_dobles.viejo)) < salida.index(avisos[0])
    assert "fallan al autenticar hasta que traiga main" in avisos[0]
    assert f"sin .env: {env_con_dobles.sin_env}" in salida
    assert not (env_con_dobles.sin_env / ".env").exists()


def _rotar(tmp_path, confirma):
    """La orden `rotar` con dobles de psql: dos bases test_* y una que no es de pruebas; la segunda
    tiene una conexión abierta."""
    sql = tmp_path / "sql.txt"
    resultado = correr_en_powershell(
        tmp_path,
        "$ErrorActionPreference = 'Stop'",
        f"$ROL = '{ROL}'; $SUPERUSUARIO = 'control_obra'; $CLAVE_DE_ANTES = 'control_obra'",
        f"$CLAVE_DEL_SUPERUSUARIO = '{tmp_path / 'clave-del-superusuario.txt'}'",
        _funciones("Nueva-Clave", "Guardar-Clave", "Clave-Del-Superusuario", "Sql-Del-Rol"),
        "function Esta-Arriba { $true }",
        f"function Read-Host {{ '{confirma}' }}",
        "function Correr-Sql([string]$clave, [string]$sql) {",
        f"  Add-Content -LiteralPath '{sql}' \"$clave|$($sql -replace '\\r?\\n', ' ')\"",
        "  if ($sql -like 'SELECT datname*') { return @('test_co_t29', 'test_co_t29_gw0') }",
        "  if ($sql -like '*test_co_t29_gw0*') { throw 'tiene conexiones' }",
        "}",
        "switch ('rotar') {",
        _orden("rotar"),
        "}",
    )
    llamadas = sql.read_text(encoding="utf-8").splitlines() if sql.exists() else []
    return resultado, [llamada.split("|", 1) for llamada in llamadas]


def test_rotar_cambia_la_clave_publicada_del_superusuario_sin_mostrar_la_nueva(tmp_path):
    resultado, llamadas = _rotar(tmp_path, "no")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    guardada = (tmp_path / "clave-del-superusuario.txt").read_text(encoding="utf-8")
    assert re.fullmatch(r"[0-9a-f]{64}", guardada)
    assert llamadas[0] == ["control_obra", f"ALTER ROLE control_obra PASSWORD '{guardada}';"]
    # Lo demás, ya con la nueva: el rol de las pruebas, sin superusuario.
    assert {clave for clave, _ in llamadas[1:]} == {guardada}
    assert "NOSUPERUSER" in llamadas[1][1]
    assert guardada not in resultado.stdout + resultado.stderr
    assert not (tmp_path / "clave-del-superusuario.txt.nueva").exists()


@pytest.mark.parametrize(("confirma", "borra"), [("sí", True), ("no", False)])
def test_rotar_borra_las_bases_de_pruebas_solo_si_se_confirma_y_sin_forzar(
    tmp_path, confirma, borra
):
    resultado, llamadas = _rotar(tmp_path, confirma)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    borradas = [sentencia for _, sentencia in llamadas if sentencia.startswith("DROP")]
    if borra:
        assert borradas == ['DROP DATABASE "test_co_t29";', 'DROP DATABASE "test_co_t29_gw0";']
        assert "borrada test_co_t29\n" in resultado.stdout
        assert "test_co_t29_gw0 sigue (tiene conexiones)" in resultado.stdout
    else:
        assert borradas == []
        assert "ninguna." in resultado.stdout  # «No borré ninguna.» (la consola cambia la é)
    assert "FORCE" not in "".join(sentencia for _, sentencia in llamadas)


# Conectado como el rol de las pruebas (en local, tras `rotar` y `env`): lo que es del servidor no
# lo puede hacer. En el CI las pruebas entran como superusuario, y se saltan.
_COMO_EL_ROL = pytest.mark.skipif(
    settings.DATABASES["default"]["USER"] != ROL, reason=f"solo conectado como {ROL}"
)


def _conectar(**cambios):
    base = settings.DATABASES["default"]
    datos = {
        "host": base["HOST"],
        "port": base["PORT"],
        "user": base["USER"],
        "password": base["PASSWORD"],
        "dbname": "postgres",
    }
    return psycopg.connect(**(datos | cambios), autocommit=True)


@_COMO_EL_ROL
@pytest.mark.parametrize(
    "sentencia",
    [
        "COPY (SELECT 1) TO PROGRAM 'cmd'",
        "CREATE ROLE x SUPERUSER",
        f"GRANT pg_execute_server_program TO {ROL}",
        "ALTER SYSTEM SET work_mem = '64MB'",
    ],
)
def test_el_rol_de_pruebas_no_puede_lo_del_servidor(sentencia):
    with _conectar() as conexion, pytest.raises(psycopg.errors.InsufficientPrivilege) as error:
        conexion.execute(sentencia)

    assert "permission denied" in str(error.value)


@_COMO_EL_ROL
def test_el_rol_de_pruebas_si_crea_bases():
    nombre = f"test_rol_{uuid.uuid4().hex[:8]}"
    with _conectar() as conexion:
        conexion.execute(f'CREATE DATABASE "{nombre}"')
        conexion.execute(f'DROP DATABASE "{nombre}"')


@_COMO_EL_ROL
def test_la_clave_publicada_ya_no_entra_como_superusuario():
    with pytest.raises(psycopg.OperationalError, match="password authentication failed"):
        _conectar(user="control_obra", password="control_obra").close()
