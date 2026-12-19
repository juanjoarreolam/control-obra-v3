"""La corrida de madrugada después de descargar: sube a la app lo que aún no le ha contestado y
deja el estado para el aviso; y «recordar», que lo lee en la sesión del administrador.

Con un SAT simulado, una app simulada, un cuadro de mensaje simulado y carpetas temporales
(`sat/tests/dobles.py`): ninguna prueba toca el SAT, la app, credenciales reales ni carpetas fuera
de las temporales.
"""

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from sat import aviso, corrida
from sat.configuracion import Configuracion, Empresa
from sat.descarga import FallaDelSat
from sat.subida import AppSinRespuesta, TokenRechazado
from sat.tests.dobles import (
    AppSimulada,
    CredencialesDePrueba,
    CuadroSimulado,
    RelojSimulado,
    SatSimulado,
    cfdi,
)

CIMA = "CIM150311QX2"
OBRA = "OBR180922LM7"


def _empresa(clave: str, rfc: str, arranque: date) -> Empresa:
    return Empresa(
        clave=clave, rfc=rfc, cer=Path(f"{clave}.cer"), key=Path(f"{clave}.key"), arranque=arranque
    )


def _uuid(n: int) -> str:
    return f"5f3c9a1e-7b2d-4c8e-9a41-{n:012d}"


def _nombre(n: int) -> str:
    """El nombre con que el archivo de XML guarda la factura `_uuid(n)`."""
    return f"{_uuid(n).upper()}.xml"


@pytest.fixture
def reloj():
    return RelojSimulado(datetime(2026, 11, 10, 2, 17))


@pytest.fixture
def sat(reloj):
    return SatSimulado(reloj)


@pytest.fixture
def app():
    return AppSimulada()


@pytest.fixture
def configuracion(tmp_path):
    return Configuracion(
        carpeta=tmp_path / "trabajo",
        app="https://obra.example.com",
        aviso=tmp_path / "aviso" / "estado.json",
        empresas=(
            _empresa("CIMA", CIMA, date(2026, 10, 1)),
            _empresa("OBRA", OBRA, date(2026, 10, 20)),
        ),
    )


@pytest.fixture
def credenciales():
    return CredencialesDePrueba({"CIMA": "clave-de-cima-7Hq2", "OBRA": "clave-de-obra-9Zt8"})


@pytest.fixture
def correr(configuracion, sat, credenciales, app, reloj):
    """Una corrida de madrugada a esa hora (por omisión, a la que marca el reloj)."""

    def correr_a_las(cuando: datetime | None = None) -> None:
        if cuando is not None:
            reloj.ir_a(cuando)
        corrida.correr(configuracion, sat=sat, credenciales=credenciales, app=app, reloj=reloj)

    return correr_a_las


# Lo que la app contesta «rechazada» a un XML que el lector sí lee.
RECHAZO = "No es una factura, un egreso ni un complemento de pago."


def _estado(configuracion) -> dict:
    """El estado para el aviso, como lo lee la cuenta del administrador."""
    return json.loads(configuracion.aviso.read_text(encoding="utf-8"))


# Subir.


@pytest.mark.parametrize(
    ("por_subir", "envios"), [(20, [20]), (21, [20, 1]), (40, [20, 20]), (41, [20, 20, 1])]
)
def test_sube_lo_descargado_en_envios_de_a_lo_mas_20(correr, sat, app, por_subir, envios):
    for n in range(por_subir):
        sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(n))

    correr(datetime(2026, 11, 10, 2, 17))

    assert [len(envio) for envio in app.envios] == envios
    assert sorted(nombre for envio in app.envios for nombre in envio) == [
        _nombre(n) for n in range(por_subir)
    ]


def test_la_app_simulada_no_acepta_un_envio_de_mas_de_20_como_la_de_verdad(app):
    envio = [(_nombre(n), cfdi(_uuid(n), CIMA)) for n in range(21)]

    with pytest.raises(AppSinRespuesta) as falla:
        app.subir(envio)
    assert str(falla.value) == "contestó 400: el envío trae 21 comprobantes"
    # Con 20, los acepta (control).
    assert [c.que_paso for c in app.subir(envio[:20])] == ["nueva"] * 20


