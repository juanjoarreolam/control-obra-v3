"""El núcleo del script que baja del SAT las facturas recibidas por cada empresa.

Con un SAT simulado, un reloj simulado y una carpeta temporal (`sat/tests/dobles.py`): ninguna
prueba toca el SAT, credenciales reales ni carpetas fuera de las temporales.
"""

from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from cfdi import lector
from sat.configuracion import Configuracion, Empresa
from sat.descarga import (
    EfirmaInservible,
    FallaDelSat,
    Reporte,
    SatNoContestoATiempo,
    SatSinRespuesta,
    descargar,
)
from sat.tests.dobles import CredencialesDePrueba, RelojSimulado, SatSimulado, cfdi

CIMA = "CIM150311QX2"
OBRA = "OBR180922LM7"


def _empresa(clave: str, rfc: str, arranque: date) -> Empresa:
    return Empresa(
        clave=clave,
        rfc=rfc,
        cer=Path(f"{clave}.cer"),
        key=Path(f"{clave}.key"),
        arranque=arranque,
    )


@pytest.fixture
def reloj():
    return RelojSimulado(datetime(2026, 11, 10, 2, 17))


@pytest.fixture
def sat(reloj):
    sat = SatSimulado(reloj)
    sat.contrasenas = {CIMA: "clave-de-cima-7Hq2", OBRA: "clave-de-obra-9Zt8"}
    return sat


@pytest.fixture
def credenciales():
    return CredencialesDePrueba({"CIMA": "clave-de-cima-7Hq2", "OBRA": "clave-de-obra-9Zt8"})


@pytest.fixture
def configuracion(tmp_path):
    return Configuracion(
        carpeta=tmp_path / "trabajo",
        app="https://obra.example.com",
        aviso=tmp_path / "aviso" / "estado.json",
        empresas=(_empresa("CIMA", CIMA, date(2026, 10, 1)),),
    )


@pytest.fixture
def correr(configuracion, sat, credenciales, reloj):
    """Una corrida del script a esa hora (por omisión, a la que marca el reloj); devuelve lo que
    reporta de cada empresa."""

    def corrida(cuando: datetime | None = None):
        if cuando is not None:
            reloj.ir_a(cuando)
        return descargar(configuracion, sat=sat, credenciales=credenciales, reloj=reloj)

    return corrida


def _archivo(configuracion) -> dict[str, bytes]:
    """El archivo de XML: el contenido de cada archivo, por su nombre."""
    carpeta = configuracion.carpeta / "archivo"
    return {a.name: a.read_bytes() for a in sorted(carpeta.iterdir())} if carpeta.exists() else {}


def test_la_primera_corrida_pide_desde_el_arranque_hasta_las_cero_horas_del_dia(correr, sat):
    correr(datetime(2026, 11, 10, 2, 17))

    assert sat.pedidas(CIMA) == [(datetime(2026, 10, 1), datetime(2026, 11, 10))]


def test_dos_corridas_en_dias_seguidos_piden_ventanas_que_se_traslapan_cinco_dias(correr, sat):
    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 11, 2, 17))

    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 11)),
    ]


def test_tras_nueve_dias_sin_correr_una_sola_solicitud_cubre_los_nueve_y_el_traslape(correr, sat):
    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 19, 7, 40))  # la máquina estuvo apagada

    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 19)),
    ]


def test_un_xml_que_el_lector_no_lee_se_guarda_con_el_nombre_que_trae(correr, sat, configuracion):
    # No se pierde ni detiene la ventana: al subirlo, la app dirá por qué no lo toma.
    cfdi_33 = cfdi("0c9f7a1b-4444-4c8e-9a41-444444444444", CIMA).replace(
        b'Version="4.0"', b'Version="3.3"'
    )
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), "0c9f7a1b-4444-4c8e-9a41-444444444444", cfdi_33)

    correr(datetime(2026, 11, 10, 2, 17))

    assert _archivo(configuracion) == {
        "0C9F7A1B-4444-4C8E-9A41-444444444444.xml": cfdi_33,
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml": sat.xml("5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"),
    }
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        "02:27 CIMA: 0c9f7a1b-4444-4c8e-9a41-444444444444.xml no se lee como CFDI 4.0 (Es un "
        "CFDI 3.3: solo se leen los CFDI 4.0.); se guardó con ese nombre.\n"
    ) in registro
    assert sat.pedidas(CIMA) == [(datetime(2026, 10, 1), datetime(2026, 11, 10))]


