"""«Revisar estatus en el SAT» del pedido consulta también las facturas que se le desligaron con
pagos y las que las sustituyen (spec #172, #179): de ellas depende lo pagado del pedido
(`cuadre._a_su_pedido`), aunque su bloque «Cuadre» no las liste. La desligada sin pagos no mueve
ninguna cifra: no se consulta, y un pedido que no tiene más que esa no lleva el botón.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. El SAT es el doble en memoria
(`sat_en_memoria`, en `conftest.py`): lo consultado se comprueba por UUID, exacto y en su orden,
el de la fecha de emisión.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cfdi.memoria import CANCELADO, NO_ENCONTRADO, VIGENTE
from compras import cuadre, facturas, pedidos
from compras.models import SituacionDeLaFactura
from compras.tests.test_pantallas_del_cuadre import PANTALLAS
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda
from tests.pagos_por_factura import DatosComunes, en_el_sat, saldos_de, transferencia

pytestmark = pytest.mark.django_db

DIA = datetime.date(2026, 12, 9)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _pagar(c, factura: str, monto: str) -> None:
    transferencia(c.rosa, (c[factura], monto), fecha=DIA)


def _desligar(c, factura: str, pedido: str) -> None:
    facturas.desligar(c.tomas, c[factura], c[pedido])


def _llega_f201b(c):
    """F-201B, de $3,000.00, que sustituye a F-201."""
    return c.otra_factura("201B", "3000.00", dia=6, sustituye=c["F-201"])


def _uuids(c, *folios: str) -> list[str]:
    return [c[folio].uuid for folio in folios]


def _al_revisar(c, sat, pedido: str) -> list[str]:
    """Los UUID por los que se pregunta al SAT, en orden, al revisar el estatus de `pedido`."""
    sat.expresiones.clear()
    revision = facturas.revisar_estatus_del_pedido(c[pedido])
    consultados = sat.consultados
    assert revision == facturas.Revision(len(consultados), len(consultados))
    return consultados


def _pagado(c, pedido: str) -> D:
    return cuadre.de(c[pedido]).pagado


# Lo que se consulta, y cómo quedan las cifras del pedido.


def test_f102_desligada_con_4000_que_el_sat_tiene_cancelada_vuelven_a_pe10_al_revisarlo(
    c, sat_en_memoria
):
    _pagar(c, "F-102", "4000.00")
    _desligar(c, "F-102", "PE-10")
    sat_en_memoria.responder(c["F-102"].uuid, CANCELADO)
    assert _pagado(c, "PE-10") == D("0.00")  # la app aún no lo sabe

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101", "F-102")

    assert _pagado(c, "PE-10") == D("4000.00")
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("2000.00"),
        "por facturar": D("14000.00"),
        "a favor": D("0.00"),
    }


def test_f102_ya_cancelada_en_la_app_se_vuelve_a_consultar_y_vigente_se_lleva_sus_4000_de_pe10(
    c, sat_en_memoria
):
    _pagar(c, "F-102", "4000.00")
    _desligar(c, "F-102", "PE-10")
    sat_en_memoria.responder(c["F-102"].uuid, CANCELADO)
    _al_revisar(c, sat_en_memoria, "PE-10")
    c["F-102"].refresh_from_db()
    assert c["F-102"].cancelado  # control
    assert _pagado(c, "PE-10") == D("4000.00")
    sat_en_memoria.responder(c["F-102"].uuid, VIGENTE)

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101", "F-102")

    assert _pagado(c, "PE-10") == D("0.00")


def test_si_el_sat_cancela_a_f201b_los_3000_de_f201_dejan_pe11_al_revisarlo(c, sat_en_memoria):
    _pagar(c, "F-201", "3000.00")
    _desligar(c, "F-201", "PE-11")
    f201b = _llega_f201b(c)
    assert f201b.situacion == SituacionDeLaFactura.POR_LIGAR
    assert _pagado(c, "PE-11") == D("3000.00")
    sat_en_memoria.responder(f201b.uuid, CANCELADO)

    assert _al_revisar(c, sat_en_memoria, "PE-11") == _uuids(c, "F-201", "F-201B")

    assert _pagado(c, "PE-11") == D("0.00")
    # Ya cancelada en la app, no sustituye a nadie: como la de una ligada, no se vuelve a consultar.
    assert _al_revisar(c, sat_en_memoria, "PE-11") == _uuids(c, "F-201")


def test_f201b_que_el_sat_no_encontro_se_vuelve_a_consultar_y_vigente_regresa_los_3000_a_pe11(
    c, sat_en_memoria
):
    """A diferencia de la cancelada: el SAT todavía puede reconocerla, y entonces sí sustituye."""
    _pagar(c, "F-201", "3000.00")
    _desligar(c, "F-201", "PE-11")
    f201b = _llega_f201b(c)
    sat_en_memoria.responder(f201b.uuid, NO_ENCONTRADO)
    _al_revisar(c, sat_en_memoria, "PE-11")
    f201b.refresh_from_db()
    assert f201b.no_encontrado  # control
    assert _pagado(c, "PE-11") == D("0.00")  # F-201 vuelve a contar: su pago se va con ella
    sat_en_memoria.responder(f201b.uuid, VIGENTE)

    assert _al_revisar(c, sat_en_memoria, "PE-11") == _uuids(c, "F-201", "F-201B")

    assert _pagado(c, "PE-11") == D("3000.00")


def test_f102_desligada_sin_ningun_pago_no_se_consulta(c, sat_en_memoria):
    _desligar(c, "F-102", "PE-10")

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101")


def test_f102_ligada_a_pe11_se_consulta_en_pe11_y_no_en_pe10_y_desligada_de_el_tambien(
    c, sat_en_memoria
):
    _pagar(c, "F-102", "4000.00")
    _desligar(c, "F-102", "PE-10")
    facturas.ligar(c.tomas, c["F-102"], c["PE-11"])

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101")
    assert _al_revisar(c, sat_en_memoria, "PE-11") == _uuids(c, "F-201", "F-102")

    _desligar(c, "F-102", "PE-11")

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101")
    assert _al_revisar(c, sat_en_memoria, "PE-11") == _uuids(c, "F-201", "F-102")


def test_f102_con_4000_marcada_no_es_de_pedido_se_consulta_en_pe10(c, sat_en_memoria):
    _pagar(c, "F-102", "4000.00")
    _desligar(c, "F-102", "PE-10")
    facturas.marcar(c.tomas, c["F-102"])

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101", "F-102")


def test_f201_desligada_y_f201b_que_la_sustituye_ligada_a_pe11_se_consultan_una_vez(
    c, sat_en_memoria
):
    _pagar(c, "F-201", "3000.00")
    assert _llega_f201b(c).pedido == c["PE-11"]  # se ligó sola
    _desligar(c, "F-201", "PE-11")

    assert _al_revisar(c, sat_en_memoria, "PE-11") == _uuids(c, "F-201", "F-201B")


def test_el_egreso_que_acredita_a_f102_se_consulta_solo_con_ella_ligada(c, sat_en_memoria):
    """Los egresos que se consultan son los de las ligadas: el de una desligada no resta de nada."""
    _pagar(c, "F-102", "4000.00")
    egreso = c.egreso(88, "500.00", c["F-102"], dia=8)
    _desligar(c, "F-102", "PE-10")

    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101", "F-102")

    facturas.ligar(c.tomas, c["F-102"], c["PE-10"])  # control
    con_ella = [*_uuids(c, "F-101", "F-102"), egreso.uuid]
    assert _al_revisar(c, sat_en_memoria, "PE-10") == con_ella


def test_con_1_desligada_y_con_3_hace_las_mismas_consultas(c):
    def leer() -> tuple[list[str], int]:
        with CaptureQueriesContext(connection) as hechas:
            leidas = cuadre.de_los_que_depende(c["PE-10"])
            assert {f.empresa.rfc for f in leidas} == {c.encinal.rfc}  # la usa la consulta al SAT
        return [f.folio_mostrado for f in leidas], len(hechas)

    _pagar(c, "F-102", "4000.00")
    _desligar(c, "F-102", "PE-10")
    de_una, con_una = leer()
    for folio, dia in (("103", 6), ("104", 7)):
        c.otra_factura(folio, "1000.00", dia=dia, ligada_a="PE-10")
        _pagar(c, f"F-{folio}", "1000.00")
        _desligar(c, f"F-{folio}", "PE-10")
    de_tres, con_tres = leer()

    assert con_tres == con_una
    # Control: sí las leyó.
    assert (de_una, de_tres) == (["F-101", "F-102"], ["F-101", "F-102", "F-103", "F-104"])


def test_depende_de_alguno_dice_si_hay_que_consultar_y_solo_pregunta_a_la_base_sin_ligadas(c):
    _pagar(c, "F-201", "3000.00")
    _desligar(c, "F-201", "PE-11")
    en_el_sat(c["F-401"])  # la única ligada de PE-13, cancelada
    _desligar(c, "F-501", "PE-15")  # sin pagos
    folios = ["PE-10", "PE-11", "PE-12", "PE-13", "PE-15"]

    def depende(folio: str) -> tuple[bool, int]:
        su_cuadre = cuadre.de(c[folio])
        with CaptureQueriesContext(connection) as hechas:
            respuesta = cuadre.depende_de_alguno(c[folio], su_cuadre)
        return respuesta, len(hechas)

    assert {folio: depende(folio) for folio in folios} == {
        "PE-10": (True, 0),  # con ligadas
        "PE-11": (True, 1),  # sin ligadas, con una desligada con pagos
        "PE-12": (False, 1),  # sin facturas
        "PE-13": (True, 0),  # con una ligada, aunque ya no cuente
        "PE-15": (False, 1),  # sin ligadas, con una desligada sin pagos
    }
    # Lo mismo que si se leyeran.
    assert {folio: bool(cuadre.de_los_que_depende(c[folio])) for folio in folios} == {
        "PE-10": True,
        "PE-11": True,
        "PE-12": False,
        "PE-13": True,
        "PE-15": False,
    }


# El botón, en el cuadre del pedido.


def _cuadre(client, quien, nombre: str, pedido) -> str:
    client.force_login(quien)
    return elemento(client.get(reverse(nombre, args=[pedido.pk])).text, "[data-cuadre]")


def _pulsar(client, cuadre_del_pedido: str):
    """Pulsa «Revisar estatus en el SAT» del bloque, que tiene que llevarlo: envía lo que manda a
    donde dice su formulario, y sigue a donde lleva."""
    formulario, boton = "[data-revisar-estatus]", "[data-revisar-comprobantes]"
    metodo, direccion = a_donde_envia(cuadre_del_pedido, formulario, boton)
    assert metodo == "post"
    envio = como_datos(lo_que_manda(cuadre_del_pedido, formulario, boton))
    return client.post(direccion, envio, follow=True)


def _cifra_pagada(cuadre_del_pedido: str) -> str:
    return texto(elemento(cuadre_del_pedido, "[data-cifra=pagado]"))


def test_rosa_revisa_pe11_sin_ninguna_ligada_y_su_pagado_pasa_de_3000_a_cero(
    client, c, sat_en_memoria
):
    _pagar(c, "F-201", "3000.00")
    _desligar(c, "F-201", "PE-11")
    sat_en_memoria.responder(_llega_f201b(c).uuid, CANCELADO)
    antes = _cuadre(client, c.rosa, "compras:pagos_del_pedido", c["PE-11"])
    assert _cifra_pagada(antes) == "$3,000.00"
    assert elementos(antes, "[data-factura]") == []  # el bloque no lista a la desligada

    respuesta = _pulsar(client, antes)

    assert respuesta.redirect_chain[-1][0] == reverse(
        "compras:pagos_del_pedido", args=[c["PE-11"].pk]
    )
    assert mensajes(respuesta.text) == ["El SAT respondió por los 2 comprobantes del pedido."]
    assert _cifra_pagada(elemento(respuesta.text, "[data-cuadre]")) == "$0.00"


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_pe11_con_solo_f201_desligada_lleva_el_boton_si_f201_tiene_pagos(client, c, nombre):
    _desligar(c, "F-201", "PE-11")
    sin_pagos = _cuadre(client, c.rosa, nombre, c["PE-11"])
    assert elementos(sin_pagos, "[data-revisar-estatus]") == []

    _pagar(c, "F-201", "3000.00")  # control

    con_pagos = _cuadre(client, c.rosa, nombre, c["PE-11"])
    assert len(elementos(con_pagos, "[data-revisar-estatus]")) == 1


def test_pe15_cancelado_recupera_los_3000_de_f501_al_revisarlo_desde_su_pagina(
    client, c, sat_en_memoria
):
    _pagar(c, "F-501", "3000.00")
    pedidos.cancelar(c.g_torre.compras, c["PE-15"], "Ya no se ocupa")
    sat_en_memoria.responder(c["F-501"].uuid, CANCELADO)
    antes = _cuadre(client, c.rosa, "compras:pedido", c["PE-15"])
    assert _cifra_pagada(antes) == "$0.00"

    respuesta = _pulsar(client, antes)

    assert respuesta.redirect_chain[-1][0] == reverse("compras:pedido", args=[c["PE-15"].pk])
    assert mensajes(respuesta.text) == ["El SAT respondió por el comprobante del pedido."]
    despues = elemento(respuesta.text, "[data-cuadre]")
    assert _cifra_pagada(despues) == "$3,000.00"
    # F-501, ya cancelada en la app, se puede volver a revisar.
    assert len(elementos(despues, "[data-revisar-estatus]")) == 1


def test_si_f201_se_liga_a_pe10_con_pe11_abierto_revisar_pe11_avisa_que_no_hay_nada(
    client, c, sat_en_memoria
):
    _pagar(c, "F-201", "3000.00")
    _desligar(c, "F-201", "PE-11")
    abierto = _cuadre(client, c.rosa, "compras:pagos_del_pedido", c["PE-11"])
    facturas.ligar(c.tomas, c["F-201"], c["PE-10"])  # Tomás, desde su pantalla
    sat_en_memoria.expresiones.clear()

    respuesta = _pulsar(client, abierto)

    assert mensajes(respuesta.text) == [
        "El pedido ya no tiene comprobantes: no hay nada que revisar en el SAT."
    ]
    assert sat_en_memoria.consultados == []
    # Control: F-201 se consulta en PE-10, con sus ligadas.
    assert _al_revisar(c, sat_en_memoria, "PE-10") == _uuids(c, "F-101", "F-201", "F-102")
