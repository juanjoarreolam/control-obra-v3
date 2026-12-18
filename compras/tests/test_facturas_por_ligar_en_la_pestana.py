"""Las facturas por ligar del pedido elegido en «Pedidos por facturar» (ticket #153, spec #150):
las candidatas de hoy, en el orden de hoy (`facturas.en_tres_tramos` puesto de corrido), en una
sola lista y sin leyendas. Cada factura dice solo su folio, su fecha, su importe, su estatus si no
es el normal, el aviso del 69-B si aplica y «Ver sus conceptos», que despliega sus conceptos sin
marcarla. Cada una lleva su casilla, también para quien solo compara; la selección (las marcadas,
las desplegadas y la resaltada) va en la dirección, y sin JavaScript «Comparar las marcadas»
vuelve a la pestaña con ella.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
PE-412 en Torre Arce con sus doce facturas por ligar de Materiales del Bajío, y Tomás, Inés, Beto
y Rosa."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import facturas
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import Concepto, Encinal, en_diciembre, encinal
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

PESTANA = "pedidos_por_facturar"
# El orden de hoy a quien ve costos en Torre Arce (Tomás, Beto). Las tres que no se parecen a
# ninguna línea (BV-2012, BV-2013 y BV-2014) van por su cercanía a la falta por facturar, que entra
# al orden de hoy antes que la antigüedad: BV-2013 ($5,800.00) la deja más cerca de cero que
# BV-2014 ($2,598.40) y que BV-2012 ($1,431.44). El caso del ticket las lista por antigüedad, que
# es el orden de quien no ve costos (`A_QUIEN_NO_VE_COSTOS`).
LAS_DOCE = [
    "BV-2004",
    "BV-2001",
    "BV-2003",
    "BV-2008",
    "BV-2002",
    "BV-2005",
    "BV-2006",
    "BV-2007",
    "BV-2013",
    "BV-2014",
    "BV-2012",
    "BV-2009",
]
A_QUIEN_NO_VE_COSTOS = [*LAS_DOCE[:8], "BV-2012", "BV-2013", "BV-2014", "BV-2009"]
LAS_CINCO_PRIMERAS = LAS_DOCE[:5]
OTRA_MONEDA = "en otra moneda: no se suma ni se compara"


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _pestana(client, quien, e: Encinal, folio: str = "PE-412", **seleccion) -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido y la selección de `seleccion`
    (cada clave, una lista de folios de factura: `marcada`, `desplegada`, `resaltada`)."""
    client.force_login(quien)
    parametros = {k: [e[f].pk for f in folios] for k, folios in seleccion.items()}
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": PESTANA, "pedido": e[folio].pk, **parametros},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _seguir(client, href: str) -> str:
    respuesta = client.get(href.replace("&amp;", "&"))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _por_ligar(html: str) -> str:
    """La sección de las facturas por ligar, en el lado derecho."""
    return elemento(elemento(html, "[data-pedido-elegido]"), "[data-facturas-por-ligar]")


def _renglones(html: str) -> list[str]:
    return elementos(_por_ligar(html), "[data-candidata]")


def _folios(html: str) -> list[str]:
    """Los folios de las facturas por ligar, en su orden."""
    return [texto(elemento(r, "[data-folio]")) for r in _renglones(html)]


def _renglon(html: str, e: Encinal, folio: str) -> str:
    return elemento(_por_ligar(html), f"[data-candidata={e[folio].pk}]")


def _fila(html: str, e: Encinal, folio: str) -> str:
    return elemento(_renglon(html, e, folio), "[data-fila]")


def _marcada(renglon: str) -> bool:
    return "checked" in etiqueta(renglon, "[data-casilla]")


def _desplegar(renglon: str) -> str:
    """La dirección de su «Ver sus conceptos» (o «Ocultar sus conceptos»)."""
    return re.search(r'href="([^"]*)"', etiqueta(renglon, "[data-desplegar]"))[1]


def _consulta(href: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(href.replace("&amp;", "&")).query)


def _pks(e: Encinal, *folios: str) -> list[str]:
    return [str(e[f].pk) for f in folios]