def test_un_pago_con_una_parcialidad_de_4301_cifras_se_guarda_como_el_que_no_se_lee(
    correr, sat, configuracion
):
    """`NumParcialidad` con más cifras de las que `int` lee lanzaba ValueError en vez del rechazo
    del lector: la descarga de la empresa fallaba a medio archivar el paquete y ese XML nunca se
    guardaba (hallazgo P4 de la revisión de los arreglos del 9 dic 2026)."""
    de_pago = "f6c1a8e3-5d2b-4c9f-b7e0-9a4d3c2b1f85"
    original = (Path(lector.__file__).parent / "tests" / "xml" / "pago.xml").read_bytes()
    pago = original.replace(b'NumParcialidad="1"', b'NumParcialidad="%s"' % (b"1" * 4301))
    assert pago != original
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), de_pago, pago)

    correr(datetime(2026, 11, 10, 2, 17))

    # El que sí se lee del mismo paquete queda con su UUID (control).
    assert _archivo(configuracion) == {
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml": sat.xml("5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"),
        f"{de_pago.upper()}.xml": pago,
    }
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        f"02:27 CIMA: {de_pago}.xml no se lee como CFDI 4.0 (NumParcialidad en DoctoRelacionado "
        f"no es un número: «{'1' * 4301}».); se guardó con ese nombre.\n"
    ) in registro


def test_un_xml_que_llega_en_dos_ventanas_traslapadas_queda_una_sola_vez(
    correr, sat, configuracion
):
    # Fechada en el traslape: viene en la ventana del 10 y otra vez en la del 11.
    sat.emitir(CIMA, datetime(2026, 11, 7, 12, 0), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    correr(datetime(2026, 11, 10, 2, 17))
    sat.emitir(CIMA, datetime(2026, 11, 10, 8, 45), "c9d8e7f6-3333-4c8e-9a41-333333333333")

    correr(datetime(2026, 11, 11, 2, 17))

    assert sat.descargados == ["S1_01", "S2_01"]
    assert sat.en_el_paquete("S2_01") == [  # el segundo paquete la vuelve a traer
        "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18.xml",
        "c9d8e7f6-3333-4c8e-9a41-333333333333.xml",
    ]
    assert _archivo(configuracion) == {
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml": sat.xml("5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"),
        "C9D8E7F6-3333-4C8E-9A41-333333333333.xml": sat.xml("c9d8e7f6-3333-4c8e-9a41-333333333333"),
    }


@pytest.fixture
def dos_empresas(configuracion):
    return replace(
        configuracion,
        empresas=(
            _empresa("CIMA", CIMA, date(2026, 10, 1)),
            _empresa("OBRA", OBRA, date(2026, 10, 20)),
        ),
    )


def test_cada_corrida_registra_lo_que_pidio_recogio_y_guardo_cada_empresa(
    dos_empresas, sat, credenciales, reloj
):
    sat.demoras[OBRA] = timedelta(minutes=31)  # lo de OBRA no está listo en la media hora
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(CIMA, datetime(2026, 11, 7, 12, 0), "a1b2c3d4-0000-4c8e-9a41-111111111111")
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), "b7e4f0a2-2222-4c8e-9a41-222222222222")

    reloj.ir_a(datetime(2026, 11, 10, 2, 17))
    descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)
    sat.emitir(CIMA, datetime(2026, 11, 10, 8, 45), "c9d8e7f6-3333-4c8e-9a41-333333333333")
    reloj.ir_a(datetime(2026, 11, 11, 2, 17))
    descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    registro = (dos_empresas.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert registro == (
        "Corrida del 2026-11-10 a las 02:17\n"
        "02:17 CIMA: pidió del 2026-10-01 00:00 al 2026-11-10 00:00 (solicitud S1).\n"
        "02:17 OBRA: pidió del 2026-10-20 00:00 al 2026-11-10 00:00 (solicitud S2).\n"
        "02:27 CIMA: bajó el paquete S1_01 en 0 segundos.\n"
        "02:27 CIMA: recogió la solicitud S1, con 1 paquete: guardó 2 XML nuevos.\n"
        "02:47 OBRA: la solicitud S2 sigue en proceso; la recoge la corrida siguiente.\n"
        "\n"
        "Corrida del 2026-11-11 a las 02:17\n"
        "02:17 CIMA: pidió del 2026-11-05 00:00 al 2026-11-11 00:00 (solicitud S3).\n"
        "02:17 OBRA: bajó el paquete S2_01 en 0 segundos.\n"
        "02:17 OBRA: recogió la solicitud S2, con 1 paquete: guardó 1 XML nuevo.\n"
        "02:17 OBRA: pidió del 2026-11-05 00:00 al 2026-11-11 00:00 (solicitud S4).\n"
        "02:27 CIMA: bajó el paquete S3_01 en 0 segundos.\n"
        "02:27 CIMA: recogió la solicitud S3, con 1 paquete: guardó 1 XML nuevo; 1 ya estaba "
        "en el archivo.\n"
        "02:47 OBRA: la solicitud S4 sigue en proceso; la recoge la corrida siguiente.\n"
        "\n"
    )


def test_ninguna_contrasena_queda_en_la_carpeta_del_script(dos_empresas, sat, credenciales, reloj):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")

    descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    # Control: cada empresa abrió el SAT con su contraseña, y la corrida dejó registro y estado.
    assert sat.efirmas[CIMA].contrasena == "clave-de-cima-7Hq2"
    assert sat.efirmas[OBRA].contrasena == "clave-de-obra-9Zt8"
    escritos = {
        a.relative_to(dos_empresas.carpeta).as_posix(): a.read_bytes()
        for a in dos_empresas.carpeta.rglob("*")
        if a.is_file()
    }
    assert {"registro.txt", "solicitudes.json"} <= escritos.keys()
    assert b"CIMA" in escritos["registro.txt"]
    for nombre, contenido in escritos.items():
        for contrasena in ("clave-de-cima-7Hq2", "clave-de-obra-9Zt8"):
            assert contrasena.encode() not in contenido, nombre


def test_verifica_cada_cinco_minutos_y_recoge_lo_que_esta_listo_a_la_media_hora(
    correr, sat, reloj, configuracion
):
    sat.demora = timedelta(minutes=30)
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")

    correr(datetime(2026, 11, 10, 2, 17))

    assert reloj.esperas == [timedelta(minutes=5)] * 6
    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]