def test_si_falla_el_segundo_envio_queda_entregado_el_primero(correr, sat, app, configuracion):
    for n in range(21):
        sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(n))
    app.fallan[2] = AppSinRespuesta("contestó 502")

    correr(datetime(2026, 11, 10, 2, 17))

    assert [len(envio) for envio in app.envios] == [20, 1]
    entregadas = json.loads((configuracion.carpeta / "entregadas.json").read_text("utf-8"))
    assert sorted(entregadas) == [_nombre(n) for n in range(20)]
    assert _estado(configuracion)["app"]["mensajes"] == [
        "la app no respondió (contestó 502); queda 1 factura por subir para la corrida siguiente."
    ]


def test_lo_que_la_app_contesto_no_se_vuelve_a_enviar_sea_cual_sea_su_resultado(correr, sat, app):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), _uuid(2))
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    sat.emitir(OBRA, datetime(2026, 10, 26, 16, 20), _uuid(4))
    app.guardadas.add(_uuid(2).upper())  # la contesta repetida
    app.rechazadas[_nombre(3)] = RECHAZO
    app.omite.add(_nombre(4))  # contesta el envío, pero no el resultado de esta

    correr(datetime(2026, 11, 10, 2, 17))
    app.omite.clear()
    sat.emitir(CIMA, datetime(2026, 11, 10, 8, 45), _uuid(5))
    correr(datetime(2026, 11, 11, 2, 17))

    # La nueva, la repetida y la rechazada ya no se envían; la que no contestó, sí.
    assert app.envios == [
        [_nombre(1), _nombre(2), _nombre(3), _nombre(4)],
        [_nombre(4), _nombre(5)],
    ]


def test_lo_entregado_con_el_valor_viejo_sin_mostrar_no_tumba_la_corrida(
    correr, sat, app, configuracion
):
    """«sin_mostrar» (guardada sin mostrar) ya no lo contesta la app (ADR 0033), pero puede seguir
    en lo entregado de antes: la corrida lo lee y sigue."""
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), _uuid(2))
    configuracion.carpeta.mkdir(parents=True, exist_ok=True)
    entregadas = configuracion.carpeta / "entregadas.json"
    entregadas.write_text(json.dumps({_nombre(1): "sin_mostrar"}), encoding="utf-8")

    correr(datetime(2026, 11, 10, 2, 17))

    assert _nombre(2) in app.envios[-1]
    assert json.loads(entregadas.read_text("utf-8"))[_nombre(2)] == "nueva"
    assert _estado(configuracion)["app"]["mensajes"] == []


def test_si_la_app_no_responde_deja_de_enviar_y_la_corrida_siguiente_reintenta(correr, sat, app):
    for n in range(21):
        sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(n))
    app.sin_respuesta = 1

    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 11, 2, 17))

    primeros = [_nombre(n) for n in range(20)]
    assert app.envios == [primeros, primeros, [_nombre(20)]]


def test_si_la_app_rechaza_el_token_no_reintenta_y_lo_reporta(correr, sat, app, configuracion):
    for n in range(21):
        sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(n))
    app.rechaza_el_token = True

    correr(datetime(2026, 11, 10, 2, 17))

    assert app.envios == [[_nombre(n) for n in range(20)]]
    estado = _estado(configuracion)["app"]
    assert estado["token_rechazado"] is True
    assert estado["mensajes"] == [
        "la app rechazó el token (contestó 401); no se reintenta y quedan 21 facturas por subir."
    ]

    # Control: con el token bueno, la corrida siguiente sube todo y ya no lo reporta.
    app.rechaza_el_token = False
    correr(datetime(2026, 11, 11, 2, 17))

    assert [len(envio) for envio in app.envios[1:]] == [20, 1]
    estado = _estado(configuracion)["app"]
    assert estado["token_rechazado"] is False
    assert estado["mensajes"] == []


