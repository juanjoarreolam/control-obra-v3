"""La barra plegada de «Pedidos por facturar» (ticket #155, spec #150): aparece con la primera
factura marcada del pedido elegido y desaparece con la última; pinta lo que da hoy
`compras.lo_marcado` (la falta por facturar con lo marcado, cuántas van marcadas y su suma con
IVA, cómo quedan contra lo recibido, los egresos que empezarían a restar y el texto del botón),
y el egreso que empezaría a restar si se liga también otra sin marcar. Al marcar o desmarcar, htmx
pide la barra (la respuesta parcial de las casillas, con `volver=bandeja`); sin JavaScript, sale
pintada después de «Comparar las marcadas». Quien solo compara la ve sin Ligar ni Revisar estatus;
sin los montos del pedido, solo ve cuántas marcó.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
PE-412 en Torre Arce con sus facturas por ligar de Materiales del Bajío y el egreso NC-21, que
acredita a BV-2001 y a BV-2002; Tomás, Inés, Beto y Rosa."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras.models import SituacionDeLaFactura
from compras.tests.ligar_en_facturas import Encinal, encinal
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

PESTANA = "pedidos_por_facturar"


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _parametros(e: Encinal, folio: str, marcadas) -> dict:
    return {
        "empresa": e.encinal.pk,
        "pestana": PESTANA,
        "pedido": e[folio].pk,
        "marcada": [e[f].pk for f in marcadas],
    }


def _pestana(client, quien, e: Encinal, *marcadas: str, folio: str = "PE-412") -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido y `marcadas` en la dirección."""
    client.force_login(quien)
    respuesta = client.get(reverse("compras:facturas"), _parametros(e, folio, marcadas))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _parcial(client, quien, e: Encinal, *marcadas: str, folio: str = "PE-412", **mas):
    """La respuesta parcial de las casillas que la pestaña pide con htmx al marcar o desmarcar:
    la selección y `volver=bandeja`, como las manda su formulario (`hx-params`)."""
    client.force_login(quien)
    return client.get(
        reverse("compras:marcadas_al_ligar", args=[e[folio].pk]),
        {"volver": "bandeja", "marcada": [e[f].pk for f in marcadas], **mas},
        headers={"HX-Request": "true"},
    )


def _barra(html: str) -> str:
    return elemento(html, "[data-barra]")


def _dato(html: str, selector: str) -> str:
    return texto(elemento(_barra(html), selector))


def _sin_barra(html: str) -> bool:
    return not elementos(html, "[data-barra]")


# ───── Aparece con la primera marcada y desaparece con la última ─────


def test_sin_marcadas_no_hay_barra(client, e):
    html = _pestana(client, e.tomas, e)
    assert _sin_barra(html)
    # Control: el lugar de la barra está, dentro del formulario de las casillas, y hay facturas.
    casillas = elemento(html, "[data-casillas]")
    assert elementos(casillas, "[data-lugar-de-la-barra]")
    assert elementos(casillas, f"[data-candidata={e['BV-2001'].pk}]")


