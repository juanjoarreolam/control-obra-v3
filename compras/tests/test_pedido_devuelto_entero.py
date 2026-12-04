"""El pedido emitido cuya recepción se devolvió entera al proveedor: lo recibido neto es 0, pero sí
tiene recepciones. Compras lo puede cerrar con faltante, y el renglón dice qué llegó."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests import test_recibir_por_insumo as por_insumo
from compras.tests.utiles import arboleda, envio_de_devolver
from config import pendientes
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def pedido(g):
    """A Cemex: 100 bultos de cemento, 30 m3 de arena y 12 horas de revolvedora."""
    pedidas = {"MAT-CEM": ("100", "187.65"), "MAT-ARE": ("30", "350.40"), "EQ-REV": ("12", "95.50")}
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave, (cantidad, _) in pedidas.items():
        requisiciones.agregar(
            requisicion, [g.muros(1)], g.insumo(clave), D(cantidad), motivo="Obra"
        )
    requisiciones.enviar(g.residente, requisicion)
    precios = [Precio(g.insumo(clave), D(precio)) for clave, (_, precio) in pedidas.items()]
    cotizaciones.capturar(g.compras, g.obra, cemex, precios)
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _renglon(pedido, clave):
    return next(r for r in pedido.renglones.all() if r.insumo.clave == clave)


def _por_pedir(renglon) -> D:
    origen = renglon.renglon_de_requisicion
    origen.refresh_from_db()
    return origen.por_pedir


def _recibir(client, pedido, archivos_en_memoria, cantidades):
    """El almacenista captura en la pantalla lo que llegó ({clave: cantidad}), con su foto
    (`test_recibir_por_insumo._recibir`, por la descripción de cada insumo)."""
    llegan = {_renglon(pedido, c).descripcion: v for c, v in cantidades.items()}
    return por_insumo._recibir(client, pedido, archivos_en_memoria, llegan)


def _devolver(client, recepcion, cantidades):
    """Devuelve al proveedor desde la pantalla de la recepción ({clave: cantidad}), con el token
    del formulario recién abierto."""
    pedido = recepcion.pedido
    envio = envio_de_devolver(
        client,
        recepcion,
        {_renglon(pedido, c).descripcion: v for c, v in cantidades.items()},
        motivo="Llegaron rotos",
    )
    respuesta = client.post(reverse("compras:devolver", args=[recepcion.pk]), envio)
    assert respuesta.status_code == 302


def _por_recibir(client, obra) -> str:
    """La sección «Por recibir» de Recepciones."""
    pantalla = client.get(reverse("compras:recepciones", args=[obra.pk])).content.decode()
    return elemento(pantalla, "[data-por-recibir]")


def _folios_por_recibir(usuario) -> list[str]:
    return [p.folio for p in pendientes.de(usuario) if p.que == "Pedido por recibir"]


def _texto(html: str) -> str:
    """Como se lee: sin etiquetas ni espacios de más."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_devuelto_todo_lo_recibido_compras_cierra_con_faltante_desde_la_cabecera(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    recepcion = _recibir(client, pedido, archivos_en_memoria, {"MAT-CEM": "40"})
    _devolver(client, recepcion, {"MAT-CEM": "40"})
    url = reverse("compras:recibir", args=[pedido.pk])
    assert url in _por_recibir(client, g.obra)
    assert _folios_por_recibir(almacenista) == [pedido.folio]

    client.force_login(g.compras)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()
    cabecera = elemento(pantalla, "[data-cabecera-del-pedido]")
    assert "Cerrar con faltante" in cabecera
    assert 'popovertarget="cerrar-pedido"' in cabecera
    assert "Cancelar pedido" not in pantalla  # ya tiene recepciones: no se cancela

    # El formulario que abre ese botón.
    (accion,) = re.findall(r'<form[^>]* action="([^"]+)"', elemento(pantalla, "#cerrar-pedido"))
    respuesta = client.post(accion, {"motivo": "Se le pide a otro proveedor"})

    assert respuesta.status_code == 302
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    # Los 40 devueltos y los 60 que nunca llegaron; lo demás, como se había pedido.
    assert _por_pedir(_renglon(pedido, "MAT-CEM")) == D("100")
    assert _por_pedir(_renglon(pedido, "MAT-ARE")) == D("30")
    assert _por_pedir(_renglon(pedido, "EQ-REV")) == D("12")
    # Ya cerrado, no se ofrece otra vez.
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()
    assert "Descargar PDF" in elemento(pantalla, "[data-cabecera-del-pedido]")
    assert "Cerrar con faltante" not in pantalla

    client.force_login(almacenista)
    assert url not in _por_recibir(client, g.obra)
    assert _folios_por_recibir(almacenista) == []


def test_sin_ninguna_recepcion_no_se_cierra_con_faltante_y_se_cancela(client, g, pedido):
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()

    assert "Descargar PDF" in elemento(pantalla, "[data-cabecera-del-pedido]")
    assert "Cerrar con faltante" not in pantalla
    assert "Cancelar pedido" in elemento(pantalla, "[data-cancelar-pedido]")


def test_con_una_recepcion_con_neto_se_cierra_con_faltante_y_no_se_cancela(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    _recibir(client, pedido, archivos_en_memoria, {"MAT-CEM": "40"})
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()

    assert "Cerrar con faltante" in elemento(pantalla, "[data-cabecera-del-pedido]")
    assert "Cancelar pedido" not in pantalla


def test_el_renglon_devuelto_entero_dice_cero_y_cuanto_se_devolvio_y_no_como_el_que_no_llego(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    recepcion = _recibir(client, pedido, archivos_en_memoria, {"MAT-CEM": "40", "MAT-ARE": "25"})
    _devolver(client, recepcion, {"MAT-CEM": "40", "MAT-ARE": "5"})

    client.force_login(g.compras)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).content.decode()

    def en_su_renglon(clave: str, marca: str) -> str:
        # Cada insumo tiene un solo renglón: una sola partida en su tabla de partidas.
        origen = _renglon(pedido, clave).renglon_de_requisicion_id
        detalle = elemento(pantalla, f"[data-detalle-del-insumo=r{origen}]")
        renglon = elemento(elemento(detalle, "[data-partidas]"), "[data-partida-del-insumo]")
        return _texto(elemento(renglon, marca))

    # Por insumo (spec #667), lo devuelto va en su columna: el devuelto entero dice 0 recibido y
    # cuánto se devolvió; el que nunca llegó, 0 y 0.
    def recibido_y_devuelto(clave: str) -> tuple[str, str]:
        return en_su_renglon(clave, "[data-recibido]"), en_su_renglon(clave, "[data-devuelto]")

    assert recibido_y_devuelto("MAT-CEM") == ("0 bulto", "40 bulto")
    assert recibido_y_devuelto("MAT-ARE") == ("20 m3", "5 m3")  # se devolvió solo una parte
    assert recibido_y_devuelto("EQ-REV") == ("0 hora", "0 hora")  # nunca llegó
