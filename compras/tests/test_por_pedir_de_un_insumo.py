"""Lo por pedir de un insumo se rechaza o se cancela de una vez (#647): «Rechazar lo por pedir de
este insumo» (compras) y «Cancelar lo por pedir» (quien pidió), con un motivo para todos. Toman
los renglones del insumo que siguen por pedir y de los que nada se ha pedido; el pedido en parte
se queda por pedir. Al rechazar, quien pidió recibe un solo aviso.

La requisición de los casos (R-1, del residente): cemento gris (MAT-CEM) 1 bulto en «Muros» del
Edificio 1, 2 bulto en «Muros» del Edificio 2 y 3 bulto en «Cimentación» del Edificio 1; arena
(MAT-ARE) 0.5 m3 en «Muros» del Edificio 1. Del cemento de «Cimentación» del Edificio 1 ya hay
1 bulto en un pedido."""

import datetime
import re
from dataclasses import dataclass
from decimal import Decimal as D
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import empresas, pedidos, proveedores, requisiciones
from compras.models import (
    Empresa,
    EstadoDeRenglon,
    EstadoDeRequisicion,
    RenglonDeRequisicion,
    Requisicion,
)
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from obras import avisos
from obras.asignaciones import quitar_rol
from obras.models import Asignacion
from obras.tests.utiles import con_rol, crear_administrador, nombrar
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

MEXICO = ZoneInfo("America/Mexico_City")


@pytest.fixture
def g():
    g = arboleda()
    nombrar(g.compras, "Mariana", "Quiñones Leal")
    nombrar(g.residente, "Ana Sofía", "Treviño Morales")
    return g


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


def _pedir(g, renglon, cantidad: str) -> None:
    """Pide `cantidad` del renglón a Cemex, a nombre de Constructora Robledo (la da de alta la
    primera vez)."""
    renglon.refresh_from_db()
    robledo = Empresa.objects.filter(clave="CA").first() or empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    pedidos.crear(
        g.compras,
        g.obra,
        proveedores.obtener_o_dar_de_alta(g.compras, "Cemex"),
        robledo,
        [pedidos.Renglon(renglon, D(cantidad), D("195"))],
    )


@pytest.fixture
def r1(g) -> R1:
    """R-1 enviada, con 1 bulto del cemento de «Cimentación» del Edificio 1 en un pedido."""
    r1 = _enviada(g)
    _pedir(g, r1.cimentacion_1, "1")
    return r1


def _estados(*renglones) -> list[tuple[str, str]]:
    for renglon in renglones:
        renglon.refresh_from_db()
    return [(renglon.estado, renglon.motivo) for renglon in renglones]


def test_compras_rechaza_lo_por_pedir_del_insumo_y_el_pedido_en_parte_sigue_por_pedir(g, r1):
    rechazados = requisiciones.rechazar_insumo(
        g.compras, r1.requisicion, g.insumo("MAT-CEM"), "Hay en almacén"
    )

    assert rechazados == 2
    assert _estados(r1.muros_1, r1.muros_2, r1.cimentacion_1, r1.arena) == [
        (EstadoDeRenglon.RECHAZADO, "Hay en almacén"),
        (EstadoDeRenglon.RECHAZADO, "Hay en almacén"),
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]
    assert (r1.muros_1.resuelto_por, r1.muros_2.resuelto_por) == (g.compras, g.compras)
    assert r1.muros_1.resuelto_en is not None
    assert r1.cimentacion_1.por_pedir == D("2")
    assert r1.arena.cantidad == D("0.5")


def test_sin_motivo_no_rechaza_nada(g, r1):
    with pytest.raises(requisiciones.RequisicionRechazada, match=r"^Escribe el motivo.$"):
        requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-CEM"), "  ")

    assert _estados(r1.muros_1, r1.muros_2) == [
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]


def test_un_insumo_sin_nada_que_tomar_dice_que_ya_no_tiene_nada_por_pedir(g, r1):
    cemento = g.insumo("MAT-CEM")
    requisiciones.rechazar_insumo(g.compras, r1.requisicion, cemento, "Hay en almacén")

    # Solo le queda el pedido en parte.
    with pytest.raises(
        requisiciones.RequisicionRechazada,
        match=r"^Cemento gris ya no tiene nada por pedir que rechazar.$",
    ):
        requisiciones.rechazar_insumo(g.compras, r1.requisicion, cemento, "Otra vez")
    with pytest.raises(
        requisiciones.RequisicionRechazada,
        match=r"^Cemento gris ya no tiene nada por pedir que cancelar.$",
    ):
        requisiciones.cancelar_insumo(g.residente, r1.requisicion, cemento, "Ya no")
    # Sin motivo, lo primero que dice es que falta: no llega a buscar qué tomar.
    with pytest.raises(requisiciones.RequisicionRechazada, match=r"^Escribe el motivo.$"):
        requisiciones.rechazar_insumo(g.compras, r1.requisicion, cemento, " ")

    assert _estados(r1.muros_1, r1.cimentacion_1) == [
        (EstadoDeRenglon.RECHAZADO, "Hay en almacén"),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]


