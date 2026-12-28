"""Respaldo nocturno a R2: un diario cada noche y el primero de cada mes también como mensual.

La retención (30 días de diarios, 12 meses de mensuales) la aplican las reglas del bucket en R2,
no el cron: su llave escribe pero nunca borra (docs/respaldos.md). La huella de cada respaldo queda
registrada en la propia base, y solo un mensual registrado cuenta como el del mes.
"""

import hashlib
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from respaldos import r2

HORA_DEL_CRON = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)  # 03:00 en Ciudad de México


class AlmacenEnMemoria:
    """Un bucket que, como el de respaldos en R2, no deja borrar ni sobrescribir."""

    def __init__(self, claves=()):
        self.objetos = {clave: b"" for clave in claves}

    def listar(self):
        return sorted(self.objetos)

    def subir(self, archivo: Path, clave):
        assert clave not in self.objetos, f"{clave} sobrescribiría un respaldo"
        self.objetos[clave] = archivo.read_bytes()

    def bajar(self, clave, archivo: Path):
        archivo.write_bytes(self.objetos[clave])


class RegistroEnMemoria:
    """La tabla `respaldo_huella` de la base: cada respaldo que subió el cron, con su huella."""

    def __init__(self, nombres=(), falla=False):
        self.renglones = dict.fromkeys(nombres, "0" * 64)
        self.falla = falla

    def nombres(self):
        if self.falla:
            raise subprocess.CalledProcessError(1, ["psql"])
        return set(self.renglones)

    def anotar(self, huellas):
        for nombre, huella in huellas.items():
            assert nombre not in self.renglones, f"{nombre} ya tenía renglón"
            self.renglones[nombre] = huella


VOLCADO = b"PGDMP respaldo de prueba"
HUELLA = hashlib.sha256(VOLCADO).hexdigest()


def volcado_falso(destino: Path):
    destino.write_bytes(VOLCADO)


def test_la_clave_lleva_la_fecha_en_utc_y_se_puede_leer_de_vuelta():
    # Las 21:00:05 del 14 en Ciudad de México son las 03:00:05 del 15 en UTC.
    momento = datetime(2026, 10, 14, 21, 0, 5, tzinfo=ZoneInfo("America/Mexico_City"))

    diario = r2.clave_para(momento)
    mensual = r2.clave_para(momento, r2.MENSUALES)

    assert diario == "diarios/control-obra-2026-10-15T030005Z.dump"
    assert mensual == "mensuales/control-obra-2026-10-15T030005Z.dump"
    assert r2.fecha_de(diario) == r2.fecha_de(mensual) == momento


def test_cada_noche_sube_un_diario_tal_como_lo_dejo_pg_dump():
    mensual = r2.clave_para(HORA_DEL_CRON, r2.MENSUALES)
    almacen = AlmacenEnMemoria([mensual])
    manana = HORA_DEL_CRON + timedelta(days=1)

    subidos = r2.respaldar(almacen, volcado_falso, manana, registro=RegistroEnMemoria([mensual]))

    assert list(subidos) == [r2.clave_para(manana)]
    assert almacen.objetos[r2.clave_para(manana)] == VOLCADO


def test_el_primer_respaldo_del_mes_tambien_queda_como_mensual():
    almacen = AlmacenEnMemoria()
    registro = RegistroEnMemoria()

    subidos = r2.respaldar(almacen, volcado_falso, HORA_DEL_CRON, registro=registro)

    mensual = r2.clave_para(HORA_DEL_CRON, r2.MENSUALES)
    assert list(subidos) == [r2.clave_para(HORA_DEL_CRON), mensual]
    assert almacen.objetos[mensual] == VOLCADO
    # Comparten archivo y huella: un renglón por cada uno.
    assert registro.renglones == {r2.clave_para(HORA_DEL_CRON): HUELLA, mensual: HUELLA}


