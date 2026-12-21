"""Lo que el script sube y lo que deja en resguardo (ADR 0033): la pregunta con que empieza cada
subida, los pares que la app permite, lo que la app ya no guarda, lo de una empresa sin alta y lo
que el lector no lee. Con un SAT simulado, la app simulada y carpetas temporales
(`sat/tests/dobles.py`); lo mismo contra la entrada de verdad, en
`tests/test_contrato_del_script.py`.

Empresas de la app: «Constructora Alfa» (CAL150311QX2, clave del script ALFA) e «Inmobiliaria
Beta» (IBE180922LM7, BETA); la configuración del script tiene además GAMMA (IGA200101AB4), que la
app no tiene dada de alta. Proveedores: «Cementos del Valle» (CVA101215AB3), «Aceros del Norte»
(ANO0907223T8) y «Gasolinera Sur» (GSU050505HT9). Pares permitidos, salvo que la prueba diga otros:
(Alfa, Cementos del Valle) y (Beta, Aceros del Norte). Cada XML lleva un UUID distinto.
"""

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from sat import aviso, corrida
from sat.configuracion import Configuracion, Empresa
from sat.subida import AppSinRespuesta
from sat.tests.dobles import (
    AppSimulada,
    CredencialesDePrueba,
    CuadroSimulado,
    RelojSimulado,
    SatSimulado,
    cfdi,
)

ALFA, BETA, GAMMA = "CAL150311QX2", "IBE180922LM7", "IGA200101AB4"
CEMENTOS, ACEROS, GASOLINERA = "CVA101215AB3", "ANO0907223T8", "GSU050505HT9"
NOMBRES = {CEMENTOS: "CEMENTOS DEL VALLE", ACEROS: "ACEROS DEL NORTE", GASOLINERA: "GASOLINERA SUR"}

NOCHE_1 = datetime(2026, 11, 10, 2, 17)
NOCHE_2 = datetime(2026, 11, 11, 2, 17)
NOCHE_3 = datetime(2026, 11, 12, 2, 17)


def _empresa(clave: str, rfc: str) -> Empresa:
    return Empresa(
        clave=clave,
        rfc=rfc,
        cer=Path(f"{clave}.cer"),
        key=Path(f"{clave}.key"),
        arranque=date(2026, 10, 1),
    )


@pytest.fixture
def reloj():
    return RelojSimulado(NOCHE_1)


@pytest.fixture
def sat(reloj):
    return SatSimulado(reloj)


@pytest.fixture
def app():
    app = AppSimulada()
    app.empresas = {ALFA, BETA}
    app.pares = {(ALFA, CEMENTOS), (BETA, ACEROS)}
    return app


@pytest.fixture
def configuracion(tmp_path):
    return Configuracion(
        carpeta=tmp_path / "trabajo",
        app="https://obra.example.com",
        aviso=tmp_path / "aviso" / "estado.json",
        empresas=(_empresa("ALFA", ALFA), _empresa("BETA", BETA), _empresa("GAMMA", GAMMA)),
    )


@pytest.fixture
def credenciales():
    return CredencialesDePrueba(
        {"ALFA": "clave-alfa-3Kp9", "BETA": "clave-beta-8Wd2", "GAMMA": "g-5Rt1"}
    )


@pytest.fixture
def correr(configuracion, sat, credenciales, app, reloj):
    """Una corrida de madrugada a esa hora."""

    def correr_a_las(cuando: datetime) -> None:
        reloj.ir_a(cuando)
        corrida.correr(configuracion, sat=sat, credenciales=credenciales, app=app, reloj=reloj)

    return correr_a_las


_UUIDS: dict[str, str] = {}


def _uuid(nombre: str) -> str:
    """El UUID del XML de ese nombre, uno distinto por nombre, en mayúsculas, como lo guarda la
    app."""
    return _UUIDS.setdefault(nombre, f"5F3C9A1E-7B2D-4C8E-9A41-{len(_UUIDS) + 1:012d}")


@pytest.fixture
def archivo(configuracion):
    """Deja en el archivo de XML del script la factura `nombre` de `emisor` a `receptor`, como si
    la hubiera bajado del SAT."""
    carpeta = configuracion.carpeta / "archivo"
    carpeta.mkdir(parents=True, exist_ok=True)

    def guardar(nombre: str, emisor: str, receptor: str, contenido: bytes | None = None) -> Path:
        xml = carpeta / nombre
        nombre_emisor = NOMBRES.get(emisor, "OTRO EMISOR")
        xml.write_bytes(contenido or cfdi(_uuid(nombre), receptor, emisor, nombre_emisor))
        return xml

    return guardar