@pytest.mark.parametrize(
    ("quien", "operacion"),
    [("compras", requisiciones.rechazar_insumo), ("residente", requisiciones.cancelar_insumo)],
)
def test_bloquea_la_requisicion_antes_de_leer_lo_que_toma_y_despues_sus_renglones_por_pk(
    g, r1, quien, operacion
):
    """Como «Cancelar lo que falta por pedir» (ADR 0010): primero la requisición, y con ella
    tomada lee lo que toma, para formarse en fila con un pedido que se emite a la vez; después
    cada renglón tomado, por pk."""
    cemento = g.insumo("MAT-CEM")
    de_la_requisicion = f'FOR UPDATE OF "{Requisicion._meta.db_table}"'
    renglones = RenglonDeRequisicion._meta.db_table

    with CaptureQueriesContext(connection) as consultas:
        operacion(getattr(g, quien), r1.requisicion, cemento, "Hay en almacén")

    sqls = [consulta["sql"] for consulta in consultas]
    primer_candado = next(i for i, sql in enumerate(sqls) if de_la_requisicion in sql)
    (lectura,) = [
        i
        for i, sql in enumerate(sqls)
        if f'"{renglones}"."insumo_id" = {cemento.pk}' in sql and "FOR UPDATE" not in sql
    ]
    assert primer_candado < lectura
    tomados = [
        int(re.search(rf'"{renglones}"\."id" = (\d+)', sql)[1])
        for sql in sqls
        if f'FOR UPDATE OF "{renglones}"' in sql
    ]
    assert tomados == [r1.muros_1.pk, r1.muros_2.pk]


def _avisos(usuario) -> list[tuple[str, str]]:
    """(texto, enlace) de cada aviso sin leer de `usuario`, el más nuevo primero."""
    return [
        (recibido.aviso.texto, recibido.aviso.enlace)
        for recibido in avisos.bandeja(usuario).filter(leido_en__isnull=True)
    ]


def test_quien_pidio_recibe_un_solo_aviso_por_el_insumo_rechazado(g, r1):
    requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-CEM"), "Hay en almacén")

    assert avisos.sin_leer(g.residente) == 1
    assert _avisos(g.residente) == [
        (
            "Compras rechazó 2 renglones de Cemento gris de R-1: Hay en almacén",
            reverse("compras:requisicion", args=[r1.requisicion.pk]),
        )
    ]


def test_con_un_solo_renglon_el_aviso_es_el_de_hoy_con_su_partida_y_su_lote(g, r1):
    requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-ARE"), "Hay en almacén")

    assert _avisos(g.residente) == [
        (
            "Compras rechazó MAT-ARE Arena (Muros · Entrega de Edificio 1) de R-1: Hay en almacén",
            reverse("compras:requisicion", args=[r1.requisicion.pk]),
        )
    ]


def _sin_avisos(g) -> None:
    for usuario in (g.residente, g.compras, g.direccion):
        assert avisos.sin_leer(usuario) == 0


def test_quien_pidio_cancela_lo_por_pedir_del_insumo_sin_avisar_a_nadie(g, r1):
    _sin_avisos(g)  # control: el pedido no le avisó a nadie todavía

    cancelados = requisiciones.cancelar_insumo(
        g.residente, r1.requisicion, g.insumo("MAT-CEM"), "Ya no"
    )

    assert cancelados == 2
    assert _estados(r1.muros_1, r1.muros_2, r1.cimentacion_1, r1.arena) == [
        (EstadoDeRenglon.CANCELADO, "Ya no"),
        (EstadoDeRenglon.CANCELADO, "Ya no"),
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]
    assert r1.muros_2.resuelto_por == g.residente
    _sin_avisos(g)
    # Queda la arena por pedir y hay algo pedido.
    r1.requisicion.refresh_from_db()
    assert r1.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_compras_no_cancela_lo_por_pedir_del_insumo(g, r1):
    with pytest.raises(requisiciones.RequisicionRechazada, match="Solo quien pidió"):
        requisiciones.cancelar_insumo(g.compras, r1.requisicion, g.insumo("MAT-CEM"), "Ya no")

    assert _estados(r1.muros_1, r1.muros_2) == [
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]


