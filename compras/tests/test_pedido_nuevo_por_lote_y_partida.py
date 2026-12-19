"""El pedido nuevo por lote y partida (spec #745, ticket #746): el detalle de cada insumo lleva,
como la requisición, la tabla de lotes («Lote | Cantidad | Por pedir», con «Todos los lotes») y
debajo la tabla de partidas («Partida | Cantidad»), agrupada por lote con su banda. El pedido no
separa por requisición: cada partida de control en un lote es un solo renglón con un solo campo, y
lo escrito ahí se reparte entre sus requisiciones, primero la más antigua.

El caso base es `cemento_en_dos_requisiciones`: R-1, la más antigua, pide cemento 4 bultos en
Muros E1 y 6 en Muros E2, y arena 0.8 m3 en Muros E1; R-2 pide cemento 2 en Cimentación E1, 1 en
Muros E1, 2 en Muros E2 y 3 en Muros E3. Cemex cotiza el cemento a $195 el bulto, la arena a $380
el m3 y los guantes de carnaza de la bolsa (2 par, B-1) a $85. Las pantallas se prueban con el
cliente de Django, como las ve quien no corre JavaScript: todos los lotes a la vista.

Cada campo se nombra por su lugar (spec #765, ticket #767): lo escrito con la pantalla abierta cae
en su lugar aunque otro pedido tome o devuelva alguno de sus renglones, y se juzga en su campo
contra lo por pedir de hoy; un lugar que ya no está se nombra arriba, y un envío con los nombres de
antes, por renglón, caduca."""

import dataclasses
import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import cotizaciones, forms_pedidos, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import ArticuloDeLaBolsa, EstadoDePedido, Pedido, RenglonDeRequisicion
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests import test_requisicion_enviada_por_insumo as requisicion_por_insumo
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    _partida,
    arboleda,
    cantidad_en_el_pedido_nuevo,
    cemento_en_dos_requisiciones,
    clave_en_el_pedido_nuevo,
    requisitar,
)
from presupuesto.tests.utiles import (
    cimentacion_fuera_de_los_lotes,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    partida_de_opus,
    publicar_sintetico,
)
from tests.elementos import columnas, elemento, elementos, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

# La empresa, la dirección del pedido nuevo y lo que dice un campo, de
# `test_pedido_nuevo_por_insumo`.
robledo = nuevo.robledo
_url, _envio, _valor = nuevo._url, nuevo._envio, nuevo._valor


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def caso(g, cemex, robledo):
    cemento_en_dos_requisiciones(g, cemex)
    return g


def _seccion(html: str, nombre: str) -> str:
    """El detalle del insumo que se llama `nombre`."""
    [seccion] = [s for s in elementos(html, "[data-de-insumo]") if nombre in texto(s)]
    return seccion


def _lotes(html: str, nombre: str) -> list[tuple[str, str, str]]:
    """(lote, cantidad, por pedir) de cada renglón de la tabla de lotes del insumo, como se leen."""
    return [
        (
            texto(elemento(lote, "[data-nombre]")),
            texto(elemento(lote, "[data-cantidad]")),
            texto(elemento(lote, "[data-por-pedir]")),
        )
        for lote in elementos(elemento(_seccion(html, nombre), "[data-lotes]"), "[data-lote]")
    ]


def _cemento(g, folio: int, partida) -> RenglonDeRequisicion:
    """El renglón del cemento de la requisición R-`folio` en `partida`."""
    return RenglonDeRequisicion.objects.get(
        requisicion__numero=folio, partida=partida, insumo=g.insumo("MAT-CEM")
    )


def _campo(g, partida) -> str:
    """El nombre del campo del cemento en `partida`, por su lugar."""
    return cantidad_en_el_pedido_nuevo(g.insumo("MAT-CEM"), partida)


def _a_donde_lleva_cada_lote(detalle: str) -> list[tuple[str, list[str]]]:
    """Sin JavaScript, cada renglón de la tabla de lotes del detalle de un insumo es una liga a la
    tabla de partidas: (su nombre, las bandas que hay a donde lleva). También la usa el pedido
    creado (`test_pedido_por_lote_y_partida`)."""
    lleva = []
    for lote in elementos(elemento(detalle, "[data-lotes]"), "[data-lote]"):
        destino = re.search(r'href="#([^"]+)"', lote).group(1)
        bandas = elementos(elemento(detalle, f"#{destino}"), "[data-banda]")
        lleva.append((texto(elemento(lote, "[data-nombre]")), [texto(b) for b in bandas]))
    return lleva


def _partidas(html: str, nombre: str) -> list[tuple[str, list[tuple[str, str, str]]]]:
    """La tabla de partidas del insumo, banda por banda: el texto de la banda y sus renglones,
    cada uno con (su partida, lo que dice su campo, su «Por pedir»)."""
    tabla = elemento(_seccion(html, nombre), "[data-partidas]")
    return [
        (
            texto(elemento(grupo, "[data-banda]")),
            [
                (
                    texto(elemento(r, "[data-su-partida]")),
                    _valor(r),
                    texto(elemento(r, "[data-por-pedir]")),
                )
                for r in elementos(grupo, "[data-campo-del-pedido]")
            ],
        )
        for grupo in elementos(tabla, "[data-grupo]")
    ]


# La tabla de lotes.


def test_la_tabla_de_lotes_dice_todos_los_lotes_y_cada_lote_en_el_orden_del_arbol(
    client, caso, cemex
):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "18 bulto", "18 bulto"),
        ("Entrega de Edificio 1", "7 bulto", "7 bulto"),
        ("Entrega de Edificio 2", "8 bulto", "8 bulto"),
        ("Entrega de Edificio 3", "3 bulto", "3 bulto"),
    ]


def test_la_tabla_de_lotes_sale_aunque_el_insumo_vaya_a_un_solo_lote(client, caso, cemex):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert _lotes(html, "Arena") == [
        ("Todos los lotes 1", "0.8 m3", "0.8 m3"),
        ("Entrega de Edificio 1", "0.8 m3", "0.8 m3"),
    ]


def _solo_cemento(g, cemex, *renglones):
    """Una requisición enviada con el cemento en cada (partida, cantidad), cotizado por Cemex."""
    requisicion = requisitar(
        g, *((partida, "MAT-CEM", cantidad) for partida, cantidad in renglones)
    )
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return requisicion