@pytest.fixture
def los_cinco(archivo):
    """A1.xml, de Cementos del Valle a Alfa, y A3.xml, de Aceros del Norte a Beta, son de par
    permitido; A2.xml (Aceros del Norte a Alfa), A4.xml (Cementos del Valle a Beta) y A5.xml
    (Gasolinera Sur a Alfa), no."""
    archivo("A1.xml", CEMENTOS, ALFA)
    archivo("A2.xml", ACEROS, ALFA)
    archivo("A3.xml", ACEROS, BETA)
    archivo("A4.xml", CEMENTOS, BETA)
    archivo("A5.xml", GASOLINERA, ALFA)


def _estado(configuracion) -> dict:
    return json.loads(configuracion.aviso.read_text(encoding="utf-8"))


def _entregadas(configuracion) -> dict:
    ruta = configuracion.carpeta / "entregadas.json"
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}


def _registro(configuracion) -> str:
    return (configuracion.carpeta / "registro.txt").read_text(encoding="utf-8")


def _de_la_corrida(configuracion, n: int = -1) -> str:
    """La sección del registro de la corrida `n` (la última, por omisión)."""
    return [seccion for seccion in _registro(configuracion).split("\n\n") if seccion][n]


def _de_la_app(configuracion, n: int = -1) -> list[str]:
    """Lo que el registro de la corrida `n` (la última, por omisión) anota de la app: lo que
    sigue a «app: » en cada renglón suyo («02:17 app: …»)."""
    return [
        renglon.partition(" app: ")[2]
        for renglon in _de_la_corrida(configuracion, n).splitlines()
        if " app: " in renglon
    ]


def _cuentas_de_la_app(configuracion) -> tuple[int, int, int]:
    """Del estado para el aviso, lo de la app: entregadas, por subir y fallas seguidas."""
    app = _estado(configuracion)["app"]
    return app["entregadas"], app["por_subir"], app["fallas_seguidas"]


# La pregunta: al empezar cada subida.


def test_si_la_app_no_contesta_la_pregunta_no_envia_nada_y_es_la_falla_de_la_noche(
    correr, app, configuracion, archivo
):
    archivo("A1.xml", CEMENTOS, ALFA)
    archivo("A2.xml", ACEROS, ALFA)  # en resguardo
    archivo("A3.xml", ACEROS, BETA)
    archivo("A0.xml", CEMENTOS, ALFA)  # entregada antes, y la app la guarda
    configuracion.carpeta.mkdir(parents=True, exist_ok=True)
    (configuracion.carpeta / "entregadas.json").write_text('{"A0.xml": "nueva"}', "utf-8")
    app.guardadas.add(_uuid("A0.xml"))
    app.pregunta_sin_respuesta = 1

    correr(NOCHE_1)

    assert (app.pruebas, app.envios) == (1, [])
    assert _cuentas_de_la_app(configuracion) == (0, 0, 1)
    assert _estado(configuracion)["app"]["mensajes"] == [
        "la app no respondió (sin conexión: ConnectionError); la corrida siguiente lo reintenta."
    ]
    assert _entregadas(configuracion) == {"A0.xml": "nueva"}
    # El registro de la corrida lo anota, y nada de envíos ni de resguardo: sin los pares no se
    # sabe qué quedó en resguardo.
    assert _de_la_app(configuracion) == [
        "la app no respondió (sin conexión: ConnectionError); la corrida siguiente lo reintenta."
    ]
    # La corrida siguiente, con la app que ya contesta, sube los dos permitidos (control).
    correr(NOCHE_2)
    assert app.envios == [["A1.xml", "A3.xml"]]
    assert _cuentas_de_la_app(configuracion) == (2, 0, 0)
    assert _de_la_app(configuracion) == [
        "envió 2 facturas: 2 nuevas.",
        "quedó en resguardo 1 factura.",
    ]


