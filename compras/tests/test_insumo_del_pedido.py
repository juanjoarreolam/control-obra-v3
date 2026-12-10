"""El insumo del pedido (spec #667, ADR 0027): los renglones de un pedido o de una propuesta que
comparten insumo, unidad, precio y tasa de IVA, leídos juntos.

Caso base: en Arboleda, R-1 (la más antigua) se capturó con el E2 primero: cemento 6 bultos en
Muros E2 y 4 en Muros E1. R-2 pide cemento 5 bultos en Muros E3 y arena 0.8 m3 en Muros E1.
Cemex cotiza el cemento a 195 el bulto y la arena a 380 el m3.
"""

from dataclasses import replace
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.insumo_del_pedido import (
    CARGADO_PARA_CONTAR,
    InsumoDelPedido,
    insumos_del_pedido,
    insumos_para_contar,
)
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    VERSIONES_CON_EL_1_DESPUES_DEL_2,
    arboleda,
    cemento_en_dos_lotes,
    cemento_en_tres_lotes,
    con_el_cemento_de_e3_en_kilos,
    requisitar,
)
from obras.tests.utiles import crear_administrador
from presupuesto.tests.utiles import publicar_sintetico, sin_el_edificio_1

pytestmark = pytest.mark.django_db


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
def caso_base(g, cemex):
    cemento_en_tres_lotes(g, cemex)


def _donde(g, renglon) -> str:
    """«R-1 Muros E1»: el folio de la requisición y la partida del renglón; «B-1» en la bolsa."""
    origen = renglon.origen
    if not hasattr(origen, "requisicion"):
        return origen.folio
    nombres = {}
    for edificio in (1, 2, 3):
        nombres[g.muros(edificio).pk] = f"Muros E{edificio}"
        nombres[g.cimentacion(edificio).pk] = f"Cimentación E{edificio}"
    return f"{origen.requisicion.folio} {nombres[origen.partida_id]}"


def _leidos(g, insumos):
    return [
        (
            insumo.descripcion,
            insumo.cantidad,
            insumo.unidad,
            insumo.precio,
            insumo.tasa_de_iva,
            [_donde(g, r) for r in insumo.renglones],
        )
        for insumo in insumos
    ]


def _pedido(g, cemex, robledo, renglones):
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        renglones,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    ).renglones.all()


def _con_el_cemento_de_e2_al_8(g, propuesta) -> list:
    """`propuesta` con el cemento de Muros E2 al 8 % de IVA: solo la tasa lo separa del cemento
    de los otros lotes, así que el cemento son dos insumos del pedido."""
    return [
        replace(r, tasa_de_iva=8) if r.fila.partida_id == g.muros(2).pk else r for r in propuesta
    ]


@pytest.mark.parametrize("de", ["propuesta", "pedido"])
def test_el_cemento_de_tres_lotes_es_un_insumo_de_15_bultos_y_la_arena_otro(
    g, cemex, robledo, caso_base, de
):
    propuesta = pedidos.propuesta(g.obra, cemex)
    renglones = propuesta if de == "propuesta" else _pedido(g, cemex, robledo, propuesta)

    assert _leidos(g, insumos_del_pedido(renglones)) == [
        ("Arena", D("0.8"), "m3", D("380"), 16, ["R-2 Muros E1"]),
        (
            "Cemento gris",
            D("15"),
            "bulto",
            D("195"),
            16,
            ["R-1 Muros E1", "R-1 Muros E2", "R-2 Muros E3"],
        ),
    ]


def test_un_pedido_con_el_cemento_de_e2_al_8_da_dos_insumos_de_cemento(
    g, cemex, robledo, caso_base
):
    propuesta = _con_el_cemento_de_e2_al_8(g, pedidos.propuesta(g.obra, cemex))

    leidos = _leidos(g, insumos_del_pedido(_pedido(g, cemex, robledo, propuesta)))

    assert [fila for fila in leidos if fila[0] == "Cemento gris"] == [
        ("Cemento gris", D("9"), "bulto", D("195"), 16, ["R-1 Muros E1", "R-2 Muros E3"]),
        ("Cemento gris", D("6"), "bulto", D("195"), 8, ["R-1 Muros E2"]),
    ]