def test_en_una_obra_sin_lotes_el_unico_lote_se_llama_como_el_presupuesto(client, robledo):
    g = arboleda(nivel_de_lotificacion=None)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    _solo_cemento(g, cemex, (partida_de_opus(20), "2"), (partida_de_opus(10), "3"))
    client.force_login(g.compras)

    html = client.get(_url(g, cemex)).text

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 1", "5 bulto", "5 bulto"),
        ("Arboleda sintético", "5 bulto", "5 bulto"),  # el nombre del presupuesto
    ]


def test_lo_de_fuera_de_los_lotes_es_un_lote_en_el_lugar_que_le_da_la_requisicion(
    client, g, cemex, robledo
):
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    requisicion = _solo_cemento(g, cemex, (fuera, "3"), (g.muros(1), "2"))
    client.force_login(g.compras)

    html = client.get(_url(g, cemex)).text

    # La requisición pone lo de fuera de los lotes al final de su presupuesto (ADR 0027).
    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 2", "5 bulto", "5 bulto"),
        ("Entrega de Edificio 1", "2 bulto", "2 bulto"),
        ("Fuera de los lotes", "3 bulto", "3 bulto"),
    ]
    enviada = requisicion_por_insumo._pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)
    assert [n for n, _ in requisicion_por_insumo._nombres_y_cantidades(enviada)] == [
        n for n, _, _ in _lotes(html, "Cemento gris")
    ]


def test_los_lotes_van_en_el_orden_del_arbol_aunque_la_requisicion_mas_antigua_pida_el_ultimo(
    client, g, cemex, robledo
):
    # En el orden del reparto, el Edificio 3 de la R-1 iría primero.
    requisitar(g, (g.muros(3), "MAT-CEM", "3"))
    _solo_cemento(g, cemex, (g.muros(1), "2"), (g.cimentacion(2), "1"))
    client.force_login(g.compras)

    html = client.get(_url(g, cemex)).text

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "6 bulto", "6 bulto"),
        ("Entrega de Edificio 1", "2 bulto", "2 bulto"),
        ("Entrega de Edificio 2", "1 bulto", "1 bulto"),
        ("Entrega de Edificio 3", "3 bulto", "3 bulto"),
    ]


def test_el_lote_retirado_va_al_final_de_los_de_su_presupuesto(client, g, cemex, robledo):
    requisitar(g, (g.muros(3), "MAT-CEM", "2"))
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del 3 se retira
    muros_e4 = _partida(g.presupuesto, "Muros", "Entrega de Edificio 4")
    _solo_cemento(g, cemex, (muros_e4, "4"), (g.muros(1), "3"))
    client.force_login(g.compras)

    html = client.get(_url(g, cemex)).text

    # La R-1, la más antigua, pide en el lote retirado: va al final aunque se reparta primero.
    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "9 bulto", "9 bulto"),
        ("Entrega de Edificio 1", "3 bulto", "3 bulto"),
        ("Entrega de Edificio 4", "4 bulto", "4 bulto"),
        ("Entrega de Edificio 3 · retirado", "2 bulto", "2 bulto"),
    ]


def test_sin_javascript_cada_lote_lleva_a_su_banda_y_todos_los_lotes_a_la_tabla_de_partidas(
    client, caso, cemex
):
    client.force_login(caso.compras)

    cemento = _seccion(client.get(_url(caso, cemex)).text, "Cemento gris")

    e1, e2, e3 = "Entrega de Edificio 1 2", "Entrega de Edificio 2 1", "Entrega de Edificio 3 1"
    assert _a_donde_lleva_cada_lote(cemento) == [
        ("Todos los lotes 3", [e1, e2, e3]),
        ("Entrega de Edificio 1", [e1]),
        ("Entrega de Edificio 2", [e2]),
        ("Entrega de Edificio 3", [e3]),
    ]


# La tabla de partidas.


def test_la_tabla_de_partidas_agrupa_por_lote_con_un_campo_por_partida(client, caso, cemex):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert _partidas(html, "Cemento gris") == [
        (
            "Entrega de Edificio 1 2",
            [("Cimentación", "2", "Por pedir 2 bulto"), ("Muros", "5", "Por pedir 5 bulto")],
        ),
        ("Entrega de Edificio 2 1", [("Muros", "8", "Por pedir 8 bulto")]),
        ("Entrega de Edificio 3 1", [("Muros", "3", "Por pedir 3 bulto")]),
    ]


def test_las_dos_tablas_dicen_sus_columnas(client, caso, cemex):
    client.force_login(caso.compras)

    cemento = _seccion(client.get(_url(caso, cemex)).text, "Cemento gris")

    assert columnas(elemento(cemento, "[data-lotes]")) == ["Lote", "Cantidad", "Por pedir"]
    assert columnas(elemento(cemento, "[data-partidas]")) == ["Partida", "Cantidad"]


def test_el_mismo_lugar_en_dos_requisiciones_es_un_renglon_con_el_campo_de_su_lugar(
    client, caso, cemex
):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    [(banda, del_1), *_] = _partidas(html, "Cemento gris")
    assert banda == "Entrega de Edificio 1 2"
    # Control: Cimentación y Muros del Edificio 1 sí son dos renglones.
    assert [partida for partida, _, _ in del_1] == ["Cimentación", "Muros"]
    # El campo de Muros E1 se llama por su lugar (spec #765), no por su primer renglón en el
    # orden del reparto ni por ningún otro de sus renglones.
    detalle = _seccion(html, "Cemento gris")
    assert f'name="{_campo(caso, caso.muros(1))}"' in detalle
    assert f'name="cantidad-r{_cemento(caso, 1, caso.muros(1)).pk}"' not in html
    assert f'name="cantidad-r{_cemento(caso, 2, caso.muros(1)).pk}"' not in html


def test_el_renglon_de_la_partida_no_dice_el_lote_ni_el_folio(client, caso, cemex):
    client.force_login(caso.compras)

    tabla = elemento(
        _seccion(client.get(_url(caso, cemex)).text, "Cemento gris"), "[data-partidas]"
    )

    renglones = [texto(r) for r in elementos(tabla, "[data-campo-del-pedido]")]
    assert len(renglones) == 4
    for renglon in renglones:
        assert "Entrega de Edificio" not in renglon
        assert "R-1" not in renglon and "R-2" not in renglon
    # Control: la banda sí dice el lote.
    assert "Entrega de Edificio 1" in texto(elementos(tabla, "[data-banda]")[0])


