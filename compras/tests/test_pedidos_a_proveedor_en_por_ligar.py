"""La tabla «Pedidos a {proveedor}» del detalle de una factura en «Por ligar» (ticket #160, spec
#150): sin «Con esta factura» ni su leyenda, por el número del folio y con sus tres cifras (Total,
Ya facturado y Falta por facturar). Cada pedido enlaza a la pestaña «Pedidos por facturar» con él
elegido y la factura marcada, desplegada y resaltada, con su ancla. Arriba van los que esperan
factura; los que ya no tienen nada por facturar (les falta $1.00 o menos, o ya se rebasaron) van al
final, plegados, con las mismas cifras y el mismo enlace (ticket #201, spec #187).

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
PE-98, PE-412, PE-415 y PE-1003 en Torre Arce, PE-600 en Bosque Sur, y BV-2001 por ligar. PE-415
(falta $0.80) no espera factura: sale plegado, después de PE-1003. Con BV-2001 ($27,909.60), la
cercanía a la falta daría PE-1003, PE-98 y PE-412, y el orden de texto del folio
PE-1003, PE-412 y PE-98: solo el número del folio da PE-98, PE-412 y PE-1003."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from compras.models import EstadoDePedido, Pedido, Proveedor, TipoDeComprobante
from compras.tests.ligar_en_facturas import (
    Concepto,
    Encinal,
    Linea,
    en_diciembre,
    encinal,
)
from tests.elementos import columnas, elemento, elementos, etiqueta, mensajes, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

ESPERAN = "[data-esperan-factura]"  # la tabla de arriba
PLEGADOS = "[data-sin-nada-por-facturar]"  # el bloque plegado al final
COLUMNAS = ["Pedido", "Obra", "Estado", "Total", "Ya facturado", "Falta por facturar"]
SIN_PEDIDOS = "Sin pedidos de este proveedor en tus obras."


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _por_ligar(client, e: Encinal, folio: str = "BV-2001", *, quien=None, **mas) -> str:
    """El detalle de `folio` en «Por ligar» de la bandeja de Encinal, como lo ve `quien` (Tomás, si
    no se dice)."""
    client.force_login(quien or e.tomas)
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": "por_ligar", "factura": e[folio].pk, **mas},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _tabla(html: str) -> str:
    return elemento(elemento(html, "[data-detalle]"), "[data-pedidos-a-proveedor]")


def _filas(html: str) -> list[str]:
    return elementos(_tabla(html), "[data-propuesto]")


def _folios(html: str, donde: str = "[data-pedidos-a-proveedor]") -> list[str]:
    """Los folios de los pedidos que trae la parte `donde` de la tabla (sin ella, toda), en su
    orden."""
    parte = elemento(_tabla(html), donde)
    return [texto(f).split()[0] for f in elementos(parte, "[data-propuesto]")]


def _cifras(html: str, folio: str) -> list[str]:
    fila = _fila(html, folio)
    return [
        texto(elemento(fila, f"[data-{cifra}]"))
        for cifra in ("total", "ya-facturado", "falta-facturar")
    ]


def _numero_del_titulo(html: str) -> str:
    return texto(elemento(_tabla(html), "#pedidos-propuestos")).split()[-1]


def _cancelar(e: Encinal, *folios: str) -> None:
    """Los saca de lo que se liga: solo se proponen los emitidos y los cerrados."""
    Pedido.objects.filter(pk__in=[e[f].pk for f in folios]).update(estado=EstadoDePedido.CANCELADO)


def _titulo_del_plegado(html: str) -> str:
    return texto(elemento(elemento(_tabla(html), PLEGADOS), "[data-cuantos-plegados]"))


def _pe430(e: Encinal) -> None:
    """PE-430, de $5,800.00, con facturas por $6,960.00: lo rebasa por $1,160.00."""
    pedido = e.pedido("PE-430", e.torre_arce, (Linea("Calentador", "1", "pza", "5000.00"),))
    for folio, precio in (("BV-1971", "4000.00"), ("BV-1972", "2000.00")):
        e.factura(
            folio, en_diciembre(1), Concepto("", "CALENTADOR", "1", "pza", precio), pedido=pedido
        )


def _fila(html: str, folio: str) -> str:
    return next(f for f in _filas(html) if texto(f).split()[0] == folio)


def _enlace(html: str, folio: str) -> str:
    (enlace,) = elementos(_fila(html, folio), "[data-a-ligar]")
    return unescape(re.search(r'href="([^"]*)"', enlace)[1])


# La tabla va por folio, sin «Con esta factura» ni su leyenda, y con sus tres cifras.


def test_va_por_el_numero_del_folio(client, e):
    html = _por_ligar(client, e)

    assert _folios(html) == ["PE-98", "PE-412", "PE-1003", "PE-415"]


def test_los_que_esperan_factura_van_en_la_tabla_y_el_pe415_plegado_despues(client, e):
    html = _por_ligar(client, e)

    assert _folios(html, ESPERAN) == ["PE-98", "PE-412", "PE-1003"]
    assert _titulo_del_plegado(html) == "1 pedido sin nada por facturar"
    assert _folios(html, PLEGADOS) == ["PE-415"]


def test_con_el_pe430_rebasado_son_dos_los_plegados(client, e):
    _pe430(e)
    html = _por_ligar(client, e)

    assert _titulo_del_plegado(html) == "2 pedidos sin nada por facturar"
    assert _folios(html, PLEGADOS) == ["PE-415", "PE-430"]
    assert _folios(html, ESPERAN) == ["PE-98", "PE-412", "PE-1003"]


def test_sin_plegados_no_sale_el_bloque_y_la_tabla_sigue_con_los_tres(client, e):
    assert elementos(_tabla(_por_ligar(client, e)), PLEGADOS)  # control: con PE-415 sí sale
    _cancelar(e, "PE-415")
    html = _por_ligar(client, e)

    assert not elementos(html, PLEGADOS)
    assert "sin nada por facturar" not in texto(html)
    assert _folios(html, ESPERAN) == ["PE-98", "PE-412", "PE-1003"]


@pytest.mark.parametrize(
    ("facturado", "falta", "donde"),
    [
        ("5799.00", "$1.00", PLEGADOS),
        ("5798.99", "$1.01", ESPERAN),
        ("5801.01", "\N{MINUS SIGN}$1.01", PLEGADOS),
    ],
)
def test_el_borde_es_un_peso(client, e, facturado, falta, donde):
    pedido = e.pedido("PE-440", e.torre_arce, (Linea("Calentador", "1", "pza", "5000.00"),))
    e.factura(
        "BV-1973",
        en_diciembre(1),
        Concepto("", "CALENTADOR", "1", "pza", facturado, iva="0"),
        pedido=pedido,
    )
    html = _por_ligar(client, e)

    assert _cifras(html, "PE-440") == ["$5,800.00", f"${facturado[0]},{facturado[1:]}", falta]
    otro = ESPERAN if donde == PLEGADOS else PLEGADOS
    assert "PE-440" in _folios(html, donde)
    assert "PE-440" not in _folios(html, otro)


def test_con_un_egreso_que_resta_vuelve_a_esperar_factura(client, e):
    pedido = e.pedido("PE-440", e.torre_arce, (Linea("Calentador", "1", "pza", "5000.00"),))
    e.factura(
        "BV-1973",
        en_diciembre(1),
        Concepto("", "CALENTADOR", "1", "pza", "5000.00"),
        pedido=pedido,
    )
    # Control: sin el egreso, facturado completo, va plegado.
    assert "PE-440" in _folios(_por_ligar(client, e), PLEGADOS)
    e.factura(
        "NC-30",
        en_diciembre(2),
        Concepto("", "DESCUENTO", "1", "ACT", "1000.00"),
        tipo=TipoDeComprobante.EGRESO,
        acredita=("BV-1973",),
    )
    html = _por_ligar(client, e)

    assert _cifras(html, "PE-440") == ["$5,800.00", "$4,640.00", "$1,160.00"]
    assert _folios(html, ESPERAN) == ["PE-98", "PE-412", "PE-440", "PE-1003"]
    assert _folios(html, PLEGADOS) == ["PE-415"]


def test_los_plegados_van_por_el_numero_del_folio_y_traen_sus_cifras(client, e):
    """Por texto, PE-1010 iría primero; por el orden en que nacieron, antes que PE-430."""
    pe1010 = e.pedido("PE-1010", e.torre_arce, (Linea("Regadera", "3", "pza", "100.00"),))
    e.factura(
        "BV-1974", en_diciembre(1), Concepto("", "REGADERA", "3", "pza", "100.00"), pedido=pe1010
    )
    _pe430(e)
    html = _por_ligar(client, e)

    assert _folios(html, PLEGADOS) == ["PE-415", "PE-430", "PE-1010"]
    assert _titulo_del_plegado(html) == "3 pedidos sin nada por facturar"
    assert _cifras(html, "PE-415") == ["$2,320.00", "$2,319.20", "$0.80"]
    assert _cifras(html, "PE-430") == ["$5,800.00", "$6,960.00", "\N{MINUS SIGN}$1,160.00"]


def test_el_numero_del_titulo_cuenta_tambien_los_plegados(client, e):
    assert _numero_del_titulo(_por_ligar(client, e)) == "4"
    _pe430(e)
    assert _numero_del_titulo(_por_ligar(client, e)) == "5"


def test_sin_javascript_el_bloque_llega_cerrado_y_se_abre_al_pulsar_su_titulo(client, e):
    """Es un `<details>` cerrado con su `<summary>`: el navegador lo abre solo."""
    html = _por_ligar(client, e)

    apertura = etiqueta(html, PLEGADOS)
    assert apertura.startswith("<details ")
    assert " open" not in apertura
    assert etiqueta(elemento(html, PLEGADOS), "[data-cuantos-plegados]").startswith("<summary ")


def test_si_todos_estan_sin_nada_por_facturar_solo_sale_el_bloque_plegado(client, e):
    _cancelar(e, "PE-98", "PE-412", "PE-1003", "PE-600")
    html = _por_ligar(client, e)

    assert _numero_del_titulo(html) == "1"
    assert _titulo_del_plegado(html) == "1 pedido sin nada por facturar"
    assert _folios(html, PLEGADOS) == ["PE-415"]
    assert not elementos(html, ESPERAN)
    assert SIN_PEDIDOS not in texto(html)


def test_a_ines_sin_rol_en_ninguna_obra_no_le_sale_ningun_pedido_ni_el_bloque(client, e):
    html = _por_ligar(client, e, quien=e.ines)

    assert SIN_PEDIDOS in texto(_tabla(html))
    assert _numero_del_titulo(html) == "0"
    assert not elementos(html, PLEGADOS)
    assert not elementos(html, ESPERAN)
    assert texto(elemento(_tabla(html), "[data-otros-pedidos]")) == (
        "Hay 5 pedidos más de este proveedor en obras que no ves."
    )


def test_el_pe412_trae_su_total_lo_ya_facturado_y_lo_que_falta(client, e):
    html = _por_ligar(client, e)

    assert _cifras(html, "PE-412") == ["$104,673.76", "$1,403.60", "$103,270.16"]


@pytest.mark.parametrize("donde", [ESPERAN, PLEGADOS])
def test_cada_cifra_va_en_su_columna_y_en_el_celular_con_su_etiqueta(client, e, donde):
    parte = elemento(_tabla(_por_ligar(client, e)), donde)

    assert columnas(parte) == COLUMNAS
    filas = elementos(parte, "[data-propuesto]")
    assert filas
    for fila in filas:
        assert re.findall(r'<td data-etiqueta="([^"]*)"', fila) == COLUMNAS[1:]


def test_sin_con_esta_factura_ni_su_leyenda(client, e):
    tabla = _tabla(_por_ligar(client, e))

    for palabra in ("Con esta factura", "igual", "parcial", "rebasa"):
        assert palabra not in texto(tabla), palabra
    assert "data-con-esta-factura" not in tabla
    assert "Falta por facturar" in texto(tabla)  # control


# Cada pedido enlaza a la pestaña con la factura marcada, desplegada y resaltada.


def test_el_pe412_enlaza_a_la_pestana_con_bv2001_marcada_desplegada_y_resaltada(client, e):
    bv_2001 = e["BV-2001"]
    enlace = _enlace(_por_ligar(client, e), "PE-412")

    direccion = urlsplit(enlace)
    assert direccion.path == reverse("compras:facturas")
    assert direccion.fragment == f"candidata-{bv_2001.pk}"
    assert parse_qs(direccion.query) == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-412"].pk)],
        "marcada": [str(bv_2001.pk)],
        "desplegada": [str(bv_2001.pk)],
        "resaltada": [str(bv_2001.pk)],
    }

    respuesta = client.get(enlace)
    assert respuesta.status_code == 200
    elegido = elemento(respuesta.content.decode(), "[data-pedido-elegido]")
    assert texto(elemento(elegido, "[data-dato=folio]")).startswith("PE-412")
    por_ligar = elemento(elegido, "[data-facturas-por-ligar]")
    renglon = elemento(por_ligar, f"[data-candidata={bv_2001.pk}]")
    assert f'id="candidata-{bv_2001.pk}"' in etiqueta(renglon, "[data-candidata]")
    assert "checked" in etiqueta(renglon, "[data-casilla]")
    assert elementos(renglon, "[data-cuerpo]")
    assert elementos(por_ligar, "[data-resaltada]") == [renglon]
    # Control: la vecina, sin marcar, sin desplegar y sin resaltar.
    vecina = elemento(por_ligar, f"[data-candidata={e['BV-2002'].pk}]")
    assert "checked" not in etiqueta(vecina, "[data-casilla]")
    assert not elementos(vecina, "[data-cuerpo]")


def test_cada_pedido_enlaza_a_su_pedido_en_la_pestana(client, e):
    html = _por_ligar(client, e)

    for folio in ("PE-98", "PE-412", "PE-415", "PE-1003"):
        consulta = parse_qs(urlsplit(_enlace(html, folio)).query)
        assert consulta["pedido"] == [str(e[folio].pk)], folio


def test_con_el_filtro_del_proveedor_el_enlace_lo_conserva(client, e):
    html = _por_ligar(client, e, proveedor=e.bajio.pk)

    consulta = parse_qs(urlsplit(_enlace(html, "PE-412")).query)
    assert consulta["proveedor"] == [str(e.bajio.pk)]
    # Control: sin el filtro, el enlace no lo lleva.
    sin = parse_qs(urlsplit(_enlace(_por_ligar(client, e), "PE-412")).query)
    assert "proveedor" not in sin


def test_el_filtro_que_llega_a_la_tabla_siempre_es_el_del_pedido(client, e):
    """El enlace conserva el filtro «cuando es el del pedido», y en la tabla siempre lo es: la
    factura del detalle sale de la lista del filtro, la tabla trae los pedidos al RFC de su emisor
    y dos proveedores no comparten RFC."""
    html = _por_ligar(client, e, proveedor=e.bajio.pk)

    folios = _folios(html)
    assert folios == ["PE-98", "PE-412", "PE-1003", "PE-415"]
    for folio in folios:
        assert e[folio].proveedor_id == e.bajio.pk, folio
        consulta = parse_qs(urlsplit(_enlace(html, folio)).query)
        assert consulta["proveedor"] == [str(e.bajio.pk)], folio
    # Con el filtro de Aceros del Norte, BV-2001 no está en la lista: el detalle es el de su
    # AN-55 y la tabla, la de su PE-500, con su filtro.
    html = _por_ligar(client, e, proveedor=e.norte.pk)
    elegida = texto(elemento(elemento(html, "[data-detalle]"), "#factura-elegida"))
    assert elegida.startswith("AN-55 ")
    assert _folios(html) == ["PE-500"]
    assert parse_qs(urlsplit(_enlace(html, "PE-500")).query)["proveedor"] == [str(e.norte.pk)]
    # Y no cabe otro proveedor con el RFC de Materiales del Bajío: lo impide su restricción.
    with pytest.raises(IntegrityError, match="proveedor_unico_por_rfc"), transaction.atomic():
        Proveedor.objects.create(
            nombre="Materiales del Bajío Sucursal", rfc=e.bajio.rfc, dado_de_alta_por=e.admin
        )
    # Control: con otro RFC, sí cabe.
    Proveedor.objects.create(
        nombre="Materiales del Bajío Sucursal", rfc="MBS190505JK5", dado_de_alta_por=e.admin
    )
    assert Proveedor.objects.filter(rfc__in=[e.bajio.rfc, "MBS190505JK5"]).count() == 2


# Un pedido plegado se puede abrir y ligar.


def test_el_pe415_plegado_enlaza_a_la_pestana_con_bv2001_y_conserva_el_filtro(client, e):
    bv_2001 = str(e["BV-2001"].pk)
    enlace = _enlace(_por_ligar(client, e, proveedor=e.bajio.pk), "PE-415")

    direccion = urlsplit(enlace)
    assert direccion.fragment == f"candidata-{bv_2001}"
    assert parse_qs(direccion.query) == {
        "empresa": [str(e.encinal.pk)],
        "pestana": ["pedidos_por_facturar"],
        "pedido": [str(e["PE-415"].pk)],
        "proveedor": [str(e.bajio.pk)],
        "marcada": [bv_2001],
        "desplegada": [bv_2001],
        "resaltada": [bv_2001],
    }
    elegido = elemento(client.get(enlace).content.decode(), "[data-pedido-elegido]")
    assert texto(elemento(elegido, "[data-dato=folio]")).startswith("PE-415")
    renglon = elemento(elegido, f"[data-candidata={bv_2001}]")
    assert "checked" in etiqueta(renglon, "[data-casilla]")
    assert elementos(renglon, "[data-cuerpo]")
    assert elementos(elegido, "[data-resaltada]") == [renglon]


@pytest.mark.parametrize(("folio", "rebasa"), [("PE-415", "$27,908.80"), ("PE-430", "$29,069.60")])
def test_desde_un_plegado_se_liga_bv2001(client, e, folio, rebasa):
    _pe430(e)
    html = _por_ligar(client, e)
    assert folio in _folios(html, PLEGADOS)
    pestana = client.get(_enlace(html, folio)).content.decode()
    ligar = "[data-casillas]", "[data-ligar-marcadas]"
    metodo, accion = a_donde_envia(pestana, *ligar)
    assert metodo == "post"

    respuesta = client.post(accion, como_datos(lo_que_manda(pestana, *ligar)), follow=True)

    elegido = elemento(respuesta.content.decode(), "[data-pedido-elegido]")
    assert mensajes(elegido) == [f"Ligaste 1 factura al {folio}: rebasa por {rebasa}"]
    e["BV-2001"].refresh_from_db()
    assert e["BV-2001"].pedido_id == e[folio].pk


# Salen los mismos pedidos que hoy.


def test_para_tomas_no_sale_el_pe600_de_bosque_sur(client, e):
    html = _por_ligar(client, e)

    folios = _folios(html)
    assert "PE-600" not in folios
    assert {"PE-98", "PE-412", "PE-1003"} <= set(folios)  # control: los tres de Torre Arce
    assert texto(elemento(_tabla(html), "[data-otros-pedidos]")) == (
        "Hay 1 pedido más de este proveedor en obras que no ves."
    )


def test_el_pe600_facturado_completo_sigue_contando_entre_los_que_no_ve(client, e):
    e.factura(
        "BV-1975",
        en_diciembre(1),
        Concepto("", "ARENA DE RIO", "10", "m3", "300.00"),
        pedido=e["PE-600"],
    )
    html = _por_ligar(client, e)

    assert texto(elemento(_tabla(html), "[data-otros-pedidos]")) == (
        "Hay 1 pedido más de este proveedor en obras que no ves."
    )
    assert _folios(html, PLEGADOS) == ["PE-415"]