def test_el_registro_de_la_corrida_dice_que_subio_y_por_que_la_app_rechazo_alguna(
    correr, sat, app, configuracion
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), _uuid(2))
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    app.guardadas.add(_uuid(2).upper())
    app.rechazadas[_nombre(3)] = RECHAZO
    correr(datetime(2026, 11, 10, 2, 17))
    sat.emitir(CIMA, datetime(2026, 11, 10, 8, 45), _uuid(4))
    app.sin_respuesta = 1
    correr(datetime(2026, 11, 11, 2, 17))

    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    primera, segunda, _ = registro.split("\n\n")
    assert primera.endswith(
        "02:27 OBRA: recogió la solicitud S2, con 1 paquete: guardó 1 XML nuevo.\n"
        "02:27 app: envió 3 facturas: 1 nueva, 1 repetida y 1 rechazada.\n"
        f"02:27 app: {_nombre(3)}, rechazada: {RECHAZO}\n"
        "02:27 app: quedaron en resguardo 0 facturas."
    )
    assert segunda.endswith(
        "02:27 app: quedaron en resguardo 0 facturas.\n"
        "02:27 app: la app no respondió (sin conexión: ConnectionError); queda 1 factura por "
        "subir para la corrida siguiente."
    )


# Lo de un receptor que no es empresa de la app: no se envía (así su emisor no pasa por el
# servidor) y queda por reintentar. El script baja lo que recibe cada empresa de su configuración,
# así que casi siempre es un alta que falta.


def test_lo_de_una_empresa_sin_alta_no_se_envia_y_entra_la_noche_siguiente_al_alta(
    correr, sat, app
):
    app.empresas.discard(OBRA)  # falta darla de alta en la app
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))

    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 11, 2, 17))
    app.empresas.add(OBRA)  # el administrador la da de alta
    correr(datetime(2026, 11, 12, 2, 17))
    correr(datetime(2026, 11, 13, 2, 17))

    # La de CIMA queda entregada la primera noche y no se reenvía (control); la de OBRA no se
    # envía hasta que hay alta, entra, y ya no.
    assert app.envios == [[_nombre(1)], [_nombre(3)]]
    assert sorted(app.guardadas) == [_uuid(1).upper(), _uuid(3).upper()]


def test_el_estado_cuenta_lo_de_la_empresa_sin_alta_por_subir_por_reintentar_y_como_falla(
    correr, sat, app, configuracion
):
    cfdi_33 = cfdi(_uuid(2), CIMA).replace(b'Version="4.0"', b'Version="3.3"')
    app.empresas.discard(OBRA)
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), _uuid(2), cfdi_33)
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    sat.emitir(OBRA, datetime(2026, 10, 26, 16, 20), _uuid(4))

    correr(datetime(2026, 11, 10, 2, 17))

    estado = _estado(configuracion)
    assert {
        clave: (empresa["entregadas"], empresa["por_subir"], empresa["ultima_subida"])
        for clave, empresa in estado["empresas"].items()
    } == {"CIMA": (1, 0, "2026-11-10T02:17"), "OBRA": (0, 2, None)}
    # La de CFDI 3.3, que el lector no lee, no se envía ni cuenta.
    llaves = ("entregadas", "por_subir", "por_reintentar_sin_empresa", "mensajes")
    assert {llave: estado["app"][llave] for llave in llaves} == {
        "entregadas": 1,
        "por_subir": 2,
        "por_reintentar_sin_empresa": 0,
        "mensajes": [],
    }
    assert {clave: e["por_reintentar"] for clave, e in estado["empresas"].items()} == {
        "CIMA": 0,
        "OBRA": 2,
    }
    assert estado["app"]["fallas_seguidas"] == 1
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert "app: envió 1 factura: 1 nueva.\n" in registro
    assert "app: no se enviaron 2 facturas de empresas sin alta en la app.\n" in registro
    assert (
        f"app: {_nombre(2)}, no se envió: Es un CFDI 3.3: solo se leen los CFDI 4.0.\n" in registro
    )
    # La noche siguiente tampoco se envían las de OBRA, y la falla sigue (control).
    correr(datetime(2026, 11, 11, 2, 17))
    assert app.envios == [[_nombre(1)]]
    assert _estado(configuracion)["app"]["fallas_seguidas"] == 2


# El estado para el aviso.

PROVEEDOR = "MATERIALES DEL BAJIO"
RFC_DEL_PROVEEDOR = "MBA0904157T3"
# El SAT nombra sus solicitudes con un UUID; el último tramo de este tiene la forma de un RFC.
SOLICITUD = "0d4c6b0e-1f2a-4b3c-9d8e-abc123456def"


