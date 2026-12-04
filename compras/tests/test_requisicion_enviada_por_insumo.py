"""La requisición enviada se lee por insumo (#645), en el acomodo de la sin enviar
(test_requisicion_por_insumo.py), con el estado de sus renglones: por insumo, cuántos siguen por
pedir; por lote, cuántos hay en cada estado; con un lote elegido, cada renglón con su estado y lo
que dice. Los totales cuentan lo vivo (por pedir y pedido).

La requisición de los casos (R-1, del residente): cemento gris (MAT-CEM) 1 bulto en «Muros» del
Edificio 1, 2 bulto en «Muros» del Edificio 2 y 3 bulto en «Cimentación» del Edificio 1; arena
(MAT-ARE) 0.5 m3 en «Muros» del Edificio 1. Después, compras rechaza el cemento de «Muros» del
Edificio 1 («Hay en almacén»), el residente cancela la arena («Ya no») y el cemento de
«Cimentación» del Edificio 1 queda pedido entero en un pedido."""

import datetime
import re
from dataclasses import dataclass
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse

from compras import empresas, pedidos, proveedores, requisiciones
from compras.models import RenglonDeRequisicion, Requisicion
from compras.tests.utiles import arboleda, tres_presupuestos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario, nombrar
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    archivo_sintetico,
    cimentacion_fuera_de_los_lotes,
    de_otro_archivo,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
    respaldo_de_los_cuatro,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

MEXICO = ZoneInfo("America/Mexico_City")


@pytest.fixture
def g():
    g = arboleda()
    nombrar(g.compras, "Mariana", "Quiñones Leal")
    nombrar(g.residente, "Ana Sofía", "Treviño Morales")
    return g


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@dataclass
class R1:
    requisicion: Requisicion
    muros_1: RenglonDeRequisicion  # cemento
    muros_2: RenglonDeRequisicion  # cemento
    cimentacion_1: RenglonDeRequisicion  # cemento
    arena: RenglonDeRequisicion


def _enviada(g) -> R1:
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros_1,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"))
    (muros_2,) = requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("2"))
    (cimentacion_1,) = requisiciones.agregar(requisicion, [g.cimentacion(1)], cemento, D("3"))
    (de_arena,) = requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)
    return R1(requisicion, muros_1, muros_2, cimentacion_1, de_arena)


def _pedir(g, proveedor, empresa, renglon, cantidad: str):
    renglon.refresh_from_db()
    return pedidos.crear(
        g.compras, g.obra, proveedor, empresa, [pedidos.Renglon(renglon, D(cantidad), D("100"))]
    )


@pytest.fixture
def r1(g, cemex, robledo, time_machine) -> R1:
    """R-1 ya rechazada, cancelada y pedida en parte, como en los casos del ticket; compras
    rechaza el 3 nov a las 10:15 y el residente cancela el 4 nov a las 23:50 (hora de la obra)."""
    r1 = _enviada(g)
    time_machine.move_to(datetime.datetime(2026, 11, 3, 10, 15, tzinfo=MEXICO), tick=False)
    requisiciones.rechazar_renglon(g.compras, r1.muros_1, "Hay en almacén")
    time_machine.move_to(datetime.datetime(2026, 11, 4, 23, 50, tzinfo=MEXICO), tick=False)
    requisiciones.cancelar_renglon(g.residente, r1.arena, "Ya no")
    _pedir(g, cemex, robledo, r1.cimentacion_1, "3")
    return r1


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    url = reverse("compras:requisicion", args=[requisicion.pk])
    respuesta = client.get(url, en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _insumos(html: str) -> list[str]:
    """Cada insumo de la lista, como se lee."""
    return [
        texto(insumo) for insumo in elementos(elemento(html, "[data-insumos]"), "[data-insumo]")
    ]


def test_cada_insumo_dice_lo_requisitado_vivo_y_cuantos_renglones_siguen_por_pedir(client, g, r1):
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion)

    # El rechazado de 1 bulto no suma; la arena, toda cancelada, sigue en la lista en cero.
    assert _insumos(html) == [
        "Arena MAT-ARE 0 m3 1 lote · 1 partida 0 de 1 por pedir",
        "Cemento gris MAT-CEM 5 bulto 2 lotes · 2 partidas 1 de 3 por pedir",
    ]


