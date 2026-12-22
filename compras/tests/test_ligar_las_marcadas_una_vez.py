"""Ligar las marcadas se hace una sola vez (ticket #137 de la spec #129; ADR 0032): el formulario de
ligar de «Pedidos por facturar» (desde el ticket #161 de la spec #150) lleva el token del registro
común de formularios ya enviados (`cuentas.doble_envio`), con la clase `facturas.LIGAR_FACTURAS` y
el pk del pedido. Su segundo envío no liga nada ni se ve como error: lleva a la pestaña con el
pedido y el aviso, aunque lo marcado ya no se pudiera ligar. Lo de dos clientes a la vez está en
`test_ligar_las_marcadas_a_la_vez.py`.

Tomás abre la pantalla de PE-412, marca BV-1311, BV-1310 y BV-1312 y pulsa el botón de ligar.
"""

import datetime
import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cfdi import memoria
from compras import facturas, pagos
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import pestana_del_pedido
from compras.tests.ligar_varias import escenario, uuid_de
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.models import Cambio, FormularioEnviado
from obras.tests.utiles import con_rol, crear_usuario
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se ligaron otras facturas. Para ligar otras, abre la "
    "pantalla de nuevo."
)
CADUCO = "El formulario caducó: vuelve a abrirlo."
LAS_TRES = ("BV-1311", "BV-1310", "BV-1312")
LIGADA, POR_LIGAR = SituacionDeLaFactura.LIGADA, SituacionDeLaFactura.POR_LIGAR


@pytest.fixture
def e():
    return escenario()


def _url(pedido) -> str:
    return reverse("compras:ligar_facturas", args=[pedido.pk])


BOTON = "[data-ligar-marcadas]"  # el de la suma: el único que liga


def _abierta(client, e, pedido, *folios) -> dict[str, list[str]]:
    """Lo que manda la pantalla de `pedido` que abre Tomás con `folios` marcadas al pulsar el
    botón de ligar (que sale con marcadas que se liguen)."""
    client.force_login(e.tomas)
    url = pestana_del_pedido(pedido, [("marcada", e.facturas[f].pk) for f in folios])
    return envio_al_abrir(client, url, boton=BOTON if folios else None)


def _ligar(client, pedido, envio):
    return client.post(_url(pedido), envio, follow=True)


def _situaciones(e, *folios) -> list[str]:
    return [Comprobante.objects.get(pk=e.facturas[f].pk).situacion for f in folios]


def _ligo() -> int:
    return Cambio.objects.filter(descripcion__startswith="Ligó").count()


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _errores(respuesta) -> str:
    return texto(elemento(respuesta.content.decode(), "[data-errores-de-ligar]"))


def _el_primero_termina_tras_la_pregunta(monkeypatch) -> None:
    """La ventana de dos envíos a la vez del mismo formulario: el primero termina justo después
    de que la pantalla, con el segundo, preguntó por su token. Su primera pregunta contesta como si
    el primero no hubiera terminado (nada); las que siguen, lo que hay."""
    original, preguntas = doble_envio.preguntar, []

    def preguntar(token, *formularios):
        preguntas.append(token)
        return None if len(preguntas) == 1 else original(token, *formularios)

    monkeypatch.setattr(doble_envio, "preguntar", preguntar)


