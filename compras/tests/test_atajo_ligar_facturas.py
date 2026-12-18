"""El atajo «Ligar facturas (N por ligar)» del bloque de cuadre del pedido (ticket #140 de la spec
#129): N son las candidatas del pedido (`facturas.candidatas`); sale si el pedido tiene ligadas o
candidatas y su pantalla abre, solo a quien liga en su obra, en la página del pedido y en la de sus
pagos, y no en la lista de pedidos ni en el «Cuadre de los pedidos» de la obra.

Los datos son los del ticket: Promotora Estrella en Residencial Encinos, con sus pedidos PE-412,
PE-415, PE-418, PE-419 y PE-409 y las facturas por ligar de sus proveedores."""

from decimal import Decimal as D
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import empresas
from compras.models import Comprobante, ConceptoDelComprobante, SituacionDeLaFactura
from compras.tests.ligar_al_pedido import CANCELADA, LIGADA, Escenario, _validado, dia
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

PROMOTORA = "PES150101AB1"
TUBOS = "TCB170303EF3"
RIOS = "MRI180404GH4"
DELTA = "FDE190505IJ5"
ALTAMIRA = "AAL200606KL6"
ATAJO = "Ligar facturas"
LINEA = (("Tubo PVC sanitario 4 pulg", "10", "400.00"),)


@pytest.fixture
def e():
    admin = crear_administrador("admin-del-140")
    promotora = empresas.dar_de_alta(admin, "Promotora Estrella", clave="PE", rfc=PROMOTORA)
    encinos, mirador = crear_obra("Residencial Encinos"), crear_obra("Torre Mirador")
    tubos = _validado(admin, "Tubos y Conexiones del Bajío", TUBOS)
    rios = _validado(admin, "Materiales Ríos", RIOS)
    delta = _validado(admin, "Ferretera Delta", DELTA)
    altamira = _validado(admin, "Aceros Altamira", ALTAMIRA)
    e = Escenario(admin, promotora, None, encinos, mirador, None, tubos, rios)
    e.pedido("PE-412", encinos, LINEA, proveedor=tubos)
    pe415 = e.pedido("PE-415", encinos, LINEA, proveedor=rios, estado="cerrado")
    e.pedido("PE-418", encinos, LINEA, proveedor=delta)
    pe419 = e.pedido("PE-419", encinos, LINEA, proveedor=altamira)
    e.pedido("PE-409", encinos, LINEA, proveedor=tubos, estado="cancelado")
    e.factura("MR-501", "46400.00", dia(10, 5), emisor=RIOS, pedido=pe415, situacion=LIGADA)
    e.factura("MR-502", "2320.00", dia(10, 6), emisor=RIOS, pedido=pe415, situacion=LIGADA)
    e.factura(
        "AA-901",
        "5220.00",
        dia(10, 7),
        emisor=ALTAMIRA,
        sat=CANCELADA,
        pedido=pe419,
        situacion=LIGADA,
    )
    e.factura("BV-1310", "4640.00", dia(11, 3))
    e.factura("BV-1311", "6960.00", dia(11, 2))
    e.factura("BV-1318", "400.00", dia(11, 7), moneda="USD")
    e.factura("FD-701", "1160.00", dia(11, 4), emisor=DELTA, sat=CANCELADA)
    e.factura(
        "FD-702", "812.00", dia(11, 5), emisor=DELTA, situacion=SituacionDeLaFactura.NO_ES_DE_PEDIDO
    )
    e.renata = con_rol(
        admin,
        crear_usuario("renata"),
        encinos,
        Accion.EDITAR_PEDIDOS,
        Accion.VER_COSTOS,
        Accion.VER_PAGOS,
    )
    e.marta = con_rol(
        admin, crear_usuario("marta"), encinos, Accion.REGISTRAR_PAGOS, Accion.VER_COSTOS
    )
    e.tomas = con_rol(
        admin,
        crear_usuario("tomas"),
        encinos,
        Accion.VER_PEDIDOS,
        Accion.AUTORIZAR_PEDIDOS,
        Accion.VER_COSTOS,
    )
    e.sergio = con_rol(admin, crear_usuario("sergio"), encinos, Accion.EDITAR_PEDIDOS)
    return e


