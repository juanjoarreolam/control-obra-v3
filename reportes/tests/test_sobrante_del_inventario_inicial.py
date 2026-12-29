"""El sobrante del inventario inicial de un insumo con compras previas es material de ellas (#782,
enmienda del 2026-11-26 del ADR 0016): el reporte de costo se lo descuenta a sus compras previas, al
importe con que entró al almacén y hasta lo comprado, repartido entre ellas por su importe, y lo
cuenta cuando sale. El cuadre del almacén lo saca de sus ajustes netos.

La arena (MAT-ARE, m3; costo de Opus 300) tiene dos compras previas del 14 ago 2026: 10 m3 a 300
en Muros del Edificio 1 (3,000) y 30 m3 a 400 sin partida (12,000), 15,000 a 375 el m3. El almacén
no tiene arena registrada. El martes 6 oct se cierra el inventario inicial con 8 m3 contados:
entran como sobrante a 375 (3,000). El martes 20 oct salen los 8 m3 a Muros del Edificio 1.

    al        Materiales y equipo  Sin partida  Ajustes netos  En almacén  Consumido
    5 oct     3,000                12,000       0              0           15,000
    19 oct    2,400                9,600        0              3,000       12,000
    20 oct    5,400                9,600        0              0           15,000

Por importe, Muros del Edificio 1 pierde 600 y lo sin partida 2,400; por cantidad serían 750 y
2,250.
"""

import datetime
import re
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse

from almacen import conteos, salidas
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from compras import previas
from reportes import costo, notas
from reportes.tests import test_costo as base
from reportes.tests import test_costo_por_semana as por_semana
from reportes.tests.test_costo import HOY, _el_dia
from reportes.tests.test_excel import _bloque, _filas, _leido, _libro, _numero
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
almacenista, cabo, cemex, robledo, foto, rh = (
    base.almacenista,
    base.cabo,
    base.cemex,
    base.robledo,
    base.foto,
    base.rh,
)
por_semanas = por_semana.por_semanas  # con faltante: un bulto de cemento que no se contó

# Las notas de la spec (Textos): las compras previas van sin lo que de ellas seguía en el almacén.
NOTA_SIN_PARTIDA = (
    "Lo que Opus no pone en ninguna partida de control, frente al consumo sin partida: el "
    "faltante del inventario inicial y las compras previas que no la llevan, sin lo que de ellas "
    "seguía en el almacén al hacer el inventario inicial. No se comparan."
)
NOTA_DEL_REAL = (
    "El real de cada partida es lo que consumió del almacén (salidas menos devoluciones, más las "
    "compras previas con esa partida y lote, sin lo que de ellas seguía en el almacén al hacer el "
    "inventario inicial) y lo devengado por su contratista; "
)
MENOS = "Menos lo que seguía en el almacén al hacer el inventario inicial"

LUNES_5 = datetime.date(2026, 10, 5)
MARTES_6 = datetime.date(2026, 10, 6)
MIERCOLES_7 = datetime.date(2026, 10, 7)
LUNES_19 = datetime.date(2026, 10, 19)
EN_AGOSTO = datetime.date(2026, 8, 14)
MEXICO = ZoneInfo("America/Mexico_City")


def _previa(g, cantidad, precio, partida=None, *, clave="MAT-ARE", unidad="m3") -> None:
    datos = {"clave": clave, "cantidad": cantidad, "unidad": unidad, "precio": precio}
    if partida is not None:
        datos["partida"] = partida
    previas.guardar(g.compras, g.obra, {**datos, "fecha": EN_AGOSTO})


def _las_de_la_arena(g) -> None:
    _previa(g, 10, 300, g.muros(1))  # 3,000
    _previa(g, 30, 400)  # 12,000, sin partida


def _inventario_inicial(g, almacenista, contado: dict[str, str]) -> None:
    """Cierra el inventario inicial con lo `contado` ({clave: cantidad en su unidad de Opus}) de
    insumos que el almacén no tenía registrados."""
    conteo = conteos.crear_inventario_inicial(almacenista, g.obra)
    for clave, cantidad in contado.items():
        conteos.contar(
            conteo.creado_por,
            conteos.agregar(conteo.creado_por, conteo, g.insumo(clave)),
            D(cantidad),
        )
    hacer_inventario_inicial(almacenista, conteo)