def test_si_falto_el_dia_primero_el_mensual_es_el_primer_respaldo_del_mes():
    tres_de_mayo = datetime(2026, 5, 3, 9, 0, tzinfo=UTC)
    almacen = AlmacenEnMemoria([r2.clave_para(datetime(2026, 4, 1, 9, 0, tzinfo=UTC))])

    registro = RegistroEnMemoria()
    r2.respaldar(almacen, volcado_falso, tres_de_mayo, registro=registro)
    r2.respaldar(almacen, volcado_falso, tres_de_mayo + timedelta(days=1), registro=registro)

    mensuales = [c for c in almacen.listar() if c.startswith(r2.MENSUALES)]
    assert mensuales == [r2.clave_para(tres_de_mayo, r2.MENSUALES)]


def test_un_anio_de_noches_deja_un_mensual_por_mes_y_no_borra_nada():
    almacen = AlmacenEnMemoria()
    registro = RegistroEnMemoria()
    ahora = HORA_DEL_CRON
    for _ in range(365):
        r2.respaldar(almacen, volcado_falso, ahora, registro=registro)
        ahora += timedelta(days=1)

    diarios = [c for c in almacen.listar() if c.startswith(r2.DIARIOS)]
    mensuales = [r2.fecha_de(c) for c in almacen.listar() if c.startswith(r2.MENSUALES)]
    assert len(diarios) == 365
    assert len(mensuales) == 12
    assert all(fecha.day == 1 for fecha in mensuales)
    assert len(registro.renglones) == 365 + 12


def test_lo_que_no_es_un_respaldo_no_cuenta_como_mensual():
    """Ni aunque tenga renglón en el registro."""
    ajenos = ["mensuales/notas.txt", "mensuales/control-obra-x.dump", "diarios/control-obra.dump"]
    almacen = AlmacenEnMemoria(ajenos)

    subidos = r2.respaldar(
        almacen, volcado_falso, HORA_DEL_CRON, registro=RegistroEnMemoria(ajenos)
    )

    assert r2.clave_para(HORA_DEL_CRON, r2.MENSUALES) in subidos


def test_si_pg_dump_falla_no_se_sube_nada():
    almacen = AlmacenEnMemoria()

    def volcado_roto(destino):
        raise RuntimeError("pg_dump terminó con error")

    registro = RegistroEnMemoria()
    with pytest.raises(RuntimeError):
        r2.respaldar(almacen, volcado_roto, HORA_DEL_CRON, registro=registro)

    assert almacen.listar() == []
    assert registro.renglones == {}


def test_si_pg_dump_deja_un_archivo_vacio_no_se_sube_nada():
    almacen = AlmacenEnMemoria()

    with pytest.raises(RuntimeError, match="no dejó un archivo"):
        r2.respaldar(
            almacen, lambda destino: destino.touch(), HORA_DEL_CRON, registro=RegistroEnMemoria()
        )

    assert almacen.listar() == []


def test_si_el_respaldo_nuevo_no_aparece_la_corrida_falla():
    class AlmacenQuePierde(AlmacenEnMemoria):
        def subir(self, archivo, clave):
            pass

    registro = RegistroEnMemoria()
    with pytest.raises(RuntimeError, match="no aparece"):
        r2.respaldar(AlmacenQuePierde(), volcado_falso, HORA_DEL_CRON, registro=registro)

    # El renglón va después de subir: un respaldo que no llegó no queda registrado.
    assert registro.renglones == {}


def test_listar_y_bajar_desde_la_linea_de_ordenes(tmp_path, capsys):
    clave = r2.clave_para(HORA_DEL_CRON)
    almacen = AlmacenEnMemoria()
    almacen.objetos[clave] = b"PGDMP"

    r2.main(["listar"], almacen)
    r2.main(["bajar", clave, str(tmp_path / "local.dump")], almacen)

    assert capsys.readouterr().out.splitlines()[0] == clave
    assert (tmp_path / "local.dump").read_bytes() == b"PGDMP"


