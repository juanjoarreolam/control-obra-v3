"""«Pedidos de la obra» en páginas (ticket #770, spec #765): los por autorizar primero, luego del
más nuevo al más viejo; «Más recientes» y «Más antiguos» al pie; el encabezado dice cuántos tiene
la obra; la pantalla lee solo los pedidos de su página, y sus renglones solo para quien ve costos.

El caso base: la obra Arboleda con pedidos a Cemex de cemento o de arena, con totales distintos:
10 bultos de cemento, $2,262.00 con IVA; 5 bultos, $1,131.00; 0.8 m3 de arena, $352.64. Los casos
van con el corte bajado a 3 (`corte`), salvo el que vigila el corte de la app.
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from compras import cotizaciones, empresas, pedidos, proveedores, views_pedidos
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda, requisitar
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CEMENTO_10 = ("MAT-CEM", "10")  # $2,262.00 con IVA
CEMENTO_5 = ("MAT-CEM", "5")  # $1,131.00
ARENA = ("MAT-ARE", "0.8")  # $352.64
TOTALES = {CEMENTO_10: "$2,262.00", CEMENTO_5: "$1,131.00", ARENA: "$352.64"}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def corte(monkeypatch):
    monkeypatch.setattr(views_pedidos, "PEDIDOS_POR_PAGINA", 3)


def _pedir(g, cemex, robledo, que, dia, *, por_autorizar=False):
    """Un pedido a Cemex de `que` (clave y cantidad), creado el `dia` de noviembre; sobre el
    umbral de la obra si `por_autorizar`."""
    clave, cantidad = que
    requisitar(g, (g.muros(1), clave, cantidad))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("380"))],
    )
    g.obra.umbral_de_autorizacion = D("100") if por_autorizar else D("1000000")
    g.obra.save()
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    assert (pedido.estado == EstadoDePedido.POR_AUTORIZAR) == por_autorizar
    creado_en = timezone.make_aware(datetime.datetime(2026, 11, dia, 23, 50))
    Pedido.objects.filter(pk=pedido.pk).update(creado_en=creado_en)
    pedido.refresh_from_db()
    return pedido


def _cuatro(g, cemex, robledo):
    """Cuatro pedidos, creados en otro orden que su fecha; del más viejo al más nuevo."""
    p3 = _pedir(g, cemex, robledo, ARENA, 3)
    p1 = _pedir(g, cemex, robledo, CEMENTO_10, 1)
    p4 = _pedir(g, cemex, robledo, CEMENTO_10, 4)
    p2 = _pedir(g, cemex, robledo, CEMENTO_5, 2)
    return [p1, p2, p3, p4]


def _cinco(g, cemex, robledo):
    """Cinco pedidos, el 2.º y el 3.º más viejos por autorizar, creados en otro orden que su
    fecha; del más viejo al más nuevo."""
    p3 = _pedir(g, cemex, robledo, ARENA, 3, por_autorizar=True)
    p5 = _pedir(g, cemex, robledo, CEMENTO_5, 5)
    p1 = _pedir(g, cemex, robledo, CEMENTO_10, 1)
    p4 = _pedir(g, cemex, robledo, CEMENTO_10, 4)
    p2 = _pedir(g, cemex, robledo, CEMENTO_5, 2, por_autorizar=True)
    return [p1, p2, p3, p4, p5]


def _pagina(client, quien, obra, pagina=None):
    client.force_login(quien)
    url = reverse("compras:pedidos", args=[obra.pk])
    respuesta = client.get(url if pagina is None else f"{url}?pagina={pagina}")
    assert respuesta.status_code == 200
    return respuesta.text


def _pks(pantalla):
    """Los pedidos de la lista, en su orden."""
    renglones = elementos(
        elemento(pantalla, "[data-pedidos-de-la-obra]"), "[data-pedido-en-la-lista]"
    )
    return [int(re.search(r'data-pedido-en-la-lista="(\d+)"', r).group(1)) for r in renglones]


def _cuenta(pantalla):
    return texto(elemento(pantalla, "[data-cuenta-de-pedidos]"))


def _pie(pantalla):
    """El texto del pie de páginas; vacío si no lo hay."""
    pies = elementos(pantalla, "[data-paginas]")
    return texto(pies[0]) if pies else ""


# Páginas, ligas al pie y encabezado.


def test_con_3_pedidos_una_sola_pagina_sin_ligas_y_el_encabezado_dice_3(
    client, g, cemex, robledo, corte
):
    p3 = _pedir(g, cemex, robledo, ARENA, 3)
    p1 = _pedir(g, cemex, robledo, CEMENTO_10, 1)
    p2 = _pedir(g, cemex, robledo, CEMENTO_5, 2)

    pantalla = _pagina(client, g.compras, g.obra)

    assert _pks(pantalla) == [p3.pk, p2.pk, p1.pk]
    assert _cuenta(pantalla) == "3"
    assert "Más antiguos" not in pantalla
    assert "Más recientes" not in pantalla
    assert _pie(pantalla) == ""


def test_con_4_pedidos_la_pagina_1_trae_los_3_mas_recientes_y_la_2_el_mas_viejo(
    client, g, cemex, robledo, corte
):
    p1, p2, p3, p4 = _cuatro(g, cemex, robledo)

    primera = _pagina(client, g.compras, g.obra)
    segunda = _pagina(client, g.compras, g.obra, 2)

    assert _pks(primera) == [p4.pk, p3.pk, p2.pk]
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert 'href="?pagina=2"' in elemento(primera, "[data-paginas]")
    assert _pks(segunda) == [p1.pk]
    assert _pie(segunda) == "Más recientes Página 2 de 2"
    assert 'href="?pagina=1"' in elemento(segunda, "[data-paginas]")
    assert _cuenta(primera) == _cuenta(segunda) == "4"


def test_los_por_autorizar_van_primero_del_mas_nuevo_al_mas_viejo(client, g, cemex, robledo, corte):
    p1, p2, p3, p4, p5 = _cinco(g, cemex, robledo)

    primera = _pagina(client, g.compras, g.obra)
    segunda = _pagina(client, g.compras, g.obra, 2)

    assert _pks(primera) == [p3.pk, p2.pk, p5.pk]
    assert _pks(segunda) == [p4.pk, p1.pk]
    assert "Página 2 de 2" in _pie(segunda)
    assert _cuenta(primera) == _cuenta(segunda) == "5"


def test_los_pedidos_del_mismo_instante_van_del_ultimo_creado_al_primero_en_todas_las_paginas(
    client, g, cemex, robledo, corte
):
    """Con la misma fecha de creación desempata el último creado. Sin desempate la base los da en
    el orden que quiera, y de una página a otra un pedido podría repetirse o faltar."""
    los_cinco = [
        _pedir(g, cemex, robledo, que, 5)
        for que in (ARENA, CEMENTO_10, CEMENTO_5, ARENA, CEMENTO_10)
    ]
    assert len({p.creado_en for p in los_cinco}) == 1
    a, b, c, d, e = los_cinco

    primera = _pagina(client, g.compras, g.obra)
    segunda = _pagina(client, g.compras, g.obra, 2)

    assert _pks(primera) == [e.pk, d.pk, c.pk]
    assert _pks(segunda) == [b.pk, a.pk]


def test_un_cancelado_sin_pagos_el_mas_viejo_sale_al_final_y_su_liga_abre_el_pedido(
    client, g, cemex, robledo, corte
):
    p1, _, _, p4, _ = _cinco(g, cemex, robledo)
    pedidos.cancelar(g.compras, p1, "No surte")
    p1.refresh_from_db()
    assert p1.estado == EstadoDePedido.CANCELADO

    segunda = _pagina(client, g.compras, g.obra, 2)

    assert _pks(segunda) == [p4.pk, p1.pk]
    renglon = elemento(segunda, f"[data-pedido-en-la-lista={p1.pk}]")
    liga = re.search(r'href="([^"]+)"', renglon).group(1)
    assert liga == reverse("compras:pedido", args=[p1.pk])
    assert p1.folio in texto(renglon)
    abierto = client.get(liga)
    assert abierto.status_code == 200
    assert texto(elemento(abierto.text, "[data-folio-del-pedido]")) == p1.folio


def test_una_pagina_que_no_existe_lleva_a_la_ultima(client, g, cemex, robledo, corte):
    p1, _, _, p4, _ = _cinco(g, cemex, robledo)

    novena = _pagina(client, g.compras, g.obra, 9)

    assert _pks(novena) == [p4.pk, p1.pk]
    assert "Página 2 de 2" in _pie(novena)


def test_con_el_corte_de_la_app_101_pedidos_van_en_dos_paginas_de_100_y_1(
    client, g, cemex, robledo
):
    assert views_pedidos.PEDIDOS_POR_PAGINA == 100
    molde = _pedir(g, cemex, robledo, ARENA, 1)
    # Cien más, sin renglones, creados en otro orden que su fecha (7 y 101 son primos entre sí).
    Pedido.objects.bulk_create(
        Pedido(
            obra=g.obra,
            proveedor=cemex,
            empresa=robledo,
            numero=100 + i,
            estado=EstadoDePedido.EMITIDO,
            emitido_en=timezone.now(),
            creado_por=g.compras,
        )
        for i in range(100)
    )
    inicio = timezone.make_aware(datetime.datetime(2026, 1, 1, 12))
    todos = list(Pedido.objects.filter(obra=g.obra).order_by("pk"))
    for i, pedido in enumerate(todos):
        pedido.creado_en = inicio + datetime.timedelta(days=(7 * i) % 101)
    Pedido.objects.bulk_update(todos, ["creado_en"])
    del_mas_nuevo = [p.pk for p in sorted(todos, key=lambda p: p.creado_en, reverse=True)]
    assert molde.pk == todos[0].pk  # el de renglones es el más viejo: (7 × 0) % 101 = 0

    primera = _pagina(client, g.compras, g.obra)
    segunda = _pagina(client, g.compras, g.obra, 2)

    assert _pks(primera) == del_mas_nuevo[:100]
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert _pks(segunda) == [molde.pk]
    assert texto(elemento(segunda, "[data-total-con-iva]")) == "$352.64"
    assert _pie(segunda) == "Más recientes Página 2 de 2"
    assert _cuenta(primera) == _cuenta(segunda) == "101"


# Lo que lee.


def _lecturas(client, quien, obra, pagina=None):
    """(la pantalla, las consultas que hizo) de la página `pagina` de «Pedidos»."""
    client.force_login(quien)
    with CaptureQueriesContext(connection) as capturadas:
        pantalla = _pagina(client, quien, obra, pagina)
    return pantalla, [q["sql"] for q in capturadas.captured_queries]


_DE_RENGLONES = re.compile(r'FROM "compras_renglondepedido".*"pedido_id" IN \(([^)]*)\)')


def _renglones_leidos(consultas):
    """Los pedidos de los que se leyeron renglones."""
    return {
        int(pk)
        for sql in consultas
        for leidos in _DE_RENGLONES.findall(sql)
        for pk in leidos.split(",")
    }


def test_compras_lee_los_renglones_solo_de_los_pedidos_de_la_pagina(
    client, g, cemex, robledo, corte
):
    p1, p2, p3, p4 = _cuatro(g, cemex, robledo)

    _, de_la_primera = _lecturas(client, g.compras, g.obra)
    segunda, de_la_segunda = _lecturas(client, g.compras, g.obra, 2)

    assert _renglones_leidos(de_la_primera) == {p2.pk, p3.pk, p4.pk}
    assert _renglones_leidos(de_la_segunda) == {p1.pk}
    # Los pedidos mismos, también solo los de la página: fuera de la cuenta, todo lleva su corte.
    for consultas in (de_la_primera, de_la_segunda):
        de_pedidos = [sql for sql in consultas if sql.startswith('SELECT "compras_pedido"."id"')]
        assert de_pedidos and all("LIMIT" in sql for sql in de_pedidos)
    # Control: los importes salen de esos renglones.
    assert texto(elemento(segunda, "[data-total-con-iva]")) == "$2,262.00"


def test_la_pagina_1_lee_lo_mismo_con_4_pedidos_que_con_5(client, g, cemex, robledo, corte):
    _cuatro(g, cemex, robledo)
    _, con_4 = _lecturas(client, g.compras, g.obra)
    _pedir(g, cemex, robledo, ARENA, 6)

    pantalla, con_5 = _lecturas(client, g.compras, g.obra)

    assert len(_pks(pantalla)) == 3  # control: la página 1 sigue llena
    assert _cuenta(pantalla) == "5"
    assert len(con_5) == len(con_4)


def test_el_almacenista_ve_las_mismas_paginas_sin_importes_y_no_se_leen_renglones(
    client, g, cemex, robledo, almacenista, corte
):
    p1, p2, p3, p4 = _cuatro(g, cemex, robledo)
    # Control: compras ve en cada renglón su total con IVA.
    de_compras = _pagina(client, g.compras, g.obra)
    totales = {
        pk: texto(
            elemento(
                elemento(de_compras, f"[data-pedido-en-la-lista={pk}]"), "[data-total-con-iva]"
            )
        )
        for pk in _pks(de_compras)
    }
    assert totales == {p4.pk: "$2,262.00", p3.pk: "$352.64", p2.pk: "$1,131.00"}

    for pagina, esperados in ((None, [p4.pk, p3.pk, p2.pk]), (2, [p1.pk])):
        pantalla, consultas = _lecturas(client, almacenista, g.obra, pagina)

        assert _pks(pantalla) == esperados
        assert _cuenta(pantalla) == "4"
        assert not any(muestra_monto(pantalla, D(m)) for m in ("2262.00", "1131.00", "352.64"))
        assert not elementos(pantalla, "[data-total-con-iva]")
        assert not [sql for sql in consultas if '"compras_renglondepedido"' in sql]