def _sale_la_arena(g, almacenista, cabo, cantidad="8") -> None:
    salidas.registrar(almacenista, g.insumo("MAT-ARE"), g.muros(1), D(cantidad), recibe=cabo)


def _materiales(obra, al) -> tuple:
    """El real de Materiales y equipo y el de Sin partida de control al día `al`."""
    reporte = costo.de_la_obra(obra, al, con_bolsa=True)
    return reporte.por_tipo[0].real, reporte.sin_partida.real


def _cuadre(obra, al) -> tuple:
    """Las seis cifras del cuadre del almacén al día `al`, en su orden; antes, que cierra."""
    c = costo.de_la_obra(obra, al, con_bolsa=True).cuadre
    assert c.comprado + c.compras_previas + c.traspasos + c.ajustes - c.en_almacen == c.consumido
    return c.comprado, c.compras_previas, c.traspasos, c.ajustes, c.en_almacen, c.consumido


@pytest.fixture
def arena(g, almacenista, cabo, time_machine):
    """El caso base: las compras previas, el inventario inicial del martes 6 y la salida del 20."""
    _el_dia(time_machine, MARTES_6)
    _las_de_la_arena(g)
    _inventario_inicial(g, almacenista, {"MAT-ARE": "8"})
    _el_dia(time_machine, HOY)
    _sale_la_arena(g, almacenista, cabo)
    return g


@pytest.mark.parametrize(
    ("al", "materiales_y_equipo", "sin_partida"),
    [
        (LUNES_5, D("3000"), D("12000")),  # antes del cierre: las compras previas enteras
        (MARTES_6, D("2400"), D("9600")),  # el día del cierre ya descuenta
        (LUNES_19, D("2400"), D("9600")),  # por cantidad serían 2,250 y 9,750
        (HOY, D("5400"), D("9600")),  # salidos los 8 m3: 15,000, lo comprado
    ],
)
def test_las_compras_previas_pierden_el_sobrante_repartido_por_su_importe(
    arena, al, materiales_y_equipo, sin_partida
):
    assert _materiales(arena.obra, al) == (materiales_y_equipo, sin_partida)


@pytest.mark.parametrize(
    ("cierre", "materiales_y_equipo", "sin_partida"),
    [
        # El lunes 5 a las 23:30 de la Ciudad de México (el 6 a las 5:30 en UTC): ya descuenta.
        (datetime.datetime(2026, 10, 5, 23, 30, tzinfo=MEXICO), D("2400"), D("9600")),
        # El martes 6 a las 00:30: al 5 aún no se había cerrado.
        (datetime.datetime(2026, 10, 6, 0, 30, tzinfo=MEXICO), D("3000"), D("12000")),
    ],
)
def test_el_descuento_cuenta_desde_la_fecha_local_del_cierre(
    g, almacenista, time_machine, cierre, materiales_y_equipo, sin_partida
):
    time_machine.move_to(cierre, tick=False)
    _las_de_la_arena(g)
    _inventario_inicial(g, almacenista, {"MAT-ARE": "8"})

    assert _materiales(g.obra, LUNES_5) == (materiales_y_equipo, sin_partida)
    assert _cuadre(g.obra, LUNES_5)[3] == 0  # «Más ajustes netos»: el sobrante sale el mismo día


def test_las_compras_previas_de_otro_insumo_no_pierden_nada(arena):
    _previa(arena, 10, 210.5, arena.muros(1), clave="MAT-CEM", unidad="bulto")  # 2,105

    # 2,105 del cemento, sin inventario, más 3,000 de la arena menos sus 600.
    assert _materiales(arena.obra, LUNES_19)[0] == D("4505")


def test_con_mas_contado_que_comprado_se_descuenta_lo_comprado(g, almacenista, cabo, time_machine):
    _el_dia(time_machine, MARTES_6)
    _las_de_la_arena(g)
    _inventario_inicial(g, almacenista, {"MAT-ARE": "50"})  # a 375: 18,750
    _el_dia(time_machine, HOY)
    _sale_la_arena(g, almacenista, cabo, "50")

    assert _materiales(g.obra, LUNES_19) == (0, 0)  # se descuentan los 15,000 comprados
    # Lo que pasó de lo comprado (3,750) sigue en los ajustes netos.
    assert _cuadre(g.obra, LUNES_19) == (0, D("15000"), 0, D("3750"), D("18750"), 0)
    assert _materiales(g.obra, HOY) == (D("18750"), 0)  # los 50 m3 cuentan al salir