def test_el_campo_de_la_partida_se_nombra_con_su_partida_y_su_lote_para_el_lector_de_pantalla(
    client, caso, cemex
):
    """Sin el lote en el renglón, el lector de pantalla lo dice en el nombre del campo."""
    client.force_login(caso.compras)
    html = client.get(_url(caso, cemex)).text

    nombres = [
        re.search(r'aria-label="([^"]*)"', _renglon_del_campo(html, _campo(caso, partida))).group(1)
        for partida in (caso.muros(1), caso.muros(2))
    ]

    assert nombres == [
        "Muros · Entrega de Edificio 1 (bulto)",
        "Muros · Entrega de Edificio 2 (bulto)",
    ]


def test_un_articulo_de_la_bolsa_lleva_solo_la_tabla_de_articulo(client, caso, cemex):
    client.force_login(caso.compras)
    html = client.get(_url(caso, cemex)).text

    guantes = _seccion(html, "Guantes de carnaza")

    tabla = elemento(guantes, "[data-partidas]")
    assert columnas(tabla) == ["Artículo", "Cantidad"]
    [renglon] = elementos(tabla, "[data-campo-del-pedido]")
    assert texto(elemento(renglon, "[data-folio]")) == "B-1"
    assert _valor(renglon) == "2"
    assert "data-lotes" not in guantes
    # Control: el cemento sí lleva su tabla de lotes.
    assert "data-lotes" in _seccion(html, "Cemento gris")