def _estado(requisicion) -> str:
    requisicion.refresh_from_db()
    return requisicion.estado


def test_sin_nada_en_pedidos_rechazar_el_cemento_y_la_arena_la_deja_cancelada(g):
    r1 = _enviada(g)

    requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-CEM"), "Hay en almacén")
    assert _estado(r1.requisicion) == EstadoDeRequisicion.ENVIADA
    requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-ARE"), "Hay en almacén")

    assert _estado(r1.requisicion) == EstadoDeRequisicion.CANCELADA


def test_con_la_cimentacion_pedida_entera_y_lo_demas_rechazado_queda_atendida(g):
    r1 = _enviada(g)
    _pedir(g, r1.cimentacion_1, "3")

    requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-CEM"), "Hay en almacén")
    assert _estado(r1.requisicion) == EstadoDeRequisicion.PARCIALMENTE_PEDIDA
    requisiciones.rechazar_insumo(g.compras, r1.requisicion, g.insumo("MAT-ARE"), "Hay en almacén")

    assert _estado(r1.requisicion) == EstadoDeRequisicion.ATENDIDA
    assert _estados(r1.cimentacion_1) == [(EstadoDeRenglon.PEDIDO, "")]


# La pantalla de la requisición enviada.


def _url(nombre: str, *args) -> str:
    return reverse(f"compras:{nombre}", args=args)


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    respuesta = client.get(_url("requisicion", requisicion.pk), en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _ventana(html: str, cual: str) -> list[str]:
    """Lo que dice la ventana (`#rechazar-insumo` o `#cancelar-insumo`), párrafo por párrafo."""
    return [texto(p) for p in elementos(elemento(html, f"#{cual}"), "[data-dice]")]


def test_la_ventana_de_compras_dice_cuantos_renglones_rechaza_y_que_el_pedido_en_parte_no(
    client, g, r1
):
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)

    boton = elemento(elemento(html, "[data-insumo-elegido]"), "[data-rechazar-insumo]")
    assert texto(boton) == "Rechazar lo por pedir de este insumo"
    assert 'popovertarget="rechazar-insumo"' in boton
    assert _ventana(html, "rechazar-insumo") == [
        "Se rechazan sus 2 renglones por pedir, con un motivo para todos.",
        "El pedido en parte no se rechaza: lo que le falta sigue por pedir.",
    ]
    # Su botón nombra lo que hace, junto a «Volver».
    assert texto(elemento(elemento(html, "#rechazar-insumo"), "[data-confirmar]")) == (
        "Rechazar lo por pedir"
    )


def test_la_ventana_no_cuenta_como_pedido_en_parte_al_pedido_entero(client, g):
    """La cimentación pedida entera ni se toma ni es un pedido en parte: la ventana solo dice
    cuántos se rechazan. Control: con 1 bulto pedido, sí lo dice (la prueba anterior)."""
    r1 = _enviada(g)
    _pedir(g, r1.cimentacion_1, "3")
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _ventana(html, "rechazar-insumo") == [
        "Se rechazan sus 2 renglones por pedir, con un motivo para todos."
    ]


@pytest.mark.parametrize(
    ("quien", "cual", "dice"),
    [
        (
            "compras",
            "rechazar-insumo",
            [
                "Se rechaza su renglón por pedir, con un motivo para todos.",
                "Los 2 pedidos en parte no se rechazan: lo que les falta sigue por pedir.",
            ],
        ),
        (
            "residente",
            "cancelar-insumo",
            [
                "Se cancela su renglón por pedir, con un motivo para todos.",
                "Los 2 pedidos en parte no se cancelan: lo que les falta sigue por pedir.",
            ],
        ),
    ],
)
def test_con_dos_pedidos_en_parte_la_ventana_los_cuenta(client, g, r1, quien, cual, dice):
    """Del cemento, la cimentación (1 de 3) y los muros del Edificio 2 (1 de 2) pedidos en parte;
    queda por tomar el de los muros del Edificio 1."""
    _pedir(g, r1.muros_2, "1")
    client.force_login(getattr(g, quien))

    html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)

    assert _ventana(html, cual) == dice