def test_recien_enviada_todo_suma_y_todo_sigue_por_pedir(client, g):
    r1 = _enviada(g)
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion)

    assert _insumos(html) == [
        "Arena MAT-ARE 0.5 m3 1 lote · 1 partida 1 de 1 por pedir",
        "Cemento gris MAT-CEM 6 bulto 2 lotes · 2 partidas 3 de 3 por pedir",
    ]


def _lotes(html: str) -> list[tuple[str, str, list[str]]]:
    """(nombre, cantidad, estados) de cada lote de la tabla de lotes, como se leen."""
    return [
        (
            texto(elemento(lote, "[data-nombre]")),
            texto(elemento(lote, "[data-cantidad]")),
            [texto(estado) for estado in elementos(lote, "[data-en-estado]")],
        )
        for lote in elementos(elemento(html, "[data-lotes]"), "[data-lote]")
    ]


def test_cada_lote_del_insumo_dice_el_estado_de_sus_renglones(client, g, r1):
    client.force_login(g.compras)

    cemento = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)
    arena = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-ARE").pk)

    assert _lotes(cemento) == [
        ("Todos los lotes 2", "5 bulto", ["1 por pedir", "1 pedido", "1 rechazado"]),
        ("Entrega de Edificio 1", "3 bulto", ["1 pedido", "1 rechazado"]),
        ("Entrega de Edificio 2", "2 bulto", ["1 por pedir"]),
    ]
    assert _lotes(arena) == [
        ("Todos los lotes 1", "0 m3", ["1 cancelado"]),
        ("Entrega de Edificio 1", "0 m3", ["1 cancelado"]),
    ]


def test_los_estados_del_lote_van_en_plural_cuando_toca(client, g, cemex, robledo):
    r1 = _enviada(g)
    requisiciones.cancelar_renglon(g.residente, r1.muros_1, "Ya no")
    requisiciones.cancelar_renglon(g.residente, r1.cimentacion_1, "Tampoco")
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _lotes(html) == [
        ("Todos los lotes 2", "2 bulto", ["1 por pedir", "2 cancelados"]),
        ("Entrega de Edificio 1", "0 bulto", ["2 cancelados"]),
        ("Entrega de Edificio 2", "2 bulto", ["1 por pedir"]),
    ]


def test_los_pedidos_y_los_rechazados_tambien_van_en_plural(client, g, cemex, robledo):
    r1 = _enviada(g)
    _pedir(g, cemex, robledo, r1.cimentacion_1, "3")
    requisiciones.rechazar_renglon(g.compras, r1.muros_1, "Hay en almacén")
    otra = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    (muros_3,) = requisiciones.agregar(otra, [g.muros(3)], cemento, D("1"))
    (cimentacion_3,) = requisiciones.agregar(otra, [g.cimentacion(3)], cemento, D("2"))
    requisiciones.enviar(g.residente, otra)
    _pedir(g, cemex, robledo, muros_3, "1")
    _pedir(g, cemex, robledo, cimentacion_3, "2")
    requisiciones.rechazar_renglon(g.compras, r1.muros_2, "Hay en almacén")
    client.force_login(g.compras)

    assert _lotes(_pantalla(client, otra, insumo=cemento.pk)) == [
        ("Todos los lotes 1", "3 bulto", ["2 pedidos"]),
        ("Entrega de Edificio 3", "3 bulto", ["2 pedidos"]),
    ]
    assert _lotes(_pantalla(client, r1.requisicion, insumo=cemento.pk))[0] == (
        "Todos los lotes 2",
        "3 bulto",
        ["1 pedido", "2 rechazados"],
    )


def test_en_un_lote_los_cancelados_van_antes_que_los_rechazados(client, g):
    """Los estados se leen por pedir, pedido, cancelado y rechazado. En el Edificio 1 la
    cimentación (rechazada) va antes que los muros (cancelados): el orden no es el de sus
    renglones."""
    r1 = _enviada(g)
    requisiciones.rechazar_renglon(g.compras, r1.cimentacion_1, "Hay en almacén")
    requisiciones.cancelar_renglon(g.residente, r1.muros_1, "Ya no")
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _lotes(html) == [
        ("Todos los lotes 2", "2 bulto", ["1 por pedir", "1 cancelado", "1 rechazado"]),
        ("Entrega de Edificio 1", "0 bulto", ["1 cancelado", "1 rechazado"]),
        ("Entrega de Edificio 2", "2 bulto", ["1 por pedir"]),
    ]