def test_lo_que_no_esta_listo_en_media_hora_lo_recoge_la_corrida_siguiente(
    correr, sat, reloj, configuracion
):
    sat.demora = timedelta(minutes=31)
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")

    correr(datetime(2026, 11, 10, 2, 17))

    assert reloj.esperas == [timedelta(minutes=5)] * 6
    assert sat.descargados == []
    assert _archivo(configuracion) == {}

    correr(datetime(2026, 11, 11, 2, 17))

    # La de ayer se recoge antes de pedir: la ventana nueva ya arranca de donde acabó.
    assert sat.descargados == ["S1_01"]
    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]
    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 11)),
    ]


def test_otra_corrida_el_mismo_dia_no_repite_la_ventana_que_sigue_pendiente(
    correr, sat, configuracion
):
    # El SAT limita las solicitudes con los mismos parámetros: una igual no se vuelve a pedir.
    sat.demora = timedelta(hours=8)
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    correr(datetime(2026, 11, 10, 2, 17))

    correr(datetime(2026, 11, 10, 9, 5))  # a mano, antes de que el SAT termine

    assert sat.pedidas(CIMA) == [(datetime(2026, 10, 1), datetime(2026, 11, 10))]

    correr(datetime(2026, 11, 10, 11, 0))  # ya terminó: la recoge y pide lo que sigue

    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]
    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 10)),
    ]


def test_con_el_arranque_en_el_dia_de_la_corrida_no_hay_ventana_que_pedir(
    configuracion, sat, credenciales, reloj
):
    # El SAT no acepta una ventana vacía; la primera se pide al día siguiente.
    configuracion = replace(configuracion, empresas=(_empresa("CIMA", CIMA, date(2026, 11, 10)),))
    reloj.ir_a(datetime(2026, 11, 10, 18, 40))
    descargar(configuracion, sat=sat, credenciales=credenciales, reloj=reloj)

    assert sat.pedidas(CIMA) == []

    reloj.ir_a(datetime(2026, 11, 11, 2, 17))
    descargar(configuracion, sat=sat, credenciales=credenciales, reloj=reloj)

    assert sat.pedidas(CIMA) == [(datetime(2026, 11, 10), datetime(2026, 11, 11))]