def test_las_compras_previas_capturadas_despues_del_cierre_pierden_lo_que_valio_el_sobrante(
    g, almacenista, cabo, time_machine
):
    _el_dia(time_machine, MARTES_6)
    _inventario_inicial(g, almacenista, {"MAT-ARE": "8"})  # al costo de Opus, 300: 2,400
    _el_dia(time_machine, MIERCOLES_7)
    _las_de_la_arena(g)
    _el_dia(time_machine, HOY)
    _sale_la_arena(g, almacenista, cabo)  # a 300

    # Se descuentan 2,400: Muros del Edificio 1 pierde 480 y lo sin partida 1,920.
    assert _materiales(g.obra, LUNES_19) == (D("2520"), D("10080"))
    # 15,000, lo comprado; al precio de las compras previas se descontarían 3,000 (14,400).
    assert _materiales(g.obra, HOY) == (D("4920"), D("10080"))


def test_las_partes_del_descuento_suman_exacto_lo_descontado(g, almacenista, time_machine):
    _el_dia(time_machine, MARTES_6)
    for partida in (g.muros(1), g.muros(2), None):
        _previa(g, 1, 200, partida, clave="MAT-CEM", unidad="bulto")  # 600 en tres
    _inventario_inicial(g, almacenista, {"MAT-CEM": "0.5"})  # a 200: 100

    materiales_y_equipo, sin_partida = _materiales(g.obra, LUNES_19)
    cuadre = _cuadre(g.obra, LUNES_19)

    assert (notas.pesos(materiales_y_equipo), notas.pesos(sin_partida)) == ("$333.33", "$166.67")
    assert materiales_y_equipo + sin_partida == D("500")  # entre las tres, 100 exactos
    assert (cuadre[3], cuadre[5]) == (0, D("500"))  # «Más ajustes netos» y «Consumido»


def test_con_precio_periodico_se_descuenta_el_importe_del_movimiento_sin_redondear(
    g, almacenista, cabo, time_machine
):
    _el_dia(time_machine, MARTES_6)
    _previa(g, 10, 300, g.muros(1))  # 3,000
    _previa(g, 20, 400)  # 8,000: 11,000 a 366.6666666667 el m3
    _inventario_inicial(g, almacenista, {"MAT-ARE": "8"})
    _el_dia(time_machine, HOY)
    _sale_la_arena(g, almacenista, cabo)

    (sobrante,) = conteos.sobrantes_del_inventario_inicial([g.obra]).values()
    assert sobrante.importe == D("2933.3333333336")
    assert _cuadre(g.obra, LUNES_19)[3] == 0  # a centavos quedaría en 0.0033333336
    assert sum(_materiales(g.obra, HOY)) == D("11000")  # a centavos, 11,000.0033333336


def test_el_sobrante_de_un_insumo_sin_compras_previas_sigue_en_los_ajustes(
    g, almacenista, time_machine
):
    _el_dia(time_machine, MARTES_6)
    _las_de_la_arena(g)
    _inventario_inicial(g, almacenista, {"MAT-ARE": "8", "MAT-CEM": "5"})  # cemento a 200: 1,000

    assert _materiales(g.obra, LUNES_19) == (D("2400"), D("9600"))
    # «Más ajustes netos», «Menos lo que queda en almacén» y «Consumido».
    assert _cuadre(g.obra, LUNES_19)[3:] == (D("1000"), D("4000"), D("12000"))


def test_el_sobrante_de_un_conteo_fisico_no_se_descuenta_y_sigue_en_los_ajustes(
    g, almacenista, time_machine
):
    """Tras el inventario inicial (8 m3 a 375), un conteo físico cuenta 10 m3 el miércoles 7 y se
    autoriza: sus 2 m3 de sobrante entran al promedio (750) y no son de las compras previas."""
    _el_dia(time_machine, MARTES_6)
    _las_de_la_arena(g)
    _inventario_inicial(g, almacenista, {"MAT-ARE": "8"})
    _el_dia(time_machine, MIERCOLES_7)
    fisico = conteos.crear(almacenista, g.obra)
    conteos.contar(
        fisico.creado_por, conteos.agregar(fisico.creado_por, fisico, g.insumo("MAT-ARE")), D("10")
    )
    conteos.terminar(almacenista, fisico)
    conteos.autorizar(g.direccion, fisico)

    # Se descuentan los 3,000 del inventario inicial; con los 750, serían 2,250 y 9,000.
    assert _materiales(g.obra, LUNES_19) == (D("2400"), D("9600"))
    # «Más ajustes netos», «Menos lo que queda en almacén» y «Consumido».
    assert _cuadre(g.obra, LUNES_19)[3:] == (D("750"), D("3750"), D("12000"))


