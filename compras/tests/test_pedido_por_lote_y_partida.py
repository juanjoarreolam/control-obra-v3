"""El pedido creado por lote y partida (spec #745, ticket #749): el detalle de cada insumo lleva,
como al armarlo, la tabla de lotes («Lote | Pedido | Recibido | Devuelto», con «Todos los lotes») y
debajo la tabla de partidas, agrupada por lote con su banda. El pedido no separa por requisición:
cada partida de control en un lote es un solo renglón, con lo pedido, lo recibido, lo devuelto y lo
que volvió a quedar por pedir de sus renglones sumados. Los folios de sus requisiciones van una vez,
en el encabezado del insumo, como ligas para quien abre cada una (spec #753) y como texto para los
demás.

El caso base es `cemento_en_dos_requisiciones`, todo pedido a Cemex y emitido: R-1, la más antigua,
pide cemento 4 bultos en Muros E1 y 6 en Muros E2, y arena 0.8 m3 en Muros E1; R-2 pide cemento 2
en Cimentación E1, 1 en Muros E1, 2 en Muros E2 y 3 en Muros E3; y los guantes de la bolsa (B-1),
2 par. Lo que se recibe del cemento se acredita en el orden del reparto: R-1 Muros E1 (4), R-1
Muros E2 (6), R-2 Cimentación E1 (2), R-2 Muros E1 (1), R-2 Muros E2 (2), R-2 Muros E3 (3); lo
devuelto, en el orden inverso. Las pantallas se prueban con el cliente de Django, como las ve quien
no corre JavaScript: todos los lotes a la vista."""

import re
from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

import archivos
from almacen import unidades
from compras import cotizaciones, devoluciones, empresas, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import RenglonDePedido, RenglonDeRecepcion, Requisicion
from compras.tests import test_pedido_nuevo_por_lote_y_partida as nuevo_por_lote
from compras.tests import test_recibir_por_insumo as recibir_por_insumo
from compras.tests.utiles import (
    arboleda,
    cemento_en_dos_requisiciones,
    contabilidad_de_serie,
    requisita,
    requisitar,
)
from compras.tests.utiles import emitido as _emitido
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico
from tests.consultas import anotar_consultas, roles_leidos
from tests.elementos import columnas, elemento, elementos, texto

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 4471"
E1, E2, E3 = "Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"
AVISO = "volvieron a quedar por pedir"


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


def _subir_foto(archivos_en_memoria, pedido) -> str:
    """La ficha de la foto de la remisión, ya en el bucket. También la usa
    `test_pedido_por_lote_y_partida_en_navegador`."""
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    return subida.ficha


@pytest.fixture
def foto(archivos_en_memoria):
    return lambda pedido: _subir_foto(archivos_en_memoria, pedido)


@pytest.fixture
def guantes(g, cemex):
    return cemento_en_dos_requisiciones(g, cemex)


@pytest.fixture
def pedido(g, cemex, robledo, guantes):
    """El pedido a Cemex de todo lo del caso base, emitido."""
    return _emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _renglon(g, pedido, folio: int, partida) -> RenglonDePedido:
    """El renglón del pedido del cemento de la requisición R-`folio` en `partida`."""
    return pedido.renglones.get(
        renglon_de_requisicion__requisicion__numero=folio,
        renglon_de_requisicion__partida=partida,
        renglon_de_requisicion__insumo=g.insumo("MAT-CEM"),
    )


def _recibir(g, pedido, almacenista, foto, *cantidades):
    """El almacenista recibe del cemento cada (folio, partida, cantidad): lo que se acredita a cada
    renglón en el orden del reparto."""
    return recepciones.recibir(
        almacenista,
        pedido,
        {
            _renglon(g, pedido, folio, partida): D(cantidad)
            for folio, partida, cantidad in cantidades
        },
        ficha_de_la_foto=foto(pedido),
    )


def _recibe_7(g):
    """Lo que se acredita al recibir 7 bultos: R-1 Muros E1 4 y R-1 Muros E2 3."""
    return ((1, g.muros(1), "4"), (1, g.muros(2), "3"))


