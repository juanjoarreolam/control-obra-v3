"""El catálogo de unidades para la ventana «Otra unidad…»: qué nombres se parecen, los parecidos
de un nombre nuevo y la búsqueda, que dice si el insumo ya tiene cada unidad."""

from decimal import Decimal as D

import pytest

from almacen import unidades
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import crear_obra, crear_usuario


@pytest.mark.parametrize(
    ("uno", "otro"),
    [
        ("KG", "KGS"),  # una «S» al final, aunque el más corto tenga 2
        ("PZ", "pzes"),  # una «ES» al final
        ("TON", "Tonelada"),  # uno empieza con el otro, y el más corto tiene 3
        ("SACO", "saca"),  # 4 o más, una letra cambiada
        ("CUBETA", "CUBTA"),  # 4 o más, una letra quitada
        ("LITRO", "LITTRO"),  # 4 o más, una letra puesta
        ("LTS", "LTRS"),  # el más largo tiene 4: una letra puesta, aunque el corto tenga 3
        ("BTO", "BLTO"),
    ],
)
def test_se_parecen(uno, otro):
    assert unidades.se_parecen(uno, otro)
    assert unidades.se_parecen(otro, uno)


@pytest.mark.parametrize(
    ("uno", "otro"),
    [
        ("pza.", "PZA"),  # el mismo nombre no es un parecido
        ("Lítro", "LITRO"),
        ("TO", "TONELADA"),  # empieza con el otro, pero el más corto tiene 2
        ("PZA", "PZE"),  # una letra cambiada, pero los dos tienen 3
        ("M3", "M2"),
        ("CAJA", "CAJON"),  # dos letras
        ("BULTO", "BALDE"),
    ],
)
def test_no_se_parecen(uno, otro):
    assert not unidades.se_parecen(uno, otro)
    assert not unidades.se_parecen(otro, uno)


@pytest.fixture
def arboleda():
    return crear_obra("Arboleda")


@pytest.fixture
def compras():
    return crear_usuario("compras")


@pytest.mark.django_db
def test_un_nombre_nuevo_trae_los_parecidos_del_catalogo_tambien_los_de_opus(arboleda, compras):
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    _insumo(arboleda, "MAT-ARE", "m3")
    unidades.definir(compras, cemento, "CAJA", D("0.05"))
    unidades.definir(compras, cemento, "Cajas", D("0.25"))

    assert unidades.parecidos("cajaa") == ["CAJA", "Cajas"]
    # Una unidad de Opus está en el catálogo aunque nadie la haya capturado.
    assert unidades.parecidos("Tons.") == ["ton"]
    # Uno que ya está en el catálogo no tiene parecidos: es él.
    assert unidades.parecidos("caja.") == []
    assert unidades.parecidos("TON") == []


def _encontrados(texto, insumo):
    return [(e.nombre, e.de_opus, e.unidad) for e in unidades.buscar(texto, insumo)]


@pytest.mark.django_db
def test_la_busqueda_dice_si_el_insumo_ya_tiene_cada_unidad(arboleda, compras):
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    arena = _insumo(arboleda, "MAT-ARE", "m3")
    cemento_fresnos = _insumo(crear_obra("Fresnos"), "MAT-CEM", "Ton.")
    cemento_en_kilos = _insumo(crear_obra("Mezquital"), "MAT-CEM", "kg")
    pza = unidades.definir(compras, cemento_fresnos, "PZA", D("0.00672"))
    paquete = unidades.definir(compras, cemento_en_kilos, "PAQUETE", D("25"))
    unidades.definir(compras, arena, "ATADO", D("0.4"))

    # Contienen «T», primero los que empiezan con ella; la de Opus de otro insumo también está.
    assert _encontrados("t", cemento) == [
        ("ton", True, None),
        ("ATADO", False, None),
        ("PAQUETE", False, None),
    ]
    # El PZA de Fresnos le aplica (la misma clave y la misma unidad de Opus); el paquete, no.
    assert _encontrados("Pz.", cemento) == [("PZA", False, pza)]
    assert _encontrados("p", cemento) == [("PAQUETE", False, None), ("PZA", False, pza)]
    assert _encontrados("p", cemento_en_kilos) == [
        ("PAQUETE", False, paquete),
        ("PZA", False, None),
    ]
    assert _encontrados("k", cemento) == [("kg", False, None)]


@pytest.mark.django_db
def test_la_busqueda_trae_a_lo_mas_veinte_primero_los_que_empiezan_con_lo_escrito(
    arboleda, compras
):
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    empiezan = [f"CAJA {n:02}" for n in range(1, 13)]
    contienen = [f"BOCA {n:02}" for n in range(1, 13)]
    for nombre in contienen + empiezan:
        unidades.agregar_nombre(compras, nombre, obra=arboleda)

    encontrados = [e.nombre for e in unidades.buscar("ca", cemento)]

    assert encontrados == empiezan + contienen[:8]
    # Con más letras, los que quedan.
    assert [e.nombre for e in unidades.buscar("boca", cemento)] == contienen
