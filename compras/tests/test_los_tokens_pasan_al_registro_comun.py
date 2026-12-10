"""La migración que pasa los tokens del pedido nuevo y de Devolver al proveedor al registro común
de formularios ya enviados (spec #61, ticket #66: `0033_los_tokens_pasan_al_registro_comun`).
Cada prueba regresa la base a `0032` (con el campo `token` del pedido y de la devolución), le
pone los tokens y las fechas con los modelos de entonces y migra otra vez hasta hoy. Mueve la
estructura de la base: son transaccionales y, al terminar, la base queda migrada aunque fallen.

Arboleda: el caso base de la recepción (el pedido CA-1 a Cemex, recibido entero al almacén por el
almacenista), una devolución de 5 bultos de cemento de esa recepción y el pedido CA-2 de 3 bultos
más. Cumbres: 7 bultos de cemento por pedir a Cemex y un umbral de $500.00; su pedido de 4
bultos, $904.80 con IVA, lo rebasa y lo autoriza dirección.
"""

import datetime
import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import devoluciones, pedidos
from compras.models import EstadoDePedido
from compras.tests import test_devolver_solo_lo_que_queda as solo_lo_que_queda
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda, requisitar
from cuentas.models import FormularioEnviado
from tests.elementos import mensajes_con_su_nivel
from tests.migraciones import como_antes

ANTES = ("compras", "0032_articulos_de_indirectos")

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Las fixtures de `test_devolver_solo_lo_que_queda`: Arboleda, su almacenista y la recepción del
# caso base, toda al almacén.
g, almacenista, recepcion = (
    solo_lo_que_queda.g,
    solo_lo_que_queda.almacenista,
    solo_lo_que_queda.recepcion,
)

EL_3, EL_4, EL_5 = (
    timezone.make_aware(datetime.datetime(2026, 11, dia, hora))
    for dia, hora in ((3, 10), (4, 9), (5, 16))
)


@pytest.fixture
def devolucion(almacenista, recepcion, g):
    """Los 5 bultos de cemento de Muros E3 que el almacenista devuelve de la recepción."""
    e3 = recepcion.renglones.get(renglon__renglon_de_requisicion__partida=g.muros(3))
    return devoluciones.devolver(almacenista, recepcion, {e3: D("5")}, motivo="Rotos")


@pytest.fixture
def ca_2(g, recepcion):
    """El pedido CA-2 a Cemex, de 3 bultos más de cemento para Muros E1, sin token."""
    (renglon,) = requisitar(g, (g.muros(1), "MAT-CEM", "3")).renglones.all()
    ca_1 = recepcion.pedido
    a_pedir = [pedidos.Renglon(renglon, D("3"), D("195"))]
    pedido = pedidos.crear(g.compras, g.obra, ca_1.proveedor, ca_1.empresa, a_pedir)
    assert pedido.folio == "CA-2"
    return pedido


def _con_tokens(*, pedidos_: dict | None = None, devoluciones_: dict | None = None) -> None:
    """Regresa la base a `0032`, les pone a los pedidos y a las devoluciones sus tokens y sus
    fechas ({pk: (token, fecha)}) con los modelos de entonces, y migra otra vez hasta hoy."""
    with como_antes(ANTES) as entonces:
        Pedido = entonces.get_model("compras", "Pedido")
        Devolucion = entonces.get_model("compras", "DevolucionAProveedor")
        for pk, (token, creado_en) in (pedidos_ or {}).items():
            Pedido.objects.filter(pk=pk).update(token=token, creado_en=creado_en)
        for pk, (token, devuelta_en) in (devoluciones_ or {}).items():
            Devolucion.objects.filter(pk=pk).update(token=token, devuelta_en=devuelta_en)


def _registro() -> list[tuple]:
    """El registro común, renglón por renglón: (token, clase, de, registrado, quién, cuándo)."""
    return list(
        FormularioEnviado.objects.order_by("enviado_en").values_list(
            "token", "clase", "de", "registrado", "enviado_por", "enviado_en"
        )
    )


def test_copia_el_token_de_ca_1_y_el_de_la_devolucion_y_no_el_de_ca_2_que_no_tiene(
    g, almacenista, recepcion, devolucion, ca_2
):
    ca_1 = recepcion.pedido
    del_pedido, de_la_devolucion = uuid.uuid4(), uuid.uuid4()

    _con_tokens(
        pedidos_={ca_1.pk: (del_pedido, EL_3)},
        devoluciones_={devolucion.pk: (de_la_devolucion, EL_5)},
    )

    assert _registro() == [
        (del_pedido, "pedido nuevo", g.obra.pk, ca_1.pk, g.compras.pk, EL_3),
        (de_la_devolucion, "devolución a proveedor", recepcion.pk, None, almacenista.pk, EL_5),
    ]