def _pagina(client, quien, url) -> str:
    client.force_login(quien)
    respuesta = client.get(url)
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _del_pedido(client, quien, pedido) -> str:
    return _pagina(client, quien, reverse("compras:pedido", args=[pedido.pk]))


def _de_sus_pagos(client, quien, pedido) -> str:
    return _pagina(client, quien, reverse("compras:pagos_del_pedido", args=[pedido.pk]))


def _atajo(html) -> str:
    """El texto del atajo, buscado dentro del bloque de cuadre."""
    return texto(elemento(elemento(html, "[data-cuadre]"), "[data-ligar-facturas]"))


# N es el número de candidatas del pedido.


def test_n_son_las_candidatas_del_pedido_tambien_la_de_otra_moneda(client, e):
    assert _atajo(_del_pedido(client, e.renata, e.pedidos["PE-412"])) == (
        "Ligar facturas (3 por ligar)"
    )


def test_la_que_se_liga_deja_de_contar(client, e):
    Comprobante.objects.filter(pk=e.facturas["BV-1311"].pk).update(
        pedido=e.pedidos["PE-412"], situacion=LIGADA
    )

    assert _atajo(_del_pedido(client, e.renata, e.pedidos["PE-412"])) == (
        "Ligar facturas (2 por ligar)"
    )


def test_ni_la_cancelada_ni_la_que_no_es_de_pedido_cuentan(client, e):
    html = _del_pedido(client, e.renata, e.pedidos["PE-418"])

    assert ATAJO not in html
    assert elementos(html, "[data-cuadre]")  # control: el bloque salió


# Sale con ligadas o candidatas, aunque N sea 0; no sin ellas ni en un pedido cancelado.


def test_sale_con_ligadas_aunque_no_haya_candidatas(client, e):
    assert _atajo(_del_pedido(client, e.renata, e.pedidos["PE-415"])) == (
        "Ligar facturas (0 por ligar)"
    )


def test_sale_con_una_sola_ligada_aunque_este_cancelada(client, e):
    assert _atajo(_del_pedido(client, e.renata, e.pedidos["PE-419"])) == (
        "Ligar facturas (0 por ligar)"
    )


def test_no_sale_sin_ligadas_ni_candidatas(client, e):
    html = _del_pedido(client, e.renata, e.pedidos["PE-418"])

    assert ATAJO not in html
    assert texto(elemento(html, "[data-cuadre]")).startswith("Cuadre")  # control


def test_no_sale_en_un_pedido_cancelado(client, e):
    html = _del_pedido(client, e.renata, e.pedidos["PE-409"])

    assert ATAJO not in html
    assert elementos(html, "[data-cuadre]")  # el bloque sí sale
    assert _atajo(_del_pedido(client, e.renata, e.pedidos["PE-412"])) == (
        "Ligar facturas (3 por ligar)"
    )  # control: el del mismo proveedor


# Solo a quien liga en la obra del pedido, también en sus pagos.


def test_quien_liga_lo_ve_en_el_pedido_y_en_sus_pagos(client, e):
    pe412 = e.pedidos["PE-412"]

    assert _atajo(_del_pedido(client, e.renata, pe412)) == "Ligar facturas (3 por ligar)"
    assert _atajo(_de_sus_pagos(client, e.renata, pe412)) == "Ligar facturas (3 por ligar)"


def test_contabilidad_no_lo_ve_en_los_pagos(client, e):
    html = _de_sus_pagos(client, e.marta, e.pedidos["PE-412"])

    assert ATAJO not in html
    assert elemento(elemento(html, "[data-cuadre]"), "[data-cifra=pedido]")  # control
    assert texto(elemento(html, "[data-cifra=pedido]")) == "$4,640.00"


def test_direccion_no_lo_ve(client, e):
    html = _del_pedido(client, e.tomas, e.pedidos["PE-412"])

    assert ATAJO not in html
    assert elementos(html, "[data-cuadre]")  # control


