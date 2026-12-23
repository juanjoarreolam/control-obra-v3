"""La pantalla «Registrar pago» de General › Pagos (spec #172, ticket #176): lo que una empresa le
debe a un proveedor, de las obras donde quien la abre registra pagos. Lista las facturas ligadas
que cuentan con saldo y los pedidos con algo por facturar; los documentos marcados llegan en la
dirección (`?documento=factura-<pk>`, `?documento=por-facturar-<pk>`) con su saldo propuesto, y
los montos los ve solo quien ve costos en su obra. Lo que pasa al enviar está en
`test_registrar_pago_envia.py` (#177).

Los datos son los comunes de la spec (`tests.pagos_por_factura`): Encinal le debe a Materiales del
Bajío F-101 ($6,000.00) y F-102 ($4,000.00) de PE-10, F-201 ($3,000.00) de PE-11 y F-501
($3,000.00) de PE-15; por facturar, PE-10 $9,940.00, PE-11 $5,000.00 y PE-12 $2,500.00.
"""

import datetime
import re

import pytest
from django.urls import reverse

from compras import facturas, pedidos
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, con_rol, crear_usuario
from pagos import registrar_pago
from tests.elementos import elemento, elementos, texto
from tests.pagos_por_factura import (
    DatosComunes,
    documentos_en_registrar_pago,
    en_el_sat,
    transferencia,
)

pytestmark = pytest.mark.django_db

DIA_DE_PAGO = datetime.date(2026, 12, 9)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _url(c, empresa=None, proveedor=None) -> str:
    return reverse(
        "pagos:registrar_pago",
        args=[(empresa or c.encinal).pk, (proveedor or c.bajio).pk],
    )


def _abrir(client, usuario, c, *documentos, empresa=None, proveedor=None) -> str:
    """La pantalla de `empresa` (Encinal) y `proveedor` (Materiales del Bajío) abierta por
    `usuario`, con `documentos` marcados en la dirección (cada uno, su clave)."""
    client.force_login(usuario)
    respuesta = client.get(_url(c, empresa, proveedor), {"documento": list(documentos)})
    assert respuesta.status_code == 200
    return respuesta.text


def _celda(renglon: str, marca: str) -> str:
    hallada = elementos(renglon, marca)
    return texto(hallada[0]) if hallada else ""


def _facturas(html: str) -> list[tuple[str, ...]]:
    """Cada factura de la lista: folio, fecha, vence, pedido, obra y saldo (vacío si no se ve)."""
    lista = elementos(html, "[data-facturas]")
    return [
        tuple(
            _celda(renglon, marca)
            for marca in (
                "[data-folio]",
                "[data-fecha]",
                "[data-vence]",
                "[data-pedido]",
                "[data-obra]",
                "[data-saldo]",
            )
        )
        for renglon in (elementos(lista[0], "[data-documento]") if lista else [])
    ]


def _por_facturar(html: str) -> list[tuple[str, ...]]:
    """Cada pedido con algo por facturar: folio, obra y lo por facturar (vacío si no se ve)."""
    lista = elementos(html, "[data-por-facturar]")
    return [
        tuple(_celda(renglon, marca) for marca in ("[data-pedido]", "[data-obra]", "[data-saldo]"))
        for renglon in (elementos(lista[0], "[data-documento]") if lista else [])
    ]


def _folios(html: str) -> list[str]:
    """Los folios de las facturas y de los pedidos por facturar, en su orden."""
    return [f[0] for f in _facturas(html)] + [p[0] for p in _por_facturar(html)]


def _clave(documento) -> str:
    """Cómo nombra la dirección a `documento`: una factura, o un pedido por su lo por facturar."""
    return registrar_pago.clave(documento)


def _renglon(html: str, documento) -> str:
    return elemento(html, f"[data-documento={_clave(documento)}]")


def _marcado(html: str, documento) -> bool:
    return documentos_en_registrar_pago(html)[_clave(documento)][0]


def _monto(html: str, documento) -> str:
    """Con qué valor llega el campo del monto del renglón de `documento`; vacío si no trae."""
    return documentos_en_registrar_pago(html)[_clave(documento)][1]


# Lista lo que se le debe a ese proveedor de esa empresa.