def _de_otro_proveedor(uuid: str, rfc_receptor: str) -> bytes:
    return (
        cfdi(uuid, rfc_receptor)
        .replace(b"MARIA ROSALES GOMEZ", PROVEEDOR.encode())
        .replace(b"ROGM750312K45", RFC_DEL_PROVEEDOR.encode())
        .replace(b'SubTotal="100.00"', b'SubTotal="48197.57"')
        .replace(b' Total="116.00"', b' Total="48213.57"')
    )


def test_el_estado_trae_fechas_cuentas_fallas_seguidas_y_mensajes_por_clave_sin_datos_de_facturas(
    correr, sat, app, credenciales, configuracion
):
    app.pares.add((CIMA, RFC_DEL_PROVEEDOR))  # un proveedor validado con pedidos de CIMA
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1), _de_otro_proveedor(_uuid(1), CIMA))
    sat.emitir(CIMA, datetime(2026, 10, 15, 9, 30), _uuid(2))
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    correr(datetime(2026, 11, 10, 2, 17))
    # La noche siguiente CIMA baja una más, pero la app no responde; el SAT no acepta lo de OBRA.
    sat.emitir(CIMA, datetime(2026, 11, 10, 8, 45), _uuid(4))
    sat.rechaza[OBRA] = FallaDelSat(
        f"El SAT no aceptó la verificación de {SOLICITUD}: 300 Usuario No Válido ({OBRA})."
    )
    credenciales.vencen["CIMA"] = datetime(2026, 12, 10, 23, 59)
    app.sin_respuesta = 1
    correr(datetime(2026, 11, 11, 2, 17))

    texto = configuracion.aviso.read_text(encoding="utf-8")
    assert json.loads(texto) == {
        "corrida": "2026-11-11T02:17",
        "empresas": {
            "CIMA": {
                "ultima_descarga": "2026-11-11T02:17",
                "ultima_subida": "2026-11-10T02:17",
                "descargadas": 1,
                "entregadas": 0,
                "por_subir": 1,
                "por_reintentar": 0,
                "fallas_seguidas": 0,
                "efirma_inservible": False,
                "efirma_vence": "2026-12-10",
                "mensajes": [],
            },
            "OBRA": {
                "ultima_descarga": "2026-11-10T02:17",
                "ultima_subida": "2026-11-10T02:17",
                "descargadas": 0,
                "entregadas": 0,
                "por_subir": 0,
                "por_reintentar": 0,
                "fallas_seguidas": 1,
                "efirma_inservible": False,
                "efirma_vence": None,
                "mensajes": [
                    "El SAT no aceptó la verificación de [UUID]: 300 Usuario No Válido ([RFC])."
                ],
            },
        },
        "app": {
            "ultima_subida": "2026-11-10T02:17",
            "entregadas": 0,
            "por_subir": 1,
            "por_reintentar_sin_empresa": 0,
            "fallas_seguidas": 1,
            "token_rechazado": False,
            "mensajes": [
                "la app no respondió (sin conexión: ConnectionError); queda 1 factura por subir "
                "para la corrida siguiente."
            ],
        },
    }
    # Control: la primera noche, la app sí recibió las facturas, con esos datos.
    assert sorted(app.guardadas) == [_uuid(n).upper() for n in (1, 2, 3)]
    sensibles = [CIMA, OBRA, RFC_DEL_PROVEEDOR, "ROGM750312K45", SOLICITUD, "48213.57", "116.00"]
    sensibles += [PROVEEDOR, "MARIA ROSALES GOMEZ", *(_uuid(n) for n in range(1, 5))]
    for sensible in sensibles:
        assert sensible.lower() not in texto.lower(), sensible


