"""El detalle de la recepción y Devolver al proveedor, por insumo del pedido (spec #667, ADR 0027):
el detalle junta lo recibido por insumo, con su detalle por lote; Devolver lleva un campo por
insumo y lo reparte en orden inverso entre los renglones que llegaron al almacén.

Caso base: en Arboleda, R-1 (la más antigua) se capturó con el E2 primero: cemento 6 bultos en
Muros E2 y 4 en Muros E1. R-2 pide cemento 5 bultos en Muros E3 y arena 0.8 m3 en Muros E1.
Cemex cotiza el cemento a 195 el bulto y la arena a 380 el m3. El orden del reparto del cemento
es R-1 E1 (4), R-1 E2 (6), R-2 E3 (5). Llega todo en una recepción: el cemento al almacén y la
arena directo al frente.
"""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, unidades
from compras import devoluciones, proveedores
from compras.models import RenglonDeRequisicion
from compras.tests.utiles import (
    arboleda,
    campos_por_insumo,
    claves_recibidas,
    con_el_cemento_de_e3_en_kilos,
    constructora_robledo,
    del_cemento,
    emitido,
    envio_de_devolver,
    formulario_de_devolver,
    kilo_del_cemento,
    pedido_de_cemento_en_kilos,
    propuesta_del_caso_base,
    recibido_entero,
    recibir_el_caso_base,
)
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 675"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def recepcion(g, almacenista, archivos_en_memoria):
    """Llegan los 15 bultos de cemento al almacén y los 0.8 m3 de arena directo al frente."""
    return recibir_el_caso_base(
        g, almacenista, archivos_en_memoria, FOTO, arena_directo_al_frente=True
    )


def _detalle(client, recepcion) -> str:
    return client.get(reverse("compras:recepcion", args=[recepcion.pk])).content.decode()


def _leido(insumo: str) -> tuple:
    """Un insumo del detalle como se lee: su descripción, lo recibido y, por renglón, dónde, cuánto
    y si llegó directo al frente."""
    return (
        texto(elemento(insumo, "[data-insumo]")),
        texto(elemento(insumo, "[data-cantidad-recibida]")),
        [
            (
                texto(elemento(r, "[data-donde]")),
                texto(elemento(r, "[data-cantidad]")),
                texto("".join(elementos(r, "[data-directo]"))),
            )
            for r in elementos(insumo, "[data-renglon-recibido]")
        ],
    )


def test_el_detalle_muestra_lo_recibido_por_insumo_con_su_detalle_por_lote(
    client, almacenista, recepcion
):
    client.force_login(almacenista)

    insumos = elementos(_detalle(client, recepcion), "[data-insumo-recibido]")

    assert [_leido(insumo) for insumo in insumos] == [
        (
            "Arena",
            "0.8 m3",
            [
                (
                    "R-2 · Muros · Entrega de Edificio 1",
                    "0.8 m3",
                    "Directo al frente: Muros · Entrega de Edificio 1",
                )
            ],
        ),
        (
            "Cemento gris",
            "15 bulto",
            [
                ("R-1 · Muros · Entrega de Edificio 1", "4 bulto", ""),
                ("R-1 · Muros · Entrega de Edificio 2", "6 bulto", ""),
                ("R-2 · Muros · Entrega de Edificio 3", "5 bulto", ""),
            ],
        ),
    ]


def _por_pedir_del_cemento(g) -> dict[str, D]:
    """Lo que queda por pedir del cemento en cada lote («E1», «E2», «E3»)."""
    lotes = {g.muros(edificio).pk: f"E{edificio}" for edificio in (1, 2, 3)}
    return {
        lotes[r.partida_id]: r.por_pedir
        for r in RenglonDeRequisicion.objects.filter(insumo=g.insumo("MAT-CEM"))
    }


def _devolver(client, recepcion, cantidades: dict[str, str]):
    """Devuelve desde la pantalla ({descripción del insumo: cantidad}), con el campo que la
    pantalla trae para ese insumo y su token."""
    url = reverse("compras:devolver", args=[recepcion.pk])
    return client.post(url, envio_de_devolver(client, recepcion, cantidades, motivo="Bultos rotos"))