def test_la_imagen_del_cron_va_fijada_por_su_huella():
    """Por etiqueta cambiaría sola entre un despliegue y otro, y es la que toca producción."""
    raiz = Path(r2.__file__).parent.parent
    bases = re.findall(
        r"^FROM (.*)$", (raiz / "respaldos" / "Dockerfile").read_text(encoding="utf-8"), re.M
    )
    [version] = re.findall(
        r'postgresMajorVersion: "(\d+)"', (raiz / "render.yaml").read_text(encoding="utf-8")
    )

    assert len(bases) == 1
    assert re.fullmatch(rf"postgres:{version}-trixie@sha256:[0-9a-f]{{64}}", bases[0]), bases[0]


def test_el_cron_no_usa_la_llave_de_r2_del_servicio_web(monkeypatch):
    monkeypatch.setenv("R2_ENDPOINT_URL", "https://0123abcd.r2.cloudflarestorage.com")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "llave-del-web")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "secreto-del-web")
    monkeypatch.setenv("R2_BUCKET", "control-obra")
    for nombre in ("BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"):
        monkeypatch.delenv(f"R2_RESPALDOS_{nombre}", raising=False)

    with pytest.raises(SystemExit, match="R2_RESPALDOS_"):
        r2.main(["listar"])


# ── La huella de cada respaldo, registrada en la base ─────────────────────────────────────────

DIC_21 = datetime(2026, 12, 21, 9, 0, 7, tzinfo=UTC)
MENSUAL_DE_DICIEMBRE = "mensuales/control-obra-2026-12-01T090003Z.dump"


def test_el_log_y_el_registro_traen_la_huella_del_respaldo_subido(monkeypatch, capsys):
    almacen = AlmacenEnMemoria([MENSUAL_DE_DICIEMBRE])
    registro = RegistroEnMemoria([MENSUAL_DE_DICIEMBRE])
    monkeypatch.setattr(r2, "volcar", volcado_falso)
    monkeypatch.setattr(r2, "_ahora", lambda: DIC_21)

    r2.main(["respaldar"], almacen, registro)

    diario = "diarios/control-obra-2026-12-21T090007Z.dump"
    [linea] = capsys.readouterr().out.splitlines()
    assert linea == f"Respaldo subido: {diario} sha256={HUELLA}"
    assert re.fullmatch(r"[0-9a-f]{64}", linea.rpartition("sha256=")[2])
    assert almacen.objetos[diario] == VOLCADO
    assert registro.renglones == {MENSUAL_DE_DICIEMBRE: "0" * 64, diario: HUELLA}


@pytest.mark.parametrize(("con_renglon", "sube_el_mensual"), [(False, True), (True, False)])
def test_solo_cuenta_el_mensual_del_mes_que_tiene_renglon(con_renglon, sube_el_mensual):
    almacen = AlmacenEnMemoria([MENSUAL_DE_DICIEMBRE])
    registro = RegistroEnMemoria([MENSUAL_DE_DICIEMBRE] if con_renglon else [])

    subidos = r2.respaldar(almacen, volcado_falso, DIC_21, registro=registro)

    mensual = "mensuales/control-obra-2026-12-21T090007Z.dump"
    assert (mensual in subidos) is sube_el_mensual
    assert "diarios/control-obra-2026-12-21T090007Z.dump" in subidos  # control: el diario sí


@pytest.mark.parametrize(
    ("ajeno", "ahora"),
    [
        # Con fecha posterior a la corrida: aunque sea de este mes, no es del cron.
        ("mensuales/control-obra-2027-03-15T000000Z.dump", datetime(2027, 3, 1, 9, tzinfo=UTC)),
        # Ya pasó su fecha, pero sin renglón tampoco cuenta.
        ("mensuales/control-obra-2027-03-15T000000Z.dump", datetime(2027, 3, 20, 9, tzinfo=UTC)),
        ("mensuales/control-obra-2026-12-01T000000Z.dump", DIC_21),
    ],
)
def test_un_mensual_que_no_subio_el_cron_no_frena_el_del_mes(ajeno, ahora):
    almacen = AlmacenEnMemoria([ajeno])

    subidos = r2.respaldar(almacen, volcado_falso, ahora, registro=RegistroEnMemoria())

    assert r2.clave_para(ahora, r2.MENSUALES) in subidos
    assert almacen.objetos[ajeno] == b""  # el otro sigue ahí, sin tocar