def test_ni_contabilidad_ni_direccion_lo_ven_en_un_pedido_con_ligadas(client, e):
    """Con ligadas, el atajo saldría aunque no vieran candidatas: lo quita que no ligan."""
    pe415 = e.pedidos["PE-415"]
    en_los_pagos = _de_sus_pagos(client, e.marta, pe415)
    en_el_pedido = _del_pedido(client, e.tomas, pe415)

    assert ATAJO not in en_los_pagos and ATAJO not in en_el_pedido
    assert "MR-501" in texto(elemento(en_los_pagos, "[data-cuadre]"))  # control
    assert "MR-501" in texto(elemento(en_el_pedido, "[data-cuadre]"))  # control
    assert _atajo(_de_sus_pagos(client, e.renata, pe415)) == "Ligar facturas (0 por ligar)"


def test_quien_no_ve_costos_no_lo_ve(client, e):
    html = _del_pedido(client, e.sergio, e.pedidos["PE-415"])

    assert ATAJO not in html
    facturas = texto(elemento(html, "[data-facturas-del-pedido]"))
    assert "MR-501" in facturas and "MR-502" in facturas  # control: el bloque salió
    assert not muestra_monto(html, D("46400.00"))


# La lista de pedidos y el «Cuadre de los pedidos» no lo llevan.


def test_la_lista_de_pedidos_no_lo_lleva(client, e):
    html = _pagina(client, e.renata, reverse("compras:pedidos", args=[e.encinos.pk]))

    assert ATAJO not in html
    lista = texto(elemento(html, "[data-pedidos-de-la-obra]"))
    assert "PE-412" in lista and "PE-415" in lista  # control
    assert _atajo(_del_pedido(client, e.renata, e.pedidos["PE-412"]))  # control


def test_el_cuadre_de_los_pedidos_no_lo_lleva(client, e):
    html = _pagina(client, e.renata, reverse("compras:cuadre", args=[e.encinos.pk]))

    assert ATAJO not in html
    # Control: los renglones de los dos pedidos salieron.
    assert elementos(html, "[data-pedido=PE-412]") and elementos(html, "[data-pedido=PE-415]")


# Abre la pantalla de ese pedido.


def _seguir(client, html) -> str:
    atajo = elemento(elemento(html, "[data-cuadre]"), "[data-ligar-facturas]")
    href = unescape(atajo.split('href="', 1)[1].split('"', 1)[0])
    respuesta = client.get(href)
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def test_el_atajo_abre_la_pantalla_con_sus_candidatas(client, e):
    pantalla = _seguir(client, _del_pedido(client, e.renata, e.pedidos["PE-412"]))

    assert "PE-412" in texto(elemento(pantalla, "[data-encabezado]"))
    folios = [texto(elemento(c, "[data-folio]")) for c in elementos(pantalla, "[data-candidata]")]
    assert sorted(folios) == ["BV-1310", "BV-1311", "BV-1318"]


def test_el_atajo_abre_la_pestana_con_el_pedido_elegido_y_sus_ligadas(client, e):
    pantalla = _seguir(client, _del_pedido(client, e.renata, e.pedidos["PE-415"]))

    assert "PE-415" in texto(elemento(pantalla, "[data-encabezado]"))
    assert elementos(pantalla, "[data-candidata]") == []
    ligadas = texto(elemento(pantalla, "[data-ligadas]"))
    assert "MR-501" in ligadas and "MR-502" in ligadas
    assert len(elementos(pantalla, "[data-ligada]")) == 2


# N se cuenta sin leer las candidatas: un número fijo de consultas, sean cuantas sean.


def _consultas_del_pedido(client, quien, pedido) -> tuple[list[str], str]:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        html = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()
    return [c["sql"] for c in consultas.captured_queries], html


def test_n_se_cuenta_sin_leer_las_candidatas(client, e):
    pe412 = e.pedidos["PE-412"]
    con_3, html = _consultas_del_pedido(client, e.renata, pe412)
    assert _atajo(html) == "Ligar facturas (3 por ligar)"  # control
    for n in range(27):
        e.factura(f"BV-15{n:02d}", "116.00", dia(11, 8))

    con_30, html = _consultas_del_pedido(client, e.renata, pe412)

    assert _atajo(html) == "Ligar facturas (30 por ligar)"
    assert len(con_30) == len(con_3)
    conceptos = ConceptoDelComprobante._meta.db_table
    assert not [sql for sql in con_30 if f'FROM "{conceptos}"' in sql]