def test_lo_devuelto_se_descuenta_en_orden_inverso_y_vuelve_a_quedar_por_pedir(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 0}

    respuesta = _devolver(client, recepcion, {"Cemento gris": "7"})

    assert respuesta.status_code == 302
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 2, "E3": 5}
    assert libro.existencia(g.insumo("MAT-CEM")) == D("8")

    respuesta = _devolver(client, recepcion, {"Cemento gris": "3"})

    assert respuesta.status_code == 302
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 5, "E3": 5}
    assert libro.existencia(g.insumo("MAT-CEM")) == D("5")


def _lo_devuelto(client, recepcion) -> list[str]:
    """«Lo devuelto» de cada devolución del detalle."""
    seccion = elemento(_detalle(client, recepcion), "[data-devoluciones-de-la-recepcion]")
    return [texto(celda) for celda in elementos(seccion, "[data-lo-devuelto]")]


def test_una_devolucion_repartida_en_varios_lotes_se_lee_como_una_por_insumo(
    client, g, almacenista, archivos_en_memoria
):
    recepcion = recibir_el_caso_base(g, almacenista, archivos_en_memoria, FOTO)
    client.force_login(almacenista)

    _devolver(client, recepcion, {"Cemento gris": "7"})
    assert _lo_devuelto(client, recepcion) == ["Cemento gris · 7 bulto"]
    # Control: son dos renglones, 5 de E3 y 2 de E2.
    assert recepcion.devoluciones.get().renglones.count() == 2

    # Otra devolución va aparte, y el otro insumo, por su lado.
    _devolver(client, recepcion, {"Cemento gris": "6", "Arena": "0.3"})
    assert sorted(_lo_devuelto(client, recepcion)) == [
        "Arena · 0.3 m3, Cemento gris · 6 bulto",
        "Cemento gris · 7 bulto",
    ]


def _con_el_de(g, edificio: int, propuesta: list, **cambios) -> list:
    """`propuesta` con `cambios` en su renglón de Muros del Edificio `edificio`."""
    return [
        replace(r, **cambios) if r.fila.partida_id == g.muros(edificio).pk else r for r in propuesta
    ]


def _devuelto_por_lote(g, cemex, almacenista, archivos_en_memoria, propuesta, cantidades: dict):
    """El pedido a Cemex de `propuesta`, recibido entero, con una sola devolución de `cantidades`
    ({edificio: cantidad del cemento, en la unidad de su renglón}). Da la recepción."""
    pedido = emitido(g, cemex, constructora_robledo(), propuesta)
    recepcion = recibido_entero(almacenista, pedido, archivos_en_memoria, FOTO)
    devoluciones.devolver(
        almacenista,
        recepcion,
        {
            recepcion.renglones.get(renglon=del_cemento(g, pedido, edificio)): D(cantidad)
            for edificio, cantidad in cantidades.items()
        },
        motivo="Bultos rotos",
    )
    return recepcion


def test_lo_devuelto_de_un_insumo_en_bultos_y_en_kilos_no_se_suma(
    client, g, almacenista, archivos_en_memoria
):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    propuesta = propuesta_del_caso_base(g, cemex, solo_cemento=True)
    propuesta = con_el_cemento_de_e3_en_kilos(g, _con_el_de(g, 2, propuesta, precio=D("190")))
    recepcion = _devuelto_por_lote(
        g, cemex, almacenista, archivos_en_memoria, propuesta, {1: "2", 2: "3", 3: "150"}
    )
    client.force_login(almacenista)

    # Control: los bultos de E1 y E2 sí se juntan, aunque por su precio son dos insumos del pedido.
    assert _lo_devuelto(client, recepcion) == ["Cemento gris · 5 bulto, Cemento gris · 150 kilo"]