def test_rosa_ve_lo_que_encinal_le_debe_a_materiales_del_bajio(client, c):
    html = _abrir(client, c.rosa, c)

    assert _facturas(html) == [
        ("F-101", "1 Dic 2026", "31 Dic 2026", "PE-10", "Torre Arce", "$6,000.00"),
        ("F-102", "5 Dic 2026", "4 Ene 2027", "PE-10", "Torre Arce", "$4,000.00"),
        ("F-201", "3 Dic 2026", "3 Dic 2026", "PE-11", "Bosque Sur", "$3,000.00"),
        ("F-501", "2 Dic 2026", "2 Dic 2026", "PE-15", "Torre Arce", "$3,000.00"),
    ]
    assert _por_facturar(html) == [
        ("PE-10", "Torre Arce", "$9,940.00"),
        ("PE-11", "Bosque Sur", "$5,000.00"),
        ("PE-12", "Bosque Sur", "$2,500.00"),
    ]
    encabezado = texto(elemento(html, "[data-de-quien]"))
    assert "Materiales del Bajío" in encabezado
    assert "Constructora Encinal" in encabezado


def test_no_salen_las_facturas_de_otra_empresa_ni_de_otro_proveedor(client, c):
    html = _abrir(client, c.rosa, c)

    assert "F-301" not in html
    assert "F-401" not in html
    assert "IR-5" not in html
    assert "PE-13" not in html
    assert "F-101" in _folios(html)  # control: la misma pantalla sí lista lo suyo


def test_en_la_de_roble_y_materiales_del_bajio_sale_f301(client, c):
    html = _abrir(client, c.rosa, c, empresa=c.roble)

    assert _facturas(html) == [
        ("F-301", "1 Dic 2026", "1 Dic 2026", "IR-5", "Torre Arce", "$1,000.00")
    ]
    assert _por_facturar(html) == []
    assert "F-101" not in html


def test_en_la_de_encinal_y_aceros_del_norte_sale_f401_y_no_f101(client, c):
    html = _abrir(client, c.rosa, c, proveedor=c.aceros)

    assert [f[0] for f in _facturas(html)] == ["F-401"]
    assert "F-101" not in html


# No lista lo que no se paga.


@pytest.mark.parametrize("documento", ["F-201", "PE-11"], ids=["la-nombra", "sin-factura"])
@pytest.mark.parametrize(
    ("pagado", "f201"),
    [("3000.00", None), ("2999.99", "$0.01")],
    ids=["pagada-completa", "le-falta-un-centavo"],
)
def test_f201_pagada_sale_solo_con_lo_que_le_falta(client, c, documento, pagado, f201):
    """Con un pago que la nombra, o con uno sin factura de su pedido, que la cubre primero."""
    transferencia(c.rosa, (c[documento], pagado), fecha=DIA_DE_PAGO)

    html = _abrir(client, c.rosa, c)

    saldos = {f[0]: f[5] for f in _facturas(html)}
    assert saldos.get("F-201") == f201
    assert saldos["F-101"] == "$6,000.00"  # control
    # Lo pagado cabe en F-201: no baja lo por facturar de PE-11.
    assert ("PE-11", "Bosque Sur", "$5,000.00") in _por_facturar(html)


def test_pe15_no_sale_entre_los_pedidos_por_facturar(client, c):
    html = _abrir(client, c.rosa, c)

    assert [p[0] for p in _por_facturar(html)] == ["PE-10", "PE-11", "PE-12"]
    assert "F-501" in _folios(html)  # control: su factura sí sale


def _por_ligar(c):
    return c.otra_factura("601", "1160.00", dia=7)


def _no_es_de_pedido(c):
    factura = c.otra_factura("602", "1160.00", dia=7)
    facturas.marcar(c.tomas, factura)
    return factura


def _cancelada(c):
    factura = c.otra_factura("603", "1160.00", dia=7, ligada_a="PE-12")
    en_el_sat(factura)
    return factura


def _sustituida(c):
    sustituida = c.otra_factura("604", "1160.00", dia=7, ligada_a="PE-12")
    sustituta = c.otra_factura("605", "1160.00", dia=8, sustituye=sustituida)
    assert sustituta.pedido == c["PE-12"]
    return sustituida


def _en_dolares(c):
    return c.otra_factura("606", "1160.00", dia=7, ligada_a="PE-12", moneda="USD")


@pytest.mark.parametrize(
    "factura", [_por_ligar, _no_es_de_pedido, _cancelada, _sustituida, _en_dolares]
)
def test_no_sale_una_factura_que_no_se_paga(client, c, factura):
    folio = factura(c).folio_mostrado

    html = _abrir(client, c.rosa, c)

    assert folio not in html
    assert "F-101" in _folios(html)  # control


def test_la_sustituta_si_sale_en_lugar_de_la_sustituida(client, c):
    _sustituida(c)

    html = _abrir(client, c.rosa, c)

    assert ("F-605", "8 Dic 2026", "8 Dic 2026", "PE-12", "Bosque Sur", "$1,160.00") in _facturas(
        html
    )