def _comparar(client, quien, e: Encinal, *marcadas: str, folio: str = "PE-412", **seleccion):
    """Sin JavaScript: abre la pestaña con `folio` elegido, marca `marcadas` y pulsa «Comparar
    las marcadas». Da la respuesta, sin seguirla."""
    html = _pestana(client, quien, e, folio, **seleccion)
    metodo, accion = a_donde_envia(html, "[data-casillas]", "[data-comparar]")
    assert metodo == "post"
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))
    datos["marcada"] = datos.get("marcada", []) + _pks(e, *marcadas)
    return client.post(accion, datos)


# Las facturas por ligar son las candidatas de hoy.


def test_las_del_pe412_son_sus_doce_candidatas(client, e):
    folios = _folios(_pestana(client, e.tomas, e))
    assert sorted(folios) == sorted(LAS_DOCE)
    hoy = facturas.candidatas(e.tomas, e["PE-412"])
    assert sorted(folios) == sorted(f.folio_mostrado for f in hoy)


def test_no_salen_la_de_otro_proveedor_ni_las_ligadas(client, e):
    folios = _folios(_pestana(client, e.tomas, e))
    assert "AN-55" not in folios
    assert "BV-1990" not in folios
    assert "BV-1991" not in folios
    assert "BV-2001" in folios  # control


def _de_roble(client, quien, e: Encinal) -> list[str]:
    """Los folios de las facturas por ligar del IR-7, de Inmobiliaria Roble, en su pestaña."""
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": e.roble.pk, "pestana": PESTANA, "pedido": e["IR-7"].pk},
    )
    assert respuesta.status_code == 200
    return _folios(respuesta.content.decode())


@pytest.mark.parametrize("quien", ["tomas", "ines"])
def test_no_sale_la_del_mismo_proveedor_a_otra_empresa(client, e, quien):
    """BV-2030, por ligar, de Materiales del Bajío a Inmobiliaria Roble: es candidata del IR-7, de
    Roble, y no del PE-412, de Encinal."""
    e.factura(
        "BV-2030",
        en_diciembre(9),
        Concepto("", "GRAVA 3/4", "4", "m3", "250.00"),
        empresa=e.roble,
    )
    quien = getattr(e, quien)

    folios = _folios(_pestana(client, quien, e))

    assert "BV-2030" not in folios
    assert sorted(folios) == sorted(LAS_DOCE)  # control: las doce de Encinal sí
    # Control: quien mira sí la ve, en el pedido de su empresa, y ahí no salen las de Encinal.
    assert _de_roble(client, quien, e) == ["BV-2030"]


def test_no_sale_la_que_se_marco_como_no_es_de_pedido(client, e):
    antes = _folios(_pestana(client, e.tomas, e))
    Comprobante.objects.filter(pk=e["BV-2006"].pk).update(
        situacion=SituacionDeLaFactura.NO_ES_DE_PEDIDO
    )

    folios = _folios(_pestana(client, e.tomas, e))

    assert "BV-2006" in antes  # control: por ligar, sí salía
    assert folios == [f for f in LAS_DOCE if f != "BV-2006"]


def test_la_seccion_dice_su_proveedor_y_cuantas(client, e):
    seccion = _por_ligar(_pestana(client, e.tomas, e))
    assert (
        texto(elemento(seccion, "#facturas-por-ligar"))
        == "Facturas por ligar de Materiales del Bajío 12"
    )


# En el orden de hoy, en una sola lista.


def test_van_en_el_orden_de_hoy(client, e):
    folios = _folios(_pestana(client, e.tomas, e))
    assert folios[:5] == ["BV-2004", "BV-2001", "BV-2003", "BV-2008", "BV-2002"]
    assert sorted(folios[5:8]) == ["BV-2005", "BV-2006", "BV-2007"]
    # Luego las tres que hoy van en «No se parecen a ninguna línea», por su cercanía.
    assert folios[8:11] == ["BV-2013", "BV-2014", "BV-2012"]
    assert folios[11] == "BV-2009"


def test_van_en_una_sola_lista_sin_el_rotulo_de_las_que_no_se_parecen(client, e):
    html = _pestana(client, e.tomas, e)
    assert "No se parecen a ninguna línea" not in html
    assert len(elementos(_por_ligar(html), "[data-por-ligar]")) == 1
    # Control: BV-2012, que hoy va en ese grupo, sí está en la lista.
    assert "BV-2012" in _folios(html)