@pytest.mark.parametrize(
    ("al", "cuadre"),
    [
        (LUNES_19, (0, D("15000"), 0, 0, D("3000"), D("12000"))),  # hoy: ajustes 3,000
        (HOY, (0, D("15000"), 0, 0, 0, D("15000"))),  # hoy: consumido 18,000
    ],
)
def test_el_cuadre_saca_el_sobrante_descontado_de_los_ajustes_netos(arena, al, cuadre):
    assert _cuadre(arena.obra, al) == cuadre


def _url(vista, obra, al) -> str:
    return f"{reverse(vista, args=[obra.pk])}?al={al:%Y-%m-%d}"


def _junto(html: str) -> str:
    return " ".join(html.split())


def test_la_pantalla_y_el_excel_del_cuadre_siguen_con_sus_seis_renglones(client, arena):
    client.force_login(arena.direccion)

    html = client.get(_url("reportes:obra", arena.obra, LUNES_19)).text
    filas = _filas(_libro(client.get(_url("reportes:obra_excel", arena.obra, LUNES_19))))

    esperado = [
        ("Comprado, sin IVA", "$0.00"),
        ("Más compras previas", "$15,000.00"),
        ("Más traspasos netos (recibidos menos enviados)", "$0.00"),
        ("Más ajustes netos", "$0.00"),
        ("Menos lo que queda en almacén", "$3,000.00"),
        ("Consumido", "$12,000.00"),
    ]
    en_pantalla = elemento(html, "[data-cuadre]")
    pares = [
        (_junto(rotulo), _junto(re.sub("<[^>]+>", "", monto)))
        for rotulo, monto in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", en_pantalla, re.S)
    ]
    assert pares == esperado
    en_excel = [_leido(f[:2], [1]) for f in _bloque(filas, "Cuadre del almacén")]
    assert en_excel[:-1] == [(r, D(m.strip("$").replace(",", ""))) for r, m in esperado]
    assert en_excel[-1][0] == "Pagado de pedidos, con IVA"  # al lado, como en la pantalla


@pytest.mark.parametrize(("al", "real"), [(LUNES_19, D("2400")), (HOY, D("5400"))])
def test_por_partida_muros_del_edificio_1_pierde_su_parte(arena, al, real):
    reporte = costo.por_partida(arena.obra, al, con_bolsa=True)

    (muros,) = [f for f in reporte.partidas if f.partida == arena.muros(1)]
    assert muros.real == real  # hoy, 3,000 y 6,000


@pytest.mark.parametrize(
    ("al", "real", "en_pantalla"),
    [(LUNES_19, D("2400"), "$2,400.00"), (HOY, D("5400"), "$5,400.00")],
)
def test_por_partida_la_pantalla_y_el_excel_leen_el_mismo_descuento(
    client, arena, al, real, en_pantalla
):
    """La pantalla por partida y su Excel dicen el real de Muros del Edificio 1 sin su parte del
    sobrante (sin descuento, 3,000 y 6,000; por cantidad, 2,250 y 5,250) (revisión de #781, P9)."""
    client.force_login(arena.direccion)

    html = client.get(_url("reportes:partidas", arena.obra, al)).text
    filas = _filas(_libro(client.get(_url("reportes:partidas_excel", arena.obra, al))))

    (fila,) = [
        f
        for f in elementos(html, "[data-fila-de-partida]")
        if "Muros · Entrega de Edificio 1" in elemento(f, "[data-nombre-de-la-partida]")
    ]
    assert _junto(re.sub("<[^>]+>", "", elemento(fila, "[data-etiqueta='Real']"))) == en_pantalla
    encabezado = next(f for f in filas if f[0] == "Partida de control")
    (del_excel,) = [
        f for f in _bloque(filas, "Partida de control") if f[0] == "Muros · Entrega de Edificio 1"
    ]
    assert _numero(del_excel[encabezado.index("Real")]) == real