def test_no_sale_un_pedido_cancelado(client, c):
    pedidos.cancelar(c.g_bosque.compras, c["PE-12"], "Ya no se necesita")

    html = _abrir(client, c.rosa, c)

    assert "PE-12" not in html
    assert "F-101" in _folios(html)  # control


def test_no_sale_un_pedido_por_autorizar(client, c):
    pedido = c.por_autorizar(c.g_torre)

    html = _abrir(client, c.rosa, c)

    assert f"por-facturar-{pedido.pk}" not in html
    assert [p[0] for p in _por_facturar(html)] == ["PE-10", "PE-11", "PE-12"]
    assert "F-101" in _folios(html)  # control


# Cada quien ve solo lo de las obras donde registra pagos.


def test_lupe_ve_solo_lo_de_torre_arce(client, c):
    html = _abrir(client, c.lupe, c)

    assert _folios(html) == ["F-101", "F-102", "F-501", "PE-10"]
    for ajeno in ("F-201", "PE-11", "PE-12"):
        assert ajeno not in html
    # Control: Rosa, en la misma pantalla, ve todo.
    assert _folios(_abrir(client, c.rosa, c)) == [
        "F-101",
        "F-102",
        "F-201",
        "F-501",
        "PE-10",
        "PE-11",
        "PE-12",
    ]


def test_tomas_que_no_registra_pagos_en_ninguna_obra_no_la_abre(client, c):
    client.force_login(c.tomas)

    assert client.get(_url(c)).status_code == 403
    client.force_login(c.rosa)
    assert client.get(_url(c)).status_code == 200  # control


def test_direccion_que_ve_pagos_sin_registrarlos_no_la_abre(client, c):
    direccion = c.g_torre.direccion
    client.force_login(direccion)

    assert client.get(reverse("pagos:lo_por_pagar")).status_code == 200  # control: abre Pagos
    assert client.get(_url(c)).status_code == 403


def test_con_una_empresa_o_un_proveedor_que_no_existen_da_404(client, c):
    client.force_login(c.rosa)
    nadie = 999_999

    sin_empresa = reverse("pagos:registrar_pago", args=[nadie, c.bajio.pk])
    sin_proveedor = reverse("pagos:registrar_pago", args=[c.encinal.pk, nadie])
    assert client.get(sin_empresa).status_code == 404
    assert client.get(sin_proveedor).status_code == 404


# Lo marcado llega en la dirección.


def test_f102_llega_marcada_con_sus_4000_propuestos_y_las_demas_sin_marcar_ni_monto(client, c):
    html = _abrir(client, c.rosa, c, _clave(c["F-102"]))

    assert _marcado(html, c["F-102"])
    assert _monto(html, c["F-102"]) == "4000.00"
    for otro in ("F-101", "F-201", "F-501", "PE-10", "PE-11", "PE-12"):
        assert not _marcado(html, c[otro]), otro
        assert _monto(html, c[otro]) == "", otro
    assert texto(elemento(html, "[data-suma]")) == "$4,000.00"


def test_lo_por_facturar_de_pe12_llega_marcado_con_sus_2500(client, c):
    pe12 = c["PE-12"]

    html = _abrir(client, c.rosa, c, _clave(pe12), _clave(c["F-101"]))

    assert _marcado(html, pe12)
    assert _monto(html, pe12) == "2500.00"
    assert _marcado(html, c["F-101"])
    assert _monto(html, c["F-101"]) == "6000.00"
    assert texto(elemento(html, "[data-suma]")) == "$8,500.00"


def test_f301_en_la_direccion_se_ignora(client, c):
    html = _abrir(client, c.rosa, c, _clave(c["F-301"]), _clave(c["F-102"]))

    assert "F-301" not in html
    assert _clave(c["F-301"]) not in html
    # Control: F-102, que llega con ella, sí se marca.
    assert _marcado(html, c["F-102"])
    assert texto(elemento(html, "[data-suma]")) == "$4,000.00"


def test_lo_que_la_direccion_no_nombra_bien_se_ignora(client, c):
    html = _abrir(client, c.rosa, c, "factura-x", "por-facturar-", "otra-cosa-1", "")

    assert not any(
        " checked" in casilla for casilla in re.findall(r'<input[^>]*name="documento"[^>]*>', html)
    )
    assert len(_folios(html)) == 7  # control: la pantalla sí se pintó


def test_cada_monto_lleva_su_etiqueta_para_el_celular(client, c):
    """Apilado, cada renglón pinta la etiqueta de sus celdas (`data-etiqueta`): la del monto dice
    qué es la caja, también en lo por facturar."""
    html = _abrir(client, c.rosa, c)

    for folio in ("F-101", "PE-12"):
        celda = elemento(_renglon(html, c[folio]), "[data-etiqueta=Monto]")
        assert 'name="monto-' in celda, folio


