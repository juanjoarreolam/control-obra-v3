"""La pantalla de la partida en un lote, con la medida del avance (#23, spec #20, ADR 0031): si la
partida tiene medida, junto al campo de la cantidad se lee contra qué mide («de 40 M2»), y se
captura en cantidad o en % (los atajos y «Otra»); sin medida, solo en %. El historial dice la
cantidad de cada captura que la trae («18 de 40 M2 · 45 %»), marcada si fue más de lo
presupuestado. Lo que no se captura, y quien no captura, la ven en solo lectura.

Datos (`avance.tests.utiles.con_medidas`), en el Edificio 1: «Cimbra de losa», 40 M2, propia;
«Losa de azotea», 51.80 M3, de un contratista; «Muro de block», 120 M2, propia; y el agrupador
«CIMENTACION», sin medida. Maistro mayor activo: «Maistro A»."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance import capturas, saldo_inicial
from avance.tests.utiles import (
    CIMBRA_1,
    alcance_falso,
    con_medidas,
    medir,
    version_nueva_con,
    ya_en,
)
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA_DE_LOSA,
    cimentacion,
    con_cimentacion_y_losas,
    concepto_de_la_losa,
    publicar_sintetico,
)
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import foto_de_avance

pytestmark = pytest.mark.django_db

CAPTURA = "[data-captura-de-avance]"


@pytest.fixture
def control():
    return crear_usuario("control")


@pytest.fixture
def m(control):
    obra = crear_obra()
    asignar(control, "control-de-obra", obra)
    with alcance_falso() as alcance:
        datos = con_medidas(obra, control)
        alcance.dar(datos.losa)
        yield datos


@pytest.fixture
def residente(client, m):
    client.force_login(m.residente)
    return m.residente


def _url(partida) -> str:
    return reverse("avance:partida", args=[partida.pk])


def _pantalla(client, partida) -> str:
    return client.get(_url(partida)).content.decode()


def _mandar(client, m, partida, *, fotos=1, maistro=True, **datos):
    """Manda el formulario de la partida con `fotos` fotos nuevas y «Maistro A» (sin él, con
    `maistro=False`), siguiendo la redirección."""
    datos["foto"] = [foto_de_avance(client.archivos, m.obra) for _ in range(fotos)]
    if maistro:
        datos["maistro"] = m.maistro.pk
    return client.post(_url(partida), datos, follow=True)


@pytest.fixture(autouse=True)
def _con_las_fotos(client, archivos_en_memoria):
    client.archivos = archivos_en_memoria


def _mensajes(respuesta) -> list[str]:
    return [str(mensaje) for mensaje in respuesta.context["messages"]]


def _historial(html: str) -> list[str]:
    """Lo que dice el avance de cada captura del historial, la más reciente primero."""
    return [
        texto(elemento(captura, "[data-paso-de-la-captura]"))
        for captura in elementos(elemento(html, "[data-historial]"), "[data-captura-pasada]")
    ]


def _de_mas(html: str) -> list[bool]:
    """Si cada captura del historial está marcada como más de lo presupuestado."""
    return [
        "más de lo presupuestado" in texto(captura)
        for captura in elementos(elemento(html, "[data-historial]"), "[data-captura-pasada]")
    ]


# Con medida y sin ella


def test_con_medida_el_campo_de_la_cantidad_lleva_su_medida_y_los_atajos_siguen(
    client, m, residente
):
    formulario = elemento(_pantalla(client, m.cimbra), CAPTURA)

    assert re.search(r'<input[^>]*name="cantidad"', formulario)
    assert texto(elemento(formulario, "[data-medida]")) == "de 40 M2"
    assert texto(elemento(formulario, "[data-cantidad]")).startswith("Cantidad hecha hasta hoy")
    atajos = elemento(formulario, "[data-atajos]")
    assert re.findall(r"<span>(\d+ %)</span>", atajos) == ["0 %", "25 %", "50 %", "75 %", "100 %"]


def test_sin_medida_no_hay_campo_de_cantidad_pero_si_atajos_y_porcentaje(client, m, residente):
    formulario = elemento(_pantalla(client, m.cimentacion), CAPTURA)

    assert 'name="cantidad"' not in formulario
    assert "data-medida" not in formulario and "de " not in texto(
        elemento(formulario, "[data-atajos]")
    )
    assert 'name="paso" value="50"' in formulario and 'name="otro"' in formulario
    # Control: «Cimbra de losa», de la misma obra, sí muestra el campo con «de 40 M2».
    cimbra = elemento(_pantalla(client, m.cimbra), CAPTURA)
    assert texto(elemento(cimbra, "[data-medida]")) == "de 40 M2"


@pytest.mark.parametrize(
    ("total", "unidad", "se_lee", "escrito"),
    [
        ("498.80", "M2", "de 498.8 M2", "498.8"),
        ("1234.50", "M2", "de 1,234.5 M2", "1,234.5"),
        ("12.345678", "M3", "de 12.345678 M3", "12.345678"),
    ],
    ids=["498.8", "1,234.5", "12.345678"],
)
def test_el_total_se_lee_con_sus_decimales_y_escribirlo_tal_cual_da_el_100(
    client, m, residente, total, unidad, se_lee, escrito
):
    medir(m.presupuesto, CIMBRA_1, total, unidad)

    formulario = elemento(_pantalla(client, m.cimbra), CAPTURA)
    _mandar(client, m, m.cimbra, cantidad=escrito)

    assert texto(elemento(formulario, "[data-medida]")) == se_lee
    captura = capturas.historial(m.cimbra, m.cimbra.lote)[0]
    assert (captura.paso, captura.medida_total, captura.mas_de_lo_presupuestado) == (
        100,
        D(total),
        False,
    )


# Registrar


def test_enviar_18_lleva_la_cifra_de_0_a_45_y_el_aviso_dice_que_quedo_en_45(client, m, residente):
    antes = _pantalla(client, m.cimbra)

    respuesta = _mandar(client, m, m.cimbra, cantidad="18")

    assert texto(elemento(antes, "[data-paso-de-hoy]")) == "0 % avance de hoy"
    assert _mensajes(respuesta) == ["Avance registrado: 1 partida al 45 %."]
    assert texto(elemento(respuesta.content.decode(), "[data-paso-de-hoy]")) == "45 % avance de hoy"
    captura = capturas.historial(m.cimbra, m.cimbra.lote)[0]
    assert (captura.medida_cantidad, captura.medida_total, captura.medida_unidad) == (
        D("18"),
        D("40"),
        "M2",
    )


def test_el_porcentaje_libre_registra_sin_instantanea(client, m, residente):
    _mandar(client, m, m.cimbra, paso="otra", otro="40")

    captura = capturas.historial(m.cimbra, m.cimbra.lote)[0]
    assert (captura.paso, captura.medida_total, captura.medida_unidad) == (40, None, "")


def test_el_total_de_un_envio_armado_a_mano_no_cuenta_manda_la_version_vigente(
    client, m, residente
):
    _mandar(
        client,
        m,
        m.cimbra,
        cantidad="18",
        total="10",
        medida_total="10",
        medida_unidad="PZA",
        unidad="PZA",
    )

    captura = capturas.historial(m.cimbra, m.cimbra.lote)[0]
    assert (captura.paso, captura.medida_cantidad, captura.medida_total, captura.medida_unidad) == (
        45,
        D("18"),
        D("40"),
        "M2",
    )


def test_la_cantidad_cero_con_motivo_baja_a_0_con_su_instantanea(client, m, residente):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))

    _mandar(client, m, m.cimbra, fotos=0, cantidad="0", motivo="se volvió a medir")

    captura = capturas.historial(m.cimbra, m.cimbra.lote)[0]
    assert (captura.paso, captura.medida_cantidad, captura.medida_total, captura.motivo) == (
        0,
        D("0"),
        D("40"),
        "se volvió a medir",
    )


# Lo que no registra


@pytest.mark.parametrize(
    ("escrito", "porque"),
    [
        ("abc", "«abc» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("Infinity", "«Infinity» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("1,5", "«1,5» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
        ("-3", "La cantidad hecha no puede ser negativa."),
        ("18.1234567", "La cantidad lleva a lo más 6 decimales."),
    ],
)
def test_una_cantidad_invalida_se_rechaza_dentro_del_formulario_y_no_registra(
    client, m, residente, escrito, porque
):
    ya_en(m, m.cimbra, 25)

    respuesta = _mandar(client, m, m.cimbra, cantidad=escrito, motivo="por si baja")

    formulario = elemento(respuesta.content.decode(), CAPTURA)
    assert texto(elemento(formulario, "[data-rechazo]")) == porque
    assert re.search(rf'name="cantidad"[^>]*value="{re.escape(escrito)}"', formulario)
    assert _historial(respuesta.content.decode()) == ["25 %"]


def test_sin_cantidad_ni_porcentaje_no_registra_nada(client, m, residente):
    respuesta = _mandar(client, m, m.cimbra)

    rechazo = texto(elemento(elemento(respuesta.content.decode(), CAPTURA), "[data-rechazo]"))
    assert rechazo == "Escribe la cantidad o elige el %."
    assert capturas.historial(m.cimbra, m.cimbra.lote) == []


def test_una_cantidad_y_un_porcentaje_a_la_vez_no_registran_nada(client, m, residente):
    respuesta = _mandar(client, m, m.cimbra, cantidad="18", paso="50")

    rechazo = texto(elemento(elemento(respuesta.content.decode(), CAPTURA), "[data-rechazo]"))
    assert rechazo == "Escribe la cantidad o elige el %, no los dos."
    assert capturas.historial(m.cimbra, m.cimbra.lote) == []


def test_subir_por_cantidad_sin_fotos_se_rechaza_sin_captura(client, m, residente):
    respuesta = _mandar(client, m, m.cimbra, fotos=0, cantidad="18")

    rechazo = texto(elemento(elemento(respuesta.content.decode(), CAPTURA), "[data-rechazo]"))
    assert rechazo == "Subir el avance pide al menos una foto (hasta 5) de cómo quedó."
    assert capturas.historial(m.cimbra, m.cimbra.lote) == []
    # Control: con una foto sí registra.
    _mandar(client, m, m.cimbra, cantidad="18")
    assert capturas.pasos([m.cimbra]) == {(m.cimbra.pk, m.cimbra.lote_id): 45}


# El mismo %


@pytest.mark.parametrize(
    ("antes", "escrito", "sigue"),
    [
        ((75, ("90", "120", "M2")), "91", "sigue en 75 %: no hay cambio que registrar"),
        ((100, ("120", "120", "M2")), "130", "sigue en 100 %: no hay cambio que registrar"),
    ],
    ids=["91_de_120", "130_sobre_el_100"],
)
def test_una_cantidad_que_deja_el_mismo_porcentaje_lo_dice_y_no_registra(
    client, m, residente, antes, escrito, sigue
):
    ya_en(m, m.muro, *antes)

    respuesta = _mandar(client, m, m.muro, fotos=0, maistro=False, cantidad=escrito)

    assert _mensajes(respuesta) == [f"«{m.muro.nombre}» {sigue}."]
    assert len(capturas.historial(m.muro, m.muro.lote)) == 1
    assert _de_mas(respuesta.content.decode()) == [False]


def test_la_cantidad_del_mismo_porcentaje_de_una_captura_en_porcentaje_lo_dice(
    client, m, residente
):
    ya_en(m, m.cimbra, 50)

    respuesta = _mandar(client, m, m.cimbra, fotos=0, maistro=False, cantidad="20")

    assert _mensajes(respuesta) == [
        f"«{m.cimbra.nombre}» sigue en 50 %: no hay cambio que registrar."
    ]
    # Control: 92.4 de 120 en «Muro de block» (en 75 %) da 77 % y sí registra.
    ya_en(m, m.muro, 75, ("90", "120", "M2"))
    otra = _mandar(client, m, m.muro, cantidad="92.4")
    assert _mensajes(otra) == ["Avance registrado: 1 partida al 77 %."]


# El historial


def test_el_historial_dice_la_cantidad_de_cada_captura_que_la_trae(client, m, residente):
    ya_en(m, m.cimbra, 40)
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))
    ya_en(m, m.losa, 33, ("17.10", "51.80", "M3"))
    ya_en(m, m.muro, 100, ("120", "120", "M2"))
    ya_en(m, m.muro, 100, ("130", "120", "M2"))

    cimbra, losa, muro = (_pantalla(client, p) for p in (m.cimbra, m.losa, m.muro))

    assert _historial(cimbra) == ["18 de 40 M2 · 45 %", "40 %"]
    assert _historial(losa) == ["17.1 de 51.8 M3 · 33 %"]
    assert _historial(muro) == ["130 de 120 M2 · 100 %", "120 de 120 M2 · 100 %"]
    assert _de_mas(muro) == [True, False]
    assert _de_mas(cimbra) == [False, False]


def test_el_historial_de_una_captura_vieja_dice_solo_su_porcentaje(client, m, residente):
    ya_en(m, m.cimbra, 50)

    assert _historial(_pantalla(client, m.cimbra)) == ["50 %"]


def test_el_historial_conserva_la_medida_con_que_se_capturo_tras_una_version_nueva(
    client, m, residente
):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))
    version_nueva_con(m.presupuesto, {CIMBRA_1: ("36", "M2")})

    html = _pantalla(client, m.cimbra)

    assert _historial(html) == ["18 de 40 M2 · 45 %"]
    assert texto(elemento(elemento(html, CAPTURA), "[data-medida]")) == "de 36 M2"


# Quien no captura y lo que no se captura


def test_sin_capturar_avance_la_partida_es_de_solo_lectura_con_sus_cantidades(client, m):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))
    almacenista = crear_usuario("almacenista")  # ve la obra, no captura avance
    asignar(almacenista, "almacenista", m.obra)
    client.force_login(almacenista)

    html = _pantalla(client, m.cimbra)
    armado = client.post(_url(m.cimbra), {"cantidad": "22", "maistro": m.maistro.pk})

    assert 'name="cantidad"' not in html and 'name="paso"' not in html
    assert _historial(html) == ["18 de 40 M2 · 45 %"]
    assert armado.status_code == 403
    assert len(capturas.historial(m.cimbra, m.cimbra.lote)) == 1
    # Control: el residente ve el campo con «de 40 M2» y registra.
    client.force_login(m.residente)
    del_residente = elemento(_pantalla(client, m.cimbra), CAPTURA)
    assert texto(elemento(del_residente, "[data-medida]")) == "de 40 M2"
    _mandar(client, m, m.cimbra, cantidad="22")
    assert capturas.pasos([m.cimbra]) == {(m.cimbra.pk, m.cimbra.lote_id): 55}


CIMBRA_2 = concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA)


def _partida_retirada(m, control):
    publicar_sintetico(m.obra, con_cimentacion_y_losas(2, sin_conceptos=[CIMBRA_1]))
    return m.cimbra, "Retirada: su avance se ve, pero no se captura."


def _lote_retirado(m, control):
    publicar_sintetico(m.obra, con_cimentacion_y_losas(2, sin_edificios=[2]))
    return m.cimbra_2, "Retirada: su avance se ve, pero no se captura."


def _saldo_abierto(m, control):
    saldo_inicial.abrir(control, m.obra)
    return m.cimbra, "Control de obra está capturando el saldo inicial de avance de la obra"


def _pendiente(m, control):
    # Una versión mete la cimbra en «CIMENTACION», que es partida: las dos quedan pendientes.
    publicar_sintetico(m.obra, con_cimentacion_y_losas(2, movidos={CIMBRA_1: cimentacion(1)}))
    medir(m.presupuesto, CIMBRA_1, "40", "M2")
    return m.cimbra, "Pendiente para control de obra: su avance se ve, pero no se captura."


@pytest.mark.parametrize(
    "lo_deja_en_solo_lectura",
    [_partida_retirada, _lote_retirado, _saldo_abierto, _pendiente],
    ids=["partida_retirada", "lote_retirado", "saldo_abierto", "pendiente"],
)
def test_lo_que_no_se_captura_queda_sin_campo_y_con_su_cantidad_en_el_historial(
    client, m, control, residente, lo_deja_en_solo_lectura
):
    m.cimbra_2 = PartidaDeControl.objects.get(renglon__opus_id=CIMBRA_2)
    medir(m.presupuesto, CIMBRA_2, "40", "M2")
    # Control: vigente en su lote, sin saldo abierto ni pendiente, tiene el campo.
    for partida in (m.cimbra, m.cimbra_2):
        assert 'name="cantidad"' in elemento(_pantalla(client, partida), CAPTURA)

    partida, por_que = lo_deja_en_solo_lectura(m, control)
    ya_en(m, partida, 45, ("18", "40", "M2"))

    html = _pantalla(client, partida)
    assert por_que in texto(html)
    assert 'name="cantidad"' not in html
    assert _historial(html) == ["18 de 40 M2 · 45 %"]