def test_la_de_otra_moneda_va_al_final_y_no_se_suma_ni_se_compara(client, e):
    html = _pestana(client, e.tomas, e)
    assert _folios(html)[-1] == "BV-2009"
    assert texto(elemento(_fila(html, e, "BV-2009"), "[data-otra-moneda]")) == OTRA_MONEDA
    assert texto(elemento(_fila(html, e, "BV-2009"), "[data-importe]")) == "$500.00 USD"
    assert not elementos(_fila(html, e, "BV-2001"), "[data-otra-moneda]")  # control


def test_ines_ve_las_cinco_primeras_en_el_mismo_orden(client, e):
    assert _folios(_pestana(client, e.ines, e))[:5] == LAS_CINCO_PRIMERAS


def test_a_ines_sin_la_falta_las_que_no_se_parecen_van_por_antiguedad(client, e):
    """Inés no ve costos en Torre Arce: sin la cercanía, a los mismos pesos emparejados decide la
    antigüedad, como hoy."""
    folios = _folios(_pestana(client, e.ines, e))
    assert folios == A_QUIEN_NO_VE_COSTOS
    assert folios[8:11] == ["BV-2012", "BV-2013", "BV-2014"]


def test_beto_ve_las_mismas_en_el_mismo_orden(client, e):
    """Beto ve costos en Torre Arce sin ligar ahí: el orden con la falta, como Tomás."""
    assert _folios(_pestana(client, e.beto, e)) == LAS_DOCE


# Cada factura dice solo lo suyo.


def test_el_renglon_de_bv2001_dice_folio_fecha_importe_y_ver_sus_conceptos(client, e):
    fila = _fila(_pestana(client, e.tomas, e), e, "BV-2001")
    assert texto(elemento(fila, "[data-folio]")) == "BV-2001"
    assert texto(elemento(fila, "[data-fecha]")) == "2 Dic 2026"
    assert texto(elemento(fila, "[data-importe]")) == "$27,909.60"
    assert texto(elemento(fila, "[data-desplegar]")) == "Ver sus conceptos"
    assert texto(fila) == "BV-2001 · 2 Dic 2026 · $27,909.60 Ver sus conceptos"


def test_dentro_del_renglon_no_salen_el_resumen_ni_las_leyendas(client, e):
    html = _pestana(client, e.tomas, e)
    renglon = _renglon(html, e, "BV-2001")
    for leyenda in ("conceptos:", "igual", "Con esta factura", "faltarían", "También encaja"):
        assert leyenda not in renglon
        assert leyenda not in _por_ligar(html)
    assert "$27,909.60" in renglon  # control


def test_bv2003_con_un_estatus_que_no_es_el_normal_lo_dice_como_hoy(client, e):
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estatus_cancelacion="En proceso")
    fila = _fila(_pestana(client, e.tomas, e), e, "BV-2003")
    assert texto(elemento(fila, "[data-estatus]")) == "Vigente · cancelación: en proceso"
    # Control: BV-2001, con el estatus normal, no dice nada.
    assert not elementos(_fila(_pestana(client, e.tomas, e), e, "BV-2001"), "[data-estatus]")


def test_con_materiales_del_bajio_en_el_69b_el_aviso_sale_en_cada_renglon(client, e):
    html = _pestana(client, e.tomas, e)
    assert not elementos(_por_ligar(html), "[data-69b]")  # control: sin la lista, no sale
    Comprobante.objects.filter(rfc_emisor=e.bajio.rfc).update(validacion_efos="100")
    html = _pestana(client, e.tomas, e)
    for renglon in _renglones(html):
        assert "69-B" in texto(elemento(renglon, "[data-69b]"))
    assert len(elementos(_por_ligar(html), "[data-69b]")) == 12


# «Ver sus conceptos» despliega sin marcar ni comparar.


def test_ver_sus_conceptos_despliega_los_de_bv2001(client, e):
    html = _pestana(client, e.tomas, e)
    assert not elementos(_renglon(html, e, "BV-2001"), "[data-cuerpo]")  # plegada al llegar
    html = _seguir(client, _desplegar(_renglon(html, e, "BV-2001")))
    renglon = _renglon(html, e, "BV-2001")
    conceptos = [
        (
            texto(elemento(c, "[data-de-concepto=no_identificacion]")),
            texto(elemento(c, "[data-de-concepto=cantidad]")),
            texto(elemento(c, "[data-de-concepto=importe]")),
        )
        for c in elementos(elemento(renglon, "[data-cuerpo]"), "[data-concepto]")
    ]
    assert conceptos == [("TUB-PVC-4", "60 tramo", "$23,100.00"), ("Y-PVC-04", "10 pza", "$960.00")]
    assert texto(elemento(renglon, "[data-desplegar]")) == "Ocultar sus conceptos"


