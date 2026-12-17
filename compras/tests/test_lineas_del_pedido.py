"""Las líneas del pedido (spec #129, ticket #130): cada una da lo emitido, lo que sigue pedido
(en cantidad y en importe sin IVA) y lo recibido neto, y de cada pedido se sabe si tuvo
recepciones. Todo sale para varios pedidos a la vez en un número fijo de consultas
(`insumo_del_pedido.lineas_de_varios`).

Los datos comunes, en la obra sintética (`arboleda`), a nombre de Constructora Ejemplar y a
Materiales Prueba, todo al 16 % de IVA. Los insumos del sintético hacen de los del caso (el tubo es
la arena, el codo y la abrazadera la revolvedora, a precios distintos, y el cemento es el cemento);
a sus renglones de pedido se les pone la descripción del caso.

- PE-412, emitido: L1 «Tubo PVC 4 pulg» a 392.00, en dos renglones de dos requisiciones (10 y 6),
  recibidas las 16 y devueltas 4 del de 6; L2 «Codo PVC 4 pulg», 10 a 45.50, recibidas y devueltas
  las 10; L3 «Cemento gris 50 kg», 12 a 245.50, recibido en dos recepciones (4 y 5) y devueltos 3;
  L4, el artículo «Cinta de aislar» de la bolsa, 8 a 38.75, recibidas 5 y devueltas 2; L5
  «Abrazadera 4 pulg» a 33.3350, en dos renglones de 1 de dos requisiciones, sin recibir.
- PE-413, cerrado: tubo, 5 a 392.00, recibidas y devueltas las 5.
- PE-414, emitido: tubo, 8 a 392.00, sin recepciones.
- PE-415, emitido: tubo, 3 a 392.00, recibidas las 3.
- PE-416, cerrado con faltante: tubo, 20 a 392.00, recibidas 14 y faltante de 6.
- PE-417, emitido: tubo, 10 a 392.00 con 2 de excedente (lo por pedir era 8), recibidas las 10 y
  devueltas 3: 2 consumen el excedente y solo 1 vuelve a quedar por pedir.
"""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import bolsa, devoluciones, empresas, pedidos, proveedores, recepciones
from compras.insumo_del_pedido import lineas_de_varios
from compras.models import RenglonDePedido
from compras.tests import test_recepciones as base
from compras.tests.utiles import MOTIVO_DEL_EXCEDENTE, requisitar
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db

g, almacenista, foto = base.g, base.almacenista, base.foto

TUBO = "Tubo PVC 4 pulg"
CODO = "Codo PVC 4 pulg"
CEMENTO = "Cemento gris 50 kg"
CINTA = "Cinta de aislar"
ABRAZADERA = "Abrazadera 4 pulg"

# El insumo del sintético que hace de cada uno.
_CLAVE = {TUBO: "MAT-ARE", CODO: "EQ-REV", CEMENTO: "MAT-CEM", ABRAZADERA: "EQ-REV"}


@dataclass
class Caso:
    pe412: object
    pe413: object
    pe414: object
    pe415: object
    pe416: object
    pe417: object

    @property
    def todos(self) -> list:
        return [self.pe412, self.pe413, self.pe414, self.pe415, self.pe416, self.pe417]


@pytest.fixture
def ejemplar():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Ejemplar", clave="CEJ", rfc="EJE000101AA1"
    )