def _recibe_7_y_devuelve_2(g, pedido, almacenista, ficha: str) -> None:
    """Recibe los 7 bultos (`_recibe_7`) y devuelve 2 de los de Muros E2: el pedido con
    recepciones y devoluciones. También lo usa `test_pedido_por_lote_y_partida_en_navegador`."""
    recepcion = recepciones.recibir(
        almacenista,
        pedido,
        {_renglon(g, pedido, folio, partida): D(c) for folio, partida, c in _recibe_7(g)},
        ficha_de_la_foto=ficha,
    )
    de_muros_e2 = RenglonDeRecepcion.objects.get(
        recepcion=recepcion, renglon=_renglon(g, pedido, 1, g.muros(2))
    )
    devoluciones.devolver(almacenista, recepcion, {de_muros_e2: D("2")}, motivo="Bultos rotos")


def _recibe_12(g):
    """12 bultos: R-1 Muros E1 4, R-1 Muros E2 6 y R-2 Cimentación E1 2."""
    return ((1, g.muros(1), "4"), (1, g.muros(2), "6"), (2, g.cimentacion(1), "2"))


def _recibe_13(g):
    """13 bultos: los 12 y R-2 Muros E1 1."""
    return (*_recibe_12(g), (2, g.muros(1), "1"))


def _pantalla(client, quien, pedido) -> str:
    client.force_login(quien)
    return client.get(reverse("compras:pedido", args=[pedido.pk])).text


def _detalle(html: str, nombre: str) -> str:
    """El detalle del insumo cuyo encabezado dice `nombre`."""
    [detalle] = [
        d
        for d in elementos(html, "[data-detalle-del-insumo]")
        if nombre in texto(elemento(d, "[data-encabezado-del-insumo]"))
    ]
    return detalle


def _celda(renglon: str, marca: str) -> str | None:
    """Lo que dice la celda `marca` del renglón; None si el renglón no la trae."""
    hallados = elementos(renglon, marca)
    return texto(hallados[0]) if hallados else None


def _lotes(html: str, nombre: str) -> list[tuple]:
    """(lote, pedido, recibido, devuelto) de cada renglón de la tabla de lotes del insumo, como se
    leen; None en la columna que no sale."""
    return [
        (
            texto(elemento(lote, "[data-nombre]")),
            _celda(lote, "[data-pedido]"),
            _celda(lote, "[data-recibido]"),
            _celda(lote, "[data-devuelto]"),
        )
        for lote in elementos(elemento(_detalle(html, nombre), "[data-lotes]"), "[data-lote]")
    ]


def _partidas(html: str, nombre: str) -> list[tuple[str, list[tuple]]]:
    """La tabla de partidas del insumo, banda por banda: el texto de la banda y sus renglones, cada
    uno con (su partida, pedido, recibido)."""
    tabla = elemento(_detalle(html, nombre), "[data-partidas]")
    return [
        (
            texto(elemento(grupo, "[data-banda]")),
            [
                (
                    texto(elemento(r, "[data-su-partida]")),
                    _celda(r, "[data-pedido]"),
                    _celda(r, "[data-recibido]"),
                )
                for r in elementos(grupo, "[data-partida-del-insumo]")
            ],
        )
        for grupo in elementos(tabla, "[data-del-lote]")
    ]


def _renglon_de_la_partida(html: str, nombre: str, lote: str, partida: str) -> str:
    """El renglón de `partida` en la banda de `lote` de la tabla de partidas del insumo."""
    tabla = elemento(_detalle(html, nombre), "[data-partidas]")
    [grupo] = [g for g in elementos(tabla, "[data-del-lote]") if f'data-grupo="{lote}"' in g]
    [renglon] = [
        r
        for r in elementos(grupo, "[data-partida-del-insumo]")
        if texto(elemento(r, "[data-su-partida]")) == partida
    ]
    return renglon


def _lote(html: str, nombre: str, lote: str) -> str:
    """El renglón de `lote` en la tabla de lotes del insumo."""
    tabla = elemento(_detalle(html, nombre), "[data-lotes]")
    [renglon] = [
        r for r in elementos(tabla, "[data-lote]") if texto(elemento(r, "[data-nombre]")) == lote
    ]
    return renglon


