"""Unidades de compra: por insumo y obra, con factor a la unidad de Opus y con historial."""

from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import requisiciones, saldo
from compras.tests.utiles import arboleda

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def test_dar_de_alta_y_cambiar_una_unidad_queda_en_su_historial(g):
    cemento = g.insumo("MAT-CEM")

    kilo = unidades.definir(g.residente, cemento, "kilo", D("0.02"))
    unidades.cambiar_factor(g.compras, kilo, D("0.025"), obra=g.obra)

    # Leída de la base: el objeto en memoria ya trae el factor nuevo aunque no se guarde.
    assert [str(u) for u in unidades.de(cemento)] == ["1 kilo = 0.025 bulto"]
    assert [(c.quien, c.descripcion) for c in kilo.cambios.all()] == [
        (g.compras, "Cambió 1 kilo de 0.02 a 0.025 bulto."),
        (g.residente, "Dio de alta 1 kilo = 0.02 bulto."),
    ]
    assert unidades.de(cemento) == [kilo]


def test_no_hay_dos_unidades_con_el_mismo_nombre_para_un_insumo(g):
    unidades.definir(g.residente, g.insumo("MAT-CEM"), "Kilo", D("0.02"))

    with pytest.raises(unidades.UnidadRechazada, match="ya existe"):
        unidades.definir(g.compras, g.insumo("MAT-CEM"), "KILO", D("0.025"))
    with pytest.raises(unidades.UnidadRechazada, match="mayor que cero"):
        unidades.definir(g.compras, g.insumo("MAT-ARE"), "bote", D("0"))


def test_cada_renglon_guarda_el_factor_con_que_se_capturo(g):
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("50"), unidad=kilo
    )

    unidades.cambiar_factor(g.compras, kilo, D("0.025"), obra=g.obra)

    renglon.refresh_from_db()
    assert (renglon.unidad, renglon.factor, renglon.cantidad_en_opus) == ("kilo", D("0.02"), D("1"))
    requisiciones.enviar(g.residente, requisicion)
    assert saldo.de(g.muros(1), g.insumo("MAT-CEM")).por_requisitar == D("3")


def test_repartir_100_kilos_entre_tres_lotes_respeta_lo_que_falta_en_cada_uno(g):
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    # De 4 bultos (200 kilos) por lote ya se requisitaron 150, 170 y 180 kilos.
    previa = requisiciones.crear(g.residente, g.obra)
    for edificio, kilos in ((1, "150"), (2, "170"), (3, "180")):
        requisiciones.agregar(
            previa, [g.muros(edificio)], g.insumo("MAT-CEM"), D(kilos), unidad=kilo
        )
    requisiciones.enviar(g.residente, previa)
    requisicion = requisiciones.crear(g.residente, g.obra)

    renglones = requisiciones.agregar(
        requisicion,
        [g.muros(1), g.muros(2), g.muros(3)],
        g.insumo("MAT-CEM"),
        D("100"),
        unidad=kilo,
    )

    assert [(r.partida, r.cantidad, r.unidad) for r in renglones] == [
        (g.muros(1), D("50"), "kilo"),
        (g.muros(2), D("30"), "kilo"),
        (g.muros(3), D("20"), "kilo"),
    ]
