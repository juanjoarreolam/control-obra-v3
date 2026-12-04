"""Saldo por requisitar: explosión de la partida de control menos lo ya requisitado."""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from almacen.cifras import cifra
from almacen.unidades import Unidad
from compras import requisiciones, saldo
from compras.tests.utiles import arboleda
from presupuesto import partidas, vigente
from presupuesto.models import Insumo
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    MALLA,
    con_muros_de_conceptos,
    concepto_del_muro,
    muros_dentro_de_la_cimentacion,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _por_requisitar(g, partida, clave, **opciones):
    return saldo.de(partida, g.insumo(clave), **opciones).por_requisitar


def test_sin_requisiciones_el_saldo_es_la_explosion_de_la_partida(g):
    saldos = saldo.saldos([g.muros(1)])

    por_clave = {g.insumo_por_pk(i).clave: s.explosion for (_, i), s in saldos.items()}
    assert por_clave == {"MAT-ARE": D("0.8"), "MAT-CEM": D("4"), "EQ-REV": D("2")}


def test_lo_enviado_descuenta_del_saldo_de_su_partida_y_lote_y_de_nadie_mas(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1.5"))

    # El borrador solo descuenta para quien lo está armando.
    assert _por_requisitar(g, g.muros(1), "MAT-CEM") == D("4")
    assert _por_requisitar(g, g.muros(1), "MAT-CEM", borrador=requisicion) == D("2.5")

    requisiciones.enviar(g.residente, requisicion)

    assert _por_requisitar(g, g.muros(1), "MAT-CEM") == D("2.5")
    assert _por_requisitar(g, g.muros(2), "MAT-CEM") == D("4")
    assert (
        _por_requisitar(g, g.cimentacion(1), "MAT-CEM")
        == saldo.de(g.cimentacion(1), g.insumo("MAT-CEM")).explosion
    )


def test_lo_cancelado_o_rechazado_deja_de_descontar(g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento, arena = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1")
    ) + requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-ARE"), D("0.5"))
    requisiciones.enviar(g.residente, requisicion)

    requisiciones.cancelar_renglon(g.residente, cemento, "Ya no se necesita")
    requisiciones.rechazar_renglon(g.compras, arena, "Hay en almacén")

    assert _por_requisitar(g, g.muros(1), "MAT-CEM") == D("4")
    assert _por_requisitar(g, g.muros(1), "MAT-ARE") == D("0.8")


def test_un_insumo_fuera_de_la_explosion_de_la_partida_tiene_saldo_cero(g):
    clavo = Insumo.objects.create(
        obra=g.obra, clave="MAT-CLA", descripcion="Clavo", unidad="kg", tipo=1, costo=40
    )
    assert saldo.de(g.muros(1), clavo).por_requisitar == 0

    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], clavo, D("2"), motivo="Cimbra")
    requisiciones.enviar(g.residente, requisicion)

    assert saldo.de(g.muros(1), clavo).por_requisitar == D("-2")


def _requisitable_por_clave(g, saldos):
    """La explosión sumada por clave de insumo, de todas las partidas de `saldos`."""
    total = {}
    for (_, insumo), uno in saldos.items():
        clave = g.insumo_por_pk(insumo).clave
        total[clave] = total.get(clave, D(0)) + uno.explosion
    return total


def test_una_partida_dentro_de_otra_no_ofrece_dos_veces_su_explosion(g):
    cimentacion = saldo.saldos([g.cimentacion(1)])
    obra = _requisitable_por_clave(g, saldo.saldos(vigente.partidas(g.presupuesto)))

    # Una versión mete «Muros» del Edificio 1 dentro de su «Cimentación», las dos partidas.
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())

    # Cimentación ya no cuenta lo de Muros: eso se ofrece una sola vez, en Muros.
    assert saldo.saldos([g.cimentacion(1)]) == cimentacion
    assert saldo.de(g.muros(1), g.insumo("MAT-CEM")).explosion == D("4")
    # Sumando todas las partidas, cada insumo se ofrece lo mismo que antes de anidarlas.
    assert _requisitable_por_clave(g, saldo.saldos(vigente.partidas(g.presupuesto))) == obra


