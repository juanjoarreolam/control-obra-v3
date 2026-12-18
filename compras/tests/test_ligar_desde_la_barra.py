"""Ligar y «Revisar estatus» desde la barra de «Pedidos por facturar» vuelven a la pestaña (ticket
#156, spec #150). Ligar sigue como hoy, de un golpe y todo o nada, con la huella de las cifras, los
motivos de cada factura y su protección contra el doble envío (ADR 0032); lo que cambia es adónde
vuelve: a la pestaña, con el mismo pedido elegido. Si liga, con el mensaje en el lado derecho y sin
la barra; si se rechaza, la pestaña se pinta sin redirigir, con la selección, la barra y el motivo
de cada factura; el segundo envío lleva a la pestaña con el aviso. «Revisar estatus de las
marcadas» vuelve con la selección y con la barra plegada o desplegada, como estaba. Las acciones
conservan sus direcciones bajo el pedido.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`)."""

import re
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.urls import reverse

from cfdi import estatus
from compras import facturas
from compras.models import Comprobante, EstadoDePedido, RenglonDePedido, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import Encinal, Linea, encinal
from compras.tests.pantallas_protegidas import PANTALLAS
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_usuario
from tests.elementos import elemento, elementos, etiqueta, mensajes, mensajes_con_su_nivel, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