# Lo ya pagado de una factura que se desligó: no cuenta en ninguna obra, y la pantalla lo avisa.


def _avisados(html: str) -> list[str]:
    """Los pagos sin pedido del aviso, como se leen."""
    return [texto(li) for li in elementos(html, "[data-pago-sin-pedido]")]


def _pagada(c, folio, referencia, *, dia=9, monto="3000.00"):
    """La factura `folio`, con lo pagado de `monto` el `dia` de diciembre en `referencia`."""
    fecha = datetime.date(2026, 12, dia)
    transferencia(c.rosa, (c[folio], monto), fecha=fecha, referencia=referencia)
    return c[folio]


def test_el_pago_de_una_factura_desligada_se_avisa_hasta_que_se_liga(client, c):
    f501 = _pagada(c, "F-501", "SPEI-1", monto="2900.00")
    transferencia(c.rosa, (c["F-101"], "1000.00"), fecha=DIA_DE_PAGO, referencia="SPEI-2")
    assert _avisados(_abrir(client, c.rosa, c)) == []

    facturas.desligar(c.tomas, f501, c["PE-15"])

    html = _abrir(client, c.rosa, c)
    assert "PE-15" in [p[0] for p in _por_facturar(html)]  # lo que ya se pagó, otra vez por pagar
    aviso = elemento(html, "[data-pagos-sin-pedido]")
    assert "No cuentan en ninguna obra mientras su factura no esté ligada a un pedido" in texto(
        aviso
    )
    assert _avisados(aviso) == [
        "SPEI-1 por $2,900.00 paga F-501, que se desligó del PE-15 y está por ligar."
    ]
    f501.refresh_from_db()
    facturas.ligar(c.tomas, f501, c["PE-15"])
    assert _avisados(_abrir(client, c.rosa, c)) == []


def test_el_de_una_marcada_no_es_de_pedido_tambien_se_avisa(client, c):
    f501 = _pagada(c, "F-501", "SPEI-1")
    facturas.desligar(c.tomas, f501, c["PE-15"])
    f501.refresh_from_db()
    facturas.marcar(c.tomas, f501)

    assert _avisados(_abrir(client, c.rosa, c)) == [
        "SPEI-1 por $3,000.00 paga F-501, que se desligó del PE-15 y está marcada «no es de "
        "pedido»."
    ]


def test_el_de_una_desligada_que_el_sat_cancela_cuenta_en_su_pedido_y_no_se_avisa(client, c):
    f501 = _pagada(c, "F-501", "SPEI-1")
    f201 = _pagada(c, "F-201", "SPEI-2")
    facturas.desligar(c.tomas, f501, c["PE-15"])
    facturas.desligar(c.tomas, f201, c["PE-11"])
    en_el_sat(f501)

    html = _abrir(client, c.rosa, c)

    assert _avisados(html) == [
        "SPEI-2 por $3,000.00 paga F-201, que se desligó del PE-11 y está por ligar."
    ]


def test_se_avisan_por_fecha_y_solo_los_de_las_obras_donde_registra(client, c):
    f501 = _pagada(c, "F-501", "SPEI-1", dia=12)
    f201 = _pagada(c, "F-201", "SPEI-2", dia=10, monto="1700.00")
    facturas.desligar(c.tomas, f501, c["PE-15"])
    facturas.desligar(c.tomas, f201, c["PE-11"])
    de_f201 = "SPEI-2 por $1,700.00 paga F-201, que se desligó del PE-11 y está por ligar."
    de_f501 = "SPEI-1 por $3,000.00 paga F-501, que se desligó del PE-15 y está por ligar."

    assert _avisados(_abrir(client, c.rosa, c)) == [de_f201, de_f501]
    assert _avisados(_abrir(client, c.lupe, c)) == [de_f501]  # Bosque Sur no es suya
    # Ni sale al pagarle a otro proveedor, ni a nombre de otra empresa.
    assert _avisados(_abrir(client, c.rosa, c, proveedor=c.aceros)) == []
    assert _avisados(_abrir(client, c.rosa, c, empresa=c.roble)) == []


def test_a_quien_no_ve_costos_se_le_avisa_sin_el_monto(client, c):
    facturas.desligar(c.tomas, _pagada(c, "F-501", "SPEI-1", monto="2900.00"), c["PE-15"])

    de_beto, de_lupe = _abrir(client, c.beto, c), _abrir(client, c.lupe, c)

    assert _avisados(de_beto) == ["SPEI-1 paga F-501, que se desligó del PE-15 y está por ligar."]
    assert not muestra_monto(de_beto, "2900.00")
    assert muestra_monto(elemento(de_lupe, "[data-pagos-sin-pedido]"), "2900.00")  # control