def _insumos(html: str) -> list[str]:
    """Cada insumo de la lista, como se lee."""
    return [
        texto(insumo) for insumo in elementos(elemento(html, "[data-insumos]"), "[data-insumo]")
    ]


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


def _destino(html: str, cual: str) -> str:
    """A dónde envía su formulario la ventana `cual`, como el navegador."""
    (destino,) = re.findall(r'<form method="post" action="([^"]*)"', elemento(html, f"#{cual}"))
    return unescape(destino)


def test_compras_rechaza_el_cemento_y_vuelve_al_mismo_insumo_y_lote(client, g, r1, time_machine):
    cemento = g.insumo("MAT-CEM")
    edificio_1 = g.muros(1).lote_id
    time_machine.move_to(datetime.datetime(2026, 11, 4, 23, 50, tzinfo=MEXICO), tick=False)
    client.force_login(g.compras)
    html = _pantalla(client, r1.requisicion, insumo=cemento.pk, lote=edificio_1)

    respuesta = client.post(
        _destino(html, "rechazar-insumo"), {"motivo": "Hay en almacén"}, follow=True
    )

    assert respuesta.redirect_chain == [
        (f"{_url('requisicion', r1.requisicion.pk)}?insumo={cemento.pk}&lote={edificio_1}", 302)
    ]
    html = respuesta.text
    assert mensajes(html) == ["Cemento gris: 2 renglones rechazados."]
    assert _insumos(html) == [
        "Arena MAT-ARE 0.5 m3 1 lote · 1 partida 1 de 1 por pedir",
        "Cemento gris MAT-CEM 3 bulto 2 lotes · 2 partidas 1 de 3 por pedir",
    ]
    assert _renglones(html) == [
        ("Cimentación", "3 bulto", "Por pedir"),
        ("Muros", "1 bulto", "Rechazado"),
    ]
    assert _lineas(html, r1.cimentacion_1, "[data-pedido-en-parte]") == [
        "Pedido 1 bulto; faltan 2."
    ]
    assert _lineas(html, r1.muros_1, "[data-motivo-del-renglon]") == ["Hay en almacén"]
    assert _lineas(html, r1.muros_1, "[data-resuelto]") == [
        "Rechazó Mariana Quiñones Leal (compras) · 4 Nov, 23:50"
    ]
    edificio_2 = _pantalla(client, r1.requisicion, insumo=cemento.pk, lote=g.muros(2).lote_id)
    assert _renglones(edificio_2) == [("Muros", "2 bulto", "Rechazado")]
    assert _lineas(edificio_2, r1.muros_2, "[data-motivo-del-renglon]") == ["Hay en almacén"]
    assert _lineas(edificio_2, r1.muros_2, "[data-resuelto]") == [
        "Rechazó Mariana Quiñones Leal (compras) · 4 Nov, 23:50"
    ]


def test_la_vista_por_agrupador_se_conserva_al_volver(client, g, r1):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=cemento.pk, vista="agrupador")
    accion = _url("rechazar_insumo", r1.requisicion.pk, cemento.pk)
    assert f'action="{accion}?insumo={cemento.pk}&amp;vista=agrupador"' in elemento(
        html, "#rechazar-insumo"
    )
    respuesta = client.post(
        f"{accion}?insumo={cemento.pk}&vista=agrupador", {"motivo": "Hay en almacén"}
    )

    assert respuesta.url == (
        f"{_url('requisicion', r1.requisicion.pk)}?insumo={cemento.pk}&vista=agrupador"
    )


def test_sin_motivo_la_pantalla_dice_escribe_el_motivo_y_no_cambia_nada(client, g, r1):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)

    respuesta = client.post(
        _url("rechazar_insumo", r1.requisicion.pk, cemento.pk), {"motivo": " "}, follow=True
    )

    assert mensajes(respuesta.text) == ["Escribe el motivo."]
    assert respuesta.redirect_chain == [
        (f"{_url('requisicion', r1.requisicion.pk)}?insumo={cemento.pk}", 302)
    ]
    assert _estados(r1.muros_1, r1.muros_2) == [
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]
    assert avisos.sin_leer(g.residente) == 0


def _estado_en_pantalla(html: str) -> str:
    return texto(elemento(html, "[data-estado-de-la-requisicion]"))