def test_un_mensual_registrado_con_fecha_posterior_a_la_corrida_no_cuenta():
    adelantado = "mensuales/control-obra-2027-03-15T000000Z.dump"
    primero_de_marzo = datetime(2027, 3, 1, 9, tzinfo=UTC)
    almacen = AlmacenEnMemoria([adelantado])

    subidos = r2.respaldar(
        almacen, volcado_falso, primero_de_marzo, registro=RegistroEnMemoria([adelantado])
    )

    assert r2.clave_para(primero_de_marzo, r2.MENSUALES) in subidos


def test_si_no_se_puede_leer_el_registro_sube_el_mensual_de_todas_formas(capsys):
    """Mejor un mensual de más que un mes sin él. Pasa también la primera noche, sin la tabla,
    aunque ya hubiera un mensual del mes: es uno más, que el candado guarda 365 días."""
    almacen = AlmacenEnMemoria([MENSUAL_DE_DICIEMBRE])
    registro = RegistroEnMemoria([MENSUAL_DE_DICIEMBRE], falla=True)

    subidos = r2.respaldar(almacen, volcado_falso, DIC_21, registro=registro)

    assert list(subidos) == [
        "diarios/control-obra-2026-12-21T090007Z.dump",
        "mensuales/control-obra-2026-12-21T090007Z.dump",
    ]
    assert "subo el mensual de todas formas" in capsys.readouterr().err


def test_si_la_clave_de_esta_noche_ya_existe_sube_con_un_sufijo_al_azar():
    """El candado del bucket no deja sobrescribirla: con la misma clave, la corrida fallaría."""
    apartada = "diarios/control-obra-2026-12-21T090007Z.dump"
    almacen = AlmacenEnMemoria([apartada, MENSUAL_DE_DICIEMBRE])
    registro = RegistroEnMemoria([MENSUAL_DE_DICIEMBRE])

    subidos = r2.respaldar(
        almacen, volcado_falso, DIC_21, registro=registro, sufijo=lambda: "3fa1c09b"
    )

    nueva = "diarios/control-obra-2026-12-21T090007Z-3fa1c09b.dump"
    assert list(subidos) == [nueva]
    assert almacen.objetos[nueva] == VOLCADO
    assert almacen.objetos[apartada] == b""
    assert r2.fecha_de(nueva) == DIC_21
    assert registro.renglones[nueva] == HUELLA


def test_el_sufijo_es_al_azar_y_de_ocho_hex():
    apartada = "diarios/control-obra-2026-12-21T090007Z.dump"
    almacen = AlmacenEnMemoria([apartada, MENSUAL_DE_DICIEMBRE])

    subidos = r2.respaldar(
        almacen, volcado_falso, DIC_21, registro=RegistroEnMemoria([MENSUAL_DE_DICIEMBRE])
    )

    [nueva] = subidos
    assert re.fullmatch(r"diarios/control-obra-2026-12-21T090007Z-[0-9a-f]{8}\.dump", nueva)


@pytest.mark.parametrize(
    "clave",
    [
        "diarios/control-obra-2026-12-21T090007Z-3fa1c09.dump",
        "diarios/control-obra-2026-12-21T090007Z-3FA1C09B.dump",
        "diarios/control-obra-2026-12-21T090007Z-3fa1c09b-1.dump",
    ],
)
def test_un_sufijo_que_no_es_de_ocho_hex_no_es_un_respaldo(clave):
    assert r2.fecha_de(clave) is None
    assert r2.fecha_de("diarios/control-obra-2026-12-21T090007Z-3fa1c09b.dump") == DIC_21


