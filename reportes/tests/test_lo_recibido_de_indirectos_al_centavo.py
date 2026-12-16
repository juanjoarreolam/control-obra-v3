"""Lo recibido de los artículos de indirectos se cuenta al centavo, como lo pedido (spec #94,
ticket #106): la bolsa de indirectos deja de salir «Rebasada» con «Disponible $0.00» y de avisar por
fracciones de centavo de lo recibido, y un rebase real de un centavo, que viene de los renglones del
pedido, sale «Rebasada» con «-$0.01» y avisa como cualquier rebase. Lo ven dirección y contabilidad
en la consulta de la bolsa de indirectos, y el real del renglón «Indirectos» del reporte de costo va
al centavo para todos, vean o no la bolsa de la obra.

Los datos están en `pagos.tests.casos_de_lo_recibido_de_indirectos`, sin lo recibido el 20 oct:
Arboleda al 6.03 % (total $3,215.04) con la renta ($1,200.00) y la vigilancia ($850.50), así que lo
disponible empieza en $1,164.54, y el reloj en el jueves 15 oct. Los artículos de cada caso son de
la bolsa de indirectos, y sus pedidos a Cemex se arman con sus renglones (los precios de 4
decimales no pasan por la cotización). Los recibe A, el almacenista: el aviso va a D, a U (autoriza
pedidos) y a C1 y C2 (contabilidad), no a A ni a compras.
"""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import bolsa, pedidos
from compras.models import BolsaDelArticulo
from cuentas.tests.montos import MENOS
from pagos import gastos_indirectos
from pagos.tests.casos_de_lo_recibido_de_indirectos import Recibidos
from pagos.tests.casos_de_los_gastos_indirectos import VIGILANCIA, dia
from pagos.tests.test_aviso_de_rebase_de_indirectos import TODOS, _a_quienes, _avisos_tras
from tests.a_la_hora import a_las
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(time_machine, archivos_en_memoria) -> Recibidos:
    return Recibidos(time_machine, archivos_en_memoria, con_lo_del_20_oct=False)


def _pedido(c: Recibidos, *renglones):
    """Compras pide a Cemex, de una vez, los artículos de indirectos dados: [(descripción, unidad,
    cantidad, precio)]. Regresa el pedido y sus artículos, en el orden dado."""
    articulos = [
        bolsa.pedir(
            c.g.residente, c.arboleda, que, unidad, D(cantidad), bolsa=BolsaDelArticulo.INDIRECTOS
        )
        for que, unidad, cantidad, _ in renglones
    ]
    pedido = pedidos.crear(
        c.g.compras,
        c.arboleda,
        c.cemex,
        c.robledo,
        [
            pedidos.Renglon(articulo, D(cantidad), D(precio))
            for articulo, (_, _, cantidad, precio) in zip(articulos, renglones, strict=True)
        ],
    )
    return pedido, articulos