def _marca(renglon: str) -> str:
    """«corto» o «completo»: la marca de lo recibido del renglón."""
    celda = elemento(renglon, "[data-recibido]")
    cortos, completos = "renglon__corto" in celda, "renglon__completo" in celda
    assert cortos != completos, celda
    return "corto" if cortos else "completo"


# La tabla de lotes.


def test_sin_recepciones_la_tabla_de_lotes_dice_lo_pedido_de_cada_lote(client, g, pedido):
    html = _pantalla(client, g.compras, pedido)

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "18 bulto", None, None),
        (E1, "7 bulto", None, None),
        (E2, "8 bulto", None, None),
        (E3, "3 bulto", None, None),
    ]
    assert columnas(elemento(_detalle(html, "Cemento gris"), "[data-lotes]")) == [
        "Lote",
        "Pedido",
    ]


@pytest.mark.parametrize(
    ("recibe", "recibido"),
    [
        (_recibe_7, ["7 bulto", "4 bulto", "3 bulto", "0 bulto"]),
        (_recibe_12, ["12 bulto", "6 bulto", "6 bulto", "0 bulto"]),
    ],
)
def test_lo_recibido_sale_en_cada_lote(client, g, pedido, almacenista, foto, recibe, recibido):
    _recibir(g, pedido, almacenista, foto, *recibe(g))

    html = _pantalla(client, g.compras, pedido)

    assert [r for _, _, r, _ in _lotes(html, "Cemento gris")] == recibido
    # Lo pedido no cambia, y sin devoluciones no sale «Devuelto».
    assert [p for _, p, _, _ in _lotes(html, "Cemento gris")] == [
        "18 bulto",
        "7 bulto",
        "8 bulto",
        "3 bulto",
    ]
    assert columnas(elemento(_detalle(html, "Cemento gris"), "[data-lotes]")) == [
        "Lote",
        "Pedido",
        "Recibido",
    ]


def test_lo_devuelto_al_proveedor_sale_en_su_lote(client, g, pedido, almacenista, foto):
    _recibe_7_y_devuelve_2(g, pedido, almacenista, foto(pedido))

    html = _pantalla(client, g.compras, pedido)

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "16 bulto", "5 bulto", "2 bulto"),
        (E1, "7 bulto", "4 bulto", "0 bulto"),
        (E2, "6 bulto", "1 bulto", "2 bulto"),
        (E3, "3 bulto", "0 bulto", "0 bulto"),
    ]
    assert columnas(elemento(_detalle(html, "Cemento gris"), "[data-lotes]")) == [
        "Lote",
        "Pedido",
        "Recibido",
        "Devuelto",
    ]


def test_los_7_bultos_que_llegan_en_recibir_se_leen_por_lote(
    client, g, pedido, almacenista, archivos_en_memoria
):
    """Por la pantalla de Recibir: el almacenista escribe 7 bultos del cemento y el servidor los
    acredita en el orden del reparto (R-1 Muros E1 4 y R-1 Muros E2 3)."""
    client.force_login(almacenista)
    recibir_por_insumo._recibir(client, pedido, archivos_en_memoria, {"Cemento gris": "7"})

    html = _pantalla(client, g.compras, pedido)

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "18 bulto", "7 bulto", None),
        (E1, "7 bulto", "4 bulto", None),
        (E2, "8 bulto", "3 bulto", None),
        (E3, "3 bulto", "0 bulto", None),
    ]