def test_un_pedido_con_dos_precios_para_el_cemento_da_dos_insumos(g, cemex, robledo, caso_base):
    propuesta = [
        replace(r, precio=D("190")) if r.fila.partida_id == g.muros(3).pk else r
        for r in pedidos.propuesta(g.obra, cemex)
    ]

    leidos = _leidos(g, insumos_del_pedido(_pedido(g, cemex, robledo, propuesta)))

    assert [fila for fila in leidos if fila[0] == "Cemento gris"] == [
        ("Cemento gris", D("10"), "bulto", D("195"), 16, ["R-1 Muros E1", "R-1 Muros E2"]),
        ("Cemento gris", D("5"), "bulto", D("190"), 16, ["R-2 Muros E3"]),
    ]


def test_un_pedido_con_el_cemento_de_e3_en_kilos_al_mismo_precio_da_dos_insumos(
    g, cemex, robledo, caso_base
):
    propuesta = con_el_cemento_de_e3_en_kilos(g, pedidos.propuesta(g.obra, cemex))

    leidos = _leidos(g, insumos_del_pedido(_pedido(g, cemex, robledo, propuesta)))

    assert [fila for fila in leidos if fila[0] == "Cemento gris"] == [
        ("Cemento gris", D("10"), "bulto", D("195"), 16, ["R-1 Muros E1", "R-1 Muros E2"]),
        ("Cemento gris", D("250"), "kilo", D("195"), 16, ["R-2 Muros E3"]),
    ]


@pytest.mark.parametrize("de", ["propuesta", "pedido"])
def test_los_guantes_de_la_bolsa_son_su_propio_insumo_al_final(g, cemex, robledo, caso_base, de):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    propuesta = pedidos.propuesta(g.obra, cemex)
    renglones = propuesta if de == "propuesta" else _pedido(g, cemex, robledo, propuesta)

    leidos = _leidos(g, insumos_del_pedido(renglones))

    assert [fila[0] for fila in leidos] == ["Arena", "Cemento gris", "Guantes de carnaza"]
    assert leidos[2] == ("Guantes de carnaza", D("2"), "par", D("40"), 16, [guantes.folio])


def test_dos_articulos_de_la_bolsa_van_por_folio_cada_uno_aparte(g, cemex, caso_base):
    casco = bolsa.pedir(g.residente, g.obra, "Casco blanco", "pieza", D("3"))
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    otros_guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("4"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(otros_guantes, D("40")), Precio(guantes, D("40")), Precio(casco, D("90"))],
    )

    # Los renglones llegan al revés del folio: el orden lo pone `insumos_del_pedido`.
    al_reves = list(reversed(pedidos.propuesta(g.obra, cemex)))
    leidos = _leidos(g, insumos_del_pedido(al_reves))

    assert [(fila[0], fila[1], fila[5]) for fila in leidos[2:]] == [
        ("Casco blanco", D("3"), [casco.folio]),
        ("Guantes de carnaza", D("2"), [guantes.folio]),
        ("Guantes de carnaza", D("4"), [otros_guantes.folio]),
    ]


def test_la_requisicion_mas_antigua_va_primero_aunque_su_lote_vaya_despues(g, cemex):
    requisitar(g, (g.muros(2), "MAT-CEM", "6"))
    requisitar(g, (g.muros(1), "MAT-CEM", "4"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])

    [cemento] = insumos_del_pedido(pedidos.propuesta(g.obra, cemex))

    assert [_donde(g, r) for r in cemento.renglones] == ["R-1 Muros E2", "R-2 Muros E1"]


def test_en_una_requisicion_va_el_lote_y_luego_el_concepto(g, cemex):
    requisitar(
        g,
        (g.muros(2), "MAT-CEM", "2"),
        (g.muros(1), "MAT-CEM", "3"),
        (g.cimentacion(2), "MAT-CEM", "5"),
        (g.cimentacion(1), "MAT-CEM", "7"),
    )
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])

    [cemento] = insumos_del_pedido(pedidos.propuesta(g.obra, cemex))

    assert [_donde(g, r) for r in cemento.renglones] == [
        "R-1 Cimentación E1",
        "R-1 Muros E1",
        "R-1 Cimentación E2",
        "R-1 Muros E2",
    ]


def test_sin_renglones_no_hay_insumos():
    assert insumos_del_pedido([]) == []


def _sin_orden_del_reparto(g, insumos):
    return [(*fila[:5], sorted(fila[5])) for fila in _leidos(g, insumos)]