def test_el_residente_cancela_lo_por_pedir_del_cemento_y_nadie_recibe_aviso(client, g, r1):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)
    html = _pantalla(client, r1.requisicion, insumo=cemento.pk)
    boton = elemento(elemento(html, "[data-insumo-elegido]"), "[data-cancelar-insumo]")
    assert texto(boton) == "Cancelar lo por pedir"
    assert _ventana(html, "cancelar-insumo") == [
        "Se cancelan sus 2 renglones por pedir, con un motivo para todos.",
        "El pedido en parte no se cancela: lo que le falta sigue por pedir.",
    ]

    respuesta = client.post(_destino(html, "cancelar-insumo"), {"motivo": "Ya no"}, follow=True)

    assert respuesta.redirect_chain == [
        (f"{_url('requisicion', r1.requisicion.pk)}?insumo={cemento.pk}", 302)
    ]
    assert mensajes(respuesta.text) == ["Cemento gris: 2 renglones cancelados."]
    assert _estados(r1.muros_1, r1.muros_2, r1.cimentacion_1) == [
        (EstadoDeRenglon.CANCELADO, "Ya no"),
        (EstadoDeRenglon.CANCELADO, "Ya no"),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]
    _sin_avisos(g)
    assert _estado_en_pantalla(respuesta.text) == "Parcialmente pedida"


def _sin_botones(html: str) -> None:
    assert "data-rechazar-insumo" not in html and 'id="rechazar-insumo"' not in html
    assert "data-cancelar-insumo" not in html and 'id="cancelar-insumo"' not in html


def test_un_insumo_sin_nada_que_tomar_no_trae_el_boton_y_a_mano_no_cambia_nada(client, g):
    r1 = _enviada(g)
    _pedir(g, r1.cimentacion_1, "3")
    requisiciones.rechazar_renglon(g.compras, r1.muros_1, "Hay en almacén")
    requisiciones.cancelar_renglon(g.residente, r1.muros_2, "Ya no")
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")

    for usuario in (g.compras, g.residente):
        client.force_login(usuario)
        _sin_botones(_pantalla(client, r1.requisicion, insumo=cemento.pk))
    # La arena sí tiene algo por pedir: a cada quien, su botón.
    client.force_login(g.residente)
    detalle = elemento(_pantalla(client, r1.requisicion, insumo=arena.pk), "[data-insumo-elegido]")
    assert texto(elemento(detalle, "[data-cancelar-insumo]")) == "Cancelar lo por pedir"
    client.force_login(g.compras)
    html = _pantalla(client, r1.requisicion, insumo=arena.pk)
    assert _ventana(html, "rechazar-insumo") == [
        "Se rechaza su renglón por pedir, con un motivo para todos."
    ]

    respuesta = client.post(
        _url("rechazar_insumo", r1.requisicion.pk, cemento.pk),
        {"motivo": "Hay en almacén"},
        follow=True,
    )

    assert mensajes(respuesta.text) == ["Cemento gris ya no tiene nada por pedir que rechazar."]
    assert _estados(r1.muros_1, r1.muros_2, r1.cimentacion_1) == [
        (EstadoDeRenglon.RECHAZADO, "Hay en almacén"),
        (EstadoDeRenglon.CANCELADO, "Ya no"),
        (EstadoDeRenglon.PEDIDO, ""),
    ]


def _su_boton(html: str, marca: str) -> str:
    """El botón del encabezado del insumo elegido (`[data-rechazar-insumo]` o
    `[data-cancelar-insumo]`), como se lee."""
    return texto(elemento(elemento(html, "[data-insumo-elegido]"), marca))


def test_con_solo_el_pedido_en_parte_por_pedir_no_hay_boton(client, g, r1):
    cemento = g.insumo("MAT-CEM")
    requisiciones.rechazar_insumo(g.compras, r1.requisicion, cemento, "Hay en almacén")
    client.force_login(g.compras)

    _sin_botones(_pantalla(client, r1.requisicion, insumo=cemento.pk))
    arena = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-ARE").pk)
    assert _su_boton(arena, "[data-rechazar-insumo]") == "Rechazar lo por pedir de este insumo"


def test_rechazar_lo_por_pedir_de_un_solo_renglon_lo_dice_en_singular(client, g, r1):
    arena = g.insumo("MAT-ARE")
    client.force_login(g.compras)
    html = _pantalla(client, r1.requisicion, insumo=arena.pk)

    respuesta = client.post(
        _destino(html, "rechazar-insumo"), {"motivo": "Hay en almacén"}, follow=True
    )

    assert mensajes(respuesta.text) == ["Arena: 1 renglón rechazado."]
    assert _estados(r1.arena) == [(EstadoDeRenglon.RECHAZADO, "Hay en almacén")]