def test_sin_enviar_ni_los_lotes_ni_los_renglones_dicen_su_estado(client, g):
    """La misma pantalla antes de enviarla: sin la columna «Estado» en los lotes ni en los
    renglones del lote elegido. Control: ya enviada, sí."""
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)
    en_el_lote = {"insumo": cemento.pk, "lote": g.muros(1).lote_id}

    sin_enviar = _pantalla(client, requisicion, **en_el_lote)
    requisiciones.enviar(g.residente, requisicion)
    enviada = _pantalla(client, requisicion, **en_el_lote)

    assert elementos(elemento(sin_enviar, "[data-lotes]"), "[data-estados]") == []
    assert elementos(elemento(sin_enviar, "[data-partidas]"), "[data-estado]") == []
    assert [
        texto(estados) for estados in elementos(elemento(enviada, "[data-lotes]"), "[data-estados]")
    ] == ["1 por pedir", "1 por pedir"]
    assert _renglones(enviada) == [("Muros", "1 bulto", "Por pedir")]


def _columnas(html: str) -> list[str]:
    """Las columnas de la tabla de partidas, como se leen (también la de acciones, oculta)."""
    partidas = elemento(html, "[data-partidas]")
    return [texto(th) for th in re.findall(r'<th scope="col".*?</th>', partidas, flags=re.S)]


def test_solo_con_un_lote_elegido_y_cada_partida_la_tabla_lleva_estado_y_acciones(client, g):
    """Con «Todos los lotes» o «Por agrupador» las partidas van sumadas: sin estado ni botón.
    Control: con un lote elegido, en «Cada partida», sí."""
    r1 = _enviada(g)
    client.force_login(g.compras)
    cemento, edificio_1 = g.insumo("MAT-CEM").pk, g.muros(1).lote_id

    con_estado = _pantalla(client, r1.requisicion, insumo=cemento, lote=edificio_1)
    todos = _pantalla(client, r1.requisicion, insumo=cemento)
    agrupador = _pantalla(
        client, r1.requisicion, insumo=cemento, lote=edificio_1, vista="agrupador"
    )

    assert _columnas(con_estado) == [
        "Partida · Entrega de Edificio 1",
        "Cantidad",
        "Estado",
        "Acciones",
    ]
    assert _columnas(todos) == ["Partida", "Cantidad"]
    assert _columnas(agrupador) == ["Partida · Entrega de Edificio 1", "Cantidad"]


def _renglones(html: str) -> list[tuple[str, str, str]]:
    """(partida, cantidad, estado) de cada renglón del lote elegido, como se leen."""
    return [
        (
            texto(elemento(renglon, "[data-su-partida]")),
            texto(elemento(renglon, "[data-cantidad]")),
            texto(elemento(renglon, "[data-estado]")),
        )
        for renglon in elementos(elemento(html, "[data-partidas]"), "[data-partida]")
    ]


def _lineas(html: str, renglon, marca: str) -> list[str]:
    return [texto(linea) for linea in elementos(elemento(html, f"#renglon-{renglon.pk}"), marca)]


def test_con_un_lote_elegido_cada_renglon_dice_su_estado_su_motivo_y_quien_lo_resolvio(
    client, g, r1
):
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk, lote=g.muros(1).lote_id)

    assert _renglones(html) == [
        ("Cimentación", "3 bulto", "Pedido"),
        ("Muros", "1 bulto", "Rechazado"),
    ]
    assert _lineas(html, r1.muros_1, "[data-motivo-del-renglon]") == ["Hay en almacén"]
    assert _lineas(html, r1.muros_1, "[data-resuelto]") == [
        "Rechazó Mariana Quiñones Leal (compras) · 3 Nov, 10:15"
    ]
    # El pedido no dice quién lo resolvió ni trae motivo, ni «Pedido 3 bulto; faltan 0.»: eso
    # es del pedido en parte (control: el renglón pedido en parte, en la prueba siguiente).
    assert _lineas(html, r1.cimentacion_1, "[data-resuelto]") == []
    assert _lineas(html, r1.cimentacion_1, "[data-motivo-del-renglon]") == []
    assert _lineas(html, r1.cimentacion_1, "[data-pedido-en-parte]") == []


