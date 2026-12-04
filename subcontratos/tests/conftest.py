"""Lo común de las pruebas de los contratos con contratistas: una obra con el prototipo
sintético de cuatro niveles («Muro PB» a «Muro N3») en tres edificios, con control de obra,
residente y dirección; `accesos` le suma un presupuesto de urbanización, sin lotes; `el_c1` y
`el_c2`, los contratos del caso base de la spec #805. O, en vez del prototipo, el caso base de la
spec #824 (`muro_n1`, `utiles.muro_n1_y_escaleras`), con su destajo D-1 y su subcontrato S-1."""

import datetime
from decimal import Decimal

import pytest

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    de_otro_archivo,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
)
from subcontratos.tests.utiles import (
    FIERRO,
    HERRERIA,
    con_alcance,
    con_rol,
    contrato,
    del_c2,
    del_caso_base,
    publicar_muro_n1,
)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def residente(obra):
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", obra)
    return usuario


@pytest.fixture
def direccion(obra):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", obra)
    return usuario


@pytest.fixture
def otro_residente(obra):
    usuario = crear_usuario("otro-residente")
    asignar(usuario, "residente", obra)
    return usuario


@pytest.fixture
def contabilidad_de_serie(obra):
    usuario = crear_usuario("contabilidad-de-serie")
    asignar(usuario, "contabilidad", obra)
    return usuario


@pytest.fixture
def gerente(obra, direccion):
    """El «gerente» de la spec #805: un rol a la medida, «Gerente de obra», que ve, edita y
    autoriza contratos con contratistas y ve costos, sin ser dirección."""
    return con_rol(
        obra,
        direccion,
        "Gerente de obra",
        "subcontratos.ver",
        "subcontratos.editar",
        "subcontratos.autorizar",
        "costos.ver",
    )


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=3)


@pytest.fixture
def muros(presupuesto):
    """Las posiciones por nombre: «Muro PB» … «Muro N3»."""
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


@pytest.fixture
def accesos(obra, control, presupuesto):
    """Un presupuesto de urbanización, «Accesos», en la misma obra que el de vivienda: no tiene
    lotes y sus posiciones son los Edificios 1 y 2."""
    urbanizacion = publicar_sintetico(
        obra, de_otro_archivo("Accesos"), nivel_de_lotificacion=None
    ).presupuesto
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, n) for n in (10, 20)])
    return urbanizacion


@pytest.fixture
def el_c1(obra, control, direccion, muros, time_machine):
    """El C-1 del caso base de la spec #805 (`utiles.del_caso_base`), nuevo, con su anticipo de
    30 000 del 5 oct: lo dan de alta y lo autorizan el 6 oct al mediodía (las 18:00 en UTC), la
    hora en que se queda la prueba."""
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
    return del_caso_base(obra, control, direccion, muros)


@pytest.fixture
def el_c2(obra, control, direccion, muros, el_c1):
    """El C-2 del caso base (`utiles.del_c2`), que ya iba, con el mismo anticipo: el mismo día y
    a la misma hora que el C-1."""
    return del_c2(obra, control, direccion, muros)


@pytest.fixture
def otra_obra(direccion):
    """Una segunda obra, con su control de obra y un edificio, donde dirección también autoriza."""
    obra = crear_obra("Valle del Sur")
    control = crear_usuario("control-valle")
    asignar(control, "control-de-obra", obra)
    asignar(direccion, "direccion", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=1)
    muros = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    return obra, control, muros


@pytest.fixture
def muro_n1(obra, control):
    """El caso base de la spec #824 publicado en la obra (`utiles.publicar_muro_n1`): sus
    posiciones por nombre."""
    return publicar_muro_n1(obra, control)


@pytest.fixture
def d1(obra, control, muro_n1):
    """El destajo D-1 del caso base: «Fierro» en los Edificios 1 y 3 a $3,200."""
    destajo = contrato(obra, control, tipo="destajo")
    return con_alcance(destajo, muro_n1[FIERRO], Decimal("3200"), 1, 3)


@pytest.fixture
def s1(obra, control, muro_n1):
    """El subcontrato S-1 del caso base: «Fierro» en el Edificio 2 a $15,000."""
    return con_alcance(contrato(obra, control, HERRERIA), muro_n1[FIERRO], Decimal("15000"), 2)