def test_guarda_cada_xml_de_todos_los_paquetes_por_su_uuid(correr, sat, configuracion):
    # Tres facturas en paquetes de a dos: el segundo paquete también se descarga.
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(CIMA, datetime(2026, 10, 29, 17, 5), "a1b2c3d4-0000-4c8e-9a41-111111111111")
    sat.emitir(CIMA, datetime(2026, 11, 9, 23, 58), "b7e4f0a2-2222-4c8e-9a41-222222222222")

    correr(datetime(2026, 11, 10, 2, 17))

    assert sat.descargados == ["S1_01", "S1_02"]
    assert _archivo(configuracion) == {
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml": sat.xml("5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"),
        "A1B2C3D4-0000-4C8E-9A41-111111111111.xml": sat.xml("a1b2c3d4-0000-4c8e-9a41-111111111111"),
        "B7E4F0A2-2222-4C8E-9A41-222222222222.xml": sat.xml("b7e4f0a2-2222-4c8e-9a41-222222222222"),
    }


def test_un_paquete_ya_guardado_no_se_vuelve_a_bajar_la_noche_siguiente(correr, sat, configuracion):
    # El SAT deja bajar cada paquete 2 veces: el que ya está en el archivo no gasta la segunda.
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(CIMA, datetime(2026, 10, 29, 17, 5), "a1b2c3d4-0000-4c8e-9a41-111111111111")
    sat.emitir(CIMA, datetime(2026, 11, 3, 8, 15), "b7e4f0a2-2222-4c8e-9a41-222222222222")
    sat.fallan["S1_02"] = [SatNoContestoATiempo(900)]  # el segundo no termina en su tope

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert sat.descargados == ["S1_01"]
    assert reportes["CIMA"].fallas == [
        "la descarga del paquete S1_02 no terminó en 900 segundos, que es el tope del script y no "
        "una falla del SAT; no se reintenta esta noche: el SAT deja bajar cada paquete 2 veces. "
        "La ventana no avanza; la corrida siguiente lo intenta otra vez."
    ]
    # Los dos XML del primer paquete ya están en el archivo: cuentan esa misma noche.
    assert (reportes["CIMA"].nuevos, reportes["CIMA"].recogidas) == (2, 0)

    reportes = correr(datetime(2026, 11, 11, 2, 17))

    assert sat.descargados == ["S1_01", "S1_02"]  # el primero, una sola vez en total
    assert reportes["CIMA"].nuevos == 1
    # El registro no le cuelga al paquete de anoche el XML de hoy.
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        "02:17 CIMA: bajó el paquete S1_02 en 0 segundos.\n"
        "02:17 CIMA: recogió la solicitud S1, con 2 paquetes (1 ya guardado en una corrida "
        "anterior): guardó 1 XML nuevo.\n"
    ) in registro
    assert _archivo(configuracion) == {
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml": sat.xml("5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"),
        "A1B2C3D4-0000-4C8E-9A41-111111111111.xml": sat.xml("a1b2c3d4-0000-4c8e-9a41-111111111111"),
        "B7E4F0A2-2222-4C8E-9A41-222222222222.xml": sat.xml("b7e4f0a2-2222-4c8e-9a41-222222222222"),
    }
    # La ventana avanzó: la nueva arranca del fin de S1 menos el traslape.
    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 11)),
    ]


def test_el_registro_anota_cuanto_tardo_en_bajar_cada_paquete(correr, sat, configuracion):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(CIMA, datetime(2026, 10, 29, 17, 5), "a1b2c3d4-0000-4c8e-9a41-111111111111")
    sat.emitir(CIMA, datetime(2026, 11, 3, 8, 15), "b7e4f0a2-2222-4c8e-9a41-222222222222")
    sat.tardan = {"S1_01": timedelta(seconds=95), "S1_02": timedelta(seconds=4)}

    correr(datetime(2026, 11, 10, 2, 17))

    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        "02:28 CIMA: bajó el paquete S1_01 en 95 segundos.\n"
        "02:28 CIMA: bajó el paquete S1_02 en 4 segundos.\n"
        "02:28 CIMA: recogió la solicitud S1, con 2 paquetes: guardó 3 XML nuevos.\n"
    ) in registro