def test_al_regresar_de_un_envio_con_error_la_cantidad_del_lote_suma_sus_campos(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    datos = _envio(client, url, robledo, **{_campo(caso, caso.muros(1)): "3"})
    datos["empresa"] = ""

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert _lotes(respuesta.text, "Cemento gris") == [
        ("Todos los lotes 3", "16 bulto", "18 bulto"),
        ("Entrega de Edificio 1", "5 bulto", "7 bulto"),
        ("Entrega de Edificio 2", "8 bulto", "8 bulto"),
        ("Entrega de Edificio 3", "3 bulto", "3 bulto"),
    ]


# Lo escrito en una partida se reparte entre sus requisiciones, primero la más antigua.


def _nombres(g) -> dict[int, str]:
    """{pk de la partida: cómo se nombra en los casos}."""
    return {
        g.cimentacion(1).pk: "Cimentación E1",
        **{g.muros(n).pk: f"Muros E{n}" for n in (1, 2, 3)},
    }


def _del_cemento(g, renglones) -> dict[tuple[str, str], D]:
    """{(folio de la requisición, partida): cantidad} de cada renglón del cemento."""
    nombre = _nombres(g)
    return {
        (r.renglon_de_requisicion.requisicion.folio, nombre[r.renglon_de_requisicion.partida_id]): (
            r.cantidad
        )
        for r in renglones
        if r.renglon_de_requisicion and r.renglon_de_requisicion.insumo.clave == "MAT-CEM"
    }


def _por_pedir(g) -> dict[tuple[str, str], D]:
    """Lo que queda por pedir del cemento de cada requisición en cada partida."""
    nombre = _nombres(g)
    return {
        (r.requisicion.folio, nombre[r.partida_id]): r.por_pedir
        for r in RenglonDeRequisicion.objects.filter(insumo=g.insumo("MAT-CEM"))
    }


def _crear(client, g, cemex, robledo, **cambios) -> Pedido:
    """Compras abre el pedido nuevo a Cemex, cambia `cambios` y lo crea."""
    client.force_login(g.compras)
    url = _url(g, cemex)
    respuesta = client.post(url, _envio(client, url, robledo, **cambios))
    assert respuesta.status_code == 302, respuesta.text
    return Pedido.objects.get()


@pytest.mark.parametrize(
    ("escrito", "de_la_r1", "de_la_r2"),
    [
        ("4.5", D("4"), D("0.5")),  # al revés serían 3.5 y 1; en proporción, 3.6 y 0.9
        ("3", D("3"), None),
        ("5", D("4"), D("1")),  # sin tocar
    ],
)
def test_lo_escrito_en_una_partida_se_pide_primero_de_la_requisicion_mas_antigua(
    client, caso, cemex, robledo, escrito, de_la_r1, de_la_r2
):
    pedido = _crear(client, caso, cemex, robledo, **{_campo(caso, caso.muros(1)): escrito})

    del_cemento = _del_cemento(caso, pedido.renglones.all())
    assert del_cemento.get(("R-1", "Muros E1")) == de_la_r1
    assert del_cemento.get(("R-2", "Muros E1")) == de_la_r2
    queda = D(1) - (de_la_r2 or D(0))
    assert _por_pedir(caso)[("R-2", "Muros E1")] == queda


def test_sin_tocar_cada_requisicion_de_la_partida_se_pide_completa(client, caso, cemex, robledo):
    pedido = _crear(client, caso, cemex, robledo)

    assert _del_cemento(caso, pedido.renglones.all()) == {
        ("R-1", "Muros E1"): D("4"),
        ("R-1", "Muros E2"): D("6"),
        ("R-2", "Cimentación E1"): D("2"),
        ("R-2", "Muros E1"): D("1"),
        ("R-2", "Muros E2"): D("2"),
        ("R-2", "Muros E3"): D("3"),
    }


@pytest.mark.parametrize("escrito", ["0", ""])
def test_una_partida_en_cero_o_vacia_no_se_pide_de_ninguna_requisicion(
    client, caso, cemex, robledo, escrito
):
    pedido = _crear(client, caso, cemex, robledo, **{_campo(caso, caso.muros(1)): escrito})

    del_cemento = _del_cemento(caso, pedido.renglones.all())
    assert ("R-1", "Muros E1") not in del_cemento and ("R-2", "Muros E1") not in del_cemento
    assert _por_pedir(caso)[("R-1", "Muros E1")] == D("4")
    assert _por_pedir(caso)[("R-2", "Muros E1")] == D("1")
    # Control: lo demás del cemento sí se pide.
    assert sum(del_cemento.values()) == D("13")


# Pedir de más en una partida.


def _renglon_del_campo(html: str, campo: str) -> str:
    """El renglón de la tabla de partidas con el campo `campo`."""
    [renglon] = [r for r in elementos(html, "[data-campo-del-pedido]") if f'name="{campo}"' in r]
    return renglon


@pytest.mark.parametrize(
    ("partida", "escrito", "mensaje"),
    [
        ("muros", "5.01", "Rebasa lo por pedir: 5 bulto."),  # de la R-1 y la R-2
        ("cimentacion", "2.01", "Rebasa lo por pedir: 2 bulto."),  # solo de la R-2
    ],
)
def test_pedir_de_mas_en_una_partida_se_rechaza_en_su_campo(
    client, caso, cemex, robledo, partida, escrito, mensaje
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    campo = _campo(caso, getattr(caso, partida)(1))

    respuesta = client.post(url, _envio(client, url, robledo, **{campo: escrito}))

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    renglon = _renglon_del_campo(respuesta.text, campo)
    assert mensaje in texto(elemento(renglon, "[data-error-del-campo]"))
    assert _valor(renglon) == escrito
    # Control: el error es de ese campo, no de otro.
    assert len(elementos(respuesta.text, "[data-error-del-campo]")) == 1


def test_pedir_justo_lo_por_pedir_de_la_partida_si_crea_el_pedido(client, caso, cemex, robledo):
    pedido = _crear(client, caso, cemex, robledo, **{_campo(caso, caso.muros(1)): "5"})

    del_cemento = _del_cemento(caso, pedido.renglones.all())
    assert (del_cemento[("R-1", "Muros E1")], del_cemento[("R-2", "Muros E1")]) == (D("4"), D("1"))


# El «Total» del insumo, sin JavaScript.


def _total(g) -> str:
    """El nombre del campo del total del cemento."""
    return f"total-{clave_en_el_pedido_nuevo(g.insumo('MAT-CEM'))}"


@pytest.mark.parametrize(
    ("total", "pedido"),
    [
        # Lote por lote serían 7 en el Edificio 1 (Cimentación 2 y Muros 5) y 2 en el 2.
        ("9", {("R-1", "Muros E1"): D("4"), ("R-1", "Muros E2"): D("5")}),
        (
            "11",
            {
                ("R-1", "Muros E1"): D("4"),
                ("R-1", "Muros E2"): D("6"),
                ("R-2", "Cimentación E1"): D("1"),
            },
        ),
    ],
)
def test_el_total_que_difiere_de_las_partidas_se_reparte_primero_en_la_requisicion_mas_antigua(
    client, caso, cemex, robledo, total, pedido
):
    client.force_login(caso.compras)

    creado = _crear(client, caso, cemex, robledo, **{_total(caso): total})

    assert _del_cemento(caso, creado.renglones.all()) == pedido


@pytest.mark.parametrize("total", ["18", ""])
def test_el_total_que_coincide_o_vacio_deja_mandar_a_las_partidas(
    client, caso, cemex, robledo, total
):
    client.force_login(caso.compras)

    creado = _crear(client, caso, cemex, robledo, **{_total(caso): total})

    assert sum(_del_cemento(caso, creado.renglones.all()).values()) == D("18")
    assert set(_por_pedir(caso).values()) == {D("0")}


def test_el_total_que_coincide_con_partidas_fuera_del_orden_del_reparto_deja_mandar_a_las_partidas(
    client, caso, cemex, robledo
):
    # Solo Muros E3 en 3, y el total en 3: si mandara el total, serían 3 de la R-1 en Muros E1.
    client.force_login(caso.compras)
    en_cero = {_campo(caso, p): "0" for p in (caso.cimentacion(1), caso.muros(1), caso.muros(2))}
    escrito = {_campo(caso, caso.muros(3)): "3", _total(caso): "3"}

    creado = _crear(client, caso, cemex, robledo, **en_cero, **escrito)

    assert _del_cemento(caso, creado.renglones.all()) == {("R-2", "Muros E3"): D("3")}


def test_un_total_de_mas_sin_motivo_pide_el_motivo_en_el_insumo(client, caso, cemex, robledo):
    """El total pasa de lo por pedir de todo el insumo (18): es excedente del pedido (spec #78) y
    sin motivo no se crea."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    total = _total(caso)

    respuesta = client.post(url, _envio(client, url, robledo, **{total: "18.01"}))

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    del_total = elemento(_seccion(respuesta.text, "Cemento gris"), "[data-total-a-pedir]")
    assert "Pides más de lo por pedir: escribe por qué." in texto(del_total)


# Lo escrito con la pantalla abierta es de su lugar (spec #765): el nombre del campo no cambia
# con lo por pedir. Otro pedido a Cemex toma un renglón antes de abrir la pantalla o con ella
# abierta; «se cancela» es `pedidos.cancelar` estando emitido, y «dirección lo rechaza»,
# `pedidos.rechazar` estando por autorizar.


def _otro_pedido_toma(g, cemex, robledo, renglon, cantidad: D | None = None) -> Pedido:
    """Otro pedido a Cemex toma `renglon` (un renglón de requisición o un artículo de la bolsa):
    entero o, con `cantidad`, solo eso."""
    [suyo] = [r for r in pedidos.propuesta(g.obra, cemex) if r.fila == renglon]
    if cantidad is not None:
        suyo = dataclasses.replace(suyo, cantidad=cantidad)
    return pedidos.crear(
        g.compras, g.obra, cemex, robledo, [suyo], motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION
    )


def _errores(html: str) -> str:
    """Lo que dice arriba del formulario: los errores que no son de un campo."""
    return texto(elemento(html, "[data-errores-del-pedido]"))


def _el_nuevo(otro: Pedido) -> Pedido:
    """El pedido que compras creó, aparte del otro."""
    return Pedido.objects.exclude(pk=otro.pk).get()


def _otro_por_autorizar_que_direccion_rechaza(g, cemex, robledo, renglon) -> Pedido:
    """Con el umbral de la obra en $500, otro pedido toma `renglon` y queda por autorizar."""
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    otro = _otro_pedido_toma(g, cemex, robledo, renglon)
    assert otro.estado == EstadoDePedido.POR_AUTORIZAR
    return otro


@pytest.mark.parametrize("como_vuelve", ["se cancela", "dirección lo rechaza"])
def test_lo_escrito_cae_en_su_lugar_cuando_vuelve_a_quedar_por_pedir_un_renglon_mas_antiguo(
    client, caso, cemex, robledo, como_vuelve
):
    r1_muros_e2 = _cemento(caso, 1, caso.muros(2))
    if como_vuelve == "se cancela":
        otro = _otro_pedido_toma(caso, cemex, robledo, r1_muros_e2)
        assert otro.estado == EstadoDePedido.EMITIDO
    else:
        otro = _otro_por_autorizar_que_direccion_rechaza(caso, cemex, robledo, r1_muros_e2)
        assert otro.total == D("1357.20")  # 6 bultos de la R-1 en Muros E2, con IVA
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    # Muros E2 propone solo los 2 de la R-2, y el cemento suma 12.
    assert _lotes(client.get(url).text, "Cemento gris")[0] == (
        "Todos los lotes 3",
        "12 bulto",
        "12 bulto",
    )
    abierta = _envio(client, url, robledo)
    assert abierta[_campo(caso, caso.muros(2))] == "2"
    if como_vuelve == "se cancela":
        pedidos.cancelar(caso.compras, otro, "Otro proveedor")
    else:
        pedidos.rechazar(caso.direccion, otro, "Muy caro")
        # El umbral sigue en $500: el nuevo también lo rebasa y lleva su motivo.
        abierta["motivo_de_autorizacion"] = MOTIVO_DE_AUTORIZACION

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    creado = _el_nuevo(otro)
    # Los 2 de Muros E2 se piden de la R-1, la más antigua, que volvió a quedar por pedir.
    assert _del_cemento(caso, creado.renglones.all()) == {
        ("R-1", "Muros E1"): D("4"),
        ("R-1", "Muros E2"): D("2"),
        ("R-2", "Cimentación E1"): D("2"),
        ("R-2", "Muros E1"): D("1"),
        ("R-2", "Muros E3"): D("3"),
    }
    por_pedir = _por_pedir(caso)
    assert (por_pedir[("R-1", "Muros E2")], por_pedir[("R-2", "Muros E2")]) == (D("4"), D("2"))
    # Con el umbral en $500, el de compras también queda por autorizar.
    emitido = como_vuelve == "se cancela"
    assert creado.estado == (EstadoDePedido.EMITIDO if emitido else EstadoDePedido.POR_AUTORIZAR)


@pytest.mark.parametrize(
    ("folio", "mensaje"),
    [
        (1, "Rebasa lo por pedir: 2 bulto."),  # quedan los 2 de la R-2
        (2, "Rebasa lo por pedir: 6 bulto."),  # el control: quedan los 6 de la R-1, como antes
    ],
)
def test_pedir_de_mas_por_lo_que_otro_pedido_tomo_entretanto_se_rechaza_en_su_campo(
    client, caso, cemex, robledo, folio, mensaje
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    muros_e2 = _campo(caso, caso.muros(2))
    assert abierta[muros_e2] == "8"
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, folio, caso.muros(2)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    renglon = _renglon_del_campo(respuesta.text, muros_e2)
    assert mensaje in texto(elemento(renglon, "[data-error-del-campo]"))
    assert _valor(renglon) == "8"
    # Control: el error es de ese campo, no de otro; y arriba no dice que algo ya no está.
    assert len(elementos(respuesta.text, "[data-error-del-campo]")) == 1
    assert "ya no está por pedir" not in respuesta.text


def test_al_corregir_lo_que_se_pide_de_mas_el_pedido_se_crea_con_lo_que_queda(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 1, caso.muros(2)))
    assert client.post(url, abierta).status_code == 200  # «Rebasa lo por pedir: 2 bulto.»
    abierta[_campo(caso, caso.muros(2))] = "2"

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    del_cemento = _del_cemento(caso, _el_nuevo(otro).renglones.all())
    assert del_cemento[("R-2", "Muros E2")] == D("2")
    assert ("R-1", "Muros E2") not in del_cemento


def test_el_articulo_de_la_bolsa_es_su_propio_lugar_y_lo_de_mas_se_rechaza_en_su_campo(
    client, caso, cemex, robledo
):
    guantes = ArticuloDeLaBolsa.objects.get(obra=caso.obra)
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    del_articulo = cantidad_en_el_pedido_nuevo(guantes)
    assert abierta[del_articulo] == "2"
    otro = _otro_pedido_toma(caso, cemex, robledo, guantes, cantidad=D("1"))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    renglon = _renglon_del_campo(respuesta.text, del_articulo)
    assert "Rebasa lo por pedir: 1 par." in texto(elemento(renglon, "[data-error-del-campo]"))
    assert len(elementos(respuesta.text, "[data-error-del-campo]")) == 1


# El IVA y «Quitar del pedido» son del insumo, no de su primer renglón.


def _iva_del_cemento(caso) -> str:
    return f"iva-{clave_en_el_pedido_nuevo(caso.insumo('MAT-CEM'))}"


def test_el_iva_elegido_se_queda_cuando_vuelve_a_quedar_por_pedir_el_primer_renglon_del_insumo(
    client, caso, cemex, robledo
):
    r1_muros_e1 = _cemento(caso, 1, caso.muros(1))  # el primer renglón del cemento
    otro = _otro_pedido_toma(caso, cemex, robledo, r1_muros_e1)
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo, **{_iva_del_cemento(caso): "8"})
    assert abierta[_campo(caso, caso.muros(1))] == "1"  # solo el de la R-2
    pedidos.cancelar(caso.compras, otro, "Otro proveedor")

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    creado = _el_nuevo(otro)
    assert _del_cemento(caso, creado.renglones.all()) == {
        ("R-1", "Muros E1"): D("1"),
        ("R-1", "Muros E2"): D("6"),
        ("R-2", "Cimentación E1"): D("2"),
        ("R-2", "Muros E2"): D("2"),
        ("R-2", "Muros E3"): D("3"),
    }
    tasas = {(r.descripcion, r.tasa_de_iva) for r in creado.renglones.all()}
    # Control: la arena y los guantes, al 16 %.
    assert tasas == {("Cemento gris", 8), ("Arena", 16), ("Guantes de carnaza", 16)}


def test_con_lo_de_mas_en_el_primer_renglon_el_iva_regresa_como_se_eligio(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo, **{_iva_del_cemento(caso): "8"})
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 1, caso.muros(1)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    cemento = _seccion(respuesta.text, "Cemento gris")
    muros_e1 = _renglon_del_campo(respuesta.text, _campo(caso, caso.muros(1)))
    assert "Rebasa lo por pedir: 1 bulto." in texto(elemento(muros_e1, "[data-error-del-campo]"))
    assert re.search(r'<option value="8" selected>', cemento)
    assert "Este campo es obligatorio." not in respuesta.text


def test_con_el_insumo_quitado_lo_de_mas_en_su_primer_renglon_no_estorba(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    quitar = f"quitar-{clave_en_el_pedido_nuevo(caso.insumo('MAT-CEM'))}"
    abierta = _envio(client, url, robledo, **{_iva_del_cemento(caso): "8", quitar: "on"})
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 1, caso.muros(1)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    creado = _el_nuevo(otro)
    assert sorted(r.descripcion for r in creado.renglones.all()) == ["Arena", "Guantes de carnaza"]


# Un lugar escrito que ya no está por pedir: el pedido no se crea y arriba se nombra el lugar.

_CAMBIO_EN_MUROS_E3 = (
    "Lo por pedir de “MAT-CEM Cemento gris” en Muros · Entrega de Edificio 3 cambió mientras "
    "armabas el pedido. Revísalo y vuelve a enviar."
)


def test_un_lugar_escrito_que_ya_no_esta_por_pedir_detiene_el_pedido_y_se_nombra(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    assert abierta[_campo(caso, caso.muros(3))] == "3"  # solo de la R-2
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.muros(3)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    assert _CAMBIO_EN_MUROS_E3 in _errores(respuesta.text)
    # La pantalla regresa sin Muros E3 y con lo demás escrito.
    assert _partidas(respuesta.text, "Cemento gris") == [
        (
            "Entrega de Edificio 1 2",
            [("Cimentación", "2", "Por pedir 2 bulto"), ("Muros", "5", "Por pedir 5 bulto")],
        ),
        ("Entrega de Edificio 2 1", [("Muros", "8", "Por pedir 8 bulto")]),
    ]


def test_dos_lugares_que_ya_no_estan_se_nombran_con_las_consultas_de_uno(
    client, caso, cemex, robledo
):
    """Lo escrito en los lugares que ya no están se busca en la base de una vez, no lugar por
    lugar: otro pedido toma Muros E3 y luego también Cimentación E1, los dos solo de la R-2."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.muros(3)))
    with CaptureQueriesContext(connection) as con_uno:
        uno = client.post(url, abierta)
    _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.cimentacion(1)))

    with CaptureQueriesContext(connection) as con_dos:
        dos = client.post(url, abierta)

    assert _errores(uno.text) == _CAMBIO_EN_MUROS_E3
    assert _errores(dos.text) == (
        "Lo por pedir de “MAT-CEM Cemento gris” en Cimentación · Entrega de Edificio 1 cambió "
        f"mientras armabas el pedido. Revísalo y vuelve a enviar. {_CAMBIO_EN_MUROS_E3}"
    )
    assert len(con_dos) == len(con_uno)