def test_el_residente_no_rechaza_lo_por_pedir_del_insumo(client, g, r1):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)

    html = _pantalla(client, r1.requisicion, insumo=cemento.pk)
    respuesta = client.post(
        _url("rechazar_insumo", r1.requisicion.pk, cemento.pk), {"motivo": "Hay en almacén"}
    )

    assert "data-rechazar-insumo" not in html and 'id="rechazar-insumo"' not in html
    assert _su_boton(html, "[data-cancelar-insumo]") == "Cancelar lo por pedir"  # el suyo sí
    assert respuesta.status_code == 403
    assert _estados(r1.muros_1, r1.muros_2) == [
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]


def test_compras_no_ve_ni_manda_cancelar_lo_por_pedir_del_insumo(client, g, r1):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)

    html = _pantalla(client, r1.requisicion, insumo=cemento.pk)
    respuesta = client.post(
        _url("cancelar_insumo", r1.requisicion.pk, cemento.pk), {"motivo": "Ya no"}
    )

    assert "data-cancelar-insumo" not in html and 'id="cancelar-insumo"' not in html
    assert _su_boton(html, "[data-rechazar-insumo]") == "Rechazar lo por pedir de este insumo"
    # No cancela requisiciones en la obra: la vista lo para antes de la operación.
    assert respuesta.status_code == 403
    assert _estados(r1.muros_1, r1.muros_2) == [
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]


def test_quien_pidio_y_ya_no_edita_requisiciones_no_cancela_lo_por_pedir(client, g, r1):
    """Si a quien pidió le quitan editar requisiciones en la obra, la vista lo para (403), aunque
    la operación lo dejaría (es quien pidió). Control: antes, la arena sí se cancela."""
    client.force_login(g.residente)
    arena = g.insumo("MAT-ARE")
    respuesta = client.post(_url("cancelar_insumo", r1.requisicion.pk, arena.pk), {"motivo": "No"})
    assert respuesta.status_code == 302
    assert _estados(r1.arena) == [(EstadoDeRenglon.CANCELADO, "No")]
    admin = crear_administrador("admin-de-los-roles")
    for asignacion in Asignacion.objects.filter(usuario=g.residente, obra=g.obra):
        quitar_rol(admin, asignacion)
    con_rol(admin, g.residente, g.obra, Accion.VER_REQUISICIONES)

    cemento = g.insumo("MAT-CEM")
    respuesta = client.post(
        _url("cancelar_insumo", r1.requisicion.pk, cemento.pk), {"motivo": "Ya no"}
    )

    assert respuesta.status_code == 403
    assert _estados(r1.muros_1, r1.muros_2) == [
        (EstadoDeRenglon.POR_PEDIR, ""),
        (EstadoDeRenglon.POR_PEDIR, ""),
    ]


def test_el_insumo_de_otra_obra_no_existe_aqui(client, g, r1):
    """Los insumos son de su obra: el cemento de Los Fresnos no es el de esta requisición (404).
    Control: el de Arboleda, sí."""
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f").insumo("MAT-CEM")
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)

    ajeno = client.post(_url("rechazar_insumo", r1.requisicion.pk, fresnos.pk), {"motivo": "No"})
    propio = client.post(_url("rechazar_insumo", r1.requisicion.pk, cemento.pk), {"motivo": "No"})

    assert (fresnos.descripcion, ajeno.status_code) == (cemento.descripcion, 404)
    assert propio.status_code == 302
    assert _estados(r1.muros_1) == [(EstadoDeRenglon.RECHAZADO, "No")]


def test_en_una_requisicion_sin_enviar_se_quita_el_insumo(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk)
    rechazo = client.post(_url("rechazar_insumo", borrador.pk, cemento.pk), {"motivo": "No"})
    cancelacion = client.post(_url("cancelar_insumo", borrador.pk, cemento.pk), {"motivo": "No"})

    _sin_botones(html)
    assert texto(elemento(html, "[data-quitar-insumo]")) == "Quitar el insumo"
    assert (rechazo.status_code, cancelacion.status_code) == (404, 404)
    assert _estados(renglon) == [(EstadoDeRenglon.POR_PEDIR, "")]
    for operacion in (requisiciones.rechazar_insumo, requisiciones.cancelar_insumo):
        with pytest.raises(requisiciones.RequisicionRechazada, match="quita el insumo"):
            operacion(g.residente, borrador, cemento, "No")