def test_el_de_un_pedido_autorizado_por_direccion_dice_quien_lo_creo_y_cuando(recepcion):
    cemex, robledo = recepcion.pedido.proveedor, recepcion.pedido.empresa
    cumbres = arboleda(obra="Cumbres", sufijo="-cumbres")
    cumbres.obra.umbral_de_autorizacion = D("500")
    cumbres.obra.save()
    (siete,) = requisitar(cumbres, (cumbres.muros(1), "MAT-CEM", "7")).renglones.all()
    pedido = pedidos.crear(
        cumbres.compras,
        cumbres.obra,
        cemex,
        robledo,
        [pedidos.Renglon(siete, D("4"), D("195"))],
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    assert (pedido.estado, pedido.total) == (EstadoDePedido.POR_AUTORIZAR, D("904.80"))
    pedidos.autorizar(cumbres.direccion, pedido)
    token = uuid.uuid4()

    with como_antes(ANTES) as entonces:
        entonces.get_model("compras", "Pedido").objects.filter(pk=pedido.pk).update(
            token=token, creado_en=EL_3, autorizado_en=EL_4, emitido_en=EL_4
        )

    assert _registro() == [
        (token, "pedido nuevo", cumbres.obra.pk, pedido.pk, cumbres.compras.pk, EL_3)
    ]


def test_despues_de_migrar_los_tokens_copiados_llevan_a_lo_que_registraron(
    client, g, almacenista, recepcion, devolucion
):
    ca_1 = recepcion.pedido
    del_pedido, de_la_devolucion = uuid.uuid4(), uuid.uuid4()
    _con_tokens(
        pedidos_={ca_1.pk: (del_pedido, EL_3)},
        devoluciones_={devolucion.pk: (de_la_devolucion, EL_5)},
    )
    nuevo_pedido = (
        reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={ca_1.proveedor_id}"
    )
    devolver = reverse("compras:devolver", args=[recepcion.pk])

    client.force_login(g.compras)
    al_pedido = client.post(nuevo_pedido, {"token": str(del_pedido)}, follow=True)
    client.force_login(almacenista)
    a_la_recepcion = client.post(devolver, {"token": str(de_la_devolucion)}, follow=True)

    assert al_pedido.redirect_chain == [(reverse("compras:pedido", args=[ca_1.pk]), 302)]
    assert mensajes_con_su_nivel(al_pedido.content.decode()) == [
        (
            "Ese formulario ya se había enviado: no se creó otro pedido. Para crear otro, abre el "
            "formulario de nuevo.",
            "info",
        )
    ]
    assert ca_1.obra.pedidos.count() == 1
    assert a_la_recepcion.redirect_chain == [
        (reverse("compras:recepcion", args=[recepcion.pk]), 302)
    ]
    assert mensajes_con_su_nivel(a_la_recepcion.content.decode()) == [
        (
            "Ese formulario ya se había enviado: no se registró otra devolución. Para registrar "
            "otra, abre el formulario de nuevo.",
            "info",
        )
    ]
    assert recepcion.devoluciones.count() == 1


@pytest.mark.parametrize(
    ("el_del_pedido", "el_de_la_devolucion", "queda"),
    [(EL_3, EL_5, "pedido nuevo"), (EL_5, EL_3, "devolución a proveedor")],
    ids=["el-pedido-es-mas-antiguo", "la-devolucion-es-mas-antigua"],
)
def test_un_mismo_token_en_un_pedido_y_en_una_devolucion_se_copia_el_mas_antiguo(
    recepcion, devolucion, el_del_pedido, el_de_la_devolucion, queda
):
    token = uuid.uuid4()

    _con_tokens(
        pedidos_={recepcion.pedido_id: (token, el_del_pedido)},
        devoluciones_={devolucion.pk: (token, el_de_la_devolucion)},
    )

    assert [(t, clase, cuando) for t, clase, _, _, _, cuando in _registro()] == [
        (token, queda, EL_3)
    ]


def test_una_base_sin_pedidos_ni_devoluciones_migra_y_el_registro_queda_vacio():
    _con_tokens()

    assert not FormularioEnviado.objects.exists()