def test_desplegada_no_se_marca_ni_se_compara(client, e):
    html = _pestana(client, e.tomas, e, desplegada=["BV-2001"])
    renglon = _renglon(html, e, "BV-2001")
    assert elementos(renglon, "[data-cuerpo]")  # control: va desplegada
    assert not _marcada(renglon)
    assert "Coinciden" not in renglon
    assert "igual" not in renglon
    assert "Comparada sola" not in renglon


def test_la_direccion_de_ver_sus_conceptos_lleva_la_desplegada_y_nada_mas(client, e):
    href = _desplegar(_renglon(_pestana(client, e.tomas, e), e, "BV-2001"))
    consulta = _consulta(href)
    assert consulta["desplegada"] == _pks(e, "BV-2001")
    assert "marcada" not in consulta
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert consulta["pestana"] == [PESTANA]
    assert href.endswith(f"#candidata-{e['BV-2001'].pk}")


def test_ocultar_sus_conceptos_la_vuelve_a_plegar(client, e):
    html = _pestana(client, e.tomas, e, desplegada=["BV-2001", "BV-2003"])
    html = _seguir(client, _desplegar(_renglon(html, e, "BV-2001")))
    assert not elementos(_renglon(html, e, "BV-2001"), "[data-cuerpo]")
    assert elementos(_renglon(html, e, "BV-2003"), "[data-cuerpo]")  # control: la otra sigue


# Cada factura se marca; marcar no despliega.


def test_tomas_marca_bv2002_y_la_direccion_la_lleva_plegada(client, e):
    respuesta = _comparar(client, e.tomas, e, "BV-2002")
    assert respuesta.status_code == 302
    consulta = _consulta(respuesta.url)
    assert consulta["marcada"] == _pks(e, "BV-2002")
    assert "desplegada" not in consulta
    html = _seguir(client, respuesta.url)
    renglon = _renglon(html, e, "BV-2002")
    assert _marcada(renglon)
    assert not elementos(renglon, "[data-cuerpo]")
    assert texto(elemento(renglon, "[data-desplegar]")) == "Ver sus conceptos"
    assert not _marcada(_renglon(html, e, "BV-2001"))  # control


def test_la_marcada_se_distingue(client, e):
    """La marcada se distingue por su casilla marcada, también la que se marca en el navegador sin
    pedir la página (`:has(:checked)`, en la hoja de estilos)."""
    html = _pestana(client, e.tomas, e, marcada=["BV-2002"])
    assert _marcada(_renglon(html, e, "BV-2002"))
    assert not _marcada(_renglon(html, e, "BV-2001"))  # control


def test_las_ligas_de_ver_sus_conceptos_llevan_las_marcadas(client, e):
    html = _pestana(client, e.tomas, e, marcada=["BV-2002"])
    consulta = _consulta(_desplegar(_renglon(html, e, "BV-2001")))
    assert consulta["marcada"] == _pks(e, "BV-2002")
    assert consulta["desplegada"] == _pks(e, "BV-2001")
    html = _seguir(client, _desplegar(_renglon(html, e, "BV-2001")))
    assert _marcada(_renglon(html, e, "BV-2002"))
    assert not elementos(_renglon(html, e, "BV-2002"), "[data-cuerpo]")


@pytest.mark.parametrize("quien", ["tomas", "ines", "beto"])
def test_quien_liga_y_quien_solo_compara_tienen_las_casillas(client, e, quien):
    html = _pestana(client, getattr(e, quien), e)
    assert all(elementos(r, "[data-casilla]") for r in _renglones(html))
    assert len(elementos(_por_ligar(html), "[data-casilla]")) == 12


def test_ines_compara_las_marcadas_sin_ligar(client, e):
    respuesta = _comparar(client, e.ines, e, "BV-2001", "BV-2002")
    assert respuesta.status_code == 302
    html = _seguir(client, respuesta.url)
    assert _marcada(_renglon(html, e, "BV-2001"))
    assert _marcada(_renglon(html, e, "BV-2002"))