def _lecturas_de_lugares(monkeypatch) -> list[str]:
    """Los datos que se leen de los lugares desde ahora: comparar un lugar con un renglón, o
    buscarlo, lee los suyos."""
    leidos = []
    leer = object.__getattribute__

    def anotada(lugar, nombre):
        leidos.append(nombre)
        return leer(lugar, nombre)

    monkeypatch.setattr(forms_pedidos._Lugar, "__getattribute__", anotada)
    return leidos


def test_buscar_los_lugares_escritos_no_compara_cada_uno_con_cada_renglon(caso, monkeypatch):
    """Cada renglón de requisición más cuesta lo mismo con 3 lugares escritos que con 2,000 del
    mismo insumo en el mismo lote."""
    cemento, muros_e1 = caso.insumo("MAT-CEM"), caso.muros(1)
    del_campo = forms_pedidos._Lugar.del_campo
    de_muros = del_campo(_campo(caso, muros_e1))
    # Las demás partidas no son de la obra: ningún renglón está en ellas.
    sin_renglon = [dataclasses.replace(de_muros, partida=10**6 + n) for n in range(2000)]
    de_cimentacion = del_campo(_campo(caso, caso.cimentacion(1)))
    lugares = [de_muros, *sin_renglon, de_cimentacion]
    leidos = _lecturas_de_lugares(monkeypatch)

    def buscar(estos):
        leidos.clear()
        hallados = forms_pedidos._en_los_lugares(estos, caso.obra.pk)
        return len(leidos), hallados

    con_2_mil, hallados = buscar(lugares)
    con_tres, _ = buscar([de_muros, sin_renglon[0], de_cimentacion])
    for _ in range(10):  # diez renglones más del cemento en Muros E1
        requisitar(caso, (muros_e1, "MAT-CEM", "1"))
    con_2_mil_y_diez_mas, despues = buscar(lugares)
    con_tres_y_diez_mas, _ = buscar([de_muros, sin_renglon[0], de_cimentacion])

    # El más antiguo de cada lugar, y nada de los que no tienen renglón.
    de_la_1, de_la_2 = _cemento(caso, 1, muros_e1), _cemento(caso, 2, caso.cimentacion(1))
    assert hallados == despues == {de_muros: de_la_1, de_cimentacion: de_la_2}
    assert de_la_1.insumo == cemento
    assert con_2_mil_y_diez_mas - con_2_mil == con_tres_y_diez_mas - con_tres