def test_con_el_estado_de_las_solicitudes_ilegible_sube_igual_y_lo_deja_en_el_estado(
    correr, sat, app, configuracion
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    app.sin_respuesta = 1  # la primera noche descarga, pero no sube
    correr(datetime(2026, 11, 10, 2, 17))
    (configuracion.carpeta / "solicitudes.json").write_text('{"CIMA": {"pend', encoding="utf-8")

    correr(datetime(2026, 11, 11, 2, 17))

    assert sat.pedidas(CIMA) == [(datetime(2026, 10, 1), datetime(2026, 11, 10))]  # no pidió
    assert app.envios[-1] == [_nombre(1)]  # pero subió lo que ya tenía
    estado = _estado(configuracion)
    assert estado["corrida"] == "2026-11-11T02:17"
    falla = (
        "la descarga no corrió (ValueError: solicitudes.json no se lee: Unterminated string "
        "starting at: line 1 column 11 (char 10))."
    )
    for clave in ("CIMA", "OBRA"):
        assert estado["empresas"][clave]["mensajes"] == [falla]
        assert estado["empresas"][clave]["fallas_seguidas"] == 1
    assert (estado["app"]["entregadas"], estado["app"]["fallas_seguidas"]) == (1, 0)
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert f"02:17 CIMA: {falla}\n" in registro


def test_con_lo_entregado_ilegible_la_corrida_descarga_y_lo_deja_en_el_estado(
    correr, sat, app, configuracion
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    correr(datetime(2026, 11, 10, 2, 17))
    (configuracion.carpeta / "entregadas.json").write_bytes(b"\xff\xfe")
    sat.emitir(CIMA, datetime(2026, 11, 10, 8, 45), _uuid(2))

    correr(datetime(2026, 11, 11, 2, 17))

    estado = _estado(configuracion)
    assert estado["corrida"] == "2026-11-11T02:17"
    assert estado["empresas"]["CIMA"]["descargadas"] == 1  # descargó
    assert estado["app"]["fallas_seguidas"] == 1
    assert estado["app"]["mensajes"] == [
        "la subida no corrió (ValueError: entregadas.json no se lee: 'utf-8' codec can't decode "
        "byte 0xff in position 0: invalid start byte)."
    ]


# Recordar.


@pytest.fixture
def cuadro():
    return CuadroSimulado()


@pytest.fixture
def recordar(configuracion, cuadro):
    """«Recordar» en la sesión del administrador: los textos de los cuadros que mostró."""

    def recordar_ahora() -> list[str]:
        cuadro.mostrados.clear()
        aviso.recordar(configuracion.aviso, cuadro)
        assert all(
            titulo == "Revisa el script de facturas del SAT" for titulo, _ in cuadro.mostrados
        )
        return [texto for _, texto in cuadro.mostrados]

    return recordar_ahora


def _el_sat_no_acepta_lo_de_cima(sat, app):
    sat.rechaza[CIMA] = FallaDelSat("El SAT no aceptó la solicitud: 300 Usuario No Válido.")


def _la_app_no_responde(sat, app):
    app.sin_respuesta = 99


@pytest.mark.parametrize(
    ("estropear", "renglon"),
    [
        (
            _el_sat_no_acepta_lo_de_cima,
            "CIMA: el SAT falló 3 noches seguidas. Lo último: El SAT no aceptó la solicitud: 300 "
            "Usuario No Válido.",
        ),
        (
            _la_app_no_responde,
            "La app falló 3 noches seguidas. Lo último: la app no respondió (sin conexión: "
            "ConnectionError); queda 1 factura por subir para la corrida siguiente.",
        ),
    ],
    ids=["el SAT", "la app"],
)
def test_recuerda_tras_tres_noches_seguidas_con_fallas_y_tras_dos_no(
    correr, sat, app, recordar, estropear, renglon
):
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    estropear(sat, app)

    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 11, 2, 17))

    assert recordar() == []

    correr(datetime(2026, 11, 12, 2, 17))

    [texto] = recordar()
    assert renglon in texto.splitlines()


def test_una_noche_sin_fallas_vuelve_a_empezar_la_cuenta(correr, sat, recordar):
    for dia, falla in [(10, True), (11, True), (12, False), (13, True), (14, True)]:
        sat.rechaza.clear()
        if falla:
            _el_sat_no_acepta_lo_de_cima(sat, None)
        correr(datetime(2026, 11, dia, 2, 17))

    assert recordar() == []

    # Control: con una noche más, son tres seguidas.
    correr(datetime(2026, 11, 15, 2, 17))

    assert len(recordar()) == 1


def test_varias_corridas_la_misma_noche_cuentan_una(correr, sat, recordar):
    _el_sat_no_acepta_lo_de_cima(sat, None)
    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 10, 7, 40))  # a mano, en la mañana
    correr(datetime(2026, 11, 10, 23, 55))
    correr(datetime(2026, 11, 11, 2, 17))

    assert recordar() == []

    # Control: la noche siguiente son tres.
    correr(datetime(2026, 11, 12, 2, 17))

    assert len(recordar()) == 1