@pytest.fixture
def materiales(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Materiales Prueba")


def _renglon(requisicion, nombre: str, cantidad: str, precio: str, **opciones):
    """El renglón del pedido de `nombre` desde su renglón en `requisicion`."""
    fila = requisicion.renglones.get(insumo__clave=_CLAVE[nombre])
    return nombre, pedidos.Renglon(fila, D(cantidad), D(precio), **opciones)


def _emitir(g, materiales, ejemplar, *con_nombre):
    """El pedido de esos (nombre, `pedidos.Renglon`), emitido, con la descripción de cada uno."""
    pedido = pedidos.crear(
        g.compras, g.obra, materiales, ejemplar, [renglon for _, renglon in con_nombre]
    )
    for (nombre, _), creado in zip(con_nombre, pedido.renglones.order_by("pk"), strict=True):
        RenglonDePedido.objects.filter(pk=creado.pk).update(descripcion=nombre)
    return pedido


def _de(pedido, nombre: str) -> list:
    return list(pedido.renglones.filter(descripcion=nombre).order_by("pk"))


def _recibir(almacenista, foto, pedido, cantidades: dict):
    return recepciones.recibir(
        almacenista,
        pedido,
        {renglon: D(cantidad) for renglon, cantidad in cantidades.items()},
        ficha_de_la_foto=foto(pedido),
    )


def _devolver(almacenista, recepcion, cantidades: dict):
    devoluciones.devolver(
        almacenista,
        recepcion,
        {recepcion.renglones.get(renglon=r): D(c) for r, c in cantidades.items()},
        motivo="Llegó dañado",
    )


def _tubo(g, materiales, ejemplar, cantidad: str, **opciones):
    """Un pedido de tubo a 392.00, de su propia requisición (de `por_pedir` o de `cantidad`)."""
    por_pedir = opciones.pop("por_pedir", cantidad)
    requisicion = requisitar(g, (g.muros(1), _CLAVE[TUBO], por_pedir))
    return _emitir(
        g, materiales, ejemplar, _renglon(requisicion, TUBO, cantidad, "392.00", **opciones)
    )


def _pe412(g, almacenista, foto, materiales, ejemplar):
    primera = requisitar(
        g,
        (g.muros(1), _CLAVE[TUBO], "10"),
        (g.muros(1), _CLAVE[CODO], "11"),
        (g.muros(1), _CLAVE[CEMENTO], "12"),
    )
    segunda = requisitar(g, (g.muros(2), _CLAVE[TUBO], "6"), (g.muros(2), _CLAVE[ABRAZADERA], "1"))
    tercera = requisitar(g, (g.muros(3), _CLAVE[ABRAZADERA], "1"))
    cinta = bolsa.pedir(g.residente, g.obra, CINTA, "pz", D("8"))
    # El codo sale de los 11 de la primera, pidiendo 10: no la completa.
    pedido = _emitir(
        g,
        materiales,
        ejemplar,
        _renglon(primera, TUBO, "10", "392.00"),
        _renglon(segunda, TUBO, "6", "392.00"),
        _renglon(primera, CODO, "10", "45.50"),
        _renglon(primera, CEMENTO, "12", "245.50"),
        (CINTA, pedidos.Renglon(cinta, D("8"), D("38.75"))),
        _renglon(segunda, ABRAZADERA, "1", "33.3350"),
        _renglon(tercera, ABRAZADERA, "1", "33.3350"),
    )
    de_10, de_6 = _de(pedido, TUBO)
    [codo], [cemento], [cinta] = _de(pedido, CODO), _de(pedido, CEMENTO), _de(pedido, CINTA)
    primera_recepcion = _recibir(
        almacenista, foto, pedido, {de_10: "10", de_6: "6", codo: "10", cemento: "4", cinta: "5"}
    )
    segunda_recepcion = _recibir(almacenista, foto, pedido, {cemento: "5"})
    _devolver(almacenista, primera_recepcion, {de_6: "4", codo: "10", cinta: "2"})
    _devolver(almacenista, segunda_recepcion, {cemento: "3"})
    return pedido


@pytest.fixture
def caso(g, almacenista, foto, materiales, ejemplar) -> Caso:
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    pe412 = _pe412(g, almacenista, foto, materiales, ejemplar)

    pe413 = _tubo(g, materiales, ejemplar, "5")
    [tubo] = _de(pe413, TUBO)
    _devolver(almacenista, _recibir(almacenista, foto, pe413, {tubo: "5"}), {tubo: "5"})

    pe414 = _tubo(g, materiales, ejemplar, "8")

    pe415 = _tubo(g, materiales, ejemplar, "3")
    _recibir(almacenista, foto, pe415, {_de(pe415, TUBO)[0]: "3"})

    pe416 = _tubo(g, materiales, ejemplar, "20")
    _recibir(almacenista, foto, pe416, {_de(pe416, TUBO)[0]: "14"})
    recepciones.cerrar_con_faltante(g.compras, pe416, "Ya no tiene")

    pe417 = _tubo(
        g,
        materiales,
        ejemplar,
        "10",
        por_pedir="8",
        excedente=D("2"),
        motivo_del_excedente=MOTIVO_DEL_EXCEDENTE,
    )
    [tubo] = _de(pe417, TUBO)
    _devolver(almacenista, _recibir(almacenista, foto, pe417, {tubo: "10"}), {tubo: "3"})
    [renglon] = _de(pe417, TUBO)
    # La premisa: de las 3 que dejaron de contar, solo 1 volvió a quedar por pedir.
    assert (renglon.regresada, renglon.vuelta_al_origen) == (D("3"), D("1"))
    return Caso(pe412, pe413, pe414, pe415, pe416, pe417)


def _linea(caso: Caso, pedido, nombre: str):
    """La línea `nombre` de `pedido`, leídos todos los pedidos del caso juntos."""
    [linea] = [
        linea
        for linea in lineas_de_varios(caso.todos)[pedido.pk].lineas
        if linea.descripcion == nombre
    ]
    return linea


def _cifras(linea) -> tuple:
    return (linea.emitido, linea.sigue_pedido, linea.importe_que_sigue_pedido)


# Lo emitido y lo que sigue pedido, en cantidad y en importe sin IVA.


@pytest.mark.parametrize(
    ("nombre", "cifras"),
    [
        # Dos renglones de 10 y 6, con 4 que dejaron de contar en el de 6: no 16 ni 6,272.00.
        (TUBO, (D("16"), D("12"), D("4704.00"))),
        # Devuelta por completo: sigue en la lista, en cero.
        (CODO, (D("10"), D("0"), D("0.00"))),
        (CEMENTO, (D("12"), D("9"), D("2209.50"))),
        # El artículo de la bolsa es su propia línea.
        (CINTA, (D("8"), D("6"), D("232.50"))),
        # 33.34 por renglón: no 66.67, que saldría de redondear la línea entera.
        (ABRAZADERA, (D("2"), D("2"), D("66.68"))),
    ],
    ids=["L1", "L2", "L3", "L4", "L5"],
)
def test_cada_linea_de_pe412_da_lo_emitido_y_lo_que_sigue_pedido(caso, nombre, cifras):
    assert _cifras(_linea(caso, caso.pe412, nombre)) == cifras


def test_pe412_da_sus_cinco_lineas_y_la_devuelta_entera_no_desaparece(caso):
    lineas = lineas_de_varios([caso.pe412])[caso.pe412.pk].lineas

    assert sorted(linea.descripcion for linea in lineas) == sorted(
        [TUBO, CODO, CEMENTO, CINTA, ABRAZADERA]
    )
    [de_l1] = [linea for linea in lineas if linea.descripcion == TUBO]
    assert len(de_l1.renglones) == 2


@pytest.mark.parametrize(
    ("pedido", "cifras"),
    [
        # Sin nada que haya dejado de contar, lo que sigue pedido es lo emitido.
        ("pe414", (D("8"), D("8"), D("3136.00"))),
        # El faltante al cerrar también lo baja: no 20 ni 7,840.00.
        ("pe416", (D("20"), D("14"), D("5488.00"))),
        # Resta las 3 que dejaron de contar, no solo la que volvió: no 9 ni 3,528.00.
        ("pe417", (D("10"), D("7"), D("2744.00"))),
    ],
)
def test_lo_que_sigue_pedido_del_tubo(caso, pedido, cifras):
    assert _cifras(_linea(caso, getattr(caso, pedido), TUBO)) == cifras


# Lo recibido neto.


@pytest.mark.parametrize(
    ("nombre", "neto"),
    [
        # 16 recibidas en sus dos renglones menos 4 devueltas: no 16 ni lo de un solo renglón.
        (TUBO, D("12")),
        # Dos recepciones de 4 y 5, con 3 devueltos.
        (CEMENTO, D("6")),
        (CINTA, D("3")),
        (CODO, D("0")),
        (ABRAZADERA, D("0")),
    ],
    ids=["L1", "L3", "L4", "L2", "L5"],
)
def test_lo_recibido_neto_de_cada_linea_de_pe412(caso, nombre, neto):
    assert _linea(caso, caso.pe412, nombre).recibido_neto == neto


@pytest.mark.parametrize(
    ("pedido", "neto"),
    [
        # Lo que dejó de contar por el faltante no se resta de lo recibido: no 8.
        ("pe416", D("14")),
        # 10 recibidas menos 3 devueltas, aunque solo 1 volvió a quedar por pedir.
        ("pe417", D("7")),
    ],
)
def test_lo_recibido_neto_del_tubo(caso, pedido, neto):
    assert _linea(caso, getattr(caso, pedido), TUBO).recibido_neto == neto


def test_dos_pedidos_con_el_mismo_insumo_leidos_juntos_no_suman_lo_del_otro(caso):
    juntos = lineas_de_varios([caso.pe412, caso.pe415])

    def del_tubo(pedido):
        [linea] = [i for i in juntos[pedido.pk].lineas if i.descripcion == TUBO]
        return linea.recibido_neto

    assert (del_tubo(caso.pe412), del_tubo(caso.pe415)) == (D("12"), D("3"))


# Si tuvo recepciones: por su existencia, no por el monto.


@pytest.mark.parametrize(
    ("pedido", "neto", "tuvo"),
    [
        # Una recepción devuelta por completo.
        ("pe413", D("0"), True),
        # El control: el mismo 0, sin recepciones.
        ("pe414", D("0"), False),
        ("pe416", D("14"), True),
    ],
)
def test_si_el_pedido_tuvo_recepciones_no_lo_decide_el_monto(caso, pedido, neto, tuvo):
    elegido = getattr(caso, pedido)
    del_pedido = lineas_de_varios(caso.todos)[elegido.pk]

    assert [linea.recibido_neto for linea in del_pedido.lineas] == [neto]
    assert del_pedido.tuvo_recepciones is tuvo


def test_pe412_tuvo_recepciones_aunque_l5_no_haya_recibido_nada(caso):
    assert _linea(caso, caso.pe412, ABRAZADERA).recibido_neto == D("0")
    assert lineas_de_varios([caso.pe412])[caso.pe412.pk].tuvo_recepciones is True


# Las mismas consultas, sean cuantos sean los renglones y los pedidos.


def _consultas(pedidos_a_leer) -> int:
    with CaptureQueriesContext(connection) as consultas:
        lineas_de_varios(pedidos_a_leer)
    return len(consultas)


def _de_la_bolsa(g, materiales, ejemplar, articulos: int):
    """Un pedido de tubo (de dos requisiciones) y `articulos` de la bolsa, a 1.00 cada uno."""
    primera = requisitar(g, (g.muros(1), _CLAVE[TUBO], "2"))
    segunda = requisitar(g, (g.muros(2), _CLAVE[TUBO], "3"))
    de_la_bolsa = [
        (
            f"Artículo {n}",
            pedidos.Renglon(
                bolsa.pedir(g.residente, g.obra, f"Artículo {n}", "pz", D("2")), D("2"), D("1.00")
            ),
        )
        for n in range(articulos)
    ]
    return _emitir(
        g,
        materiales,
        ejemplar,
        _renglon(primera, TUBO, "2", "392.00"),
        _renglon(segunda, TUBO, "3", "392.00"),
        *de_la_bolsa,
    )


def _recibir_y_devolver_algo(almacenista, foto, pedido):
    """Recibe todo y devuelve 1 de cada renglón de pk par."""
    renglones = list(pedido.renglones.order_by("pk"))
    recepcion = _recibir(almacenista, foto, pedido, {r: r.cantidad for r in renglones})
    _devolver(almacenista, recepcion, {r: "1" for r in renglones if r.pk % 2 == 0})


def test_un_pedido_de_3_renglones_y_uno_de_100_se_leen_en_las_mismas_consultas(
    g, almacenista, foto, materiales, ejemplar
):
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    chico = _de_la_bolsa(g, materiales, ejemplar, 1)
    grande = _de_la_bolsa(g, materiales, ejemplar, 98)
    assert (chico.renglones.count(), grande.renglones.count()) == (3, 100)
    for pedido in (chico, grande):
        _recibir_y_devolver_algo(almacenista, foto, pedido)

    assert _consultas([chico]) == _consultas([grande])
    # Y lo leído es lo de cada uno: el tubo recibido entero, con 1 devuelto si su pk es par.
    for pedido in (chico, grande):
        [tubo] = [i for i in lineas_de_varios([pedido])[pedido.pk].lineas if i.descripcion == TUBO]
        devueltos = sum(1 for r in tubo.renglones if r.pk % 2 == 0)
        assert tubo.recibido_neto == D("5") - devueltos


def test_1_pedido_y_8_pedidos_se_leen_en_las_mismas_consultas_con_las_mismas_cifras(
    g, caso, materiales, ejemplar
):
    otros = [_tubo(g, materiales, ejemplar, "4"), _tubo(g, materiales, ejemplar, "7")]
    ocho = [*caso.todos, *otros]
    assert len(ocho) == 8

    assert _consultas([caso.pe412]) == _consultas(ocho)

    def cifras(lineas) -> list[tuple]:
        return [(*_cifras(i), i.recibido_neto) for i in lineas.lineas]

    juntos = lineas_de_varios(ocho)
    for pedido in ocho:
        assert cifras(juntos[pedido.pk]) == cifras(lineas_de_varios([pedido])[pedido.pk])
    [tubo] = [i for i in juntos[caso.pe412.pk].lineas if i.descripcion == TUBO]
    assert (tubo.sigue_pedido, tubo.recibido_neto) == (D("12"), D("12"))