@pytest.mark.parametrize(
    ("estropear", "mensaje"),
    [
        (
            lambda app: setattr(app, "rechaza_el_token_en_la_pregunta", True),
            "la app rechazó el token (contestó 401); no se reintenta.",
        ),
        (
            lambda app: setattr(app, "token_guardado", False),
            "la app rechazó el token (falta en el Administrador de credenciales); no se reintenta.",
        ),
    ],
    ids=["la app rechaza el token", "falta el token"],
)
def test_si_la_pregunta_no_tiene_token_que_sirva_no_envia_nada_y_lo_reporta(
    correr, app, configuracion, los_cinco, estropear, mensaje
):
    estropear(app)

    correr(NOCHE_1)

    assert app.envios == []
    estado = _estado(configuracion)["app"]
    assert (estado["token_rechazado"], estado["mensajes"]) == (True, [mensaje])
    assert (estado["entregadas"], estado["por_subir"]) == (0, 0)
    assert _de_la_app(configuracion) == [mensaje]


def test_sin_nada_que_subir_pregunta_igual_una_vez_y_si_la_pregunta_falla_es_la_falla_de_la_noche(
    correr, app, configuracion
):
    correr(NOCHE_1)

    assert (app.pruebas, app.envios) == (1, [])
    assert _cuentas_de_la_app(configuracion) == (0, 0, 0)

    app.pregunta_sin_respuesta = 1
    correr(NOCHE_2)

    assert (app.pruebas, app.envios) == (2, [])
    assert _cuentas_de_la_app(configuracion) == (0, 0, 1)
    assert _estado(configuracion)["app"]["mensajes"] == [
        "la app no respondió (sin conexión: ConnectionError); la corrida siguiente lo reintenta."
    ]


def test_si_la_pregunta_contesta_y_el_primer_envio_falla_la_falla_es_del_envio(
    correr, app, configuracion, los_cinco
):
    app.sin_respuesta = 1  # el primer envío

    correr(NOCHE_1)

    assert (app.pruebas, app.envios) == (1, [["A1.xml", "A3.xml"]])
    # Por subir, solo las dos de par permitido.
    assert _estado(configuracion)["app"]["mensajes"] == [
        "la app no respondió (sin conexión: ConnectionError); quedan 2 facturas por subir para "
        "la corrida siguiente."
    ]
    assert _cuentas_de_la_app(configuracion) == (0, 2, 1)


# Sube solo lo de par permitido y que no ha entregado, de 20 en 20.


def test_sube_solo_lo_de_par_permitido(correr, app, los_cinco):
    correr(NOCHE_1)

    assert app.envios == [["A1.xml", "A3.xml"]]


def test_compara_los_rfc_del_xml_en_mayusculas_y_sin_espacios(correr, app, archivo):
    archivo("A1.xml", "cva 101215ab3", "cal150311qx2")

    correr(NOCHE_1)

    assert app.envios == [["A1.xml"]]
    assert app.guardadas == {_uuid("A1.xml")}


@pytest.mark.parametrize(
    ("permitidos", "en_resguardo", "envios"),
    [(21, 0, [20, 1]), (20, 5, [20]), (21, 5, [20, 1])],
    ids=["21", "25 con 5 en resguardo", "26 con 5 en resguardo"],
)
def test_sube_lo_permitido_en_envios_de_a_lo_mas_20_sin_que_lo_en_resguardo_ocupe_lugar(
    correr, app, archivo, permitidos, en_resguardo, envios
):
    for n in range(en_resguardo):  # sus nombres ordenan primero
        archivo(f"A{n:02}.xml", ACEROS, ALFA)
    for n in range(permitidos):
        archivo(f"B{n:02}.xml", CEMENTOS, ALFA)

    correr(NOCHE_1)

    assert [len(envio) for envio in app.envios] == envios
    assert sorted(nombre for envio in app.envios for nombre in envio) == [
        f"B{n:02}.xml" for n in range(permitidos)
    ]


def test_lo_permitido_ya_entregado_que_la_app_guarda_no_se_vuelve_a_enviar(correr, app, archivo):
    archivo("A1.xml", CEMENTOS, ALFA)
    correr(NOCHE_1)
    archivo("A6.xml", CEMENTOS, ALFA)  # una nueva, de la noche siguiente

    correr(NOCHE_2)

    assert app.envios == [["A1.xml"], ["A6.xml"]]
    assert _uuid("A1.xml") in app.guardadas


# Lo que queda en resguardo: no se envía ni cuenta, y el estado no lo menciona.