# Cuando el SAT falla.

UN_MINUTO, CINCO, QUINCE = timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)


def test_si_el_sat_no_contesta_reintenta_al_minuto_a_los_5_y_a_los_15_y_luego_lo_deja(
    correr, sat, reloj
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    correr(datetime(2026, 11, 10, 2, 17))  # descargó hasta el 10
    sat.llamadas.clear()
    sat.sin_respuesta[CIMA] = 4  # el intento y sus tres reintentos

    reportes = correr(datetime(2026, 11, 11, 2, 17))

    assert sat.llamadas == [(CIMA, "solicitar")] * 4
    assert reloj.esperas == [UN_MINUTO, CINCO, QUINCE]
    assert reportes["CIMA"].fallas == [
        "el SAT no contestó ni tras 3 reintentos (sin conexión); la ventana no avanza."
    ]

    correr(datetime(2026, 11, 12, 2, 17))

    # La ventana no avanzó: la corrida siguiente pide desde el mismo inicio que la que falló.
    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 12)),
    ]


def test_si_el_sat_contesta_en_un_reintento_la_corrida_sigue_sin_reportar_falla(
    correr, sat, reloj, configuracion
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.sin_respuesta[CIMA] = 2

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert sat.llamadas[:4] == [(CIMA, "solicitar")] * 3 + [(CIMA, "verificar")]
    assert reloj.esperas[:3] == [UN_MINUTO, CINCO, CINCO]  # el segundo 5 ya es la verificación
    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]
    assert reportes["CIMA"].fallas == []
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        "02:17 CIMA: el SAT no contestó (sin conexión); reintenta en 1 minuto.\n"
        "02:18 CIMA: el SAT no contestó (sin conexión); reintenta en 5 minutos.\n"
        "02:23 CIMA: pidió del 2026-10-01 00:00 al 2026-11-10 00:00 (solicitud S1).\n"
    ) in registro


def test_la_descarga_que_se_corta_en_su_ultimo_reintento_no_culpa_al_sat(correr, sat, reloj):
    # Tres veces sin conexión y, a la cuarta, no termina en su tope: el mensaje es el del tope.
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.fallan["S1_01"] = [SatSinRespuesta("sin conexión")] * 3 + [SatNoContestoATiempo(900)]

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert sat.llamadas.count((CIMA, "descargar")) == 4
    assert reloj.esperas[-3:] == [UN_MINUTO, CINCO, QUINCE]
    assert reportes["CIMA"].fallas == [
        "la descarga del paquete S1_01 no terminó en 900 segundos, que es el tope del script y no "
        "una falla del SAT; no se reintenta esta noche: el SAT deja bajar cada paquete 2 veces. "
        "La ventana no avanza; la corrida siguiente lo intenta otra vez."
    ]
    # Control: la que sigue sin conexión hasta el final sí es «ni tras 3 reintentos».
    sat.fallan["S1_01"] = [SatSinRespuesta("sin conexión")] * 4

    reportes = correr(datetime(2026, 11, 11, 2, 17))

    assert reportes["CIMA"].fallas == [
        "el SAT no contestó ni tras 3 reintentos (sin conexión); la ventana no avanza."
    ]


def test_la_solicitud_que_se_corta_en_su_ultimo_reintento_tampoco_se_da_por_no_contestada(
    correr, sat, reloj
):
    # A la cuarta, la solicitud sí salió y no regresó a tiempo: el SAT pudo registrarla.
    sat.fallan["solicitar"] = [SatSinRespuesta("sin conexión")] * 3 + [SatNoContestoATiempo(120)]

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert sat.llamadas == [(CIMA, "solicitar")] * 4
    assert reloj.esperas == [UN_MINUTO, CINCO, QUINCE]
    assert reportes["CIMA"].fallas == [
        "el SAT no contestó la solicitud a tiempo (no contestó en 120 segundos); no se reintenta "
        "esta noche: pudo registrarla, y pedirla otra vez igual gasta del límite de solicitudes "
        "idénticas. La ventana no avanza."
    ]