def test_con_bv2001_marcada_sale_la_barra(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    lugar = elemento(elemento(html, "[data-casillas]"), "[data-lugar-de-la-barra]")
    assert elementos(lugar, "[data-barra]")


def test_al_marcar_bv2001_la_respuesta_parcial_trae_la_barra_y_al_desmarcarla_ya_no(client, e):
    con_ella = _parcial(client, e.tomas, e, "BV-2001")
    assert con_ella.status_code == 200
    assert elementos(con_ella.content.decode(), "[data-barra]")

    sin_ella = _parcial(client, e.tomas, e)
    assert sin_ella.status_code == 200
    assert _sin_barra(sin_ella.content.decode())


# ───── Dice lo de lo_marcado y el botón de hoy ─────


def test_con_bv2001_dice_la_falta_la_suma_contra_lo_recibido_y_ligar_1_factura(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    assert _dato(html, "[data-renglon=falta]") == "falta por facturar $75,360.56"
    assert _dato(html, "[data-cuantas]") == "1 marcada · $27,909.60 con IVA"
    assert _dato(html, "[data-renglon=recibido]") == "contra lo recibido: falta $39,690.56"
    assert _dato(html, "[data-ligar-marcadas]") == "Ligar 1 factura"


def test_con_bv2001_y_bv2002_resta_nc21_y_dice_ligar_2_facturas(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2002")
    assert _dato(html, "[data-renglon=falta]") == "falta por facturar $67,384.40"
    assert _dato(html, "[data-renglon=egresos]") == "con el egreso NC-21 de \N{MINUS SIGN}$1,160.00"
    assert _dato(html, "[data-cuantas]") == "2 marcadas · $37,045.76 con IVA"
    assert _dato(html, "[data-renglon=recibido]") == "contra lo recibido: falta $31,714.40"
    assert _dato(html, "[data-ligar-marcadas]") == "Ligar 2 facturas"


def test_bv2001_bv2003_y_bv2004_rebasan(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2003", "BV-2004")
    assert _dato(html, "[data-ligar-marcadas]") == "Ligar 3 facturas (rebasan por $6,361.44)"
    assert _dato(html, "[data-cuantas]") == "3 marcadas · $109,631.60 con IVA"


def test_bv2001_y_bv2009_la_de_dolares_no_se_suma(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2009")
    assert _dato(html, "[data-ligar-marcadas]") == "Ligar 2 facturas (1 en USD, que no se suma)"
    # La suma con IVA es solo la de pesos.
    assert _dato(html, "[data-cuantas]") == "2 marcadas · $27,909.60 con IVA"


# ───── El egreso que empezaría a restar si se liga también otra ─────


def test_con_bv2001_sola_nc21_empezaria_a_restar_si_se_liga_tambien_bv2002(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    avisos = [texto(a) for a in elementos(_barra(html), "[data-egreso-incompleto]")]
    assert avisos == [
        "NC-21 de \N{MINUS SIGN}$1,160.00 empezaría a restar si se liga también BV-2002"
    ]
    # Con ella sola, NC-21 no resta: la suma no lo nombra.
    assert not elementos(_barra(html), "[data-renglon=egresos]")


def test_con_bv2001_y_bv2002_nc21_ya_resta_y_no_sale_el_aviso(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2002")
    assert not elementos(_barra(html), "[data-egreso-incompleto]")
    # Control: la suma lo nombra.
    assert "NC-21" in _dato(html, "[data-renglon=egresos]")


# ───── Se repinta sin recargar la página ─────


def test_la_respuesta_parcial_con_las_dos_marcadas_ya_trae_la_falta(client, e):
    respuesta = _parcial(client, e.tomas, e, "BV-2001", "BV-2002")
    html = respuesta.content.decode()
    assert _dato(html, "[data-renglon=falta]") == "falta por facturar $67,384.40"
    assert _dato(html, "[data-ligar-marcadas]") == "Ligar 2 facturas"
    # Solo la barra y las ligas de cada factura: no la pestaña entera.
    assert not elementos(html, "[data-pedido-elegido]")
    assert "<html" not in html


def test_la_respuesta_parcial_deja_la_seleccion_en_la_direccion_de_la_pestana(client, e):
    respuesta = _parcial(client, e.tomas, e, "BV-2001", "BV-2002")
    direccion = urlsplit(respuesta["HX-Replace-Url"])
    assert direccion.path == reverse("compras:facturas")
    consulta = parse_qs(direccion.query)
    assert consulta["pestana"] == [PESTANA]
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2002"].pk)])


def test_la_respuesta_parcial_conserva_el_filtro_por_proveedor_en_la_direccion(client, e):
    respuesta = _parcial(client, e.tomas, e, "BV-2001", proveedor=e.bajio.pk)
    consulta = parse_qs(urlsplit(respuesta["HX-Replace-Url"]).query)
    assert consulta["proveedor"] == [str(e.bajio.pk)]
    # Control: sin el filtro, la dirección no lo lleva.
    sin_filtro = _parcial(client, e.tomas, e, "BV-2001")
    assert "proveedor" not in parse_qs(urlsplit(sin_filtro["HX-Replace-Url"]).query)


def _liga_de_desplegar(html: str, pk: int) -> str:
    lugar = elemento(html, f"#desplegar-{pk}")
    return re.search(r'href="([^"]*)"', lugar)[1].replace("&amp;", "&")


def test_la_respuesta_parcial_trae_las_ligas_de_ver_sus_conceptos_con_las_marcadas(client, e):
    """La liga «Ver sus conceptos» de cada factura llega fuera de su lugar (`hx-swap-oob`) con
    las marcadas de ahora: desplegar una después de marcar no las suelta."""
    html = _parcial(client, e.tomas, e, "BV-2001", "BV-2002").content.decode()
    bv_2003 = e["BV-2003"].pk
    assert "hx-swap-oob" in etiqueta(html, f"#desplegar-{bv_2003}")
    consulta = parse_qs(urlsplit(_liga_de_desplegar(html, bv_2003)).query)
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2002"].pk)])
    assert consulta["desplegada"] == [str(bv_2003)]
    assert consulta["pedido"] == [str(e["PE-412"].pk)]


def test_la_pestana_carga_htmx_con_defer_solo_con_un_pedido_elegido(client, e):
    html = _pestana(client, e.tomas, e)
    scripts = re.findall(r"<script\b[^>]*htmx[^>]*>", html)
    assert len(scripts) == 1 and "defer" in scripts[0]
    # Control: la pestaña de facturas por ligar, sin pedido elegido, no lo carga.
    otra = client.get(
        reverse("compras:facturas"), {"empresa": e.encinal.pk, "pestana": "por_ligar"}
    )
    assert otra.status_code == 200
    assert not re.search(r"<script\b[^>]*htmx", otra.content.decode())


def test_las_casillas_piden_la_barra_al_cambiar_sin_hx_on(client, e):
    html = _pestana(client, e.tomas, e)
    casillas = etiqueta(html, "[data-casillas]")
    url = reverse("compras:marcadas_al_ligar", args=[e["PE-412"].pk])
    assert f'hx-get="{url}"' in casillas
    assert 'hx-trigger="change"' in casillas
    assert 'hx-target="#barra"' in casillas
    params = re.search(r'hx-params="([^"]*)"', casillas)[1].split(",")
    assert {"marcada", "desplegada", "resaltada", "proveedor"} <= set(params)
    assert "volver" not in params  # desde el ticket #161 todo vuelve a la pestaña
    # Los tokens del formulario no viajan en una dirección.
    assert "token" not in params and "csrfmiddlewaretoken" not in params
    assert "hx-on" not in html
    assert elementos(html, "#barra")  # el lugar que repinta


# ───── Sin JavaScript, sale después de «Comparar las marcadas» ─────


def test_sin_javascript_comparar_las_marcadas_vuelve_con_la_barra(client, e):
    html = _pestana(client, e.tomas, e)
    metodo, accion = a_donde_envia(html, "[data-casillas]", "[data-comparar]")
    assert metodo == "post"
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))
    datos["marcada"] = [str(e["BV-2001"].pk), str(e["BV-2002"].pk)]

    respuesta = client.post(accion, datos, follow=True)

    assert respuesta.status_code == 200
    vuelta = respuesta.content.decode()
    assert _dato(vuelta, "[data-renglon=falta]") == "falta por facturar $67,384.40"
    assert texto(elemento(elemento(vuelta, "[data-pedido-elegido]"), "[data-dato=folio]")) == (
        "PE-412"
    )


def test_enter_en_una_casilla_compara_y_no_liga(client, e):
    """El primer botón de envío del formulario es el que pulsa Enter: con la barra a la vista,
    compara las marcadas, como «Comparar las marcadas», y no liga."""
    html = _pestana(client, e.tomas, e, "BV-2001")
    casillas = elemento(html, "[data-casillas]")
    primero = re.search(r"<button\b[^>]*>", casillas)[0]
    assert "data-al-pulsar-enter" in primero and 'type="submit"' in primero
    _, al_pulsar_enter = a_donde_envia(html, "[data-casillas]", "[data-al-pulsar-enter]")
    _, comparar = a_donde_envia(html, "[data-casillas]", "[data-comparar]")
    _, ligar = a_donde_envia(html, "[data-casillas]", "[data-ligar-marcadas]")
    assert al_pulsar_enter == comparar
    assert al_pulsar_enter != ligar


# ───── Los botones envían a sus acciones de hoy ─────


def test_ligar_envia_a_la_accion_de_hoy_y_liga(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2002")
    metodo, accion = a_donde_envia(html, "[data-casillas]", "[data-ligar-marcadas]")
    assert (metodo, accion) == ("post", reverse("compras:ligar_facturas", args=[e["PE-412"].pk]))
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-ligar-marcadas]"))
    assert datos["token"] and datos["huella"]

    respuesta = client.post(accion, datos)

    assert respuesta.status_code == 302
    for folio in ("BV-2001", "BV-2002"):
        factura = e[folio]
        factura.refresh_from_db()
        assert factura.situacion == SituacionDeLaFactura.LIGADA
        assert factura.pedido_id == e["PE-412"].pk
    # Control: la que no se marcó sigue por ligar.
    bv_2003 = e["BV-2003"]
    bv_2003.refresh_from_db()
    assert bv_2003.situacion == SituacionDeLaFactura.POR_LIGAR


def test_revisar_estatus_envia_a_la_accion_de_hoy(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001")
    metodo, accion = a_donde_envia(html, "[data-casillas]", "[data-revisar-marcadas]")
    url = reverse("compras:revisar_estatus_de_las_marcadas", args=[e["PE-412"].pk])
    assert (metodo, accion) == ("post", url)
    assert _dato(html, "[data-revisar-marcadas]") == "Revisar estatus"


# ───── Quien solo compara ─────


def test_ines_ve_cuantas_marco_sin_montos_ni_botones(client, e):
    html = _pestana(client, e.ines, e, "BV-2001", "BV-2002")
    barra = _barra(html)
    assert _dato(html, "[data-cuantas]") == "2 marcadas"
    assert "$67,384.40" not in barra
    assert "$37,045.76" not in barra
    assert "contra lo recibido" not in barra
    assert not elementos(barra, "[data-ligar-marcadas]")
    assert not elementos(barra, "[data-revisar-marcadas]")
    assert "Ligar" not in texto(barra) and "Revisar estatus" not in texto(barra)


def test_a_ines_tampoco_le_llegan_los_montos_en_la_respuesta_parcial(client, e):
    respuesta = _parcial(client, e.ines, e, "BV-2001", "BV-2002")
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert _dato(html, "[data-cuantas]") == "2 marcadas"
    for monto in ("$67,384.40", "$37,045.76", "contra lo recibido", "Ligar"):
        assert monto not in html


def test_control_tomas_ve_las_tres_cifras_y_los_dos_botones(client, e):
    html = _pestana(client, e.tomas, e, "BV-2001", "BV-2002")
    barra = _barra(html)
    assert "$67,384.40" in barra
    assert "$37,045.76" in barra
    assert "contra lo recibido" in barra
    assert elementos(barra, "[data-ligar-marcadas]")
    assert elementos(barra, "[data-revisar-marcadas]")


def test_beto_ve_las_cifras_sin_ligar_ni_revisar_estatus(client, e):
    html = _pestana(client, e.beto, e, "BV-2001", "BV-2002")
    barra = _barra(html)
    assert _dato(html, "[data-renglon=falta]") == "falta por facturar $67,384.40"
    assert _dato(html, "[data-cuantas]") == "2 marcadas · $37,045.76 con IVA"
    assert _dato(html, "[data-renglon=recibido]") == "contra lo recibido: falta $31,714.40"
    assert not elementos(barra, "[data-ligar-marcadas]")
    assert not elementos(barra, "[data-revisar-marcadas]")
    # Sin Ligar, el formulario no lleva el token del registro ni la huella.
    datos = como_datos(lo_que_manda(html, "[data-casillas]", "[data-comparar]"))
    assert "token" not in datos and "huella" not in datos


def test_beto_tambien_recibe_la_barra_en_la_respuesta_parcial(client, e):
    respuesta = _parcial(client, e.beto, e, "BV-2001", "BV-2002")
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert _dato(html, "[data-renglon=falta]") == "falta por facturar $67,384.40"
    assert not elementos(html, "[data-ligar-marcadas]")


def test_rosa_no_abre_la_bandeja_y_no_recibe_la_barra(client, e):
    respuesta = _parcial(client, e.rosa, e, "BV-2001")
    assert respuesta.status_code == 403
    # Control: Tomás, con la misma petición, sí.
    assert _parcial(client, e.tomas, e, "BV-2001").status_code == 200


def test_la_barra_de_un_pedido_que_no_ve_da_404(client, e):
    """PE-600 es de Bosque Sur, donde Tomás no tiene rol."""
    assert _parcial(client, e.tomas, e, "BV-2001", folio="PE-600").status_code == 404
    # Control: Beto, que liga en Bosque Sur, sí.
    assert _parcial(client, e.beto, e, "BV-2001", folio="PE-600").status_code == 200


def test_sin_volver_la_respuesta_parcial_tambien_es_la_barra(client, e):
    """Desde el ticket #161 no queda la suma de «Ligar facturas al pedido»: sin `volver` (una
    petición de antes), la respuesta parcial es la barra, con el botón de ligar solo a quien
    liga."""
    url = reverse("compras:marcadas_al_ligar", args=[e["PE-412"].pk])
    client.force_login(e.tomas)
    respuesta = client.get(url, {"marcada": [e["BV-2001"].pk]})
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert elementos(html, "[data-barra]")
    assert elementos(html, "[data-ligar-marcadas]")
    assert not elementos(html, "[data-suma]")
    client.force_login(e.beto)  # solo compara: la barra, sin ligar
    beto = client.get(url, {"marcada": [e["BV-2001"].pk]}).content.decode()
    assert elementos(beto, "[data-barra]")
    assert not elementos(beto, "[data-ligar-marcadas]")


def test_a_quien_solo_compara_la_barra_le_dice_solo_lectura(client, e):
    """DESIGN.md, «Barra de comparación»: a quien no liga, «Solo lectura: comparas, no ligas»."""
    for quien in (e.ines, e.beto):
        barra = elemento(_pestana(client, quien, e, "BV-2001"), "[data-barra]")
        assert texto(elemento(barra, "[data-solo-compara]")) == "Solo lectura: comparas, no ligas"
    # Control: a Tomás, que liga, no se lo dice; su barra sí sale, con Ligar.
    barra = elemento(_pestana(client, e.tomas, e, "BV-2001"), "[data-barra]")
    assert elementos(barra, "[data-solo-compara]") == []
    assert elementos(barra, "[data-ligar-marcadas]")


# ───── Consultas fijas ─────


def _consultas(hacer) -> int:
    with CaptureQueriesContext(connection) as consultas:
        hacer()
    return len(consultas)


@pytest.mark.parametrize("quien", ["tomas", "ines"])
def test_la_respuesta_parcial_no_crece_con_las_marcadas(client, e, quien):
    usuario = getattr(e, quien)
    _parcial(client, usuario, e, "BV-2001")  # la sesión ya abierta
    una = _consultas(lambda: _parcial(client, usuario, e, "BV-2001"))
    cuatro = _consultas(
        lambda: _parcial(client, usuario, e, "BV-2001", "BV-2002", "BV-2003", "BV-2004")
    )
    assert una == cuatro


def test_la_pestana_con_la_barra_no_crece_con_las_marcadas(client, e):
    _pestana(client, e.tomas, e, "BV-2001")
    una = _consultas(lambda: _pestana(client, e.tomas, e, "BV-2001"))
    cuatro = _consultas(
        lambda: _pestana(client, e.tomas, e, "BV-2001", "BV-2002", "BV-2003", "BV-2004")
    )
    assert una == cuatro