def test_lo_en_resguardo_no_se_envia_no_queda_entregado_ni_cuenta_y_el_registro_dice_cuantos(
    correr, app, configuracion, los_cinco
):
    correr(NOCHE_1)

    assert app.envios == [["A1.xml", "A3.xml"]]
    assert _entregadas(configuracion) == {"A1.xml": "nueva", "A3.xml": "nueva"}
    estado = _estado(configuracion)
    assert _cuentas_de_la_app(configuracion) == (2, 0, 0)
    assert estado["app"]["por_reintentar_sin_empresa"] == 0
    assert {clave: e["por_reintentar"] for clave, e in estado["empresas"].items()} == {
        "ALFA": 0,
        "BETA": 0,
        "GAMMA": 0,
    }
    assert "app: quedaron en resguardo 3 facturas.\n" in _de_la_corrida(configuracion) + "\n"


@pytest.mark.parametrize(
    ("en_resguardo", "renglon"),
    [(1, "app: quedó en resguardo 1 factura."), (0, "app: quedaron en resguardo 0 facturas.")],
)
def test_el_registro_dice_cuantas_quedaron_en_resguardo_aunque_sea_ninguna(
    correr, configuracion, archivo, en_resguardo, renglon
):
    archivo("A1.xml", CEMENTOS, ALFA)
    if en_resguardo:
        archivo("A2.xml", ACEROS, ALFA)

    correr(NOCHE_1)

    assert renglon in _de_la_corrida(configuracion).splitlines()[-1]


def test_una_noche_solo_con_resguardo_no_envia_ni_cuenta_y_la_ultima_subida_no_cambia(
    correr, app, configuracion, archivo
):
    archivo("A1.xml", CEMENTOS, ALFA)
    correr(NOCHE_1)  # con 1 entregada: la última subida es la de esta corrida
    assert _estado(configuracion)["app"]["ultima_subida"] == "2026-11-10T02:17"
    archivo("A2.xml", ACEROS, ALFA)
    archivo("A4.xml", CEMENTOS, BETA)
    archivo("A5.xml", GASOLINERA, ALFA)

    correr(NOCHE_2)

    assert app.envios == [["A1.xml"]]
    estado = _estado(configuracion)
    assert _cuentas_de_la_app(configuracion) == (0, 0, 0)
    assert {clave: e["ultima_subida"] for clave, e in estado["empresas"].items()} == {
        "ALFA": "2026-11-10T02:17",
        "BETA": None,
        "GAMMA": None,
    }
    assert estado["app"]["ultima_subida"] == "2026-11-10T02:17"
    assert estado["corrida"] == "2026-11-11T02:17"


def _llaves(estado: dict) -> tuple:
    return (
        sorted(estado),
        [sorted(empresa) for empresa in estado["empresas"].values()],
        sorted(estado["app"]),
    )


def test_el_estado_no_menciona_lo_en_resguardo_y_tiene_las_llaves_del_de_ejemplo(
    correr, configuracion, los_cinco
):
    correr(NOCHE_1)

    texto = configuracion.aviso.read_text(encoding="utf-8")
    for dato in (CEMENTOS, ACEROS, GASOLINERA, "Gasolinera Sur", "resguardo"):
        assert dato.lower() not in texto.lower(), dato
    ejemplo = json.loads(
        (Path(aviso.__file__).parent / "estado-de-ejemplo.json").read_text(encoding="utf-8")
    )
    [de_una_empresa] = _llaves(ejemplo)[1]
    assert _llaves(json.loads(texto)) == (
        _llaves(ejemplo)[0],
        [de_una_empresa] * 3,
        _llaves(ejemplo)[2],
    )
    # Control: las cuentas de entregadas y por subir sí están.
    assert _cuentas_de_la_app(configuracion)[:2] == (2, 0)


@pytest.fixture
def recordar(configuracion):
    """«Recordar» en la sesión del administrador: los textos de los cuadros que mostró."""

    def recordar_ahora() -> list[str]:
        cuadro = CuadroSimulado()
        aviso.recordar(configuracion.aviso, cuadro)
        return [texto for _, texto in cuadro.mostrados]

    return recordar_ahora


def test_tres_noches_solo_con_resguardo_no_muestran_ningun_cuadro(correr, app, archivo, recordar):
    archivo("A2.xml", ACEROS, ALFA)
    for noche in (NOCHE_1, NOCHE_2, NOCHE_3):
        correr(noche)

    assert recordar() == []
    assert app.envios == []

    # Control: tres noches en que la app no contesta la pregunta, sí.
    app.pregunta_sin_respuesta = 3
    for dia in (13, 14, 15):
        correr(datetime(2026, 11, dia, 2, 17))
    [texto] = recordar()
    assert "La app falló 3 noches seguidas" in texto