def test_para_contar_da_los_mismos_insumos_en_el_mismo_orden_sin_leer_el_arbol(
    g, cemex, robledo, caso_base, django_assert_num_queries
):
    """Con el cemento de E3 en kilos, unos guantes y un casco de la bolsa: los mismos insumos del
    pedido, en el mismo orden de la lista, sin consultas si los renglones traen lo suyo cargado.
    Los renglones llegan fuera de ese orden: la bolsa primero y al revés del folio, y la arena al
    final."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco blanco", "pieza", D("3"))
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(guantes, D("40")), Precio(casco, D("90"))]
    )
    propuesta = con_el_cemento_de_e3_en_kilos(g, pedidos.propuesta(g.obra, cemex))
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        propuesta,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    renglones = list(pedido.renglones.select_related(*CARGADO_PARA_CONTAR))
    de_la_bolsa = sorted(
        (r for r in renglones if r.articulo_id), key=lambda r: r.origen.numero, reverse=True
    )
    llegan = [
        *de_la_bolsa,
        *(r for r in renglones if r.descripcion == "Cemento gris"),
        *(r for r in renglones if r.descripcion == "Arena"),
    ]
    assert len(llegan) == len(renglones) == 6

    with django_assert_num_queries(0):
        para_contar = insumos_para_contar(llegan)

    assert _sin_orden_del_reparto(g, para_contar) == _sin_orden_del_reparto(
        g, insumos_del_pedido(pedido.renglones.all())
    )
    assert [i.descripcion for i in para_contar] == [
        "Arena",
        "Cemento gris",
        "Cemento gris",
        "Guantes de carnaza",
        "Casco blanco",
    ]
    assert [i.unidad for i in para_contar] == ["m3", "bulto", "kilo", "par", "pieza"]
    # No los cuenta: lotes y partidas quedan sin contar, no en cero.
    assert {(i.cuantos_lotes, i.cuantas_partidas) for i in para_contar} == {(None, None)}


# La clave del insumo del pedido no depende del orden del árbol (spec #842): sale de un dato fijo
# de sus renglones. Caso base (`cemento_en_dos_lotes`): R-1 pide cemento 4 bultos en Muros E1 y 6
# en Muros E2, y arena 0.8 m3; el pedido a Cemex lleva todo, y el cemento es un insumo de 10
# bultos. «La versión» quita la Entrega de Edificio 1; «la que reordena» pone el 2 antes que el 1
# (`VERSIONES_CON_EL_1_DESPUES_DEL_2`).


def _pedido_del_caso_base(g, cemex, robledo, *, e2_primero=False):
    """El pedido a Cemex de todo lo del caso base."""
    cemento_en_dos_lotes(g, cemex, e2_primero=e2_primero)
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _del_cemento(pedido) -> list:
    """Los insumos del pedido del cemento, releídos del pedido."""
    return [
        i for i in insumos_del_pedido(pedido.renglones.all()) if i.descripcion == "Cemento gris"
    ]


def _edificios(insumo, partidas: dict[int, int]) -> list[int]:
    """El edificio de cada renglón del insumo, en el orden del reparto (`partidas`: {pk de la
    partida: su edificio}, leídas antes de publicar)."""
    return [partidas[r.origen.partida_id] for r in insumo.renglones]


def _edificio_de_cada_muro(g) -> dict[int, int]:
    """{pk de la partida «Muros» de los Edificios 1 y 2: su edificio}."""
    return {g.muros(edificio).pk: edificio for edificio in (1, 2)}


@pytest.mark.parametrize("e2_primero", [False, True], ids=["e1-creado-antes", "e2-creado-antes"])
@pytest.mark.parametrize("version", VERSIONES_CON_EL_1_DESPUES_DEL_2)
def test_la_clave_del_cemento_no_cambia_al_publicar_una_version(
    g, cemex, robledo, version, e2_primero
):
    pedido = _pedido_del_caso_base(g, cemex, robledo, e2_primero=e2_primero)
    muros = _edificio_de_cada_muro(g)
    [antes] = _del_cemento(pedido)
    assert _edificios(antes, muros) == [1, 2]
    # La premisa de cada variante: el renglón de requisición de E1 (el primero del reparto) se
    # capturó antes que el de E2, o después.
    primero, segundo = (origen.pk for origen in antes.origenes)
    assert (segundo < primero) == e2_primero

    publicar_sintetico(g.obra, VERSIONES_CON_EL_1_DESPUES_DEL_2[version]())

    [despues] = _del_cemento(pedido)
    # El orden del reparto sí cambia; la clave, no.
    assert _edificios(despues, muros) == [2, 1]
    assert despues.clave == antes.clave
    assert despues.clave.startswith("r")


@pytest.mark.parametrize("e2_primero", [False, True], ids=["e1-creado-antes", "e2-creado-antes"])
def test_la_clave_es_la_del_renglon_de_requisicion_de_menor_pk(g, cemex, robledo, e2_primero):
    """«r<pk>» con el pk del renglón de requisición de menor pk entre los suyos, se haya capturado
    antes el de E1 o el de E2. La revolvedora, que Cemex no cotiza, va capturada entre el cemento
    y la arena: así los pk de los renglones del pedido, que van seguidos, no pueden coincidir
    todos con los de sus renglones de requisición, y la clave no puede salir del renglón de
    pedido sin que se note."""
    cemento = [(g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-CEM", "6")]
    if e2_primero:
        cemento.reverse()
    requisicion = requisitar(
        g, *cemento, (g.muros(1), "EQ-REV", "2"), (g.muros(1), "MAT-ARE", "0.8")
    )
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("380"))],
    )
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    primero_del_cemento, _, _, arena = requisicion.renglones.order_by("pk")
    assert any(r.pk != r.renglon_de_requisicion_id for r in pedido.renglones.all())

    claves = {i.descripcion: i.clave for i in insumos_del_pedido(pedido.renglones.all())}

    assert claves == {
        "Cemento gris": f"r{primero_del_cemento.pk}",
        "Arena": f"r{arena.pk}",
    }


def test_dos_insumos_de_cemento_conservan_claves_distintas(g, cemex, robledo):
    """El cemento de E2 al 8 % de IVA: dos insumos de cemento, cada uno con su clave."""
    cemento_en_dos_lotes(g, cemex)
    propuesta = _con_el_cemento_de_e2_al_8(g, pedidos.propuesta(g.obra, cemex))
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, propuesta)
    antes = [i.clave for i in _del_cemento(pedido)]
    assert len(set(antes)) == 2

    publicar_sintetico(g.obra, sin_el_edificio_1())

    despues = [i.clave for i in _del_cemento(pedido)]
    assert len(set(despues)) == 2
    assert sorted(despues) == sorted(antes)


def test_un_articulo_de_la_bolsa_conserva_su_clave(g, cemex, robledo):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("85"))])
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    [antes] = [i for i in insumos_del_pedido(pedido.renglones.all()) if i.es_de_la_bolsa]
    assert antes.clave == f"a{guantes.pk}"

    publicar_sintetico(g.obra, sin_el_edificio_1())

    [despues] = [i for i in insumos_del_pedido(pedido.renglones.all()) if i.es_de_la_bolsa]
    assert despues.clave == f"a{guantes.pk}"


@pytest.mark.parametrize("orden", ["pk", "-pk"], ids=["como-se-capturaron", "al-reves"])
@pytest.mark.parametrize("version", VERSIONES_CON_EL_1_DESPUES_DEL_2)
def test_para_contar_da_al_cemento_la_misma_clave(g, cemex, robledo, version, orden):
    """Sin leer el árbol, el cemento tiene la misma clave, lleguen sus renglones como lleguen."""
    pedido = _pedido_del_caso_base(g, cemex, robledo)
    publicar_sintetico(g.obra, VERSIONES_CON_EL_1_DESPUES_DEL_2[version]())
    llegan = pedido.renglones.select_related(*CARGADO_PARA_CONTAR).order_by(orden)

    contados = [i.clave for i in insumos_para_contar(llegan) if i.descripcion == "Cemento gris"]

    assert contados == [i.clave for i in _del_cemento(pedido)]


# El excedente del pedido del insumo (spec #78): lo leen el detalle del pedido y la sección de
# autorización, con la misma regla.


def _con_excedente(*partes: tuple[str, str]) -> InsumoDelPedido:
    """Un insumo del pedido con un renglón por (su parte del excedente, su motivo), en ese orden."""
    return InsumoDelPedido(
        tuple(SimpleNamespace(excedente=D(e), motivo_del_excedente=m) for e, m in partes)
    )


def test_el_excedente_del_insumo_suma_el_de_sus_renglones_con_el_motivo_del_primero_que_lo_lleva():
    """El primer renglón no lleva excedente: su motivo no cuenta. Ni el del último."""
    insumo = _con_excedente(("0", "Viejo"), ("0.75", "Por tonelada"), ("0.25", "Por tarima"))

    assert (insumo.excedente, insumo.motivo_del_excedente) == (D("1.00"), "Por tonelada")


def test_un_insumo_sin_excedente_no_lleva_motivo():
    insumo = _con_excedente(("0", ""), ("0", ""))

    assert (insumo.excedente, insumo.motivo_del_excedente) == (D("0"), "")