PESTANA = "pedidos_por_facturar"
LIGAR = "[data-ligar-marcadas]"
REVISAR = "[data-revisar-marcadas]"
CASILLAS = "[data-casillas]"
CIFRAS_CAMBIARON = "Las cifras cambiaron: se reordenaron las candidatas."
YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se ligaron otras facturas. Para ligar otras, abre la "
    "pantalla de nuevo."
)
LIGADA, POR_LIGAR = SituacionDeLaFactura.LIGADA, SituacionDeLaFactura.POR_LIGAR


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _en_la_pestana(e: Encinal, folio: str, *marcadas: str, **mas) -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido y `marcadas` en la dirección."""
    pares = [("empresa", e.encinal.pk), ("pestana", PESTANA), ("pedido", e[folio].pk)]
    pares += [("marcada", e[f].pk) for f in marcadas] + list(mas.items())
    return f"{reverse('compras:facturas')}?{urlencode(pares)}"


def _pestana(client, quien, e: Encinal, folio: str, *marcadas: str, **mas) -> str:
    client.force_login(quien)
    respuesta = client.get(_en_la_pestana(e, folio, *marcadas, **mas))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _envio(html: str, boton: str = LIGAR) -> dict[str, list[str]]:
    """Lo que manda sin JavaScript el formulario de las casillas al pulsar `boton`."""
    return como_datos(lo_que_manda(html, CASILLAS, boton))


def _ligar_desde_la_barra(client, quien, e: Encinal, folio: str, *marcadas: str):
    """Abre la pestaña con `marcadas` y da a dónde envía Ligar y lo que manda."""
    html = _pestana(client, quien, e, folio, *marcadas)
    metodo, accion = a_donde_envia(html, CASILLAS, LIGAR)
    assert metodo == "post"
    return accion, _envio(html)


def _lado_derecho(html: str) -> str:
    return elemento(html, "[data-pedido-elegido]")


def _elegido(html: str) -> str:
    return texto(elemento(elemento(_lado_derecho(html), "[data-encabezado]"), "[data-dato=folio]"))


def _marcada(html: str, e: Encinal, folio: str) -> bool:
    candidata = elemento(elemento(html, "[data-por-ligar]"), f"[data-candidata={e[folio].pk}]")
    return " checked" in etiqueta(candidata, "[data-casilla]")


def _ligadas(html: str) -> list[int]:
    lista = elemento(_lado_derecho(html), "[data-ligadas]")
    return [
        int(pk) for pk in (_atributo(li, "data-ligada") for li in elementos(lista, "[data-ligada]"))
    ]


def _atributo(html: str, nombre: str) -> str:
    apertura = html.split(">", 1)[0]
    return apertura.split(f'{nombre}="', 1)[1].split('"', 1)[0]


def _situacion(e: Encinal, folio: str) -> str:
    return Comprobante.objects.get(pk=e[folio].pk).situacion


def _destino(respuesta) -> tuple[str, dict[str, list[str]]]:
    direccion = urlsplit(respuesta["Location"])
    return direccion.path, parse_qs(direccion.query)


# ───── Al ligar, la pantalla se queda en el pedido ─────


def test_al_ligar_bv2001_y_bv2002_se_queda_en_el_pe412_con_el_mensaje_y_sin_barra(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2002")
    # Ligar conserva su dirección bajo el pedido.
    assert accion == reverse("compras:ligar_facturas", args=[e["PE-412"].pk])

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 302
    camino, consulta = _destino(respuesta)
    assert camino == reverse("compras:facturas")
    assert consulta["pestana"] == [PESTANA]
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert "marcada" not in consulta  # la barra se va: lo marcado ya se ligó
    html = client.get(respuesta["Location"]).content.decode()
    assert _elegido(html) == "PE-412"
    assert mensajes(_lado_derecho(html)) == [
        "Ligaste 2 facturas al PE-412: falta por facturar $67,384.40"
    ]
    assert not elementos(html, "[data-barra]")
    assert {e["BV-2001"].pk, e["BV-2002"].pk} <= set(_ligadas(html))
    # No salta al siguiente pedido de la lista.
    assert _elegido(html) != "PE-1003"
    assert [_situacion(e, f) for f in ("BV-2001", "BV-2002")] == [LIGADA, LIGADA]


def test_el_mensaje_de_ligar_va_en_el_lado_derecho_y_no_arriba_de_la_pestana(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2002")
    html = client.post(accion, envio, follow=True).content.decode()
    # Una sola lista de mensajes en la página: la del lado derecho.
    assert len(elementos(html, "[data-mensajes]")) == 1
    assert elementos(_lado_derecho(html), "[data-mensajes]")


def test_al_ligar_conserva_el_filtro_por_proveedor(client, e):
    client.force_login(e.tomas)
    url = _en_la_pestana(e, "PE-412", "BV-2001", proveedor=e.bajio.pk)
    html = client.get(url).content.decode()
    _, accion = a_donde_envia(html, CASILLAS, LIGAR)

    respuesta = client.post(accion, _envio(html))

    assert _destino(respuesta)[1]["proveedor"] == [str(e.bajio.pk)]
    # Control: sin el filtro, la vuelta no lo lleva.
    otra = _pestana(client, e.tomas, e, "PE-412", "BV-2003")
    assert "proveedor" not in _destino(client.post(accion, _envio(otra)))[1]


def test_un_pedido_que_ya_no_esta_por_facturar_sigue_elegido_con_su_nota(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-98", "BV-2013")

    html = client.post(accion, envio, follow=True).content.decode()

    assert mensajes(_lado_derecho(html)) == ["Ligaste 1 factura al PE-98: igual"]
    assert _elegido(html) == "PE-98"
    lista = elemento(html, "[data-pedidos-por-facturar]")
    renglones = elementos(lista, "[data-pedido-por-facturar]")
    # Arriba de la lista, elegido, con su nota, y una sola vez: ya no está entre los por facturar.
    assert _atributo(renglones[0], "data-pedido-por-facturar") == "PE-98"
    assert texto(elemento(renglones[0], "[data-nota]")) == (
        "Abierto desde el pedido · no está por facturar"
    )
    folios = [_atributo(r, "data-pedido-por-facturar") for r in renglones]
    assert folios.count("PE-98") == 1
    assert "PE-412" in folios  # control: la lista trae los que siguen por facturar


# ───── Un rechazo pinta la pestaña ─────


def test_si_otra_persona_liga_antes_la_pestana_sale_con_la_barra_de_ahora_y_el_aviso(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001")
    otra = con_rol(
        e.admin, crear_usuario("otra"), e.torre_arce, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    facturas.ligar(otra, e["BV-2002"], e["PE-412"])

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 200  # sin redirigir
    html = respuesta.content.decode()
    assert _situacion(e, "BV-2001") == POR_LIGAR
    assert _elegido(html) == "PE-412"
    assert _marcada(html, e, "BV-2001")
    # La barra con las cifras de ahora: con BV-2002 ya ligada, NC-21 empieza a restar.
    barra = elemento(html, "[data-barra]")
    assert texto(elemento(barra, "[data-renglon=falta]")) == "falta por facturar $67,384.40"
    assert texto(elemento(barra, LIGAR)) == "Ligar 1 factura"
    assert (CIFRAS_CAMBIARON, "warning") in mensajes_con_su_nivel(_lado_derecho(html))


def test_con_bv2003_cancelada_en_el_sat_no_se_liga_ninguna_y_sale_marcada_con_su_motivo(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2003")
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estado=estatus.CANCELADO)

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert [_situacion(e, f) for f in ("BV-2001", "BV-2003")] == [POR_LIGAR, POR_LIGAR]
    assert _elegido(html) == "PE-412"
    motivo = "La factura BV-2003 está cancelada en el SAT: ya no se liga."
    no_se_ligo = elemento(_lado_derecho(html), "[data-no-se-ligo]")
    assert [texto(m) for m in elementos(no_se_ligo, "[data-motivo]")] == [motivo]
    assert _marcada(html, e, "BV-2003")
    assert _marcada(html, e, "BV-2001")  # control: la otra también sigue marcada
    bv_2003 = elemento(elemento(html, "[data-por-ligar]"), f"[data-candidata={e['BV-2003'].pk}]")
    assert texto(elemento(bv_2003, "[data-ya-no-se-liga]")) == motivo
    # La barra sigue, con la que sí se liga.
    assert texto(elemento(elemento(html, "[data-barra]"), LIGAR)) == "Ligar 1 factura"


def test_la_pestana_rechazada_trae_otra_vez_el_formulario_protegido_con_el_mismo_token(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2003")
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estado=estatus.CANCELADO)

    html = client.post(accion, envio).content.decode()

    casillas = etiqueta(html, CASILLAS)
    assert "data-enviar-una-vez" in casillas
    assert _envio(html)["token"] == envio["token"]
    # Con BV-2003 desmarcada, el mismo formulario liga BV-2001.
    sin_ella = _envio(html) | {"marcada": [str(e["BV-2001"].pk)]}
    sin_ella["del_boton"] = [str(e["BV-2001"].pk)]
    assert client.post(accion, sin_ella).status_code == 302
    assert _situacion(e, "BV-2001") == LIGADA


def test_sin_la_huella_de_las_cifras_se_pinta_la_pestana_sin_ligar(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001")
    del envio["huella"]

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 200
    assert _situacion(e, "BV-2001") == POR_LIGAR
    assert _elegido(respuesta.content.decode()) == "PE-412"


def test_si_lo_marcado_no_es_lo_que_decia_el_boton_la_pestana_lo_dice_sin_ligar(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001")
    envio["marcada"] = [str(e["BV-2001"].pk), str(e["BV-2002"].pk)]

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert [_situacion(e, f) for f in ("BV-2001", "BV-2002")] == [POR_LIGAR, POR_LIGAR]
    assert any(m.startswith("Lo marcado no era lo que decía el botón") for m in mensajes(html))
    assert _marcada(html, e, "BV-2002")
    assert texto(elemento(elemento(html, "[data-barra]"), LIGAR)) == "Ligar 2 facturas"


def test_un_token_que_no_se_lee_lo_dice_en_la_pestana(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001")
    envio["token"] = ["no-es-un-uuid"]

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert texto(elemento(_lado_derecho(html), "[data-errores-de-ligar]")) == (
        "El formulario caducó: vuelve a abrirlo."
    )
    assert _situacion(e, "BV-2001") == POR_LIGAR


def _candidata(html: str, e: Encinal, folio: str) -> str:
    return elemento(elemento(html, "[data-por-ligar]"), f"[data-candidata={e[folio].pk}]")


def _rechazo_con_la_seleccion_completa(client, e: Encinal):
    """Tomás envía Ligar al PE-412 con toda la selección que la pestaña lleva (el filtro de
    Materiales del Bajío, BV-2001 y BV-2003 marcadas, BV-2004 desplegada, BV-2002 resaltada y la
    barra desplegada), y se rechaza porque el SAT ya reporta cancelada a BV-2003. Da lo que envió
    y la respuesta."""
    client.force_login(e.tomas)
    html = _pestana(
        client,
        e.tomas,
        e,
        "PE-412",
        "BV-2001",
        "BV-2003",
        proveedor=e.bajio.pk,
        desplegada=e["BV-2004"].pk,
        resaltada=e["BV-2002"].pk,
        barra="desplegada",
    )
    _, accion = a_donde_envia(html, CASILLAS, LIGAR)
    envio = _envio(html)
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estado=estatus.CANCELADO)
    return envio, client.post(accion, envio)


def test_un_rechazo_vuelve_con_el_filtro_las_marcadas_la_desplegada_la_resaltada_y_la_barra(
    client, e
):
    envio, respuesta = _rechazo_con_la_seleccion_completa(client, e)

    # Control: el formulario de las casillas sí mandó cada parte de la selección.
    assert envio["proveedor"] == [str(e.bajio.pk)]
    assert envio["marcada"] == [str(e["BV-2001"].pk), str(e["BV-2003"].pk)]
    assert envio["desplegada"] == [str(e["BV-2004"].pk)]
    assert envio["resaltada"] == [str(e["BV-2002"].pk)]
    assert envio["barra"] == ["desplegada"]
    assert respuesta.status_code == 200  # se rechazó: la pestaña, sin redirigir
    html = respuesta.content.decode()
    assert [_situacion(e, f) for f in ("BV-2001", "BV-2003")] == [POR_LIGAR, POR_LIGAR]
    assert elementos(_lado_derecho(html), "[data-no-se-ligo]")
    # El filtro por proveedor: en su selector y en el formulario de las casillas.
    assert dict(lo_que_manda(html, "[data-filtro-de-proveedor]"))["proveedor"] == str(e.bajio.pk)
    de_vuelta = _envio(html)
    assert de_vuelta["proveedor"] == [str(e.bajio.pk)]
    # Las dos marcadas, y solo ellas.
    assert [f for f in ("BV-2001", "BV-2002", "BV-2003", "BV-2004") if _marcada(html, e, f)] == [
        "BV-2001",
        "BV-2003",
    ]
    # La desplegada, con sus conceptos a la vista, y solo ella.
    assert elementos(_candidata(html, e, "BV-2004"), "[data-cuerpo]")
    assert not elementos(_candidata(html, e, "BV-2001"), "[data-cuerpo]")
    assert de_vuelta["desplegada"] == [str(e["BV-2004"].pk)]
    # La resaltada, y solo ella.
    resaltadas = elementos(elemento(html, "[data-por-ligar]"), "[data-resaltada]")
    assert [_atributo(r, "data-candidata") for r in resaltadas] == [str(e["BV-2002"].pk)]
    assert de_vuelta["resaltada"] == [str(e["BV-2002"].pk)]
    # La barra, desplegada como estaba.
    assert _estado_de_la_barra(html) == "desplegada"
    assert " open" in etiqueta(elemento(html, "[data-barra]"), "[data-comparacion]")


def test_un_rechazo_con_la_barra_plegada_vuelve_con_ella_plegada(client, e):
    """El control del anterior: sin filtro, sin desplegadas, sin resaltada y con la barra
    plegada, el rechazo no inventa ninguna."""
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2003")
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estado=estatus.CANCELADO)

    html = client.post(accion, envio).content.decode()

    assert dict(lo_que_manda(html, "[data-filtro-de-proveedor]"))["proveedor"] == ""
    assert not elementos(elemento(html, "[data-por-ligar]"), "[data-cuerpo]")
    assert not elementos(elemento(html, "[data-por-ligar]"), "[data-resaltada]")
    assert _estado_de_la_barra(html) == "plegada"
    assert " open" not in etiqueta(elemento(html, "[data-barra]"), "[data-comparacion]")


_MARCADA_EN_EL_MENU = re.compile(r'<a\b[^>]*aria-current="page"[^>]*>.*?</a>', re.S)


def _marcadas_en_el_menu(html: str) -> list[str]:
    """La primera palabra de cada liga del menú marcada como la actual («Facturas 13»: su cuenta
    de las por ligar va detrás)."""
    menu = elemento(html, "#menu")
    return [texto(liga).split()[0] for liga in _MARCADA_EN_EL_MENU.findall(menu)]


def test_tras_un_rechazo_de_ligar_el_menu_sigue_marcando_facturas(client, e):
    """El rechazo se pinta en la dirección de la acción (`/pedidos/<pk>/facturas/`), que no cuelga
    de la de General › Facturas: la liga la lista entre sus pantallas."""
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2003")
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estado=estatus.CANCELADO)

    respuesta = client.post(accion, envio)

    assert respuesta.status_code == 200
    assert respuesta.request["PATH_INFO"] == reverse(
        "compras:ligar_facturas", args=[e["PE-412"].pk]
    )
    assert _marcadas_en_el_menu(respuesta.content.decode()) == ["Facturas"]
    # Control: la pestaña, en su propia dirección, marca la misma.
    assert _marcadas_en_el_menu(_pestana(client, e.tomas, e, "PE-412")) == ["Facturas"]


# ───── El segundo envío ─────


def _ligo(factura: Comprobante) -> int:
    return Cambio.objects.filter(
        descripcion__startswith=f"Ligó la factura {factura.folio_mostrado} "
    ).count()


def test_el_segundo_envio_vuelve_a_la_pestana_con_el_aviso_sin_ligar_dos_veces(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001", "BV-2002")

    client.post(accion, envio, follow=True)  # el primero, con su mensaje ya leído
    segundo = client.post(accion, envio)

    assert segundo.status_code == 302
    camino, consulta = _destino(segundo)
    assert camino == reverse("compras:facturas")
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    html = client.get(segundo["Location"]).content.decode()
    assert _elegido(html) == "PE-412"
    assert mensajes_con_su_nivel(_lado_derecho(html)) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert [_ligo(e["BV-2001"]), _ligo(e["BV-2002"])] == [1, 1]


# ───── Revisar estatus vuelve con la selección y la barra como estaba ─────


def _revisar(client, quien, e: Encinal, *marcadas: str, **mas):
    html = _pestana(client, quien, e, "PE-412", *marcadas, **mas)
    metodo, accion = a_donde_envia(html, CASILLAS, REVISAR)
    assert (metodo, accion) == (
        "post",
        reverse("compras:revisar_estatus_de_las_marcadas", args=[e["PE-412"].pk]),
    )
    return client.post(accion, _envio(html, REVISAR))


def _estado_de_la_barra(html: str) -> str:
    return _atributo(etiqueta(elemento(html, "[data-barra]"), "[data-estado-de-la-barra]"), "value")


def test_revisar_estatus_vuelve_a_la_pestana_con_las_dos_marcadas_y_la_barra_plegada(client, e):
    respuesta = _revisar(client, e.tomas, e, "BV-2001", "BV-2003")

    assert respuesta.status_code == 302
    camino, consulta = _destino(respuesta)
    assert camino == reverse("compras:facturas")
    assert consulta["pedido"] == [str(e["PE-412"].pk)]
    assert sorted(consulta["marcada"]) == sorted([str(e["BV-2001"].pk), str(e["BV-2003"].pk)])
    assert "barra" not in consulta
    html = client.get(respuesta["Location"]).content.decode()
    assert _elegido(html) == "PE-412"
    assert _marcada(html, e, "BV-2001") and _marcada(html, e, "BV-2003")
    assert not _marcada(html, e, "BV-2002")  # control
    assert _estado_de_la_barra(html) == "plegada"
    assert "El SAT respondió por los 2 comprobantes." in mensajes(_lado_derecho(html))


def test_revisar_estatus_con_la_barra_desplegada_vuelve_con_ella_desplegada(client, e):
    html = _pestana(client, e.tomas, e, "PE-412", "BV-2001", barra="desplegada")
    assert _estado_de_la_barra(html) == "desplegada"

    respuesta = _revisar(client, e.tomas, e, "BV-2001", barra="desplegada")

    assert _destino(respuesta)[1]["barra"] == ["desplegada"]
    vuelta = client.get(respuesta["Location"]).content.decode()
    assert _estado_de_la_barra(vuelta) == "desplegada"


def test_revisar_estatus_conserva_las_desplegadas_y_el_filtro(client, e):
    respuesta = _revisar(
        client,
        e.tomas,
        e,
        "BV-2001",
        desplegada=e["BV-2004"].pk,
        proveedor=e.bajio.pk,
    )
    consulta = _destino(respuesta)[1]
    assert consulta["desplegada"] == [str(e["BV-2004"].pk)]
    assert consulta["proveedor"] == [str(e.bajio.pk)]


def test_sin_volver_revisar_estatus_tambien_vuelve_a_la_pestana(client, e):
    """Desde el ticket #161 ya no hay pantalla vieja: sin `volver` (un formulario de antes),
    revisar también vuelve a la pestaña."""
    client.force_login(e.tomas)
    url = reverse("compras:revisar_estatus_de_las_marcadas", args=[e["PE-412"].pk])
    respuesta = client.post(url, {"marcada": [e["BV-2001"].pk]})
    assert _destino(respuesta)[0] == reverse("compras:facturas")


def test_la_respuesta_parcial_conserva_la_barra_desplegada(client, e):
    client.force_login(e.tomas)
    url = reverse("compras:marcadas_al_ligar", args=[e["PE-412"].pk])
    pedido = {"volver": "bandeja", "marcada": [e["BV-2001"].pk, e["BV-2002"].pk]}

    desplegada = client.get(url, pedido | {"barra": "desplegada"}, headers={"HX-Request": "true"})

    assert _estado_de_la_barra(desplegada.content.decode()) == "desplegada"
    assert parse_qs(urlsplit(desplegada["HX-Replace-Url"]).query)["barra"] == ["desplegada"]
    # Control: sin decirlo, plegada, y la dirección no lo lleva.
    plegada = client.get(url, pedido, headers={"HX-Request": "true"})
    assert _estado_de_la_barra(plegada.content.decode()) == "plegada"
    assert "barra" not in parse_qs(urlsplit(plegada["HX-Replace-Url"]).query)


def test_las_casillas_mandan_el_estado_de_la_barra_con_la_respuesta_parcial(client, e):
    html = _pestana(client, e.tomas, e, "PE-412", "BV-2001")
    casillas = etiqueta(html, CASILLAS)
    params = casillas.split('hx-params="', 1)[1].split('"', 1)[0].split(",")
    assert "barra" in params
    assert _envio(html, REVISAR)["barra"] == ["plegada"]


# ───── La bandeja es la pantalla protegida ─────


def test_la_lista_de_pantallas_protegidas_nombra_la_bandeja_de_facturas():
    protegidas = {p.nombre: p.plantillas for p in PANTALLAS}
    assert "compras/_pedido_elegido.html" in protegidas["la bandeja de facturas"]
    assert "compras/_pedido_elegido.html" in protegidas["la bandeja de facturas rechazada"]


def test_a_quien_liga_el_formulario_de_las_casillas_lo_protege_y_carga_el_script(client, e):
    html = _pestana(client, e.tomas, e, "PE-412", "BV-2001")
    assert "data-enviar-una-vez" in etiqueta(html, CASILLAS)
    assert "js/enviar-una-vez" in elemento(html, "[data-facturas-por-ligar]")
    # Control: a Beto, que solo compara, sin el token ni la marca ni el script.
    del_que_compara = _pestana(client, e.beto, e, "PE-412", "BV-2001")
    assert "data-enviar-una-vez" not in etiqueta(del_que_compara, CASILLAS)
    assert "js/enviar-una-vez" not in del_que_compara
    assert elementos(del_que_compara, "[data-barra]")


# ───── A quien no liga, la acción le contesta como hoy ─────


def test_ines_envia_ligar_al_pe412_y_recibe_403_sin_ligar_nada(client, e):
    accion, envio = _ligar_desde_la_barra(client, e.tomas, e, "PE-412", "BV-2001")
    client.force_login(e.ines)

    assert client.post(accion, envio).status_code == 403
    assert _situacion(e, "BV-2001") == POR_LIGAR

    # Control: Tomás, con el mismo envío, sí liga.
    client.force_login(e.tomas)
    assert client.post(accion, envio).status_code == 302
    assert _situacion(e, "BV-2001") == LIGADA


def test_beto_que_no_liga_en_torre_arce_tampoco_revisa_estatus_desde_la_pestana(client, e):
    client.force_login(e.beto)
    url = reverse("compras:revisar_estatus_de_las_marcadas", args=[e["PE-412"].pk])
    assert client.post(url, {"volver": "bandeja", "marcada": [e["BV-2001"].pk]}).status_code == 403


# ───── Las acciones de un pedido que no se liga contestan 404 ─────

# Cada acción del pedido elegido: a dónde envía y lo que manda, dado el pedido. Desligar va por la
# factura (BV-1990, ligada al PE-412) y nombra al pedido en lo que manda.
_ACCIONES_DEL_PEDIDO = {
    "ligar": lambda e, pedido: (
        reverse("compras:ligar_facturas", args=[pedido.pk]),
        {"marcada": [e["BV-2001"].pk]},
    ),
    "revisar estatus": lambda e, pedido: (
        reverse("compras:revisar_estatus_de_las_marcadas", args=[pedido.pk]),
        {},
    ),
    "tomar un SKU": lambda e, pedido: (
        reverse("compras:tomar_sku", args=[pedido.pk]),
        {"insumo": "", "sku": "PEG-1L"},
    ),
    "desligar": lambda e, pedido: (
        reverse("compras:desligar_factura", args=[e["BV-1990"].pk]),
        {"pedido": pedido.pk},
    ),
}


@pytest.mark.parametrize("accion", list(_ACCIONES_DEL_PEDIDO))
@pytest.mark.parametrize(
    "estado",
    [EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.RECHAZADO, EstadoDePedido.CANCELADO],
)
def test_las_acciones_de_un_pedido_por_autorizar_rechazado_o_cancelado_contestan_404(
    client, e, estado, accion
):
    """Tomás liga en Torre Arce, y el pedido es de ahí: lo único que se lo niega es su estado."""
    bomba = Linea("Bomba centrífuga 2 HP", "1", "pza", "9200.00")
    no_se_liga = e.pedido("PE-418", e.torre_arce, (bomba,), estado=estado)
    client.force_login(e.tomas)

    direccion, envio = _ACCIONES_DEL_PEDIDO[accion](e, no_se_liga)
    assert client.post(direccion, envio).status_code == 404
    assert _situacion(e, "BV-2001") == POR_LIGAR
    assert Comprobante.objects.get(pk=e["BV-1990"].pk).pedido_id == e["PE-412"].pk
    assert not RenglonDePedido.objects.filter(pedido=no_se_liga).exclude(sku="").exists()

    # Control: el mismo envío al PE-412, emitido, llega a la acción.
    direccion, envio = _ACCIONES_DEL_PEDIDO[accion](e, e["PE-412"])
    assert client.post(direccion, envio).status_code in (200, 302)