def test_los_lotes_van_en_el_orden_del_arbol_aunque_la_requisicion_mas_antigua_pida_el_ultimo(
    client, g, cemex, robledo
):
    # En el orden del reparto, el Edificio 3 de la R-1 iría primero.
    requisitar(g, (g.muros(3), "MAT-CEM", "3"))
    requisitar(g, (g.muros(1), "MAT-CEM", "2"), (g.cimentacion(2), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    pedido = _emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    html = _pantalla(client, g.compras, pedido)

    assert _lotes(html, "Cemento gris") == [
        ("Todos los lotes 3", "6 bulto", None, None),
        (E1, "2 bulto", None, None),
        (E2, "1 bulto", None, None),
        (E3, "3 bulto", None, None),
    ]


def test_sin_javascript_cada_lote_lleva_a_su_banda(client, g, pedido):
    cemento = _detalle(_pantalla(client, g.compras, pedido), "Cemento gris")

    assert nuevo_por_lote._a_donde_lleva_cada_lote(cemento) == [
        ("Todos los lotes 3", [f"{E1} 2", f"{E2} 1", f"{E3} 1"]),
        (E1, [f"{E1} 2"]),
        (E2, [f"{E2} 1"]),
        (E3, [f"{E3} 1"]),
    ]


# La tabla de partidas.


def test_cada_partida_de_un_lote_es_un_renglon_con_sus_sumas(client, g, pedido, almacenista, foto):
    _recibir(g, pedido, almacenista, foto, *_recibe_7(g))

    html = _pantalla(client, g.compras, pedido)

    assert _partidas(html, "Cemento gris") == [
        (f"{E1} 2", [("Cimentación", "2 bulto", "0 bulto"), ("Muros", "5 bulto", "4 bulto")]),
        (f"{E2} 1", [("Muros", "8 bulto", "3 bulto")]),
        (f"{E3} 1", [("Muros", "3 bulto", "0 bulto")]),
    ]
    assert columnas(elemento(_detalle(html, "Cemento gris"), "[data-partidas]")) == [
        "Partida",
        "Pedido",
        "Recibido",
    ]


@pytest.mark.parametrize(
    ("hasta", "encabezados"),
    [
        ("pedido", ["Partida", "Pedido"]),
        ("recibido", ["Partida", "Pedido", "Recibido"]),
        ("devuelto", ["Partida", "Pedido", "Recibido", "Devuelto"]),
    ],
)
def test_la_banda_de_cada_lote_abarca_todas_las_columnas_de_la_tabla_de_partidas(
    client, g, pedido, almacenista, foto, hasta, encabezados
):
    if hasta == "recibido":
        _recibir(g, pedido, almacenista, foto, *_recibe_7(g))
    elif hasta == "devuelto":
        _recibe_7_y_devuelve_2(g, pedido, almacenista, foto(pedido))

    html = _pantalla(client, g.compras, pedido)

    tabla = elemento(_detalle(html, "Cemento gris"), "[data-partidas]")
    assert columnas(tabla) == encabezados
    assert [
        re.search(r'colspan="(\d+)"', banda).group(1) for banda in elementos(tabla, "[data-banda]")
    ] == [str(len(encabezados))] * 3


def test_lo_devuelto_sale_en_la_partida_de_su_lote(client, g, pedido, almacenista, foto):
    _recibe_7_y_devuelve_2(g, pedido, almacenista, foto(pedido))

    html = _pantalla(client, g.compras, pedido)

    def devuelto(lote, partida):
        return _celda(
            _renglon_de_la_partida(html, "Cemento gris", lote, partida), "[data-devuelto]"
        )

    assert [devuelto(E1, "Muros"), devuelto(E2, "Muros"), devuelto(E3, "Muros")] == [
        "0 bulto",
        "2 bulto",
        "0 bulto",
    ]


def test_el_mismo_lugar_en_dos_requisiciones_sale_una_vez_y_sin_folio(client, g, pedido):
    html = _pantalla(client, g.compras, pedido)

    cemento = _detalle(html, "Cemento gris")
    tabla = elemento(cemento, "[data-partidas]")
    [del_e1] = [b for b in elementos(tabla, "[data-del-lote]") if f'data-grupo="{E1}"' in b]
    muros = [
        r
        for r in elementos(del_e1, "[data-partida-del-insumo]")
        if texto(elemento(r, "[data-su-partida]")) == "Muros"
    ]
    assert len(muros) == 1
    assert "R-1" not in texto(muros[0]) and "R-2" not in texto(muros[0])
    assert "R-1" not in texto(tabla) and "R-2" not in texto(tabla)
    # Control: el encabezado del cemento sí dice sus folios.
    assert [folio for folio, _ in _ligas(html, "Cemento gris")] == ["R-1", "R-2"]


@pytest.mark.parametrize(
    ("recibe", "de_muros", "de_e1", "marca"),
    [
        (_recibe_12, "4 bulto", "6 bulto", "corto"),
        (_recibe_13, "5 bulto", "7 bulto", "completo"),
    ],
)
def test_el_color_de_lo_recibido_se_decide_sobre_la_suma(
    client, g, pedido, almacenista, foto, recibe, de_muros, de_e1, marca
):
    # Con 12, el renglón de la R-1 en Muros E1 llegó entero (4 de 4); el de la R-2, nada.
    _recibir(g, pedido, almacenista, foto, *recibe(g))

    html = _pantalla(client, g.compras, pedido)

    muros = _renglon_de_la_partida(html, "Cemento gris", E1, "Muros")
    assert (_celda(muros, "[data-pedido]"), _celda(muros, "[data-recibido]")) == (
        "5 bulto",
        de_muros,
    )
    assert _marca(muros) == marca
    lote = _lote(html, "Cemento gris", E1)
    assert (_celda(lote, "[data-pedido]"), _celda(lote, "[data-recibido]")) == ("7 bulto", de_e1)
    assert _marca(lote) == marca
    # Control: Cimentación E1 llegó entera con los 12 y con los 13.
    assert _marca(_renglon_de_la_partida(html, "Cemento gris", E1, "Cimentación")) == "completo"
    # Todo el insumo, 18, sigue corto: con los 13, el lote del Edificio 1 ya no lo dice por él.
    todos = _lote(html, "Cemento gris", "Todos los lotes 3")
    assert _marca(todos) == "corto"


def test_la_partida_retirada_sigue_en_su_lote_rotulada_como_en_la_requisicion(client, g, pedido):
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    html = _pantalla(client, g.compras, pedido)

    assert _lotes(html, "Cemento gris")[3] == (E3, "3 bulto", None, None)
    [*_, (banda, renglones)] = _partidas(html, "Cemento gris")
    assert (banda, renglones) == (f"{E3} 1", [("Muros · retirada", "3 bulto", None)])
    # La requisición la rotula igual en su tabla de partidas del mismo lote.
    r2 = Requisicion.objects.get(obra=g.obra, numero=2)
    clave = re.search(r'data-lote="([^"]+)"', _lote(html, "Cemento gris", E3)).group(1)
    requisicion = client.get(
        reverse("compras:requisicion", args=[r2.pk]),
        {"insumo": g.insumo("MAT-CEM").pk, "lote": clave},
    ).text
    assert [
        texto(elemento(p, "[data-su-partida]"))
        for p in elementos(elemento(requisicion, "[data-partidas]"), "[data-partida]")
    ] == ["Muros · retirada"]


def test_el_equivalente_en_la_unidad_de_opus_se_suma_en_la_partida(
    client, g, cemex, robledo, guantes
):
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    en_kilos = [
        replace(
            r,
            unidad_de_compra=kilo,
            factor=D("0.02"),
            cantidad=r.cantidad / D("0.02"),
            precio=r.precio * D("0.02"),
        )
        if getattr(r.fila, "insumo_id", None) == g.insumo("MAT-CEM").pk
        else r
        for r in pedidos.propuesta(g.obra, cemex)
    ]
    pedido = _emitido(g, cemex, robledo, en_kilos)

    html = _pantalla(client, g.compras, pedido)

    # Muros E1: 200 kilo de la R-1 y 50 de la R-2.
    muros = _renglon_de_la_partida(html, "Cemento gris", E1, "Muros")
    assert _celda(muros, "[data-pedido]") == "250 kilo = 5 bulto"
    # La tabla de lotes va solo en la unidad del pedido.
    assert _celda(_lote(html, "Cemento gris", E1), "[data-pedido]") == "350 kilo"


# Lo que volvió a quedar por pedir.


def test_lo_que_volvio_a_quedar_por_pedir_sale_sumado_en_su_partida(
    client, g, pedido, almacenista, foto
):
    _recibir(g, pedido, almacenista, foto, (1, g.muros(1), "3"))
    recepciones.cerrar_con_faltante(g.compras, pedido)

    html = _pantalla(client, g.compras, pedido)

    def aviso(lote, partida):
        renglon = _renglon_de_la_partida(html, "Cemento gris", lote, partida)
        return [texto(a) for a in elementos(renglon, "[data-regresado]")]

    # Muros E1: 1 de la R-1 y 1 de la R-2, una sola vez.
    assert aviso(E1, "Muros") == [f"2 bulto {AVISO}."]
    assert texto(_renglon_de_la_partida(html, "Cemento gris", E1, "Muros")).count(AVISO) == 1
    assert aviso(E2, "Muros") == [f"8 bulto {AVISO}."]
    assert aviso(E1, "Cimentación") == [f"2 bulto {AVISO}."]
    assert aviso(E3, "Muros") == [f"3 bulto {AVISO}."]


def test_sin_faltante_ni_devoluciones_ningun_aviso(client, g, pedido, almacenista, foto):
    _recibir(g, pedido, almacenista, foto, *_recibe_7(g))

    html = _pantalla(client, g.compras, pedido)

    assert AVISO not in html
    assert "data-regresado" not in html
    # Control: la tabla de partidas trae sus cuatro renglones.
    assert sum(len(renglones) for _, renglones in _partidas(html, "Cemento gris")) == 4


# El encabezado del insumo y la bolsa.


def _ligas(html: str, nombre: str) -> list[tuple[str, str]]:
    """(texto, destino) de cada liga del encabezado del insumo a una requisición."""
    encabezado = elemento(_detalle(html, nombre), "[data-encabezado-del-insumo]")
    folios = elementos(encabezado, "[data-folios-del-insumo]")
    if not folios:
        return []
    return [
        (texto(a), destino)
        for destino, a in re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', folios[0], re.S)
    ]


def _a_la_requisicion(g, numero: int) -> str:
    return reverse(
        "compras:requisicion", args=[Requisicion.objects.get(obra=g.obra, numero=numero).pk]
    )


def test_el_encabezado_dice_los_folios_de_sus_requisiciones_como_ligas(client, g, pedido):
    html = _pantalla(client, g.compras, pedido)

    assert _ligas(html, "Cemento gris") == [
        ("R-1", _a_la_requisicion(g, 1)),
        ("R-2", _a_la_requisicion(g, 2)),
    ]
    assert _ligas(html, "Arena") == [("R-1", _a_la_requisicion(g, 1))]


# El folio liga solo a quien abre esa requisición (spec #753, A9): R-1 la pide el residente y
# R-2, «requisita», que abre los pedidos y edita sus requisiciones sin ver las de los demás.


@pytest.fixture
def contabilidad(g):
    return contabilidad_de_serie(g)


@pytest.fixture
def de_dos_autores(g, cemex, robledo):
    """El pedido a Cemex del caso base, emitido, con R-2 pedida por «requisita» (`g.requisita`)."""
    g.requisita = requisita(g)
    cemento_en_dos_requisiciones(g, cemex, r2_por=g.requisita)
    return _emitido(g, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def _folios(html: str, nombre: str) -> str:
    """Lo que dicen los folios del encabezado del insumo, ligas o no («R-1, R-2»)."""
    encabezado = elemento(_detalle(html, nombre), "[data-encabezado-del-insumo]")
    return texto(elemento(encabezado, "[data-folios-del-insumo]")).replace(" ,", ",")


@pytest.mark.parametrize("quien", ["compras", "direccion"])
def test_a_quien_abre_las_dos_requisiciones_el_encabezado_le_liga_cada_folio(
    client, g, de_dos_autores, quien
):
    html = _pantalla(client, getattr(g, quien), de_dos_autores)

    assert _folios(html, "Cemento gris") == "R-1, R-2"
    assert _ligas(html, "Cemento gris") == [
        ("R-1", _a_la_requisicion(g, 1)),
        ("R-2", _a_la_requisicion(g, 2)),
    ]
    assert _ligas(html, "Arena") == [("R-1", _a_la_requisicion(g, 1))]


def test_a_contabilidad_el_encabezado_le_dice_los_folios_sin_ligas(
    client, g, de_dos_autores, contabilidad
):
    html = _pantalla(client, contabilidad, de_dos_autores)

    assert _folios(html, "Cemento gris") == "R-1, R-2"  # control: los folios sí salen
    assert _folios(html, "Arena") == "R-1"
    assert _ligas(html, "Cemento gris") == []
    assert _ligas(html, "Arena") == []
    assert _a_la_requisicion(g, 1) not in html
    assert _a_la_requisicion(g, 2) not in html


def test_a_requisita_el_encabezado_le_liga_solo_la_suya(client, g, de_dos_autores):
    html = _pantalla(client, g.requisita, de_dos_autores)

    assert _folios(html, "Cemento gris") == "R-1, R-2"
    assert _ligas(html, "Cemento gris") == [("R-2", _a_la_requisicion(g, 2))]
    assert _folios(html, "Arena") == "R-1"
    assert _ligas(html, "Arena") == []
    assert _a_la_requisicion(g, 1) not in html


@pytest.mark.parametrize("quien", ["contabilidad", "compras"])
def test_el_pedido_lee_una_vez_los_roles_de_quien_lo_abre(
    client, g, de_dos_autores, contabilidad, quien
):
    usuario = contabilidad if quien == "contabilidad" else g.compras
    client.force_login(usuario)

    with anotar_consultas() as consultas:
        respuesta = client.get(reverse("compras:pedido", args=[de_dos_autores.pk]))

    assert respuesta.status_code == 200
    assert roles_leidos(consultas, de=usuario) == 1
    assert _folios(respuesta.text, "Cemento gris") == "R-1, R-2"  # control: preguntó por las dos


def test_un_articulo_de_la_bolsa_sigue_con_una_sola_tabla(client, g, pedido, guantes):
    html = _pantalla(client, g.compras, pedido)

    del_articulo = _detalle(html, "Guantes de carnaza")
    assert elementos(del_articulo, "[data-lotes]") == []
    tabla = elemento(del_articulo, "[data-partidas]")
    assert columnas(tabla) == ["Artículo", "Pedido"]
    [renglon] = elementos(tabla, "[data-renglon-del-insumo]")
    assert guantes.folio in texto(renglon) and "2 par" in texto(renglon)
    assert _ligas(html, "Guantes de carnaza") == []
    assert "/requisiciones/" not in del_articulo
    # Control: el cemento sí lleva su tabla de lotes y sus ligas.
    cemento = _detalle(html, "Cemento gris")
    assert len(elementos(cemento, "[data-lotes]")) == 1
    assert len(_ligas(html, "Cemento gris")) == 2


def test_el_detalle_ya_no_tiene_un_ancla_por_renglon_de_pedido(client, g, pedido):
    html = _pantalla(client, g.compras, pedido)

    for renglon in pedido.renglones.all():
        assert f'id="renglon-{renglon.pk}"' not in html
    # Control: las partidas siguen en la pantalla.
    assert sum(len(renglones) for _, renglones in _partidas(html, "Cemento gris")) == 4


def test_la_pantalla_lee_una_sola_vez_las_recepciones_del_pedido(
    client, g, pedido, almacenista, foto
):
    _recibir(g, pedido, almacenista, foto, *_recibe_7(g))
    client.force_login(g.compras)

    with CaptureQueriesContext(connection) as consultas:
        html = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    # La lista de sus recepciones ya dice si tiene: a lo más queda la pregunta de
    # `pedidos.cancelable`.
    si_tiene = [
        c["sql"]
        for c in consultas.captured_queries
        if c["sql"].startswith('SELECT 1 AS "a" FROM "compras_recepcion"')
    ]
    assert len(si_tiene) <= 1, si_tiene
    # Control: con recepciones, el pedido se puede cerrar con faltante.
    assert reverse("compras:cerrar_pedido", args=[pedido.pk]) in html