def test_el_mismo_formulario_enviado_dos_veces_liga_una_sola_vez(client, e):
    envio = _abierta(client, e, e.pe412, *LAS_TRES)

    primero = _ligar(client, e.pe412, envio)
    segundo = _ligar(client, e.pe412, envio)

    assert _situaciones(e, *LAS_TRES) == [LIGADA] * 3
    assert _mensajes(primero) == [
        ("Ligaste 3 facturas al PE-412: falta por facturar $2,320.00", "success")
    ]
    assert segundo.redirect_chain == [(pestana_del_pedido(e.pe412, ancla="detalle"), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _ligo() == 3


def test_volver_con_atras_y_marcar_otra_no_la_liga(client, e):
    envio = _abierta(client, e, e.pe412, *LAS_TRES)
    _ligar(client, e.pe412, envio)
    con_otra = envio | {"marcada": [*envio["marcada"], str(e.facturas["BV-1316"].pk)]}

    segundo = _ligar(client, e.pe412, con_otra)

    assert _situaciones(e, "BV-1316") == [POR_LIGAR]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _ligo() == 3


@pytest.mark.parametrize("token", [None, "", "no-es-un-uuid"])
def test_sin_token_caduco_y_no_liga_ninguna(client, e, token):
    envio = _abierta(client, e, e.pe412, *LAS_TRES)
    if token is None:
        del envio["token"]
    else:
        envio["token"] = [token]

    respuesta = _ligar(client, e.pe412, envio)

    assert respuesta.status_code == 200
    assert _errores(respuesta) == CADUCO
    assert _situaciones(e, *LAS_TRES) == [POR_LIGAR] * 3
    assert _ligo() == 0


def test_el_token_de_una_tanda_que_se_ligo_a_otro_pedido_caduco(client, e):
    pe415 = e.pedidos["PE-415"]
    del_415 = _abierta(client, e, pe415, "BV-1316")
    assert _mensajes(_ligar(client, pe415, del_415))[0][1] == "success"
    envio = _abierta(client, e, e.pe412, *LAS_TRES) | {"token": del_415["token"]}

    respuesta = _ligar(client, e.pe412, envio)

    assert respuesta.status_code == 200
    assert _errores(respuesta) == CADUCO
    assert _situaciones(e, *LAS_TRES) == [POR_LIGAR] * 3


def test_el_token_de_un_pago_registrado_al_pedido_caduco(client, e):
    contabilidad = con_rol(
        e.ines, crear_usuario("marta"), e.torre_arce, Accion.REGISTRAR_PAGOS, Accion.VER_COSTOS
    )
    del_pago = uuid.uuid4()
    pagos.registrar_transferencia(
        contabilidad,
        e.pe412.empresa,
        e.pe412.proveedor,
        fecha=datetime.date(2026, 12, 1),
        referencia="SPEI 7",
        monto=D("100.00"),
        renglones=[(e.pe412, D("100.00"))],
        token=del_pago,
    )
    envio = _abierta(client, e, e.pe412, *LAS_TRES) | {"token": [str(del_pago)]}

    respuesta = _ligar(client, e.pe412, envio)

    assert _errores(respuesta) == CADUCO
    assert _situaciones(e, *LAS_TRES) == [POR_LIGAR] * 3


def test_un_envio_rechazado_no_gasta_el_formulario(client, e, sat_en_memoria):
    envio = _abierta(client, e, e.pe412, *LAS_TRES)
    sat_en_memoria.responder(uuid_de("BV-1312"), memoria.CANCELADO)
    facturas.revisar_estatus([e.facturas["BV-1312"]])
    rechazo = _ligar(client, e.pe412, envio)
    assert _situaciones(e, *LAS_TRES) == [POR_LIGAR] * 3
    assert not FormularioEnviado.objects.exists()

    # La pestaña repintada trae el mismo token y BV-1312 marcada, con su motivo (ticket #156).
    otra_vez = como_datos(lo_que_manda(rechazo.content.decode(), PROTEGIDO, BOTON))
    assert otra_vez["token"] == envio["token"]
    assert sorted(otra_vez["marcada"]) == sorted(str(e.facturas[f].pk) for f in LAS_TRES)
    # Tomás la desmarca (la barra repinta su botón con las dos) y la manda otra vez.
    las_dos = [str(e.facturas[f].pk) for f in ("BV-1311", "BV-1310")]
    otra_vez |= {"marcada": las_dos, "del_boton": [",".join(las_dos)]}
    respuesta = _ligar(client, e.pe412, otra_vez)

    assert _situaciones(e, "BV-1311", "BV-1310", "BV-1312") == [LIGADA, LIGADA, POR_LIGAR]
    assert _mensajes(respuesta) == [
        ("Ligaste 2 facturas al PE-412: falta por facturar $5,800.00", "success")
    ]


def test_el_segundo_que_se_cruza_con_el_primero_ve_el_aviso_y_no_el_rechazo(client, e, monkeypatch):
    """Tras el primero, el segundo habría salido rechazado por las cifras (las ligadas de PE-412
    cambiaron) y por las facturas, ya ligadas."""
    envio = _abierta(client, e, e.pe412, *LAS_TRES)
    _ligar(client, e.pe412, envio)
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _ligar(client, e.pe412, envio)

    assert segundo.redirect_chain == [(pestana_del_pedido(e.pe412, ancla="detalle"), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    html = segundo.content.decode()
    assert "las cifras cambiaron" not in html.lower()
    assert "ya está ligada" not in html
    assert _ligo() == 3


def test_un_rechazo_que_no_llega_a_apartar_el_token_no_le_gana_al_aviso(client, e, monkeypatch):
    """Atrás, desmarcar todo y mandar otra vez mientras el primer envío termina. Un envío sin
    marcadas se rechaza antes de tomar el pedido y de apartar el token (`facturas.ligar_varias`),
    así que el aviso solo sale porque la vista vuelve a preguntar antes de mostrar el rechazo."""
    sin_marcadas = _abierta(client, e, e.pe412)
    assert "marcada" not in sin_marcadas
    # Control: con un formulario que nadie ha enviado, ese envío sí muestra su rechazo.
    assert _errores(_ligar(client, e.pe412, sin_marcadas)) == "Marca las facturas que vas a ligar."
    envio = _abierta(client, e, e.pe412, *LAS_TRES)
    _ligar(client, e.pe412, envio)
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _ligar(
        client, e.pe412, {k: v for k, v in envio.items() if k not in ("marcada", "del_boton")}
    )

    assert segundo.redirect_chain == [(pestana_del_pedido(e.pe412, ancla="detalle"), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "data-errores-de-ligar" not in segundo.content.decode()
    assert _ligo() == 3


def test_el_rechazo_por_lo_que_decia_el_boton_tampoco_le_gana_al_aviso(client, e, monkeypatch):
    """Atrás, desmarcar una y pulsar el botón, que decía tres, mientras el primer envío termina:
    el aviso de que ya se había enviado, sin el de que lo marcado no era lo del botón."""
    envio = _abierta(client, e, e.pe412, *LAS_TRES)
    _ligar(client, e.pe412, envio)
    _el_primero_termina_tras_la_pregunta(monkeypatch)

    segundo = _ligar(client, e.pe412, envio | {"marcada": envio["marcada"][:2]})

    assert segundo.redirect_chain == [(pestana_del_pedido(e.pe412, ancla="detalle"), 302)]
    assert _mensajes(segundo) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert _ligo() == 3


def test_el_token_se_aparta_con_la_clase_de_ligar_y_el_pk_del_pedido(client, e):
    envio = _abierta(client, e, e.pe412, *LAS_TRES)

    _ligar(client, e.pe412, envio)

    (enviado,) = FormularioEnviado.objects.all()
    assert (str(enviado.token), enviado.clase, enviado.de, enviado.enviado_por) == (
        envio["token"][0],
        facturas.LIGAR_FACTURAS,
        e.pe412.pk,
        e.tomas,
    )