def test_el_saldo_del_fierro_de_un_muro_partido_es_la_explosion_de_la_malla_sin_el_concreto():
    # Un muro partido en sus tres conceptos (ADR 0018), en dos lotes: en N1 la malla explota en
    # 100 pza de MAT-MALLA y el concreto en 100 m3 de MAT-CONC; la cimbra es mano de obra.
    g = arboleda(contenido=con_muros_de_conceptos(2), con_partidas=False)
    control = get_user_model().objects.get(username="control")  # el de `arboleda`
    conceptos = [concepto_del_muro(1, 1, cual) for cual in (CIMBRA, MALLA, CONCRETO)]
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, c) for c in conceptos])
    elegidas = {(p.renglon.opus_id, p.lote.nombre): p for p in vigente.partidas(g.presupuesto)}
    fierro, colado = (
        elegidas[(concepto_del_muro(1, 1, cual), "Entrega de Edificio 1")]
        for cual in (MALLA, CONCRETO)
    )
    fierro_del_2 = elegidas[(concepto_del_muro(2, 1, MALLA), "Entrega de Edificio 2")]
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [fierro], g.insumo("MAT-MALLA"), D("30"))
    requisiciones.enviar(g.residente, requisicion)

    assert {
        g.insumo_por_pk(i).clave: (s.explosion, s.por_requisitar)
        for (_, i), s in saldo.saldos([fierro]).items()
    } == {"MAT-MALLA": (D("100"), D("70"))}
    assert saldo.de(fierro, g.insumo("MAT-CONC")).por_requisitar == 0
    # Control: el concreto sí es del colado, y la malla del Edificio 2 sigue entera.
    assert saldo.de(colado, g.insumo("MAT-CONC")).por_requisitar == D("100")
    assert saldo.de(fierro_del_2, g.insumo("MAT-MALLA")).por_requisitar == D("100")


# La lectura del saldo partida por partida (spec #753, A1): lo que a cada partida le queda a
# menos de 0.0001 de cero cuenta 0; la suma se lee con el mismo umbral y está agotada si no llega
# a 0.0001. Lo que se lee, como lo escribe la pantalla (`cifra`).


def _se_lee(*quedan: str) -> tuple[str, bool]:
    lectura = saldo.lectura(D(q) for q in quedan)
    return cifra(lectura.se_lee), lectura.agotado


@pytest.mark.parametrize(
    ("quedan", "se_lee"),
    [
        (["0.00004"], ("0", True)),
        # Sumadas antes de leer serían 0.00012: «0.0001», no agotada (el último caso).
        (["0.00004"] * 3, ("0", True)),
        (["0.0001"], ("0.0001", False)),
        (["0.00009"], ("0", True)),
        (["-0.00004", "-0.00005"], ("0", True)),
        (["-0.0001"], ("-0.0001", True)),
        # Lo rebasado resta.
        (["-2", "4"], ("2", False)),
        (["-2", "0.00004"], ("-2", True)),
        # Sin leer la suma, «-0» y «0.0001» en color de agotado.
        (["-2.00003", "2"], ("0", True)),
        (["-2", "2.00007"], ("0", True)),
        # Sumadas antes, 0.00329: «0.0033».
        (["0.00007"] * 47, ("0", True)),
        # Control: un solo saldo con lo que sumarían las tres de 0.00004 y las 47 de 0.00007.
        (["0.00012"], ("0.0001", False)),
        (["0.00329"], ("0.0033", False)),
    ],
)
def test_la_lectura_cuenta_0_lo_que_a_cada_partida_le_queda_a_menos_de_0_0001(quedan, se_lee):
    assert _se_lee(*quedan) == se_lee


# En una unidad de compra (spec #753, A2): lo que suman las partes del «Máx» de cada lote en ella,
# hacia abajo; lo rebasado de un lote desde 0.0001 resta, convertido, y la suma baja a 4 decimales.
# Queda bajo cero solo si en la de Opus se lee bajo cero. 1 kilo = 0.02 bulto; 1 caja = 7 bulto.

KILO, CAJA = Unidad("kilo", D("0.02")), Unidad("caja", D("7"))


@pytest.mark.parametrize(
    ("quedan", "en_kilo", "en_caja"),
    [
        # Un resto menor a 0.0001 cuenta su parte del «Máx».
        (["0.00004"], "0.002", "0"),
        # Convertida la suma de una vez, «0.0002 caja».
        (["0.00044"] * 3, "0.066", "0"),
        # Un rebase menor a 0.0001 cuenta 0: convertido, «-0.002 kilo» y «-0 caja».
        (["-0.00004"], "0", "0"),
        # Desde 0.0001 resta: -0.0000142857 caja baja a -0.0001.
        (["-0.0001"], "-0.005", "-0.0001"),
        # Lo que en la de Opus se lee «0» no se lee bajo cero: las sumas dan -0.0015 kilo y
        # -0.0000186 caja.
        (["-2.00003", "2"], "0", "0"),
        (["-0.0001", "0.0001"], "0", "0"),
        # Lo rebasado resta de las partes del «Máx» (0.5714 caja), sin redondear: 0.2856 caja.
        (["-2", "4"], "100", "0.2856"),
        # Junto a un rebase, un resto cuenta su parte, y un rebase menor a 0.0001 cuenta 0 (contado,
        # -100.002 kilo).
        (["-2", "0.00004"], "-99.998", "-0.2858"),
        (["-2", "-0.00004"], "-100", "-0.2858"),
    ],
)
def test_en_una_unidad_de_compra_se_lee_lo_que_suman_las_partes_del_max(quedan, en_kilo, en_caja):
    quedan = [D(q) for q in quedan]

    assert cifra(saldo.se_lee_en(KILO, quedan)) == en_kilo
    assert cifra(saldo.se_lee_en(CAJA, quedan)) == en_caja