# Lo de un receptor que no es empresa de la app: no se envía y se avisa «dala de alta».


def _falta_el_alta(clave: str) -> str:
    return (
        f"{clave}: la app no recibió 1 factura suya y la dejó por reintentar. {clave} no está "
        "dada de alta en la app, o su RFC ahí no coincide con el de la configuración del script: "
        "dala de alta en Administración › Empresas o corrige el RFC, y entra sola en la corrida "
        "siguiente. Para confirmarlo, corre «Revisar la instalación» en la cuenta del script."
    )


def test_lo_de_una_empresa_sin_alta_no_se_envia_y_cuenta_por_reintentar_en_su_clave(
    correr, app, configuracion, archivo
):
    archivo("G1.xml", CEMENTOS, GAMMA)
    archivo("A1.xml", CEMENTOS, ALFA)  # control: lo de Alfa sí se envía

    correr(NOCHE_1)

    assert app.envios == [["A1.xml"]]
    estado = _estado(configuracion)
    gamma = estado["empresas"]["GAMMA"]
    assert (gamma["por_reintentar"], gamma["por_subir"]) == (1, 1)
    assert estado["app"]["fallas_seguidas"] == 1
    assert "app: no se envió 1 factura de una empresa sin alta en la app." in _de_la_corrida(
        configuracion
    )


def test_con_dos_de_empresas_sin_alta_el_registro_va_en_plural(correr, configuracion, archivo):
    archivo("G1.xml", CEMENTOS, GAMMA)
    archivo("G2.xml", ACEROS, GAMMA)

    correr(NOCHE_1)

    assert "app: no se enviaron 2 facturas de empresas sin alta en la app." in _de_la_corrida(
        configuracion
    )
    assert _estado(configuracion)["empresas"]["GAMMA"]["por_reintentar"] == 2


def test_tras_tres_noches_el_cuadro_pide_dar_de_alta_la_empresa_y_tras_dos_no(
    correr, archivo, recordar
):
    archivo("G1.xml", CEMENTOS, GAMMA)
    correr(NOCHE_1)
    correr(NOCHE_2)

    assert recordar() == []

    correr(NOCHE_3)

    [texto] = recordar()
    assert texto.splitlines()[2:] == [_falta_el_alta("GAMMA")]


def test_lo_de_un_rfc_que_no_esta_en_la_configuracion_cuenta_sin_empresa(
    correr, app, configuracion, archivo, recordar
):
    archivo("Z1.xml", CEMENTOS, "ZZZ010101AA1")

    for noche in (NOCHE_1, NOCHE_2, NOCHE_3):
        correr(noche)

    assert app.envios == []
    assert _estado(configuracion)["app"]["por_reintentar_sin_empresa"] == 1
    [texto] = recordar()
    assert texto.splitlines()[2:] == [
        "La app no recibió 1 factura de una empresa que ya no está en la configuración del "
        "script y la dejó por reintentar. Si esa empresa sigue en el grupo, dala de alta en "
        "Administración › Empresas y entra sola en la corrida siguiente."
    ]


def test_lo_de_una_empresa_de_la_app_en_resguardo_no_pide_dar_de_alta_nada(
    correr, app, configuracion, archivo, recordar
):
    archivo("A2.xml", ACEROS, ALFA)

    for noche in (NOCHE_1, NOCHE_2, NOCHE_3):
        correr(noche)

    estado = _estado(configuracion)
    assert [e["por_reintentar"] for e in estado["empresas"].values()] == [0, 0, 0]
    assert estado["app"]["por_reintentar_sin_empresa"] == 0
    assert recordar() == []
    assert app.envios == []


# Lo que el lector rechaza: no se envía ni cuenta, y el registro lo anota en cada corrida.