def _consulta(client, quien, obra) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse("reportes:indirectos", args=[obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _disponible(html: str) -> str:
    cifras = elemento(html, "[data-cifras-de-la-bolsa-de-indirectos]")
    return texto(elemento(cifras, "[data-cifra=disponible]"))


def _rebasada(html: str) -> bool:
    return bool(elementos(html, "[data-rebasada]"))


def _del_articulo(html: str, que: str) -> tuple[str, str]:
    """Lo pedido y lo recibido del artículo `que` en la consulta."""
    (fila,) = [
        a
        for a in elementos(elemento(html, "[data-articulos]"), "[data-articulo]")
        if texto(elemento(a, "[data-que]")) == que
    ]
    return texto(elemento(fila, "[data-pedido]")), texto(elemento(fila, "[data-recibido]"))


# Un artículo con cantidad fraccionaria carga lo recibido al centavo.


@pytest.mark.parametrize(
    ("m3", "recibido", "disponible", "a_quienes"),
    [
        # Antes de la spec #94: -$0.002925, «Rebasada» y aviso.
        ("0.375", "$462.96", "$0.00", set()),
        # Control: 0.3751 m3 sí la rebasan.
        ("0.3751", "$463.09", f"{MENOS}$0.13", TODOS),
    ],
    ids=["0.375-m3", "0.3751-m3"],
)
def test_un_articulo_de_cantidad_fraccionaria_carga_lo_recibido_al_centavo(
    client, c, m3, recibido, disponible, a_quienes
):
    c.capturar(c.c1, c.arboleda, "Papelería", dia(10, 15), "701.58")
    assert _disponible(_consulta(client, c.d, c.arboleda)) == "$462.96"
    pedido, _ = _pedido(c, ("Grava", "m3", m3, "1234.5678"))

    avisos = _avisos_tras(lambda: c.recibir(pedido))

    html = _consulta(client, c.d, c.arboleda)
    assert _del_articulo(html, "Grava")[1] == recibido
    assert _disponible(html) == disponible
    assert _rebasada(html) is bool(a_quienes)
    assert _a_quienes(avisos) == a_quienes


# Un rebase real de un centavo que viene de los renglones del pedido.

TRES_ARTICULOS = (
    ("Café para la oficina", "pza", "1", "388.175"),
    ("Cartuchos de tinta", "pza", "1", "388.175"),
    ("Hojas carta", "pza", "1", "388.19"),
)


def test_tres_renglones_que_suman_un_centavo_mas_la_rebasan_y_avisan(client, c):
    pedido, _ = _pedido(c, *TRES_ARTICULOS)

    avisos = _avisos_tras(lambda: c.recibir(pedido))

    html = _consulta(client, c.d, c.arboleda)
    # 388.18 + 388.18 + 388.19; antes de la spec #94 sumaban $1,164.54 sin rebase.
    assert [_del_articulo(html, que)[1] for que, *_ in TRES_ARTICULOS] == [
        "$388.18",
        "$388.18",
        "$388.19",
    ]
    assert _disponible(html) == f"{MENOS}$0.01"
    assert _rebasada(html)
    assert _a_quienes(avisos) == TODOS


def test_con_la_vigilancia_un_centavo_menor_los_tres_renglones_no_la_rebasan(client, c):
    gastos_indirectos.corregir(c.c2, c.vigilancia, VIGILANCIA, dia(10, 14), D("850.49"))
    assert _disponible(_consulta(client, c.d, c.arboleda)) == "$1,164.55"
    pedido, _ = _pedido(c, *TRES_ARTICULOS)

    avisos = _avisos_tras(lambda: c.recibir(pedido))

    html = _consulta(client, c.d, c.arboleda)
    assert _disponible(html) == "$0.00"
    assert not _rebasada(html)
    assert _a_quienes(avisos) == set()


# El borde de la mitad del centavo.


@pytest.mark.parametrize(
    ("precio", "recibido", "disponible", "a_quienes"),
    [
        # Antes de la spec #94 la rebasaba por -$0.004.
        ("1164.5440", "$1,164.54", "$0.00", set()),
        ("1164.5450", "$1,164.55", f"{MENOS}$0.01", TODOS),
    ],
    ids=["1164.5440", "1164.5450"],
)
def test_la_mitad_del_centavo_sube(client, c, precio, recibido, disponible, a_quienes):
    pedido, _ = _pedido(c, ("Mobiliario de oficina", "pza", "1", precio))

    avisos = _avisos_tras(lambda: c.recibir(pedido))

    html = _consulta(client, c.d, c.arboleda)
    assert _del_articulo(html, "Mobiliario de oficina")[1] == recibido
    assert _disponible(html) == disponible
    assert _rebasada(html) is bool(a_quienes)
    assert _a_quienes(avisos) == a_quienes


# Lo recibido en varias entregas vale lo pedido.


@pytest.mark.parametrize(
    ("papeleria", "tras_la_segunda", "al_final", "a_quienes"),
    [
        # Antes de la spec #94, la tercera dejaba -$0.0002, «Rebasada» y aviso.
        ("1064.54", "$33.33", "$0.00", set()),
        # Control: un centavo más de papelería, y la tercera sí la rebasa.
        ("1064.55", "$33.32", f"{MENOS}$0.01", TODOS),
    ],
    ids=["papeleria-1064.54", "papeleria-1064.55"],
)
def test_tres_entregas_una_por_semana_valen_lo_pedido(
    client, c, time_machine, papeleria, tras_la_segunda, al_final, a_quienes
):
    c.capturar(c.c1, c.arboleda, "Papelería", dia(10, 15), papeleria)
    a_las(time_machine, dia(10, 1))
    pedido, (conectores,) = _pedido(c, ("Conectores", "pza", "3", "33.3334"))
    avisos_de_las_dos = []
    for lunes in (5, 12):
        a_las(time_machine, dia(10, lunes))
        avisos_de_las_dos += _avisos_tras(lambda: c.recibir(pedido, {conectores: "1"}))
    assert _disponible(_consulta(client, c.d, c.arboleda)) == tras_la_segunda
    assert _a_quienes(avisos_de_las_dos) == set()

    a_las(time_machine, dia(10, 19))
    avisos = _avisos_tras(lambda: c.recibir(pedido, {conectores: "1"}))

    html = _consulta(client, c.d, c.arboleda)
    assert _disponible(html) == al_final
    assert _rebasada(html) is bool(a_quienes)
    assert _a_quienes(avisos) == a_quienes
    assert _del_articulo(html, "Conectores") == ("$100.00", "$100.00")


# La nota de la consulta.


def test_la_nota_de_los_articulos_dice_que_lo_recibido_va_al_centavo_como_su_pedido(client, c):
    pedido, _ = _pedido(c, ("Grava", "m3", "0.375", "1234.5678"))
    c.recibir(pedido)

    html = _consulta(client, c.d, c.arboleda)

    assert texto(elemento(html, "[data-lo-que-carga]")) == (
        "Lo pedido, sin IVA, no carga la bolsa de indirectos; lo recibido, sin IVA, menos lo "
        "devuelto al proveedor y al centavo como su pedido, sí."
    )


# El real del renglón «Indirectos» del reporte de costo va al centavo para todos.


def _reporte_de_costo(client, quien, obra) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse("reportes:obra", args=[obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _real(html: str, marca: str) -> str:
    return texto(elemento(elemento(html, f"[{marca}]"), "[data-etiqueta=Real]"))


def test_el_real_de_indirectos_va_al_centavo_vea_o_no_la_bolsa_de_la_obra(client, c):
    pedido, _ = _pedido(c, *TRES_ARTICULOS)
    c.recibir(pedido)
    control = get_user_model().objects.get(username="control")

    de_direccion = _reporte_de_costo(client, c.d, c.arboleda)
    de_control = _reporte_de_costo(client, control, c.arboleda)

    # La renta, la vigilancia y los tres renglones; antes de la spec #94, $3,215.04.
    assert _real(de_direccion, "data-renglon-de-indirectos") == "$3,215.05"
    assert _real(de_control, "data-renglon-de-indirectos") == "$3,215.05"
    assert elementos(de_control, "[data-renglon-de-la-bolsa]") == []
    assert elementos(de_direccion, "[data-renglon-de-la-bolsa]")  # control: dirección sí la ve