def test_recuerda_en_cuanto_la_app_rechaza_el_token(correr, sat, app, recordar):
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    app.rechaza_el_token = True

    correr(datetime(2026, 11, 10, 2, 17))

    assert recordar() == [
        "Corrida del 2026-11-10 a las 02:17.\n"
        "\n"
        "La app rechazó el token (contestó 401); no se reintenta y queda 1 factura por subir. "
        "Genera otro en «Subir facturas» y guárdalo en la cuenta del script."
    ]

    # Control: con el token bueno, la noche siguiente ya no lo recuerda.
    app.rechaza_el_token = False
    correr(datetime(2026, 11, 11, 2, 17))

    assert recordar() == []


@pytest.mark.parametrize(
    ("vence", "renglon"),
    [
        (datetime(2026, 12, 10, 23, 59), "CIMA: la e.firma vence el 2026-12-10."),  # en 30 días
        (datetime(2026, 12, 11, 0, 5), None),  # en 31
        (
            datetime(2026, 11, 10, 1, 0),
            "CIMA: la e.firma no sirve (venció el 2026-11-10 01:00); no se reintenta.",
        ),
    ],
    ids=["en 30 días", "en 31 días", "vencida"],
)
def test_recuerda_la_efirma_que_vence_en_30_dias_o_menos_o_ya_no_sirve(
    correr, credenciales, recordar, vence, renglon
):
    credenciales.vencen["CIMA"] = vence

    correr(datetime(2026, 11, 10, 2, 17))

    assert recordar() == ([f"Corrida del 2026-11-10 a las 02:17.\n\n{renglon}"] if renglon else [])


def test_con_una_sola_noche_con_fallas_y_nada_mas_no_muestra_nada(
    correr, sat, app, recordar, configuracion
):
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    _el_sat_no_acepta_lo_de_cima(sat, app)
    app.sin_respuesta = 1

    correr(datetime(2026, 11, 10, 2, 17))

    assert recordar() == []
    # Control: el estado sí trae la noche con fallas del SAT y de la app.
    estado = _estado(configuracion)
    assert estado["empresas"]["CIMA"]["fallas_seguidas"] == 1
    assert estado["app"]["fallas_seguidas"] == 1


def test_sin_estado_todavia_no_muestra_nada(configuracion, recordar):
    assert not configuracion.aviso.exists()

    assert recordar() == []


def _no_se_lee(configuracion, motivo: str) -> str:
    return (
        f"El estado para el aviso no se lee ({configuracion.aviso}): {motivo}.\n"
        "\n"
        "Mientras no se lea, este cuadro no puede decir si el script falla. Si el clon del script "
        "y el tuyo no están en la misma versión de main, tráelos al día (README, «Script de "
        "facturas del SAT»)."
    )


def test_con_el_estado_a_medias_lo_recuerda_en_vez_de_callar(configuracion, recordar):
    configuracion.aviso.parent.mkdir(parents=True)
    configuracion.aviso.write_text('{"corrida": "2026-11-10T02:17", "empre', encoding="utf-8")

    assert recordar() == [
        _no_se_lee(
            configuracion,
            "JSONDecodeError: Unterminated string starting at: line 1 column 33 (char 32)",
        )
    ]


@pytest.mark.parametrize(
    ("de_quien", "llave"),
    [
        ("app", "token_rechazado"),
        # Las cuentas de por reintentar, aunque el cuadro solo las diga a la tercera noche.
        ("app", "por_reintentar_sin_empresa"),
        ("OBRA", "por_reintentar"),
    ],
)
def test_con_el_estado_al_que_le_falta_una_llave_lo_recuerda_en_vez_de_callar(
    correr, recordar, configuracion, de_quien, llave
):
    correr(datetime(2026, 11, 10, 2, 17))
    # Control: el estado entero, sin nada que avisar, no muestra nada.
    assert recordar() == []
    estado = _estado(configuracion)
    # Como si el script escribiera otro formato.
    del (estado["app"] if de_quien == "app" else estado["empresas"][de_quien])[llave]
    configuracion.aviso.write_text(json.dumps(estado), encoding="utf-8")

    assert recordar() == [_no_se_lee(configuracion, f"le falta «{llave}»")]