def test_lo_que_el_lector_rechaza_no_se_envia_ni_cuenta_y_el_registro_lo_anota_cada_noche(
    correr, app, configuracion, archivo
):
    cfdi_33 = cfdi(_uuid("B1.xml"), ALFA, CEMENTOS).replace(b'Version="4.0"', b'Version="3.3"')
    archivo("B1.xml", CEMENTOS, ALFA, cfdi_33)
    (configuracion.carpeta / "archivo" / "B2.xml").write_bytes(b"")
    archivo("A1.xml", CEMENTOS, ALFA)

    correr(NOCHE_1)

    assert app.envios == [["A1.xml"]]
    estado = _estado(configuracion)
    assert (estado["app"]["por_subir"], estado["app"]["fallas_seguidas"]) == (0, 0)
    assert [e["por_subir"] for e in estado["empresas"].values()] == [0, 0, 0]

    correr(NOCHE_2)

    assert app.envios == [["A1.xml"]]  # A1.xml quedó entregada la primera noche (control)
    for corrida_ in (_de_la_corrida(configuracion, 0), _de_la_corrida(configuracion, 1)):
        assert "app: B1.xml, no se envió: Es un CFDI 3.3: solo se leen los CFDI 4.0." in corrida_
        assert "app: B2.xml, no se envió: El archivo no es un XML válido." in corrida_


# Lo entregado que la app ya no guarda vuelve a evaluarse cada noche, salvo lo rechazado.


@pytest.fixture
def entregadas(configuracion):
    """Deja lo entregado del script como si una corrida de antes lo hubiera anotado."""

    def anotar(**que_paso: str) -> None:
        configuracion.carpeta.mkdir(parents=True, exist_ok=True)
        datos = {f"{nombre}.xml": que for nombre, que in que_paso.items()}
        (configuracion.carpeta / "entregadas.json").write_text(json.dumps(datos), "utf-8")

    return anotar


def test_lo_entregado_que_la_app_guarda_sigue_entregado_y_no_se_reenvia(
    correr, app, configuracion, archivo, entregadas
):
    xml = archivo("A1.xml", CEMENTOS, ALFA)
    assert _uuid("A1.xml").lower().encode() in xml.read_bytes()  # el XML, en minúsculas
    entregadas(A1="nueva")
    app.guardadas.add(_uuid("A1.xml"))  # la app, en mayúsculas

    correr(NOCHE_1)

    assert app.envios == []
    assert _entregadas(configuracion) == {"A1.xml": "nueva"}
    assert "app: quedaron en resguardo 0 facturas." in _de_la_corrida(configuracion)


@pytest.mark.parametrize("que_paso", ["nueva", "repetida", "sin_mostrar"])
def test_lo_entregado_que_la_app_ya_no_guarda_se_reenvia_si_su_par_esta_permitido(
    correr, app, configuracion, archivo, entregadas, que_paso
):
    """Salió de la app al quitar la validación, y Cementos del Valle se volvió a validar antes de
    la corrida. «sin_mostrar» es el valor viejo de lo entregado (ya no lo contesta la app)."""
    archivo("A1.xml", CEMENTOS, ALFA)
    entregadas(A1=que_paso)

    correr(NOCHE_1)

    assert app.envios == [["A1.xml"]]
    assert _entregadas(configuracion) == {"A1.xml": "nueva"}
    assert app.guardadas == {_uuid("A1.xml")}


def test_lo_entregado_que_la_app_ya_no_guarda_sin_su_par_sale_de_lo_entregado_y_queda_en_resguardo(
    correr, app, configuracion, archivo, entregadas
):
    archivo("A1.xml", CEMENTOS, ALFA)
    archivo("A3.xml", ACEROS, BETA)
    entregadas(A1="nueva", A3="nueva")
    app.guardadas.add(_uuid("A3.xml"))  # control: esta sí la guarda
    app.pares.discard((ALFA, CEMENTOS))  # sin volver a validar a Cementos del Valle

    correr(NOCHE_1)

    assert app.envios == []
    assert _entregadas(configuracion) == {"A3.xml": "nueva"}
    assert "app: quedó en resguardo 1 factura." in _de_la_corrida(configuracion)
    assert _cuentas_de_la_app(configuracion) == (0, 0, 0)


def test_lo_entregado_como_rechazada_que_la_app_no_guarda_sigue_entregado_y_no_se_reenvia(
    correr, app, configuracion, archivo, entregadas
):
    archivo("A1.xml", CEMENTOS, ALFA)  # de par permitido
    archivo("A6.xml", CEMENTOS, ALFA)
    entregadas(A1="rechazada", A6="nueva")  # control: la nueva sí se reenvía

    correr(NOCHE_1)

    assert app.envios == [["A6.xml"]]
    assert _entregadas(configuracion) == {"A1.xml": "rechazada", "A6.xml": "nueva"}