def test_al_volver_a_enviar_sin_el_lugar_que_ya_no_esta_el_pedido_se_crea(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.muros(3)))
    regresa = client.post(url, abierta)
    assert _CAMBIO_EN_MUROS_E3 in _errores(regresa.text)

    respuesta = client.post(url, como_datos(lo_que_manda(regresa.text, "[data-enviar-una-vez]")))

    assert respuesta.status_code == 302, _errores(respuesta.text)
    creado = _el_nuevo(otro)
    assert _del_cemento(caso, creado.renglones.all()) == {
        ("R-1", "Muros E1"): D("4"),
        ("R-1", "Muros E2"): D("6"),
        ("R-2", "Cimentación E1"): D("2"),
        ("R-2", "Muros E1"): D("1"),
        ("R-2", "Muros E2"): D("2"),
    }  # 15 bultos: 2, 5 y 8
    descripciones = sorted(r.descripcion for r in creado.renglones.all())
    assert [d for d in descripciones if d != "Cemento gris"] == ["Arena", "Guantes de carnaza"]


def test_un_lugar_que_ya_no_esta_en_cero_no_detiene_el_pedido(client, caso, cemex, robledo):
    """La negativa de `test_un_lugar_escrito_que_ya_no_esta_por_pedir_detiene_el_pedido_y_se_nombra`
    (su control: con 3 en Muros E3, el aviso)."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo, **{_campo(caso, caso.muros(3)): "0"})
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.muros(3)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    assert sum(_del_cemento(caso, _el_nuevo(otro).renglones.all()).values()) == D("15")


def test_un_lugar_que_ya_no_esta_de_un_insumo_quitado_no_detiene_el_pedido(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    quitar = f"quitar-{clave_en_el_pedido_nuevo(caso.insumo('MAT-CEM'))}"
    abierta = _envio(client, url, robledo, **{quitar: "on"})
    assert abierta[_campo(caso, caso.muros(3))] == "3"
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.muros(3)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    creado = _el_nuevo(otro)
    assert sorted(r.descripcion for r in creado.renglones.all()) == ["Arena", "Guantes de carnaza"]


def test_con_el_insumo_quitado_que_otro_pedido_tomo_entero_el_pedido_se_crea_sin_el(
    client, caso, cemex, robledo
):
    """Si otro pedido toma todo el cemento, de la pantalla abierta ya no queda ni su «Quitar del
    pedido»: lo escrito en sus lugares tampoco cuenta."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    abierta[f"quitar-{clave_en_el_pedido_nuevo(caso.insumo('MAT-CEM'))}"] = "on"
    cemento = [
        r
        for r in pedidos.propuesta(caso.obra, cemex)
        if getattr(r.fila, "insumo", None) == caso.insumo("MAT-CEM")
    ]
    otro = pedidos.crear(caso.compras, caso.obra, cemex, robledo, cemento)

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 302, _errores(respuesta.text)
    creado = _el_nuevo(otro)
    assert sorted(r.descripcion for r in creado.renglones.all()) == ["Arena", "Guantes de carnaza"]