def test_una_empresa_que_falla_no_detiene_a_las_demas(dos_empresas, sat, credenciales, reloj):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), "b7e4f0a2-2222-4c8e-9a41-222222222222")
    sat.sin_respuesta[CIMA] = 99  # caído para CIMA toda la noche

    reloj.ir_a(datetime(2026, 11, 10, 2, 17))
    reportes = descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    assert sat.pedidas(CIMA) == []
    assert sat.pedidas(OBRA) == [(datetime(2026, 10, 20), datetime(2026, 11, 10))]
    assert list(_archivo(dos_empresas)) == ["B7E4F0A2-2222-4C8E-9A41-222222222222.xml"]
    assert len(reportes["CIMA"].fallas) == 1
    assert reportes["OBRA"].fallas == []


def _paquete_danado(sat):
    sat.danados.add("S1_01")  # el de CIMA, que pide primero


def _respuesta_inesperada(sat):
    sat.rechaza[CIMA] = KeyError("IdSolicitud")  # satcfdi contestó sin lo que se le pidió


@pytest.mark.parametrize(
    ("estropear", "que_paso"),
    [
        (_paquete_danado, "BadZipFile: File is not a zip file"),
        (_respuesta_inesperada, "KeyError: 'IdSolicitud'"),
    ],
    ids=["paquete dañado", "respuesta inesperada"],
)
def test_algo_inesperado_en_una_empresa_es_su_falla_y_las_demas_siguen(
    dos_empresas, sat, credenciales, reloj, estropear, que_paso
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), "b7e4f0a2-2222-4c8e-9a41-222222222222")
    estropear(sat)

    reloj.ir_a(datetime(2026, 11, 10, 2, 17))
    reportes = descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    assert reportes["CIMA"].fallas == [
        f"falló algo que no se esperaba ({que_paso}); se reintenta en la corrida siguiente."
    ]
    # Control: OBRA descargó en la misma corrida.
    assert reportes["OBRA"] == Reporte(recogidas=1, nuevos=1)
    assert list(_archivo(dos_empresas)) == ["B7E4F0A2-2222-4C8E-9A41-222222222222.xml"]

    sat.danados.clear()
    sat.rechaza.clear()
    reloj.ir_a(datetime(2026, 11, 11, 2, 17))
    descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    # La noche siguiente, lo de CIMA llega: no se perdió nada.
    assert "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml" in _archivo(dos_empresas)


def test_un_corte_a_media_escritura_deja_entero_el_estado_de_las_solicitudes(
    correr, sat, configuracion, monkeypatch
):
    sat.demora = timedelta(days=3)  # la primera noche queda pendiente
    correr(datetime(2026, 11, 10, 2, 17))
    solicitudes = configuracion.carpeta / "solicitudes.json"
    antes = solicitudes.read_text(encoding="utf-8")

    def a_medias(ruta, contenido, *argumentos, **opciones):
        datos = contenido.encode() if isinstance(contenido, str) else contenido
        with open(ruta, "wb") as archivo:
            archivo.write(datos[: len(datos) // 2])
        raise OSError("se fue la luz")

    with monkeypatch.context() as cortes:
        cortes.setattr(Path, "write_text", a_medias)
        cortes.setattr(Path, "write_bytes", a_medias)
        # Pide la ventana del 11 y, al anotarla, se corta.
        reportes = correr(datetime(2026, 11, 11, 2, 17))

    assert reportes["CIMA"].fallas == [
        "falló algo que no se esperaba (OSError: se fue la luz); se reintenta en la corrida "
        "siguiente."
    ]
    assert solicitudes.read_text(encoding="utf-8") == antes


def test_otra_cosa_que_el_sat_no_acepta_se_reporta_tal_cual_sin_reintentar(
    dos_empresas, sat, credenciales, reloj
):
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), "b7e4f0a2-2222-4c8e-9a41-222222222222")
    no_acepta = "El SAT no aceptó la solicitud: 5002 Se agotó las solicitudes de por vida."
    sat.rechaza[CIMA] = FallaDelSat(no_acepta)

    reloj.ir_a(datetime(2026, 11, 10, 2, 17))
    reportes = descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    assert [operacion for rfc, operacion in sat.llamadas if rfc == CIMA] == ["solicitar"]
    assert reportes["CIMA"] == Reporte(fallas=[no_acepta])
    assert list(_archivo(dos_empresas)) == ["B7E4F0A2-2222-4C8E-9A41-222222222222.xml"]