def test_lo_entregado_con_el_valor_viejo_sin_mostrar_que_la_app_guarda_sigue_entregado(
    correr, app, configuracion, archivo, entregadas
):
    archivo("A1.xml", CEMENTOS, ALFA)
    entregadas(A1="sin_mostrar")
    app.guardadas.add(_uuid("A1.xml"))

    correr(NOCHE_1)

    assert app.envios == []
    assert _entregadas(configuracion) == {"A1.xml": "sin_mostrar"}


def test_lo_entregado_cuyo_xml_ya_no_esta_o_no_se_lee_se_queda_como_esta(
    correr, app, configuracion, archivo, entregadas
):
    archivo("A7.xml", CEMENTOS, ALFA, b"<roto")
    entregadas(A1="nueva", A7="repetida")  # A1.xml ya no está en el archivo

    correr(NOCHE_1)

    assert app.envios == []
    assert _entregadas(configuracion) == {"A1.xml": "nueva", "A7.xml": "repetida"}
    assert _estado(configuracion)["app"]["mensajes"] == []


# Si la app contesta «por reintentar» a algo de una empresa suya, la lista cambió entre la pregunta
# y el envío: es la regla, y queda en resguardo.


def test_lo_que_la_app_deja_por_reintentar_por_la_regla_queda_en_resguardo_sin_falla_ni_aviso(
    correr, app, configuracion, archivo, recordar
):
    archivo("A1.xml", CEMENTOS, ALFA)
    app.pares_al_enviar = set()  # al enviar, el par ya no está permitido

    for noche in (NOCHE_1, NOCHE_2, NOCHE_3):
        correr(noche)

    assert app.envios == [["A1.xml"]] * 3
    assert _entregadas(configuracion) == {}
    estado = _estado(configuracion)
    assert [e["por_reintentar"] for e in estado["empresas"].values()] == [0, 0, 0]
    assert _cuentas_de_la_app(configuracion) == (0, 0, 0)
    assert recordar() == []
    corrida_ = _de_la_corrida(configuracion)
    assert (
        "app: A1.xml, por reintentar: Su emisor no es un proveedor validado al que esa empresa le "
        "emitió algún pedido." in corrida_
    )
    assert "app: quedó en resguardo 1 factura." in corrida_


# La que firmó una autoridad del SAT que la app no conoce (ADR 0038): no es la regla. Se reenvía
# cada noche y cuenta como falla, para que el cuadro avise.


def test_la_que_firmo_una_autoridad_que_la_app_no_conoce_se_reenvia_cada_noche_y_es_falla(
    correr, app, configuracion, archivo, recordar
):
    archivo("A1.xml", CEMENTOS, ALFA)
    archivo("A2.xml", CEMENTOS, ALFA)  # control: entra la primera noche
    app.sin_autoridad.add("A1.xml")

    for noche in (NOCHE_1, NOCHE_2, NOCHE_3):
        correr(noche)

    assert app.envios == [["A1.xml", "A2.xml"], ["A1.xml"], ["A1.xml"]]
    assert _entregadas(configuracion) == {"A2.xml": "nueva"}
    estado = _estado(configuracion)
    assert estado["empresas"]["ALFA"]["por_subir"] == 1
    assert _cuentas_de_la_app(configuracion) == (0, 1, 3)
    falla = (
        "la app dejó por reintentar 1 factura: la firmó una autoridad del SAT que esta versión de "
        "la app no conoce. Se reenvía cada noche; entra cuando la app se actualice."
    )
    assert estado["app"]["mensajes"] == [falla]
    [texto] = recordar()
    assert f"La app falló 3 noches seguidas. Lo último: {falla}" in texto
    corrida_ = _de_la_corrida(configuracion)
    assert (
        "app: A1.xml, por reintentar: La firmó una autoridad del SAT que esta versión de la app "
        "no conoce." in corrida_
    )
    assert "app: quedaron en resguardo 0 facturas." in corrida_
    assert f"app: {falla}" in corrida_


