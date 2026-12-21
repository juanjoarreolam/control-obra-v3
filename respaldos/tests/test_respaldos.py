"""Respaldo nocturno a R2: un diario cada noche y el primero de cada mes también como mensual.

La retención (30 días de diarios, 12 meses de mensuales) la aplican las reglas del bucket en R2,
no el cron: su llave escribe pero nunca borra (docs/respaldos.md).
"""

import re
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


def volcado_falso(destino: Path):
    destino.write_bytes(b"PGDMP respaldo de prueba")


def test_la_clave_lleva_la_fecha_en_utc_y_se_puede_leer_de_vuelta():
    # Las 21:00:05 del 14 en Ciudad de México son las 03:00:05 del 15 en UTC.
    momento = datetime(2026, 10, 14, 21, 0, 5, tzinfo=ZoneInfo("America/Mexico_City"))

    diario = r2.clave_para(momento)
    mensual = r2.clave_para(momento, r2.MENSUALES)

    assert diario == "diarios/control-obra-2026-10-15T030005Z.dump"
    assert mensual == "mensuales/control-obra-2026-10-15T030005Z.dump"
    assert r2.fecha_de(diario) == r2.fecha_de(mensual) == momento


def test_cada_noche_sube_un_diario_tal_como_lo_dejo_pg_dump():
    almacen = AlmacenEnMemoria([r2.clave_para(HORA_DEL_CRON, r2.MENSUALES)])
    manana = HORA_DEL_CRON + timedelta(days=1)

    subidos = r2.respaldar(almacen, volcado_falso, manana)

    assert subidos == [r2.clave_para(manana)]
    assert almacen.objetos[r2.clave_para(manana)] == b"PGDMP respaldo de prueba"


def test_el_primer_respaldo_del_mes_tambien_queda_como_mensual():
    almacen = AlmacenEnMemoria()

    subidos = r2.respaldar(almacen, volcado_falso, HORA_DEL_CRON)

    mensual = r2.clave_para(HORA_DEL_CRON, r2.MENSUALES)
    assert subidos == [r2.clave_para(HORA_DEL_CRON), mensual]
    assert almacen.objetos[mensual] == b"PGDMP respaldo de prueba"


def test_si_falto_el_dia_primero_el_mensual_es_el_primer_respaldo_del_mes():
    tres_de_mayo = datetime(2026, 5, 3, 9, 0, tzinfo=UTC)
    almacen = AlmacenEnMemoria([r2.clave_para(datetime(2026, 4, 1, 9, 0, tzinfo=UTC))])

    r2.respaldar(almacen, volcado_falso, tres_de_mayo)
    r2.respaldar(almacen, volcado_falso, tres_de_mayo + timedelta(days=1))

    mensuales = [c for c in almacen.listar() if c.startswith(r2.MENSUALES)]
    assert mensuales == [r2.clave_para(tres_de_mayo, r2.MENSUALES)]


def test_un_anio_de_noches_deja_un_mensual_por_mes_y_no_borra_nada():
    almacen = AlmacenEnMemoria()
    ahora = HORA_DEL_CRON
    for _ in range(365):
        r2.respaldar(almacen, volcado_falso, ahora)
        ahora += timedelta(days=1)

    diarios = [c for c in almacen.listar() if c.startswith(r2.DIARIOS)]
    mensuales = [r2.fecha_de(c) for c in almacen.listar() if c.startswith(r2.MENSUALES)]
    assert len(diarios) == 365
    assert len(mensuales) == 12
    assert all(fecha.day == 1 for fecha in mensuales)


def test_lo_que_no_es_un_respaldo_no_cuenta_como_mensual():
    ajenos = ["mensuales/notas.txt", "mensuales/control-obra-x.dump", "diarios/control-obra.dump"]
    almacen = AlmacenEnMemoria(ajenos)

    subidos = r2.respaldar(almacen, volcado_falso, HORA_DEL_CRON)

    assert r2.clave_para(HORA_DEL_CRON, r2.MENSUALES) in subidos


def test_si_pg_dump_falla_no_se_sube_nada():
    almacen = AlmacenEnMemoria()

    def volcado_roto(destino):
        raise RuntimeError("pg_dump terminó con error")

    with pytest.raises(RuntimeError):
        r2.respaldar(almacen, volcado_roto, HORA_DEL_CRON)

    assert almacen.listar() == []


def test_si_pg_dump_deja_un_archivo_vacio_no_se_sube_nada():
    almacen = AlmacenEnMemoria()

    with pytest.raises(RuntimeError, match="no dejó un archivo"):
        r2.respaldar(almacen, lambda destino: destino.touch(), HORA_DEL_CRON)

    assert almacen.listar() == []


def test_si_el_respaldo_nuevo_no_aparece_la_corrida_falla():
    class AlmacenQuePierde(AlmacenEnMemoria):
        def subir(self, archivo, clave):
            pass

    with pytest.raises(RuntimeError, match="no aparece"):
        r2.respaldar(AlmacenQuePierde(), volcado_falso, HORA_DEL_CRON)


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