def test_lo_devuelto_en_dos_kilos_de_distinto_factor_no_se_suma(
    client, g, almacenista, archivos_en_memoria
):
    """La misma unidad es nombre y factor: el kilo de E2 vale 0.025 bulto y el de E3, 0.02."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    kilo = {"unidad_de_compra": kilo_del_cemento(g), "precio": D("4")}
    propuesta = propuesta_del_caso_base(g, cemex, solo_cemento=True)
    propuesta = _con_el_de(g, 2, propuesta, **kilo, factor=D("0.025"), cantidad=D("240"))
    propuesta = _con_el_de(g, 3, propuesta, **kilo, factor=D("0.02"), cantidad=D("250"))
    recepcion = _devuelto_por_lote(
        g, cemex, almacenista, archivos_en_memoria, propuesta, {2: "100", 3: "150"}
    )
    client.force_login(almacenista)

    assert _lo_devuelto(client, recepcion) == ["Cemento gris · 100 kilo, Cemento gris · 150 kilo"]


def test_lo_devuelto_en_dos_unidades_de_igual_factor_y_distinto_nombre_no_se_suma(
    client, g, almacenista, archivos_en_memoria
):
    """La misma unidad es nombre y factor: el kilo de E2 y el litro de E3 valen 0.02 bulto."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    litro = unidades.definir(g.compras, g.insumo("MAT-CEM"), "litro", D("0.02"))
    de_igual_factor = {"factor": D("0.02"), "precio": D("4")}
    propuesta = propuesta_del_caso_base(g, cemex, solo_cemento=True)
    propuesta = _con_el_de(
        g, 2, propuesta, **de_igual_factor, unidad_de_compra=kilo_del_cemento(g), cantidad=D("300")
    )
    propuesta = _con_el_de(
        g, 3, propuesta, **de_igual_factor, unidad_de_compra=litro, cantidad=D("250")
    )
    recepcion = _devuelto_por_lote(
        g, cemex, almacenista, archivos_en_memoria, propuesta, {2: "100", 3: "150"}
    )
    client.force_login(almacenista)

    assert _lo_devuelto(client, recepcion) == ["Cemento gris · 100 kilo, Cemento gris · 150 litro"]


def test_lo_devuelto_lleva_separador_de_miles(client, g, almacenista, archivos_en_memoria):
    pedido = pedido_de_cemento_en_kilos(
        g,
        proveedores.obtener_o_dar_de_alta(g.compras, "Cemex"),
        constructora_robledo(),
        bultos="40",
    )
    recepcion = recibido_entero(almacenista, pedido, archivos_en_memoria, FOTO)
    client.force_login(almacenista)

    _devolver(client, recepcion, {"Cemento gris": "1500"})

    assert _lo_devuelto(client, recepcion) == ["Cemento gris · 1,500 kilo"]


def test_no_se_devuelve_mas_de_lo_que_queda_del_insumo_en_la_recepcion(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)

    respuesta = _devolver(client, recepcion, {"Cemento gris": "16"})

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-de-la-devolucion]")
    assert "solo quedan 15 bulto por devolver" in texto(errores)
    assert not recepcion.devoluciones.exists()
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 0, "E3": 0}


def test_tras_devolver_7_el_tope_es_lo_que_queda_8(client, g, almacenista, recepcion):
    client.force_login(almacenista)
    assert _devolver(client, recepcion, {"Cemento gris": "7"}).status_code == 302

    rechazada = _devolver(client, recepcion, {"Cemento gris": "9"})

    assert rechazada.status_code == 200
    errores = elemento(rechazada.content.decode(), "[data-errores-de-la-devolucion]")
    assert "solo quedan 8 bulto por devolver" in texto(errores)
    assert recepcion.devoluciones.count() == 1
    assert _por_pedir_del_cemento(g) == {"E1": 0, "E2": 2, "E3": 5}

    aceptada = _devolver(client, recepcion, {"Cemento gris": "8"})

    assert aceptada.status_code == 302
    assert recepcion.devoluciones.count() == 2
    assert _por_pedir_del_cemento(g) == {"E1": 4, "E2": 6, "E3": 5}
    assert libro.existencia(g.insumo("MAT-CEM")) == D("0")


def test_lo_que_llego_directo_al_frente_no_trae_campo_de_devolver(
    client, g, almacenista, recepcion
):
    client.force_login(almacenista)
    url = reverse("compras:devolver", args=[recepcion.pk])
    arena = RenglonDeRequisicion.objects.get(insumo=g.insumo("MAT-ARE"))
    # El campo que llevaría la arena: el de la clave con que el detalle marca su insumo del pedido.
    campo = f"cantidad-{claves_recibidas(_detalle(client, recepcion))['Arena']}"

    pantalla, token = formulario_de_devolver(client, recepcion)

    # Control: el cemento, que llegó al almacén en la misma recepción, sí trae su campo.
    assert list(campos_por_insumo(pantalla)) == ["Cemento gris"]
    assert campo not in pantalla
    respuesta = client.post(url, {campo: "0.8", "motivo": "Mojada", "token": token})
    assert respuesta.status_code == 200
    assert not recepcion.devoluciones.exists()
    arena.refresh_from_db()
    assert arena.por_pedir == 0