# Los montos solo a quien ve costos.


def test_beto_ve_f101_y_pe10_sin_saldos_ni_montos_propuestos(client, c):
    pe10 = c["PE-10"]

    html = _abrir(client, c.beto, c, _clave(c["F-101"]), _clave(pe10))

    assert [f[0] for f in _facturas(html)] == ["F-101", "F-102", "F-501"]
    assert [p[0] for p in _por_facturar(html)] == ["PE-10"]
    assert _marcado(html, c["F-101"])
    assert _monto(html, c["F-101"]) == ""
    assert _monto(html, pe10) == ""
    for monto in ("6000.00", "4000.00", "3000.00", "9940.00"):
        assert not muestra_monto(html, monto), monto
    assert "data-propuesto" not in html


def test_lupe_si_ve_los_saldos_y_los_montos_propuestos_de_f101_y_pe10(client, c):
    pe10 = c["PE-10"]

    html = _abrir(client, c.lupe, c, _clave(c["F-101"]), _clave(pe10))

    assert _facturas(html)[0] == (
        "F-101",
        "1 Dic 2026",
        "31 Dic 2026",
        "PE-10",
        "Torre Arce",
        "$6,000.00",
    )
    assert _por_facturar(html) == [("PE-10", "Torre Arce", "$9,940.00")]
    assert _monto(html, c["F-101"]) == "6000.00"
    assert _monto(html, pe10) == "9940.00"
    # Control del de Beto: esos cuatro montos sí están en la página.
    for monto in ("6000.00", "4000.00", "3000.00", "9940.00"):
        assert muestra_monto(html, monto), monto


def test_nora_ve_los_saldos_solo_en_la_obra_donde_ve_costos(client, c):
    """Nora registra pagos en las dos obras y ve costos solo en Torre Arce: de Bosque Sur ve
    F-201, PE-11 y PE-12 sin su saldo ni monto propuesto, aunque lleguen marcados."""
    nora = crear_usuario("nora")
    asignar(nora, "contabilidad", c.torre_arce)
    con_rol(c.admin, nora, c.bosque_sur, Accion.VER_PAGOS, Accion.REGISTRAR_PAGOS)
    marcados = [c["F-101"], c["F-201"], c["PE-10"], c["PE-12"]]

    html = _abrir(client, nora, c, *(_clave(d) for d in marcados))

    assert {f[0]: f[5] for f in _facturas(html)} == {
        "F-101": "$6,000.00",
        "F-102": "$4,000.00",
        "F-201": "",
        "F-501": "$3,000.00",
    }
    assert {p[0]: p[2] for p in _por_facturar(html)} == {
        "PE-10": "$9,940.00",
        "PE-11": "",
        "PE-12": "",
    }
    assert [(_marcado(html, d), _monto(html, d)) for d in marcados] == [
        (True, "6000.00"),
        (True, ""),
        (True, "9940.00"),
        (True, ""),
    ]
    assert "data-propuesto" not in _renglon(html, c["F-201"])
    assert "data-propuesto" in _renglon(html, c["F-101"])  # control
    for monto in ("5000.00", "2500.00"):  # lo por facturar de PE-11 y el de PE-12
        assert not muestra_monto(html, monto), monto


# Marca «Pagos» en el menú y lleva sus migas.

_MARCADA = re.compile(r'<a\b[^>]*aria-current="page"[^>]*>.*?</a>', re.DOTALL)


def test_el_menu_marca_pagos_y_las_migas_llevan_a_lo_por_pagar(client, c):
    html = _abrir(client, c.rosa, c)

    marcadas = [texto(liga) for liga in _MARCADA.findall(elemento(html, "#menu"))]
    assert marcadas == ["Pagos"]
    migas = elemento(html, "[data-migas]")
    assert re.findall(r'href="([^"]*)"', migas) == [reverse("pagos:lo_por_pagar")]
    assert texto(migas) == "General Pagos Registrar pago"


def test_a_beto_que_no_abre_pagos_las_migas_no_lo_ligan(client, c):
    html = _abrir(client, c.beto, c)

    assert reverse("pagos:lo_por_pagar") not in elemento(html, "[data-migas]")
    assert texto(elemento(html, "[data-migas]")) == "General Pagos Registrar pago"
    # Control: Beto sí abre la pantalla, con lo de Torre Arce.
    assert "F-101" in _folios(html)