def test_el_cuadro_dice_lo_de_cada_empresa_y_lo_de_la_app_una_vez(
    correr, sat, app, credenciales, recordar
):
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.rechaza[OBRA] = FallaDelSat("El SAT no aceptó la solicitud: 300 Usuario No Válido.")
    app.rechaza_el_token = True  # tres noches: lo dice una vez
    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 11, 2, 17))
    credenciales.vencen["CIMA"] = datetime(2026, 12, 12, 9, 0)
    correr(datetime(2026, 11, 12, 2, 17))

    assert recordar() == [
        "Corrida del 2026-11-12 a las 02:17.\n"
        "\n"
        "CIMA: la e.firma vence el 2026-12-12.\n"
        "OBRA: el SAT falló 3 noches seguidas. Lo último: El SAT no aceptó la solicitud: 300 "
        "Usuario No Válido.\n"
        "La app rechazó el token (contestó 401); no se reintenta y queda 1 factura por subir. "
        "Genera otro en «Subir facturas» y guárdalo en la cuenta del script."
    ]


# El cuadro nombra la empresa a la que le falta el alta.


def _falta_el_alta(clave: str, cuantas: str, las: str, entran: str) -> str:
    """El renglón del cuadro de una empresa sin alta, entero: lo que cambia de uno a otro."""
    return (
        f"{clave}: la app no recibió {cuantas} y {las} dejó por reintentar. {clave} no está dada "
        "de alta en la app, o su RFC ahí no coincide con el de la configuración del script: dala "
        f"de alta en Administración › Empresas o corrige el RFC, y {entran} en la corrida "
        "siguiente. Para confirmarlo, corre «Revisar la instalación» en la cuenta del script."
    )


def test_el_cuadro_nombra_la_empresa_sin_alta_y_tras_darla_de_alta_no_dice_nada(
    correr, sat, app, configuracion, recordar
):
    app.empresas.discard(OBRA)  # falta darla de alta en la app
    sat.emitir(CIMA, datetime(2026, 10, 14, 9, 30), _uuid(1))
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    sat.emitir(OBRA, datetime(2026, 10, 26, 16, 20), _uuid(4))

    correr(datetime(2026, 11, 10, 2, 17))

    texto = configuracion.aviso.read_text(encoding="utf-8")
    estado = json.loads(texto)
    assert {clave: e["por_reintentar"] for clave, e in estado["empresas"].items()} == {
        "CIMA": 0,
        "OBRA": 2,
    }
    assert (estado["app"]["mensajes"], estado["app"]["fallas_seguidas"]) == ([], 1)
    for rfc in (CIMA, OBRA):
        assert rfc not in texto
    # Control: el registro de la corrida, que solo lee la cuenta del script, sí lo cuenta.
    registro = (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")
    assert "app: no se enviaron 2 facturas de empresas sin alta en la app." in registro
    assert app.envios == [[_nombre(1)]]  # las de OBRA no se enviaron

    correr(datetime(2026, 11, 11, 2, 17))
    assert recordar() == []  # dos noches: todavía no

    correr(datetime(2026, 11, 12, 2, 17))
    [texto] = recordar()
    renglones = texto.splitlines()
    assert renglones[2:] == [_falta_el_alta("OBRA", "2 facturas suyas", "las", "entran solas")]
    assert "La app falló" not in texto
    assert not any(renglon.startswith("CIMA:") for renglon in renglones)

    # El administrador da de alta OBRA: la corrida siguiente entrega sus dos facturas.
    app.empresas.add(OBRA)
    correr(datetime(2026, 11, 13, 2, 17))

    estado = _estado(configuracion)
    assert (
        estado["empresas"]["OBRA"]["por_reintentar"],
        estado["empresas"]["OBRA"]["entregadas"],
    ) == (0, 2)
    assert estado["app"]["fallas_seguidas"] == 0
    assert recordar() == []


def test_el_cuadro_dice_en_singular_la_de_una_empresa_y_aparte_las_de_ninguna_de_la_configuracion(
    correr, sat, app, configuracion, recordar
):
    """Las de una empresa que se quitó de la configuración, cuyos XML siguen en el archivo, van en
    un renglón sin clave."""
    quitada = "QUI190101AB1"
    archivo = configuracion.carpeta / "archivo"
    archivo.mkdir(parents=True)
    for n in (7, 8):
        (archivo / _nombre(n)).write_bytes(cfdi(_uuid(n), quitada))
    app.empresas.discard(OBRA)
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))

    for dia in (10, 11, 12):
        correr(datetime(2026, 11, dia, 2, 17))

    assert _estado(configuracion)["app"]["por_reintentar_sin_empresa"] == 2
    assert quitada not in configuracion.aviso.read_text(encoding="utf-8")
    assert recordar() == [
        "Corrida del 2026-11-12 a las 02:17.\n"
        "\n" + _falta_el_alta("OBRA", "1 factura suya", "la", "entra sola") + "\n"
        "La app no recibió 2 facturas de una empresa que ya no está en la configuración del "
        "script y las dejó por reintentar. Si esa empresa sigue en el grupo, dala de alta en "
        "Administración › Empresas y entran solas en la corrida siguiente."
    ]