# Un psql de mentira: guarda la tabla en un JSON. Sin el archivo, la tabla no existe.
PSQL = r"""
import json, sys
from pathlib import Path

estado = Path(sys.argv[1])
opciones = sys.argv[2:]
variables = dict(o.removeprefix("--set=").split("=", 1) for o in opciones if o.startswith("--set="))
assert "--set=ON_ERROR_STOP=1" in opciones and "--no-psqlrc" in opciones, opciones
if "--file=-" in opciones:
    sql = sys.stdin.read()
    assert "--single-transaction" in opciones, opciones
    assert sql.index("CREATE TABLE IF NOT EXISTS public.respaldo_huella") < sql.index(
        "INSERT INTO public.respaldo_huella"
    ), sql
    tabla = json.loads(estado.read_text()) if estado.exists() else {}
    i = 0
    while f"nombre{i}" in variables:
        assert f":'nombre{i}'" in sql and f":'sha256_{i}'" in sql, sql
        tabla[variables[f"nombre{i}"]] = variables[f"sha256_{i}"]
        i += 1
    estado.write_text(json.dumps(tabla))
else:
    [orden] = [o for o in opciones if o.startswith("--command=")]
    assert orden == "--command=SELECT nombre FROM public.respaldo_huella", orden
    if not estado.exists():
        print('ERROR:  relation "public.respaldo_huella" does not exist', file=sys.stderr)
        sys.exit(1)
    print("\n".join(json.loads(estado.read_text())))
"""


@pytest.fixture
def registro_con_psql(tmp_path):
    doble = tmp_path / "psql.py"
    doble.write_text(PSQL, encoding="utf-8")
    registro = r2.RegistroEnLaBase([sys.executable, str(doble), str(tmp_path / "tabla.json")])
    registro.tabla = tmp_path / "tabla.json"
    return registro


def test_el_registro_en_la_base_crea_la_tabla_y_anota_un_renglon_por_respaldo(registro_con_psql):
    with pytest.raises(subprocess.CalledProcessError):
        registro_con_psql.nombres()  # control: aún no hay tabla

    r2.respaldar(AlmacenEnMemoria(), volcado_falso, DIC_21, registro=registro_con_psql)

    assert json.loads(registro_con_psql.tabla.read_text()) == {
        "diarios/control-obra-2026-12-21T090007Z.dump": HUELLA,
        "mensuales/control-obra-2026-12-21T090007Z.dump": HUELLA,
    }
    assert registro_con_psql.nombres() == {
        "diarios/control-obra-2026-12-21T090007Z.dump",
        "mensuales/control-obra-2026-12-21T090007Z.dump",
    }


def test_con_el_registro_en_la_base_la_noche_siguiente_no_repite_el_mensual(registro_con_psql):
    almacen = AlmacenEnMemoria()

    r2.respaldar(almacen, volcado_falso, DIC_21, registro=registro_con_psql)
    otra = r2.respaldar(
        almacen, volcado_falso, DIC_21 + timedelta(days=1), registro=registro_con_psql
    )

    assert list(otra) == ["diarios/control-obra-2026-12-22T090007Z.dump"]


@pytest.mark.django_db
def test_el_sql_del_registro_corre_en_postgres():
    """El de verdad, con psql en la imagen del cron, se prueba en la base de pruebas (la tabla se
    deshace con la transacción de la prueba)."""
    from django.db import connection

    def para_psycopg(sql):
        return re.sub(r":'(\w+)'", r"%(\1)s", sql)

    huellas = {"diarios/a.dump": "a" * 64, "mensuales/a.dump": "a" * 64}
    sql, variables = r2.sql_para_anotar(huellas)
    with connection.cursor() as cursor:
        cursor.execute(para_psycopg(sql), variables)
        cursor.execute(r2.LEER_LAS_HUELLAS)
        assert set(cursor.fetchall()) == {("diarios/a.dump",), ("mensuales/a.dump",)}
        cursor.execute(
            "SELECT table_schema, column_name, data_type, is_nullable FROM"
            " information_schema.columns WHERE table_name = 'respaldo_huella' ORDER BY column_name"
        )
        assert cursor.fetchall() == [
            ("public", "nombre", "text", "NO"),
            ("public", "sha256", "text", "NO"),
            ("public", "subido", "timestamp with time zone", "NO"),
        ]