def test_sin_informacion_en_la_ventana_la_ventana_avanza_y_no_es_falla(correr, sat, configuracion):
    # Ningún proveedor le facturó a CIMA en la ventana.
    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert reportes["CIMA"].fallas == []
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert "02:27 CIMA: recogió la solicitud S1: sin información en la ventana.\n" in registro

    correr(datetime(2026, 11, 11, 2, 17))

    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 11, 5), datetime(2026, 11, 11)),
    ]


@pytest.mark.parametrize(
    ("perdida", "contesta", "a_las"),
    [
        ("S1", "Rechazada", "02:22"),  # al verificarla
        ("S1", "Vencida", "02:22"),
        ("S1_01", "5007 No existe el paquete solicitado", "02:27"),  # al descargar, ya lista
    ],
)
def test_una_solicitud_perdida_se_vuelve_a_pedir_una_vez_con_el_inicio_un_segundo_despues(
    correr, sat, configuracion, perdida, contesta, a_las
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.perdidas[perdida] = contesta

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 10, 1, 0, 0, 1), datetime(2026, 11, 10)),
    ]
    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]
    assert reportes["CIMA"].fallas == []
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        f"{a_las} CIMA: la solicitud S1 se perdió ({contesta}); la pidió otra vez del "
        "2026-10-01 00:00:01 al 2026-11-10 00:00 (solicitud S2).\n"
    ) in registro

    correr(datetime(2026, 11, 11, 2, 17))

    # La ventana avanzó con la que se volvió a pedir.
    assert sat.pedidas(CIMA)[2:] == [(datetime(2026, 11, 5), datetime(2026, 11, 11))]


def test_una_solicitud_perdida_de_una_noche_a_otra_no_se_repite_si_la_ventana_nueva_la_cubre(
    correr, sat, configuracion
):
    # El SAT limita las solicitudes: esa noche se pide una sola.
    sat.demora = timedelta(hours=5)  # la de la primera noche no queda lista en la media hora
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    correr(datetime(2026, 11, 10, 2, 17))
    sat.perdidas["S1"] = "Vencida"

    reportes = correr(datetime(2026, 11, 11, 2, 17))

    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 10, 1), datetime(2026, 11, 11)),  # la nueva, que cubre a la perdida
    ]
    assert reportes["CIMA"].fallas == []
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert (
        "02:17 CIMA: la solicitud S1 se perdió (Vencida); no se vuelve a pedir: la cubre la "
        "solicitud S2.\n"
    ) in registro

    correr(datetime(2026, 11, 12, 2, 17))

    # Con la nueva llega lo de la perdida, y la ventana avanza.
    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]
    assert sat.pedidas(CIMA)[2:] == [(datetime(2026, 11, 6), datetime(2026, 11, 12))]


def test_una_perdida_que_la_ventana_nueva_no_cubre_se_vuelve_a_pedir(correr, sat):
    sat.demora = timedelta(days=3)
    correr(datetime(2026, 11, 10, 2, 17))  # S1, del 1 de octubre al 10, queda pendiente
    sat.demora = timedelta(minutes=10)
    correr(datetime(2026, 11, 11, 2, 17))  # S2, del 1 al 11, se recoge: descargada hasta el 11
    sat.perdidas["S1"] = "Vencida"

    correr(datetime(2026, 11, 12, 2, 17))

    # La nueva va del 6 al 12 y no cubre a la perdida: esa se vuelve a pedir.
    assert sat.pedidas(CIMA)[2:] == [
        (datetime(2026, 11, 6), datetime(2026, 11, 12)),
        (datetime(2026, 10, 1, 0, 0, 1), datetime(2026, 11, 10)),
    ]


def test_recoger_una_solicitud_vieja_despues_de_una_nueva_no_regresa_la_ventana(correr, sat):
    sat.demora = timedelta(days=2)
    correr(datetime(2026, 11, 10, 2, 17))  # S1, del 1 de octubre al 10, lista hasta el 12
    sat.demora = timedelta(minutes=10)
    correr(datetime(2026, 11, 11, 2, 17))  # S2, del 1 al 11, se recoge: descargada hasta el 11

    correr(datetime(2026, 11, 12, 2, 17))  # recoge S1, que acaba el 10

    # La ventana nueva sigue desde el 11, menos el traslape.
    assert sat.pedidas(CIMA)[2:] == [(datetime(2026, 11, 6), datetime(2026, 11, 12))]