def test_el_renglon_cancelado_dice_su_motivo_y_quien_lo_cancelo(client, g, r1):
    client.force_login(g.residente)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-ARE").pk, lote=g.muros(1).lote_id)

    assert _renglones(html) == [("Muros", "0.5 m3", "Cancelado")]
    assert _lineas(html, r1.arena, "[data-motivo-del-renglon]") == ["Ya no"]
    assert _lineas(html, r1.arena, "[data-resuelto]") == [
        "Canceló Ana Sofía Treviño Morales (residente) · 4 Nov, 23:50"
    ]


def test_el_renglon_pedido_en_parte_sigue_por_pedir_y_dice_cuanto_falta(client, g, cemex, robledo):
    r1 = _enviada(g)
    _pedir(g, cemex, robledo, r1.muros_2, "1")
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk, lote=g.muros(2).lote_id)

    assert _renglones(html) == [("Muros", "2 bulto", "Por pedir")]
    assert _lineas(html, r1.muros_2, "[data-pedido-en-parte]") == ["Pedido 1 bulto; faltan 1."]
    # Con su barra: lo pedido contra lo requisitado.
    en_parte = elemento(elemento(html, f"#renglon-{r1.muros_2.pk}"), "[data-pedido-en-parte]")
    assert _barras(en_parte) == [{"min": D("0"), "max": D("2"), "value": D("1")}]
    assert "3 de 3 por pedir" in _insumos(html)[1]


def _barras(html: str) -> list[dict[str, D]]:
    """Cada `<meter>`, con su mínimo, su máximo y su valor."""
    return [
        {nombre: D(valor) for nombre, valor in re.findall(r'(min|max|value)="([^"]*)"', barra)}
        for barra in re.findall(r"<meter\b[^>]*>", html)
    ]


def test_el_renglon_que_rebasa_el_saldo_lo_dice_con_su_motivo_a_compras_y_a_direccion(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"
    )
    requisiciones.enviar(g.residente, requisicion)

    for usuario in (g.compras, g.direccion):
        client.force_login(usuario)
        html = _pantalla(
            client, requisicion, insumo=g.insumo("MAT-CEM").pk, lote=g.muros(1).lote_id
        )
        assert "Rebasa el saldo por 1 bulto. Motivo: Se desperdició" in texto(
            elemento(html, f"#renglon-{renglon.pk}")
        )


def _partidas(html: str, fila: str = "data-partida") -> list[tuple[str, str]]:
    """(nombre, cantidad) de cada `fila` de la tabla de partidas: la partida o, por agrupador,
    `data-agrupador`."""
    return [
        (texto(elemento(una, "[data-nombre]")), texto(elemento(una, "[data-cantidad]")))
        for una in elementos(elemento(html, "[data-partidas]"), f"[{fila}]")
    ]


def test_con_todos_los_lotes_las_partidas_y_los_agrupadores_suman_lo_vivo(client, g, r1):
    client.force_login(g.direccion)
    cemento = g.insumo("MAT-CEM").pk

    # «Muros»: los 2 bulto por pedir del Edificio 2; el rechazado del Edificio 1 no suma.
    assert _partidas(_pantalla(client, r1.requisicion, insumo=cemento)) == [
        ("Cimentación · 1 lote", "3 bulto"),
        ("Muros · 2 lotes", "2 bulto"),
    ]
    por_agrupador = _pantalla(client, r1.requisicion, insumo=cemento, vista="agrupador")
    assert _partidas(por_agrupador, "data-agrupador") == [
        ("Cimentación · 1 partida", "3 bulto"),
        ("Muros · 1 partida", "2 bulto"),
    ]


# Lo retirado y el orden (antes, en las bandas partida › lote: test_requisicion_por_partida.py).
# En el sintético, el árbol pone en cada lote «Cimentación» antes que «Muros», y los lotes en el
# orden Edificio 1, 2, 3 (el Edificio 2 tiene el ID de Opus más chico): se captura en otro orden.