def test_la_de_la_autoridad_se_reconoce_por_su_codigo_y_no_por_la_redaccion_del_motivo(
    correr, app, configuracion, archivo
):
    """La app puede cambiar la redacción del motivo sin que el script, de una versión anterior,
    mande esas facturas a resguardo en silencio."""
    archivo("A1.xml", CEMENTOS, ALFA)
    archivo("A2.xml", CEMENTOS, ALFA)
    app.sin_autoridad.update({"A1.xml", "A2.xml"})
    app.dice_de_la_autoridad = "Su certificado es de una autoridad nueva del SAT."

    correr(NOCHE_1)

    assert _cuentas_de_la_app(configuracion) == (0, 2, 1)
    corrida_ = _de_la_corrida(configuracion)
    assert "app: quedaron en resguardo 0 facturas." in corrida_
    # Lo que la app dijo va al registro tal cual; la falla la dice el script con sus palabras.
    assert (
        "app: A1.xml, por reintentar: Su certificado es de una autoridad nueva del SAT." in corrida_
    )
    assert _estado(configuracion)["app"]["mensajes"] == [
        "la app dejó por reintentar 2 facturas: las firmó una autoridad del SAT que esta versión "
        "de la app no conoce. Se reenvían cada noche; entran cuando la app se actualice."
    ]


def test_si_la_app_ya_la_acepta_entra_y_deja_de_ser_falla(correr, app, configuracion, archivo):
    archivo("A1.xml", CEMENTOS, ALFA)
    app.sin_autoridad.add("A1.xml")
    correr(NOCHE_1)
    app.sin_autoridad.clear()  # la app ya conoce a esa autoridad

    correr(NOCHE_2)

    assert _entregadas(configuracion) == {"A1.xml": "nueva"}
    assert _cuentas_de_la_app(configuracion) == (1, 0, 0)
    assert _estado(configuracion)["app"]["mensajes"] == []


def test_la_noche_siguiente_con_los_pares_al_dia_lo_de_la_regla_sube_solo_con_su_par(
    correr, app, configuracion, archivo
):
    archivo("A1.xml", CEMENTOS, ALFA)
    app.pares_al_enviar = set()
    correr(NOCHE_1)
    app.pares_al_enviar = None
    app.pares.discard((ALFA, CEMENTOS))  # la pregunta ya no lo trae

    correr(NOCHE_2)

    assert app.envios == [["A1.xml"]]  # en resguardo: no se envió
    app.pares.add((ALFA, CEMENTOS))  # con el par

    correr(NOCHE_3)

    assert app.envios == [["A1.xml"], ["A1.xml"]]
    assert _entregadas(configuracion) == {"A1.xml": "nueva"}


def test_si_la_app_contesta_rechazada_queda_entregada_y_no_se_reenvia(
    correr, app, configuracion, archivo
):
    archivo("A1.xml", CEMENTOS, ALFA)
    app.rechazadas["A1.xml"] = "No es una factura, un egreso ni un complemento de pago."

    correr(NOCHE_1)
    correr(NOCHE_2)

    assert app.envios == [["A1.xml"]]
    assert _entregadas(configuracion) == {"A1.xml": "rechazada"}
    assert _cuentas_de_la_app(configuracion) == (0, 0, 0)


# La «última subida» y las pruebas que hacen fallar el envío.


def test_la_ultima_subida_es_la_de_la_noche_con_alguna_entregada_y_no_la_cambia_el_resguardo(
    correr, configuracion, archivo
):
    archivo("A1.xml", CEMENTOS, ALFA)
    correr(datetime(2026, 11, 12, 2, 17))
    archivo("A2.xml", ACEROS, ALFA)  # en resguardo

    correr(datetime(2026, 11, 13, 2, 17))

    estado = _estado(configuracion)
    assert (estado["empresas"]["ALFA"]["ultima_subida"], estado["app"]["ultima_subida"]) == (
        "2026-11-12T02:17",
        "2026-11-12T02:17",
    )


def test_si_falla_el_segundo_envio_quedan_por_subir_las_demas_y_la_noche_siguiente_suben(
    correr, app, configuracion, archivo
):
    for n in range(45):
        archivo(f"A{n:02}.xml", CEMENTOS, ALFA)
    archivo("B1.xml", ACEROS, ALFA)  # en resguardo: no cuenta por subir
    app.fallan[2] = AppSinRespuesta("sin conexión: ConnectionError")

    correr(NOCHE_1)

    assert [len(envio) for envio in app.envios] == [20, 20]
    assert _cuentas_de_la_app(configuracion)[:2] == (20, 25)
    assert _estado(configuracion)["app"]["mensajes"] == [
        "la app no respondió (sin conexión: ConnectionError); quedan 25 facturas por subir para "
        "la corrida siguiente."
    ]

    correr(NOCHE_2)

    # La pregunta de cada noche no cuenta como envío.
    assert [len(envio) for envio in app.envios] == [20, 20, 20, 5]
    assert _cuentas_de_la_app(configuracion) == (25, 0, 0)