def test_una_version_que_retira_la_partida_escrita_detiene_el_pedido_con_el_mismo_aviso(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    assert abierta[_campo(caso, caso.muros(3))] == "3"
    publicar_sintetico(caso.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert _CAMBIO_EN_MUROS_E3 in _errores(respuesta.text)


def _cambio_en(lugar: str) -> str:
    return (
        f"Lo por pedir de “MAT-CEM Cemento gris” en {lugar} cambió mientras armabas el pedido. "
        "Revísalo y vuelve a enviar."
    )


@pytest.mark.parametrize("donde", ["sin lotes", "fuera de los lotes"])
def test_el_aviso_nombra_lo_sin_lote_como_la_requisicion_por_insumo(client, robledo, donde):
    if donde == "sin lotes":
        g = arboleda(nivel_de_lotificacion=None)
        partida, otra, lote = partida_de_opus(20), partida_de_opus(10), "Arboleda sintético"
    else:
        g = arboleda()
        partida, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
        otra, lote = g.muros(1), "Fuera de los lotes"
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    _solo_cemento(g, cemex, (partida, "3"), (otra, "2"))
    client.force_login(g.compras)
    url = _url(g, cemex)
    abierta = _envio(client, url, robledo)
    assert (abierta[_campo(g, partida)], abierta[_campo(g, otra)]) == ("3", "2")
    tomado = RenglonDeRequisicion.objects.get(partida=partida, insumo=g.insumo("MAT-CEM"))
    otro = _otro_pedido_toma(g, cemex, robledo, tomado)

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    assert _cambio_en(f"{partida.nombre} · {lote}") in _errores(respuesta.text)


def test_el_aviso_nombra_la_partida_escrita_y_no_otra_del_insumo_en_su_lote(
    client, caso, cemex, robledo
):
    """En el Edificio 1 el cemento va a dos partidas: Cimentación, solo de la R-2, y Muros, que
    además trae un renglón más antiguo, de la R-1. El aviso nombra la que se escribió."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    assert abierta[_campo(caso, caso.cimentacion(1))] == "2"
    otro = _otro_pedido_toma(caso, cemex, robledo, _cemento(caso, 2, caso.cimentacion(1)))

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    errores = _errores(respuesta.text)
    assert _cambio_en("Cimentación · Entrega de Edificio 1") in errores
    assert "Muros" not in errores


@pytest.mark.parametrize("ajeno", ["un lugar de otra obra", "lo sin lote de otro presupuesto"])
def test_lo_escrito_en_un_nombre_que_no_es_un_lugar_de_la_obra_ni_se_nombra_ni_detiene_el_pedido(
    client, g, cemex, robledo, ajeno
):
    """Un nombre de campo armado a mano: el de un lugar de otra obra, o el que junta una partida
    sin lote de la obra con el presupuesto de otra. Ninguno es un lugar de la obra: lo escrito ahí
    no se lee y el aviso no nombra el insumo, la partida ni el lote de nadie."""
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    _solo_cemento(g, cemex, (fuera, "3"), (g.muros(1), "2"))
    lomas = arboleda(obra="Lomas del Sol", sufijo="-de-lomas")
    _solo_cemento(lomas, cemex, (lomas.muros(3), "4"))
    de_lomas = cantidad_en_el_pedido_nuevo(lomas.insumo("MAT-CEM"), lomas.muros(3))
    # Control: en su obra, el de Lomas sí es un lugar con lo suyo por pedir.
    client.force_login(lomas.compras)
    assert _envio(client, _url(lomas, cemex), robledo)[de_lomas] == "4"
    client.force_login(g.compras)
    url = _url(g, cemex)
    abierta = _envio(client, url, robledo)
    de_fuera = _campo(g, fuera)
    assert abierta[de_fuera] == "3"  # control: con su presupuesto, lo sin lote sí es un lugar
    nombre = {
        "un lugar de otra obra": de_lomas,
        "lo sin lote de otro presupuesto": de_fuera.replace(
            f"-s{g.presupuesto.pk}-", f"-s{lomas.presupuesto.pk}-"
        ),
    }[ajeno]
    assert nombre not in abierta

    respuesta = client.post(url, {**abierta, nombre: "4"})

    assert respuesta.status_code == 302, _errores(respuesta.text)
    pedido = Pedido.objects.get()
    assert sum(r.cantidad for r in pedido.renglones.all()) == D("5")  # los 3 y los 2 de la obra


def test_el_aviso_de_una_partida_que_ya_estaba_retirada_al_abrir_la_dice_retirada(
    client, caso, cemex, robledo
):
    r2_muros_e3 = _cemento(caso, 2, caso.muros(3))
    publicar_sintetico(caso.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    # Lo de Muros E3 sigue por pedir, en su partida retirada: su lugar es esa partida.
    [retirada] = [n for n in abierta if re.fullmatch(r"cantidad-i\d+-l\d+-x\d+", n)]
    assert abierta[retirada] == "3"
    otro = _otro_pedido_toma(caso, cemex, robledo, r2_muros_e3)

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    assert _cambio_en("Muros · retirada · Entrega de Edificio 3") in _errores(respuesta.text)


def test_un_articulo_de_la_bolsa_que_otro_pedido_tomo_entero_conserva_su_rechazo(
    client, caso, cemex, robledo
):
    guantes = ArticuloDeLaBolsa.objects.get(obra=caso.obra)
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    abierta = _envio(client, url, robledo)
    otro = _otro_pedido_toma(caso, cemex, robledo, guantes)

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    errores = _errores(respuesta.text)
    assert "B-1 Guantes de carnaza ya no está por pedir a este proveedor." in errores
    assert "cambió mientras armabas el pedido" not in errores


# Una pantalla abierta antes del despliegue, con los campos nombrados por renglón, caduca.


def test_un_envio_con_los_nombres_de_antes_caduca(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    # Un campo por renglón de requisición y el IVA con el primer renglón de su insumo.
    cemento = _cemento(caso, 1, caso.muros(1))
    arena = RenglonDeRequisicion.objects.get(insumo=caso.insumo("MAT-ARE"))
    guantes = ArticuloDeLaBolsa.objects.get(obra=caso.obra)
    de_antes = {
        "token": client.get(url).context["form"]["token"].value(),
        "empresa": robledo.pk,
        **{
            f"cantidad-r{renglon.pk}": str(renglon.cantidad)
            for renglon in RenglonDeRequisicion.objects.filter(requisicion__obra=caso.obra)
        },
        f"iva-r{cemento.pk}": "16",
        f"iva-r{arena.pk}": "16",
        f"cantidad-a{guantes.pk}": "2",
        f"iva-a{guantes.pk}": "16",
    }

    respuesta = client.post(url, de_antes)

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert "El formulario caducó: vuelve a abrirlo." in _errores(respuesta.text)
    # Regresa como recién abierta: lo por pedir en cada campo, sin otros errores.
    assert _valor(_renglon_del_campo(respuesta.text, _campo(caso, caso.muros(2)))) == "8"
    assert "Este campo es obligatorio." not in respuesta.text


def test_la_misma_pantalla_abierta_otra_vez_crea_el_pedido_con_todo(client, caso, cemex, robledo):
    """El control de `test_un_envio_con_los_nombres_de_antes_caduca`."""
    pedido = _crear(client, caso, cemex, robledo)

    assert sum(_del_cemento(caso, pedido.renglones.all()).values()) == D("18")
    assert pedido.renglones.count() == 8  # 6 del cemento, la arena y los guantes


@pytest.mark.parametrize(
    ("de_antes", "escrito"),
    [
        ("cantidad-a{articulo}", "2"),
        ("iva-r{renglon}", "16"),
        ("iva-a{articulo}", "16"),
        ("quitar-r{renglon}", "on"),
        ("quitar-a{articulo}", "on"),
        ("total-r{renglon}", "4"),
        ("total-a{articulo}", "2"),
    ],
)
def test_un_envio_con_un_solo_nombre_de_antes_tambien_caduca(
    client, caso, cemex, robledo, de_antes, escrito
):
    """La pantalla de antes no siempre manda una cantidad por renglón de requisición: la de solo
    artículos de la bolsa manda las suyas por artículo y, con JavaScript, lo vacío no viaja. Con
    cualquiera de sus nombres, de un renglón o de un artículo, el envío caduca."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    nombre = de_antes.format(
        renglon=_cemento(caso, 1, caso.muros(1)).pk,
        articulo=ArticuloDeLaBolsa.objects.get(obra=caso.obra).pk,
    )
    envio = {
        "token": client.get(url).context["form"]["token"].value(),
        "empresa": robledo.pk,
        nombre: escrito,
    }

    respuesta = client.post(url, envio)

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert _errores(respuesta.text) == "El formulario caducó: vuelve a abrirlo."
    # Regresa como recién abierta: lo por pedir en cada campo.
    assert _valor(_renglon_del_campo(respuesta.text, _campo(caso, caso.muros(2)))) == "8"


# Los importes: cada renglón al centavo, como el pedido (`RenglonDePedido`), aunque la partida
# junte dos requisiciones.


def _muros_e1_en_dos_requisiciones(g, cemex, precio: str) -> None:
    """R-1 y R-2 piden cada una 1.5 bultos de cemento en Muros E1; Cemex lo cotiza a `precio`."""
    requisitar(g, (g.muros(1), "MAT-CEM", "1.5"))
    requisitar(g, (g.muros(1), "MAT-CEM", "1.5"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D(precio))])


def _importe_en_la_lista(html: str, nombre: str) -> str:
    [renglon] = [
        r
        for r in elementos(elemento(html, "[data-insumos]"), "[data-renglon-de-insumo]")
        if texto(elemento(r, "[data-nombre]")) == nombre
    ]
    return texto(elemento(renglon, "[data-importe]"))


def test_el_importe_y_el_total_redondean_cada_requisicion_de_la_partida_como_el_pedido(
    client, g, cemex, robledo
):
    _muros_e1_en_dos_requisiciones(g, cemex, "3.33")
    client.force_login(g.compras)

    html = client.get(_url(g, cemex)).text

    # 1.5 × 3.33 = 4.995: 5.00 de cada requisición y 0.80 de IVA de cada una. En una sola cuenta
    # serían 3 × 3.33 = 9.99 y 11.59.
    assert _importe_en_la_lista(html, "Cemento gris") == "$10.00"
    assert texto(elemento(elemento(html, "[data-total-del-pedido]"), "[data-total]")) == "$11.60"
    assert _crear(client, g, cemex, robledo).total == D("11.60")