def test_si_la_que_se_volvio_a_pedir_tambien_se_pierde_no_se_pide_otra_y_se_reporta(
    correr, sat, configuracion
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.perdidas["S1"] = "Rechazada"
    sat.perdidas["S2_01"] = "5007 No existe el paquete solicitado"

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert sat.pedidas(CIMA) == [
        (datetime(2026, 10, 1), datetime(2026, 11, 10)),
        (datetime(2026, 10, 1, 0, 0, 1), datetime(2026, 11, 10)),
    ]
    assert _archivo(configuracion) == {}
    assert reportes["CIMA"].fallas == [
        "la solicitud S2 se perdió otra vez (5007 No existe el paquete solicitado); la ventana "
        "no avanza."
    ]

    correr(datetime(2026, 11, 11, 2, 17))

    # La ventana no avanzó: la corrida siguiente pide desde el arranque.
    assert sat.pedidas(CIMA)[2:] == [(datetime(2026, 10, 1), datetime(2026, 11, 11))]


# La e.firma.


def _vencida(sat, credenciales):
    credenciales.vencen["CIMA"] = datetime(2026, 11, 10, 1, 0)  # una hora antes de la corrida


def _revocada(sat, credenciales):
    sat.rechaza[CIMA] = EfirmaInservible("304 Certificado Revocado o Caduco")


def _con_la_contrasena_mala(sat, credenciales):
    credenciales.contrasenas["CIMA"] = "clave-de-cima-7Hq3"


@pytest.mark.parametrize(
    ("estropear", "motivo", "llamadas"),
    [
        (_vencida, "venció el 2026-11-10 01:00", []),  # ni se usa
        (_revocada, "304 Certificado Revocado o Caduco", ["solicitar"]),
        (_con_la_contrasena_mala, "la contraseña no abre el .key", []),
    ],
)
def test_con_la_efirma_vencida_revocada_o_con_la_contrasena_mala_no_reintenta_y_lo_reporta(
    dos_empresas, sat, credenciales, reloj, estropear, motivo, llamadas
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), "b7e4f0a2-2222-4c8e-9a41-222222222222")
    estropear(sat, credenciales)

    reloj.ir_a(datetime(2026, 11, 10, 2, 17))
    reportes = descargar(dos_empresas, sat=sat, credenciales=credenciales, reloj=reloj)

    assert [operacion for rfc, operacion in sat.llamadas if rfc == CIMA] == llamadas
    assert UN_MINUTO not in reloj.esperas
    assert reportes["CIMA"].fallas == [f"la e.firma no sirve ({motivo}); no se reintenta."]
    assert reportes["CIMA"].efirma_inservible
    # Control: OBRA, con su e.firma buena, descargó en la misma corrida.
    assert list(_archivo(dos_empresas)) == ["B7E4F0A2-2222-4C8E-9A41-222222222222.xml"]
    assert reportes["OBRA"] == Reporte(recogidas=1, nuevos=1)


@pytest.mark.parametrize(
    ("vence", "por_vencer"),
    [
        (datetime(2026, 12, 10, 23, 59), date(2026, 12, 10)),  # en 30 días
        (datetime(2026, 12, 11, 0, 5), None),  # en 31
    ],
)
def test_una_efirma_que_vence_en_30_dias_o_menos_se_reporta_por_vencer_y_con_31_no(
    correr, sat, credenciales, configuracion, vence, por_vencer
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18")
    credenciales.vencen["CIMA"] = vence

    reportes = correr(datetime(2026, 11, 10, 2, 17))

    assert reportes["CIMA"].efirma_por_vencer == por_vencer
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    aviso = "02:17 CIMA: la e.firma vence el 2026-12-10, en 30 días.\n"
    assert (aviso in registro) == (por_vencer is not None)
    # Todavía sirve: descarga y no es falla.
    assert list(_archivo(configuracion)) == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18.xml"]
    assert reportes["CIMA"].fallas == []