def test_cuando_la_app_no_contesta_la_pregunta_el_cuadro_no_lleva_renglon_de_alta_que_falta(
    correr, sat, app, configuracion, recordar
):
    # Sin respuesta a la pregunta no se sabe qué empresas tiene la app: nada cuenta por reintentar
    # ni por subir, ni la de OBRA, sin alta, ni la de una empresa que se quitó de la configuración.
    app.empresas.discard(OBRA)
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(3))
    archivo = configuracion.carpeta / "archivo"
    archivo.mkdir(parents=True)
    (archivo / _nombre(7)).write_bytes(cfdi(_uuid(7), "QUI190101AB1"))
    app.pregunta_sin_respuesta = 99

    for dia in (10, 11, 12):
        correr(datetime(2026, 11, dia, 2, 17))

    estado = _estado(configuracion)
    assert (estado["app"]["por_subir"], estado["app"]["por_reintentar_sin_empresa"]) == (0, 0)
    assert (
        estado["empresas"]["OBRA"]["por_subir"],
        estado["empresas"]["OBRA"]["por_reintentar"],
    ) == (0, 0)
    [texto] = recordar()
    assert texto.splitlines()[2:] == [
        "La app falló 3 noches seguidas. Lo último: la app no respondió (sin conexión: "
        "ConnectionError); la corrida siguiente lo reintenta."
    ]
    assert "Administración › Empresas" not in texto


@pytest.mark.parametrize(
    ("falla", "lo_de_la_app"),
    [
        (
            AppSinRespuesta("sin conexión: ConnectionError"),
            "La app falló 3 noches seguidas. Lo último: la app no respondió (sin conexión: "
            "ConnectionError); quedan 3 facturas por subir para la corrida siguiente.",
        ),
        (
            TokenRechazado("contestó 401"),
            "La app rechazó el token (contestó 401); no se reintenta y quedan 3 facturas por "
            "subir. Genera otro en «Subir facturas» y guárdalo en la cuenta del script.",
        ),
    ],
    ids=["la app no responde", "la app rechaza el token"],
)
def test_la_noche_en_que_ademas_la_app_falla_el_cuadro_dice_las_dos_cosas(
    correr, sat, app, recordar, falla, lo_de_la_app
):
    """La tercera noche sin el alta de OBRA, cuyas dos facturas no se envían, hay más de 20 por
    subir de CIMA: la app contesta el primer envío y falla en el segundo."""
    app.empresas.discard(OBRA)
    sat.emitir(OBRA, datetime(2026, 10, 25, 16, 20), _uuid(1))
    sat.emitir(OBRA, datetime(2026, 10, 26, 16, 20), _uuid(2))
    correr(datetime(2026, 11, 10, 2, 17))
    correr(datetime(2026, 11, 11, 2, 17))
    for n in range(10, 31):  # 21 de CIMA: un envío de 20 y otro de 1
        sat.emitir(CIMA, datetime(2026, 11, 11, 12, 0), _uuid(n))
    app.fallan[len(app.envios) + 2] = falla

    correr(datetime(2026, 11, 12, 2, 17))

    assert [len(envio) for envio in app.envios[-2:]] == [20, 1]
    [texto] = recordar()
    assert texto.splitlines()[2:] == [
        lo_de_la_app,
        _falta_el_alta("OBRA", "2 facturas suyas", "las", "entran solas"),
    ]