# La resaltada llega con su ancla.


def test_bv2003_llega_marcada_desplegada_y_resaltada_con_su_ancla_en_su_lugar(client, e):
    html = _pestana(
        client, e.tomas, e, marcada=["BV-2003"], desplegada=["BV-2003"], resaltada=["BV-2003"]
    )
    renglon = _renglon(html, e, "BV-2003")
    assert _marcada(renglon)
    assert elementos(renglon, "[data-cuerpo]")
    assert elementos(_por_ligar(html), "[data-resaltada]") == [renglon]
    # El ancla, en su lugar de la lista: la tercera.
    anclas = re.findall(r'<li[^>]*\bid="(candidata-\d+)"', _por_ligar(html))
    assert anclas.index(f"candidata-{e['BV-2003'].pk}") == LAS_DOCE.index("BV-2003") == 2
    assert f'id="candidata-{e["BV-2003"].pk}"' in etiqueta(renglon, "[data-candidata]")


def test_sin_resaltada_ninguna_se_resalta(client, e):
    html = _pestana(client, e.tomas, e, marcada=["BV-2003"])
    assert not elementos(_por_ligar(html), "[data-resaltada]")
    assert _marcada(_renglon(html, e, "BV-2003"))  # control


def test_la_resaltada_sigue_en_la_direccion_de_ver_sus_conceptos_y_al_comparar(client, e):
    html = _pestana(client, e.tomas, e, resaltada=["BV-2003"])
    assert _consulta(_desplegar(_renglon(html, e, "BV-2001")))["resaltada"] == _pks(e, "BV-2003")
    respuesta = _comparar(client, e.tomas, e, "BV-2001", resaltada=["BV-2003"])
    assert _consulta(respuesta.url)["resaltada"] == _pks(e, "BV-2003")


# Otra moneda se marca junto con las de pesos.


def test_tomas_marca_bv2009_y_bv2001_y_quedan_las_dos_marcadas(client, e):
    respuesta = _comparar(client, e.tomas, e, "BV-2009", "BV-2001")
    assert sorted(_consulta(respuesta.url)["marcada"]) == sorted(_pks(e, "BV-2001", "BV-2009"))
    html = _seguir(client, respuesta.url)
    assert _marcada(_renglon(html, e, "BV-2009"))
    assert _marcada(_renglon(html, e, "BV-2001"))
    assert not _marcada(_renglon(html, e, "BV-2002"))  # control


# Sin JavaScript, «Comparar las marcadas» vuelve con la selección.


def test_sin_javascript_comparar_vuelve_a_la_pestana_con_el_pe412_y_las_dos_marcadas(client, e):
    respuesta = _comparar(client, e.tomas, e, "BV-2001", "BV-2002")
    assert respuesta.status_code == 302
    assert urlsplit(respuesta.url).path == reverse("compras:facturas")
    consulta = _consulta(respuesta.url)
    assert consulta["empresa"] == [str(e.encinal.pk)]
    assert consulta["pestana"] == [PESTANA]
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert sorted(consulta["marcada"]) == sorted(_pks(e, "BV-2001", "BV-2002"))
    html = _seguir(client, respuesta.url)
    assert texto(elemento(elemento(html, "[data-pedido-elegido]"), "[data-dato=folio]")) == "PE-412"
    assert [f for f in _folios(html) if _marcada(_renglon(html, e, f))] == ["BV-2001", "BV-2002"]


def test_comparar_conserva_las_desplegadas_y_el_filtro_por_proveedor(client, e):
    client.force_login(e.tomas)
    html = client.get(
        reverse("compras:facturas"),
        {
            "empresa": e.encinal.pk,
            "pestana": PESTANA,
            "pedido": e["PE-412"].pk,
            "proveedor": e.bajio.pk,
            "desplegada": e["BV-2004"].pk,
        },
    ).content.decode()
    _, accion = a_donde_envia(html, "[data-casillas]", "[data-comparar]")
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))
    datos["marcada"] = _pks(e, "BV-2001")
    consulta = _consulta(client.post(accion, datos).url)
    assert consulta["proveedor"] == [str(e.bajio.pk)]
    assert consulta["desplegada"] == _pks(e, "BV-2004")
    assert consulta["marcada"] == _pks(e, "BV-2001")