def test_por_semana_antes_de_la_app_lleva_lo_comprado_sin_lo_que_seguia_en_el_almacen(arena):
    reporte = costo.por_semana(arena.obra, HOY, con_bolsa=True)

    antes = reporte.antes_de_la_app
    assert (antes.compras_previas, antes.descontado, antes.real) == (
        D("15000"),
        D("3000"),
        D("12000"),
    )
    assert [(f.semana and f.semana.inicio, f.real) for f in reporte.filas] == [
        (None, D("12000")),
        (LUNES_19, D("3000")),  # la salida de los 8 m3
    ]
    obra = costo.de_la_obra(arena.obra, HOY, con_bolsa=True)
    assert reporte.filas[-1].real_acumulado == obra.total.real == D("15000")


def test_la_fila_de_antes_de_la_app_dice_cuanto_seguia_en_el_almacen(client, arena):
    client.force_login(arena.direccion)

    html = client.get(_url("reportes:semanas", arena.obra, HOY)).text

    antes = _junto(elementos(html, "[data-fila-de-semana]")[0])
    assert (
        "frente a las compras previas ($15,000.00, menos $3,000.00 que seguían en el almacén al "
        "hacer el inventario inicial), la nómina previa ($0.00)"
    ) in antes


def test_con_faltante_antes_de_la_app_no_descuenta_ni_lo_dice(client, por_semanas):
    client.force_login(por_semanas.direccion)

    reporte = costo.por_semana(por_semanas.obra, HOY, con_bolsa=True)
    html = client.get(_url("reportes:semanas", por_semanas.obra, HOY)).text

    antes = reporte.antes_de_la_app
    assert (antes.compras_previas, antes.descontado, antes.inventario_inicial) == (
        D("2705"),
        0,
        D("200"),
    )
    antes = _junto(elemento(html, "[data-antes-de-la-app]"))
    assert "frente a las compras previas ($2,705.00), la nómina previa ($3,000.00)" in antes
    assert "menos" not in antes


def test_el_excel_por_semana_dice_lo_que_seguia_en_el_almacen_tras_las_compras_previas(
    client, arena
):
    client.force_login(arena.direccion)

    filas = _filas(_libro(client.get(_url("reportes:semanas_excel", arena.obra, HOY))))

    bloque = [_leido(f[:2], [1]) for f in _bloque(filas, "Antes de la app", "Importe")]
    i = bloque.index(("Compras previas", D("15000")))
    assert bloque[i + 1] == (MENOS, D("3000"))


def test_con_faltante_el_excel_por_semana_lleva_el_renglon_en_cero(client, por_semanas):
    client.force_login(por_semanas.direccion)

    filas = _filas(_libro(client.get(_url("reportes:semanas_excel", por_semanas.obra, HOY))))

    bloque = [_leido(f[:2], [1]) for f in _bloque(filas, "Antes de la app", "Importe")]
    i = bloque.index(("Compras previas", D("2705")))
    assert bloque[i + 1] == (MENOS, 0)


def test_las_notas_dicen_que_las_compras_previas_van_sin_lo_que_seguia_en_el_almacen(client, arena):
    client.force_login(arena.direccion)

    obra = client.get(_url("reportes:obra", arena.obra, HOY)).text
    partidas = client.get(_url("reportes:partidas", arena.obra, HOY)).text
    de_la_obra = _filas(_libro(client.get(_url("reportes:obra_excel", arena.obra, HOY))))
    por_partida = _filas(_libro(client.get(_url("reportes:partidas_excel", arena.obra, HOY))))

    assert NOTA_SIN_PARTIDA in _junto(elemento(obra, "[data-renglon-sin-partida]"))
    (sin_partida,) = [f for f in de_la_obra if f[0] == notas.SIN_PARTIDA_DE_CONTROL]
    assert sin_partida[-1] == NOTA_SIN_PARTIDA
    assert _junto(elemento(partidas, "[data-nota-del-real]")).count(NOTA_DEL_REAL) == 1
    del_pie = [f[1] for f in _bloque(por_partida, "Reporte de costo") if f[0] == "Nota"]
    assert [nota for nota in del_pie if nota.startswith(NOTA_DEL_REAL)] != []