def _cemento_en(g, *partidas) -> Requisicion:
    """Enviada, con cemento en cada partida, en ese orden: 3, 2, 1… bulto."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    for cantidad, partida in zip(range(len(partidas), 0, -1), partidas, strict=True):
        requisiciones.agregar(requisicion, [partida], cemento, D(cantidad), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    return requisicion


def test_la_partida_retirada_sale_al_final_rotulada(client, g):
    requisicion = _cemento_en(g, g.muros(3), g.cimentacion(3), g.muros(1))
    tercero = g.muros(3).lote_id
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.compras)
    cemento = g.insumo("MAT-CEM").pk

    assert _partidas(_pantalla(client, requisicion, insumo=cemento)) == [
        ("Cimentación · 1 lote", "2 bulto"),
        ("Muros · 1 lote", "1 bulto"),
        ("Muros · retirada · 1 lote", "3 bulto"),
    ]
    assert _renglones(_pantalla(client, requisicion, insumo=cemento, lote=tercero)) == [
        ("Cimentación", "2 bulto", "Por pedir"),
        ("Muros · retirada", "3 bulto", "Por pedir"),
    ]


def test_con_dos_presupuestos_la_partida_retirada_sale_al_final_de_toda_la_lista(client, g):
    """«Arboleda sintético» va antes que «Urbanización sintética»: su partida retirada no se
    queda entre las suyas, va después de las vigentes de los dos."""
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo()).presupuesto
    control = crear_usuario("control-de-la-urbanizacion")
    asignar(control, "control-de-obra", g.obra)
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 20)], {})
    (calle,) = vigente.partidas(urbanizacion)
    requisicion = _cemento_en(g, g.muros(3), calle, g.muros(1))
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 de Arboleda pierde «Muros»
    client.force_login(g.compras)

    html = _pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _partidas(html) == [
        ("Muros · 1 lote", "1 bulto"),
        (f"{calle.nombre} · 1 lote", "2 bulto"),
        ("Muros · retirada · 1 lote", "3 bulto"),
    ]


def test_las_partidas_van_en_el_orden_comun_de_los_presupuestos_y_la_retirada_al_final(client):
    """Cargada en el orden Accesos, Prototipo 10, Prototipo 2: las partidas salen Prototipo 2,
    Prototipo 10, Accesos (spec #572), no por nombre del presupuesto ni por el de alta. La de
    Prototipo 10 que se retira, al final de todas."""
    t = tres_presupuestos()
    requisicion = _cemento_en(
        t,
        t.partida("Accesos", "Entrega de Edificio 2"),
        t.partida("Prototipo 10", "Muros", "Entrega de Edificio 3"),
        t.partida("Prototipo 10", "Muros", "Entrega de Edificio 1"),
        t.partida("Prototipo 2", "Cimentación", "Entrega de Edificio 1"),
    )
    # Prototipo 10, de su archivo, pierde «Muros» del Edificio 3.
    respaldo = respaldo_de_los_cuatro("Prototipo 10")
    publicar_sintetico(t.obra, modificado_en_opus(respaldo=respaldo))
    client.force_login(t.compras)

    html = _pantalla(client, requisicion, insumo=t.insumo("MAT-CEM").pk)

    assert [nombre for nombre, _ in _partidas(html)] == [
        "Cimentación · 1 lote",
        "Muros · 1 lote",
        "Entrega de Edificio 2 · 1 lote",
        "Muros · retirada · 1 lote",
    ]


def test_el_lote_retirado_sale_al_final_rotulado(client, g):
    requisicion = _cemento_en(g, g.muros(3), g.muros(1))
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del 3 se retira
    client.force_login(g.compras)

    assert _lotes(_pantalla(client, requisicion)) == [
        ("Todos los lotes 2", "3 bulto", ["2 por pedir"]),
        ("Entrega de Edificio 1", "1 bulto", ["1 por pedir"]),
        ("Entrega de Edificio 3 · retirado", "2 bulto", ["1 por pedir"]),
    ]


def test_los_lotes_van_en_el_orden_del_arbol_y_no_en_el_de_captura(client, g):
    requisicion = _cemento_en(g, g.muros(2), g.muros(1))
    client.force_login(g.compras)

    assert [nombre for nombre, _, _ in _lotes(_pantalla(client, requisicion))] == [
        "Todos los lotes 2",
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
    ]


# Lo cargado a una partida que una versión dejó fuera de los lotes (spec #693, ticket #697):
# Arboleda tras la versión que sube «Cimentación» del Edificio 1 arriba de los lotes; sus
# réplicas de los Edificios 2 y 3 siguen en su lote. R-1 pide cemento 3 bultos en la Cimentación
# de fuera, 2 en Muros E1 y 1 en Cimentación E2, capturados al revés del árbol: el orden que se
# lee es el suyo. Que lo de fuera vaya al final de su presupuesto, en la tabla de lotes y en el
# reparto, lo prueba test_fuera_de_los_lotes_al_final.py (ticket #733).


@pytest.fixture
def fuera(g):
    """La Cimentación del Edificio 1, ya fuera de los lotes."""
    fuera, _ = cimentacion_fuera_de_los_lotes(g.obra, 1)
    return fuera


def _r1_con_la_de_fuera(g, fuera, otra=None) -> Requisicion:
    """R-1, enviada: cemento 1 bulto en `otra` (sin ella, Cimentación E2), 2 en Muros E1 y 3 en
    la Cimentación de fuera, capturados en ese orden."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    for partida, cantidad in ((otra or g.cimentacion(2), "1"), (g.muros(1), "2"), (fuera, "3")):
        requisiciones.agregar(requisicion, [partida], cemento, D(cantidad), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    return requisicion


def _nombres_y_cantidades(html: str) -> list[tuple[str, str]]:
    return [(nombre, cantidad) for nombre, cantidad, _ in _lotes(html)]


def test_elegido_fuera_de_los_lotes_sus_partidas_lo_dicen(client, g, fuera):
    requisicion = _r1_con_la_de_fuera(g, fuera)
    client.force_login(g.compras)
    cemento = g.insumo("MAT-CEM").pk

    de_fuera = _pantalla(
        client, requisicion, insumo=cemento, lote=f"presupuesto-{g.presupuesto.pk}"
    )
    del_1 = _pantalla(client, requisicion, insumo=cemento, lote=g.muros(1).lote_id)

    assert _columnas(de_fuera)[0] == "Partida · Fuera de los lotes"
    assert _renglones(de_fuera) == [("Cimentación", "3 bulto", "Por pedir")]
    # Control: un lote del árbol, con su nombre.
    assert _columnas(del_1)[0] == "Partida · Entrega de Edificio 1"


def test_lo_de_fuera_de_los_lotes_cuenta_como_un_lote(client, g, fuera):
    requisicion = _r1_con_la_de_fuera(g, fuera)
    client.force_login(g.compras)

    html = _pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _insumos(html) == ["Cemento gris MAT-CEM 6 bulto 3 lotes · 2 partidas 3 de 3 por pedir"]
    assert _partidas(html) == [
        ("Cimentación · 2 lotes", "4 bulto"),
        ("Muros · 1 lote", "2 bulto"),
    ]


def test_lo_de_un_presupuesto_sin_lotes_sigue_con_su_nombre(client):
    g = arboleda(nivel_de_lotificacion=None)
    requisicion = requisiciones.crear(g.residente, g.obra)
    edificio_1 = partida_de_opus(20)  # en la urbanización, las partidas son los edificios
    requisiciones.agregar(requisicion, [edificio_1], g.insumo("MAT-CEM"), D("2"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    client.force_login(g.compras)

    html = _pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _nombres_y_cantidades(html) == [
        ("Todos los lotes 1", "2 bulto"),
        ("Arboleda sintético", "2 bulto"),
    ]
    assert "Fuera de los lotes" not in html


def test_lo_de_fuera_de_los_lotes_va_al_final_de_su_presupuesto_con_la_clave_de_lo_sin_lote(
    client, g, fuera
):
    """Después de los lotes de su presupuesto (ticket #733), con la clave en la dirección de lo
    sin lote de su presupuesto."""
    requisicion = _r1_con_la_de_fuera(g, fuera)
    client.force_login(g.compras)

    html = _pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)

    claves = re.findall(r'data-lote="([^"]+)"', elemento(html, "[data-lotes]"))
    assert claves == [
        "todos",
        str(g.muros(1).lote_id),
        str(g.cimentacion(2).lote_id),
        f"presupuesto-{g.presupuesto.pk}",
    ]


def test_lo_enviado_fuera_de_los_lotes_lo_sigue_estando_si_su_partida_regresa_a_un_lote(
    client, g, fuera
):
    """Se decide por el renglón, no por la partida: el renglón guardó que iba sin lote."""
    requisicion = _r1_con_la_de_fuera(g, fuera)
    publicar_sintetico(g.obra, archivo_sintetico())  # la Cimentación regresa a su lote
    fuera.refresh_from_db()
    assert fuera.lote_id is not None
    client.force_login(g.compras)

    html = _pantalla(client, requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert ("Fuera de los lotes", "3 bulto") in _nombres_y_cantidades(html)


# Quién la ve y qué conserva.


def _elegido(html: str) -> str:
    """El insumo que pinta la derecha y su lote marcado en la tabla de lotes."""
    lotes = elementos(elemento(html, "[data-lotes]"), "[data-lote]")
    (marcado,) = [lote for lote in lotes if 'aria-current="true"' in lote.split(">", 1)[0]]
    return (
        f"{texto(elemento(html, '#insumo-elegido'))} · {texto(elemento(marcado, '[data-nombre]'))}"
    )


def test_quien_pidio_compras_y_direccion_la_leen_por_insumo_sin_bandas(client, g, r1):
    for usuario in (g.residente, g.compras, g.direccion):
        client.force_login(usuario)
        html = _pantalla(client, r1.requisicion)

        assert len(_insumos(html)) == 2
        assert "data-banda" not in html and "data-sub-banda" not in html


def test_un_residente_de_otra_obra_no_la_abre(client, g, r1):
    otra = arboleda(obra="Los Fresnos", sufijo="-f")
    url = reverse("compras:requisicion", args=[r1.requisicion.pk])

    client.force_login(otra.residente)
    assert client.get(url).status_code == 403
    client.force_login(g.compras)
    assert client.get(url).status_code == 200


def test_el_insumo_y_el_lote_de_la_direccion_se_abren(client, g, r1):
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk, lote=g.muros(2).lote_id)

    assert _elegido(html) == "Cemento gris MAT-CEM · Entrega de Edificio 2"
    assert _renglones(html) == [("Muros", "2 bulto", "Por pedir")]


def test_conserva_su_folio_su_seguimiento_y_cancelar_lo_que_falta_por_pedir(client, g, r1):
    client.force_login(g.residente)

    html = _pantalla(client, r1.requisicion)

    assert "R-1" in texto(elemento(html, "[data-meta]"))
    assert "enviada el" in texto(elemento(html, "[data-seguimiento]"))
    assert "Cancelar lo que falta por pedir" in elemento(html, "[data-cancelar-lo-que-falta]")
    # Enviada ya no se edita, aunque pinta el detalle del insumo.
    assert "data-editar-insumo" not in html and "data-quitar-insumo" not in html
    assert texto(elemento(html, "#insumo-elegido")) == "Arena MAT-ARE"
    # Compras no la cancela.
    client.force_login(g.compras)
    assert "data-cancelar-lo-que-falta" not in _pantalla(client, r1.requisicion)


def test_sin_nada_que_cancelar_no_sale_cancelar_lo_que_falta_por_pedir(client, g, cemex, robledo):
    """Lo pedido en parte no se cancela (`requisiciones.cancelar`): si es lo único por pedir, la
    cancelación no tendría qué tomar y el botón no sale."""
    r1 = _enviada(g)
    _pedir(g, cemex, robledo, r1.cimentacion_1, "1")
    requisiciones.rechazar_renglon(g.compras, r1.muros_1, "Hay en almacén")
    requisiciones.cancelar_renglon(g.residente, r1.arena, "Ya no")
    client.force_login(g.residente)
    # Control: queda el de «Muros» del Edificio 2, que sí se cancela.
    con_algo = _pantalla(client, r1.requisicion)
    assert texto(elemento(con_algo, "[data-cancelar-lo-que-falta]")).startswith(
        "Cancelar lo que falta por pedir"
    )

    requisiciones.cancelar_renglon(g.residente, r1.muros_2, "Tampoco")

    html = _pantalla(client, r1.requisicion)
    assert "data-cancelar-lo-que-falta" not in html
    # Lo que le falta a la cimentación sigue por pedir.
    assert _insumos(html)[1].endswith("1 de 3 por pedir")