def test_comparar_no_lleva_las_que_no_son_candidatas(client, e):
    client.force_login(e.tomas)
    datos = {"volver": "bandeja", "marcada": _pks(e, "BV-2001", "BV-1990", "AN-55")}
    respuesta = client.post(reverse("compras:comparar_las_marcadas", args=[e["PE-412"].pk]), datos)
    assert _consulta(respuesta.url)["marcada"] == _pks(e, "BV-2001")


def test_comparar_sin_volver_tambien_vuelve_a_la_pestana(client, e):
    """Desde el ticket #161 ya no hay pantalla vieja a la cual volver: sin `volver` (un formulario
    de antes), comparar también vuelve a la pestaña con el pedido y la marcada."""
    client.force_login(e.tomas)
    respuesta = client.post(
        reverse("compras:comparar_las_marcadas", args=[e["PE-412"].pk]),
        {"marcada": _pks(e, "BV-2001")},
    )
    destino = urlsplit(respuesta.url)
    assert destino.path == reverse("compras:facturas")
    assert parse_qs(destino.query)["pedido"] == [str(e["PE-412"].pk)]
    assert parse_qs(destino.query)["marcada"] == _pks(e, "BV-2001")


def test_rosa_no_abre_la_bandeja_y_no_compara_desde_la_pestana(client, e):
    client.force_login(e.rosa)
    url = reverse("compras:comparar_las_marcadas", args=[e["PE-412"].pk])
    respuesta = client.post(url, {"volver": "bandeja", "marcada": _pks(e, "BV-2001")})
    assert respuesta.status_code == 403
    # Control: Beto, que abre el pedido sin ligar, sí compara.
    client.force_login(e.beto)
    assert client.post(url, {"volver": "bandeja", "marcada": _pks(e, "BV-2001")}).status_code == 302


def test_comparar_un_pedido_que_no_ve_da_404(client, e):
    client.force_login(e.tomas)
    datos = {"volver": "bandeja"}
    url = reverse("compras:comparar_las_marcadas", args=[e["PE-600"].pk])  # de Bosque Sur
    assert client.post(url, datos).status_code == 404
    url = reverse("compras:comparar_las_marcadas", args=[e["PE-417"].pk])  # por autorizar
    assert client.post(url, datos).status_code == 404
    url = reverse("compras:comparar_las_marcadas", args=[e["PE-412"].pk])  # control
    assert client.post(url, datos).status_code == 302


# El número de consultas no crece con las facturas.


def _consultas(client, quien, e: Encinal, **parametros) -> tuple[int, str]:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(
            reverse("compras:facturas"),
            {"empresa": e.encinal.pk, "pestana": PESTANA, "pedido": e["PE-412"].pk, **parametros},
        )
    return len(consultas), respuesta.content.decode()


@pytest.mark.parametrize("quien", ["tomas", "ines"])
def test_el_mismo_numero_de_consultas_con_12_candidatas_y_con_6(client, e, quien):
    quien = getattr(e, quien)
    _consultas(client, quien, e)  # lo que la sesión lee una sola vez
    con_12, html = _consultas(client, quien, e)
    assert len(_folios(html)) == 12
    Comprobante.objects.filter(pk__in=[e[f].pk for f in LAS_DOCE[6:]]).update(
        situacion=SituacionDeLaFactura.NO_ES_DE_PEDIDO
    )
    con_6, html = _consultas(client, quien, e)
    assert len(_folios(html)) == 6
    assert con_6 == con_12


def test_el_mismo_numero_de_consultas_con_una_desplegada_y_marcada_y_con_cuatro(client, e):
    _consultas(client, e.tomas, e)
    con_una, html = _consultas(
        client, e.tomas, e, desplegada=[e["BV-2001"].pk], marcada=[e["BV-2001"].pk]
    )
    assert len(elementos(_por_ligar(html), "[data-cuerpo]")) == 1
    cuatro = [e[f].pk for f in ("BV-2001", "BV-2002", "BV-2004", "BV-2008")]
    con_cuatro, html = _consultas(client, e.tomas, e, desplegada=cuatro, marcada=cuatro)
    assert len(elementos(_por_ligar(html), "[data-cuerpo]")) == 4
    assert con_cuatro == con_una
