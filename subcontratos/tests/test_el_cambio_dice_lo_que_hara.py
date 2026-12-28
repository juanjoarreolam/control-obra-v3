"""El cambio por autorizar dice lo que la autorización haría hoy (spec #841, ticket #850): de cada
partida que entra, su lote de hoy, el paso validado hoy en él y lo que suma al monto, de la misma
revisión con que se autoriza (`contratos.plan_del_cambio`). Si una versión movió la partida de
lote después de proponerlo, lo dice junto al lote: «(se propuso en …)».

El caso base: el C-1, autorizado, con IVA de 16 % y retención de 5 %, tiene «Muros» en Entrega
de Edificio 1 a $2,000.00 por lote, sin avance: su monto es $2,000.00. «Barda» es una partida sin
réplicas en Entrega de Edificio 1, con 50 % validado. Control de obra propone el Cambio 1: mete
«Barda» a $1,000.00 por lote. «La versión» pasa «Barda» a Entrega de Edificio 2, donde no tiene
capturas; «la captura de 25 %» es una de «Barda» ahí, validada después de la versión.

Si hoy la autorización lo rechazaría (ticket #851), el cambio lo dice debajo de lo que propone:
«Hoy no se autorizaría: …», con el mensaje con que la autorización lo rechaza, primero el de la
revisión y luego el del saldo inicial de avance abierto si mete partidas.

En el prototipo de cuatro niveles, el Edificio 1 trae además «Muros» (renglón 1050) y «Barda»
(1060), que ningún otro edificio tiene: elegidas ahí, no tienen réplicas."""

import datetime
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from avance import saldo_inicial
from avance.tests.utiles import el_maistro
from presupuesto import partidas
from presupuesto.tests.utiles import (
    NIVELES_DE_CUATRO,
    con_edificios,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
)
from subcontratos import contratos, pantallas
from subcontratos.models import CambioAlContrato, ContratoConContratista, EstadoDeCambio
from subcontratos.tests.utiles import (
    HERRERIA,
    anticipo_por_cambio,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    detalle,
    en_lotes,
)
from tests.a_la_hora import a_las
from tests.elementos import elemento, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

MUROS, BARDA = 1050, 1060  # sus renglones de Opus, en el Edificio 1
DEL_1 = {1: (*NIVELES_DE_CUATRO, "Muros", "Barda")}
SIN_LA_VERSION = "sin-la-version"
CON_LA_VERSION = "con-la-version"
CON_LA_CAPTURA = "con-la-version-y-la-captura-de-25"
ENTRA_CON_LA_CAPTURA = (
    "Entra «Barda» en Entrega de Edificio 2 (se propuso en Entrega de Edificio 1) · desde 25 % hoy "
    "a $1,000.00 por lote: suma $750.00 al monto"
)
LO_PROPUESTO = "Entra «Barda» en Entrega de Edificio 1 a $1,000.00 por lote"
SALE_MUROS = "Sale «Muros» de Entrega de Edificio 1"
MURO_N1_AL_2 = "Entra «Muro N1» en Entrega de Edificio 2 a $300.00 por lote: suma $300.00 al monto"
# Los escenarios de `no_se_autorizaria`, uno por razón: cada uno, el nombre del fixture que lo arma.
PENDIENTE = "barda_pendiente"
YA_ESTA = "otro_cambio_ya_metio_barda"
EN_EL_C2 = "el_c2_tomo_barda"
SIN_EL_ANTICIPO = "otro_cambio_ya_quito_el_anticipo"
YA_SALIO = "otro_cambio_ya_saco_muros"
ESCENARIOS = [PENDIENTE, YA_ESTA, EN_EL_C2, SIN_EL_ANTICIPO, YA_SALIO]
LA_LINEA = "[data-hoy-no-se-autorizaria]"
SALDO_ABIERTO = (
    "La obra tiene abierto su saldo inicial de avance: el avance base de cada lote aún no se "
    "conoce. Se autoriza cuando control de obra lo cierre."
)


def _hoy(time_machine, dia: int):
    """Las 22 h de ese día de octubre en la obra: en UTC ya es el siguiente."""
    a_las(time_machine, datetime.date(2026, 10, dia), 22)


def _deja_a_barda_pendiente(obra):
    """Publica una versión que mete «Barda» dentro de «Muro N3» del Edificio 1: queda pendiente
    para control de obra."""
    publicar_sintetico(obra, con_edificios(3, formas=DEL_1, movidos={BARDA: 1040}))


@pytest.fixture
def presupuesto(obra, control):
    """El prototipo de cuatro niveles con «Muros» y «Barda» en el Edificio 1, elegidas ahí."""
    elegido = prototipo_de_cuatro_niveles(obra, control, edificios=3, formas=DEL_1)
    partidas.elegir(control, elegido, [renglon_de_opus(elegido, i) for i in (MUROS, BARDA)])
    return elegido


@pytest.fixture
def capturar(archivos_en_memoria, residente, obra):
    def a_paso(cargos, paso):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, cargos, paso, maistro=el_maistro(obra)
        )

    return a_paso


def _el_c1_autorizado(obra, control, direccion, muros) -> ContratoConContratista:
    """El C-1 del caso base, autorizado hoy: «Muros» en Entrega de Edificio 1 a $2,000.00."""
    elegido = con_alcance(contrato(obra, control), muros["Muros"], D("2000"), 1)
    autorizado(elegido, control, direccion)
    return elegido


@pytest.fixture
def c1(obra, control, direccion, muros, capturar, time_machine):
    """El C-1 del caso base, autorizado el día 5; el día 6, «Barda» va al 50 % en el Edificio 1."""
    _hoy(time_machine, 5)
    elegido = _el_c1_autorizado(obra, control, direccion, muros)
    _hoy(time_machine, 6)
    capturar(en_lotes(muros["Barda"], 1), 50)
    return elegido


@pytest.fixture
def cambio_1(control, c1, muros, time_machine):
    """El Cambio 1, que control de obra propone el día 7: mete «Barda» a $1,000.00 por lote."""
    _hoy(time_machine, 7)
    barda = muros["Barda"]
    return contratos.proponer_cambio(
        control, c1, "Entra Barda", contratos.Entra(barda.clave, barda.partidas, D("1000"))
    )


@pytest.fixture
def escenario(request, obra, capturar, cambio_1, time_machine):
    """Lo que pasa después de proponer el Cambio 1: nada, la versión el día 8, o además la
    captura de 25 % el día 9. Las pruebas siguen el día 9."""
    if request.param != SIN_LA_VERSION:
        _hoy(time_machine, 8)
        publicar_sintetico(obra, con_edificios(3, formas=DEL_1, movidos={BARDA: 2000}))
    _hoy(time_machine, 9)
    if request.param == CON_LA_CAPTURA:
        capturar([partida_de_opus(BARDA)], 25)
    return request.param


def _bloque(client, quien, cambio) -> str:
    """El HTML del bloque del cambio en la pantalla del contrato, como lo ve `quien`."""
    return elemento(detalle(client, quien, cambio.contrato), f"#cambio-{cambio.pk}")


def _el_cambio(client, quien, cambio) -> str:
    """El texto del bloque del cambio, como lo lee `quien`."""
    return texto(_bloque(client, quien, cambio))


# El cambio por autorizar dice el lote, el paso y el monto con que la autorización metería la
# partida hoy, y eso es lo que queda al autorizarlo.


@pytest.mark.parametrize(
    "escenario, dice",
    [
        (
            SIN_LA_VERSION,
            "Entra «Barda» en Entrega de Edificio 1 · desde 50 % hoy a $1,000.00 por lote: "
            "suma $500.00 al monto",
        ),
        (
            CON_LA_VERSION,
            "Entra «Barda» en Entrega de Edificio 2 (se propuso en Entrega de Edificio 1) a "
            "$1,000.00 por lote: suma $1,000.00 al monto",
        ),
        (CON_LA_CAPTURA, ENTRA_CON_LA_CAPTURA),
    ],
    indirect=["escenario"],
)
def test_el_cambio_por_autorizar_dice_el_lote_el_paso_y_el_monto_con_que_entraria_hoy(
    client, direccion, cambio_1, escenario, dice
):
    lo_que_dice = _el_cambio(client, direccion, cambio_1)

    assert dice in lo_que_dice
    assert ("desde" in lo_que_dice) == (escenario != CON_LA_VERSION)


@pytest.mark.parametrize(
    "escenario, lote, base, monto",
    [
        (CON_LA_VERSION, "Entrega de Edificio 2", 0, D("3000")),
        (CON_LA_CAPTURA, "Entrega de Edificio 2", 25, D("2750")),
        (SIN_LA_VERSION, "Entrega de Edificio 1", 50, D("2500")),  # control
    ],
    indirect=["escenario"],
)
def test_al_autorizarlo_el_alcance_y_el_monto_quedan_como_el_cambio_decia(
    c1, direccion, cambio_1, escenario, lote, base, monto
):
    assert contratos.monto(c1) == D("2000")

    contratos.autorizar_cambio(direccion, cambio_1)

    de_barda = next(r for r in contratos.alcance(c1) if r.nombre == "Barda")
    assert [(f.lote.nombre, f.paso_base) for f in de_barda.partidas] == [(lote, base)]
    assert contratos.monto(c1) == monto


@pytest.mark.parametrize(
    "escenario, lote, paso, cuenta",
    [
        (CON_LA_VERSION, "Entrega de Edificio 2", 0, D("1000")),
        (CON_LA_CAPTURA, "Entrega de Edificio 2", 25, D("750")),
        (SIN_LA_VERSION, "Entrega de Edificio 1", 50, D("500")),  # control
    ],
    indirect=["escenario"],
)
def test_el_plan_dice_el_lote_de_hoy_el_paso_y_lo_que_cuenta_lo_que_entra(
    cambio_1, escenario, lote, paso, cuenta
):
    plan = contratos.plan_del_cambio(cambio_1)

    (barda,) = plan.entran
    assert (barda.partida.nombre, barda.lote.nombre) == ("Barda", lote)
    assert (barda.paso, barda.precio, barda.cuenta) == (paso, D("1000"), cuenta)
    assert plan.rechazo == ""


def test_con_varios_lotes_la_aclaracion_va_junto_al_lote_que_cambio(
    client, obra, control, direccion, c1, muros, time_machine
):
    """Una versión pasa «Muro N1» del Edificio 2 al 4, que la versión crea sin el suyo: ahí queda
    sola, sin pendiente; la del 3 no se mueve."""
    n1 = muros["Muro N1"]
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control, c1, "Entra Muro N1", contratos.Entra(n1.clave, en_lotes(n1, 2, 3), D("300"))
    )
    _hoy(time_machine, 8)
    publicar_sintetico(obra, con_edificios(4, formas={**DEL_1, 4: ("PB",)}, movidos={2020: 4000}))

    assert (
        "Entra «Muro N1» en Entrega de Edificio 4 (se propuso en Entrega de Edificio 2) y Entrega "
        "de Edificio 3 a $300.00 por lote: suman $600.00 al monto"
    ) in _el_cambio(client, direccion, cambio)
    contratos.autorizar_cambio(direccion, cambio)
    de_n1 = next(r for r in contratos.alcance(c1) if r.nombre == "Muro N1")
    assert sorted(f.lote.nombre for f in de_n1.partidas) == [
        "Entrega de Edificio 3",
        "Entrega de Edificio 4",
    ]
    assert contratos.monto(c1) == D("2600")


def _consultas_del_contrato(client, quien, elegido) -> int:
    """Cuántas consultas hace la pantalla del contrato, como la ve `quien`."""
    with CaptureQueriesContext(connection) as consultas:
        detalle(client, quien, elegido)
    return len(consultas.captured_queries)


def test_cada_cambio_por_autorizar_le_cuesta_a_la_pantalla_lo_mismo_con_uno_o_tres_lotes(
    client, control, direccion, c1, muros, time_machine
):
    """La pantalla del contrato revisa cada cambio por autorizar (`planes_de_los_cambios`): cada
    uno le cuesta las mismas consultas, meta un lote o tres, y no más porque haya otros."""
    _hoy(time_machine, 7)

    def proponer(nombre, *lotes):
        posicion = muros[nombre]
        entra = contratos.Entra(posicion.clave, en_lotes(posicion, *lotes), D("300"))
        contratos.proponer_cambio(control, c1, f"Entra {nombre}", entra)
        return _consultas_del_contrato(client, direccion, c1)

    _consultas_del_contrato(client, direccion, c1)  # la primera carga trae lo que se guarda
    con_uno = proponer("Muro N1", 1)
    con_dos = proponer("Muro N2", 1)
    con_el_de_tres_lotes = proponer("Muro N3", 1, 2, 3)

    assert con_dos > con_uno  # control: un cambio más sí cuesta
    assert con_el_de_tres_lotes - con_dos == con_dos - con_uno


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
def test_preguntar_el_plan_no_cambia_nada(c1, cambio_1, escenario):
    plan = contratos.plan_del_cambio(cambio_1)

    assert [e.partida.nombre for e in plan.entran] == ["Barda"]  # control: sí dice qué haría
    cambio_1.refresh_from_db()
    assert cambio_1.estado == EstadoDeCambio.POR_AUTORIZAR
    assert [(r.nombre, len(r.partidas)) for r in contratos.alcance(c1)] == [("Muros", 1)]
    assert contratos.monto(c1) == D("2000")


def _candados(consultas: CaptureQueriesContext) -> list[str]:
    """De esas consultas, las que toman un candado (`FOR UPDATE`, ADR 0010)."""
    return [c["sql"] for c in consultas.captured_queries if "FOR UPDATE" in c["sql"]]


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
def test_preguntar_el_plan_no_toma_el_candado_del_contrato(direccion, cambio_1, escenario):
    with CaptureQueriesContext(connection) as al_preguntar:
        plan = contratos.plan_del_cambio(cambio_1)
    with CaptureQueriesContext(connection) as al_autorizar:
        contratos.autorizar_cambio(direccion, cambio_1)

    assert [e.partida.nombre for e in plan.entran] == ["Barda"]  # control: sí revisó el cambio
    assert _candados(al_preguntar) == []
    del_contrato = f'"{ContratoConContratista._meta.db_table}"'
    assert any(del_contrato in sql for sql in _candados(al_autorizar))  # control: autorizar sí


def _retenciones_del(plan) -> list[tuple[str, D, D]]:
    """De cada retención que el plan mueve: (nombre, % de hoy, % nuevo)."""
    return [(r.nombre, r.anterior, r.porcentaje) for r in plan.retenciones]


def test_el_plan_dice_los_precios_el_iva_la_retencion_y_los_anticipos_que_cambian(
    control, direccion, c1, muros
):
    """Al C-1 (IVA de 16 %, retención de 5 %, «Muros» a $2,000.00) un cambio ya autorizado le dio
    un anticipo de $30,000.00 del 5 de octubre. Otro cambio le sube «Muros» a $2,500.00, pasa el
    IVA a 8 % y la retención a 10 %, agrega un anticipo de $12,000.00 del 20 de octubre y quita
    el del 5. Un tercero solo pasa la retención a 3 %."""
    de_muros, del_20 = muros["Muros"], datetime.date(2026, 10, 20)
    anticipo_por_cambio(c1, control, direccion, 30000, 5)
    (del_5,) = c1.anticipos.all()
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Otras condiciones",
        contratos.Precio(de_muros.clave, D("2500")),
        contratos.Iva(D("8")),
        contratos.Retencion(D("10"), c1.retenciones.get()),
        contratos.Anticipo(D("12000"), del_20),
        contratos.SinAnticipo(del_5),
    )
    otro = contratos.proponer_cambio(
        control, c1, "Retiene menos", contratos.Retencion(D("3"), c1.retenciones.get())
    )

    plan = contratos.plan_del_cambio(cambio)
    del_otro = contratos.plan_del_cambio(otro)

    (precio,) = plan.precios
    assert (precio.renglon.posicion_id, precio.precio) == (de_muros.clave, D("2500"))
    assert (plan.iva, _retenciones_del(plan)) == (D("8"), [("Retención", D("5.00"), D("10.00"))])
    assert (plan.anticipos, plan.sin_anticipos) == ([(D("12000"), del_20)], [del_5])
    assert (plan.entran, plan.salen, plan.rechazo) == ([], [], "")
    # Control: el que solo cambia la retención no dice nada de lo demás.
    assert (del_otro.precios, del_otro.iva) == ([], None)
    assert _retenciones_del(del_otro) == [("Retención", D("5.00"), D("3.00"))]
    assert (del_otro.anticipos, del_otro.sin_anticipos) == ([], [])
    # Y lo que el plan dice es lo que queda al autorizarlo.
    contratos.autorizar_cambio(direccion, cambio)
    c1.refresh_from_db()
    assert (c1.iva, c1.retenciones.get().porcentaje) == (D("8"), D("10"))
    assert [(a.monto, a.fecha) for a in c1.anticipos.all()] == [(D("12000"), del_20)]
    assert [(r.nombre, r.precio) for r in contratos.alcance(c1)] == [("Muros", D("2500"))]


def test_el_plan_lee_el_contrato_como_esta_hoy_y_no_como_lo_trae_el_cambio(control, direccion, c1):
    """Dos cambios pasan el IVA del C-1 de 16 a 8 %. Autorizado el primero, el segundo ya no lo
    cambia: su plan no trae IVA nuevo, como su autorización, aunque el cambio traiga en memoria el
    contrato como estaba al proponerlo."""
    primero, segundo = (
        contratos.proponer_cambio(control, c1, f"IVA al 8 % ({n})", contratos.Iva(D("8")))
        for n in (1, 2)
    )
    assert contratos.plan_del_cambio(segundo).iva == D("8")  # control: hoy sí lo cambia

    contratos.autorizar_cambio(direccion, primero)

    assert segundo.contrato.iva == D("16")  # control: el cambio trae el contrato de antes
    assert contratos.plan_del_cambio(segundo).iva is None


def _sale_muros(control, c1, muros, capturar, time_machine):
    """«Muros» va al 75 % el día 7 y control de obra propone sacarla el 8."""
    _hoy(time_machine, 7)
    capturar(en_lotes(muros["Muros"], 1), 75)
    _hoy(time_machine, 8)
    return contratos.proponer_cambio(
        control, c1, "Sale Muros", contratos.Sale(en_lotes(muros["Muros"], 1))
    )


def test_lo_que_sale_dice_lo_devengado_que_sigue_en_el_monto(
    client, control, direccion, c1, muros, capturar, time_machine
):
    cambio = _sale_muros(control, c1, muros, capturar, time_machine)

    assert (
        "Sale «Muros» de Entrega de Edificio 1: $1,500.00 ya devengados siguen en el monto"
    ) in _el_cambio(client, direccion, cambio)
    (sale,) = contratos.plan_del_cambio(cambio).salen
    assert (sale.fila.partida.nombre, sale.paso, sale.devengado) == ("Muros", 75, D("1500"))
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(c1) == D("1500")


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
def test_quien_no_ve_costos_lee_el_lote_de_hoy_y_el_paso_sin_cifras(
    client, obra, direccion, cambio_1, escenario
):
    sin_costos = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")

    lo_que_dice = _el_cambio(client, sin_costos, cambio_1)

    assert (
        "Entra «Barda» en Entrega de Edificio 2 (se propuso en Entrega de Edificio 1) · desde "
        "25 % hoy"
    ) in lo_que_dice
    assert "$" not in lo_que_dice
    assert "suma $750.00 al monto" in _el_cambio(client, direccion, cambio_1)  # control


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
def test_quien_propuso_el_cambio_lee_lo_mismo_que_direccion(
    client, control, direccion, cambio_1, escenario
):
    """Control de obra propuso el Cambio 1 y no lo autoriza: lee lo que la autorización haría hoy,
    lo mismo que dirección (historia 9 de la spec)."""
    de_control = _bloque(client, control, cambio_1)
    de_direccion = _bloque(client, direccion, cambio_1)

    assert ENTRA_CON_LA_CAPTURA in texto(de_control)
    assert ENTRA_CON_LA_CAPTURA in texto(de_direccion)
    assert "Autorizar cambio" not in de_control  # lo propuso: no le toca autorizarlo
    assert "Autorizar cambio" in de_direccion  # control


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
def test_a_quien_pide_las_palabras_sin_el_plan_se_le_dice_lo_mismo_que_con_el(cambio_1, escenario):
    """`pantallas.modificaciones` sin `plan` lo lee ella: no dice lo propuesto."""
    sin_el_plan = pantallas.modificaciones(cambio_1, True)

    assert sin_el_plan == [ENTRA_CON_LA_CAPTURA]
    plan = contratos.plan_del_cambio(cambio_1)
    assert sin_el_plan == pantallas.modificaciones(cambio_1, True, plan)


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
@pytest.mark.parametrize("se_autoriza", [True, False], ids=["autorizado", "rechazado"])
def test_el_cambio_ya_resuelto_sigue_diciendo_lo_que_se_propuso(
    client, direccion, cambio_1, escenario, se_autoriza
):
    """Con la captura de 25 %: si el cambio resuelto dijera lo que haría hoy, diría «desde 25 %
    hoy», además de «(se propuso en …)» y «suma»."""
    if se_autoriza:
        contratos.autorizar_cambio(direccion, cambio_1)
    else:
        contratos.rechazar_cambio(direccion, cambio_1, "No procede")

    lo_que_dice = _el_cambio(client, direccion, cambio_1)

    assert LO_PROPUESTO in lo_que_dice
    assert "desde" not in lo_que_dice
    assert "suma" not in lo_que_dice
    assert "se propuso" not in lo_que_dice


@pytest.mark.parametrize("escenario", [CON_LA_CAPTURA], indirect=True)
def test_el_cambio_ya_autorizado_que_hoy_si_pasaria_la_revision_dice_lo_que_se_propuso(
    client, control, direccion, c1, cambio_1, escenario
):
    """Autorizado el Cambio 1, otro cambio saca «Barda»: revisado hoy, el Cambio 1 sí pasaría
    (entraría a Entrega de Edificio 2 desde 25 %). Ya no está por autorizar: dice lo propuesto."""
    contratos.autorizar_cambio(direccion, cambio_1)
    (de_barda,) = [r for r in contratos.alcance(c1) if r.nombre == "Barda"]
    sale_barda = contratos.proponer_cambio(
        control,
        c1,
        "Sale Barda",
        contratos.Sale([(f.partida_id, f.lote_id) for f in de_barda.partidas]),
    )
    contratos.autorizar_cambio(direccion, sale_barda)
    hoy_haria = contratos.plan_del_cambio(cambio_1)
    assert [(e.lote.nombre, e.paso) for e in hoy_haria.entran] == [("Entrega de Edificio 2", 25)]

    lo_que_dice = _el_cambio(client, direccion, cambio_1)

    assert LO_PROPUESTO in lo_que_dice
    assert "desde" not in lo_que_dice
    assert "suma" not in lo_que_dice
    assert "se propuso" not in lo_que_dice


# Si hoy la revisión rechazaría el cambio, el plan lo dice con el mensaje de la revisión y el
# cambio lista lo que propone, sin montos que no se aplicarán.


@pytest.mark.parametrize("no_se_autorizaria", [PENDIENTE], indirect=True)
def test_el_plan_de_un_cambio_que_hoy_se_rechazaria_dice_el_mensaje_de_la_autorizacion(
    direccion, cambio_1, no_se_autorizaria
):
    plan = contratos.plan_del_cambio(cambio_1)

    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.autorizar_cambio(direccion, cambio_1)
    assert "está pendiente para control de obra" in plan.rechazo
    assert plan.rechazo == str(rechazo.value)
    assert (plan.entran, plan.salen) == ([], [])
    assert contratos.plan_del_cambio(no_se_autorizaria.pasa).rechazo == ""  # control


@pytest.mark.parametrize("no_se_autorizaria", [PENDIENTE], indirect=True)
def test_si_hoy_la_revision_lo_rechazaria_el_cambio_no_dice_montos_que_no_se_aplicaran(
    client, direccion, cambio_1, no_se_autorizaria
):
    lo_que_dice = _el_cambio(client, direccion, cambio_1)

    assert LO_PROPUESTO in lo_que_dice
    assert "desde" not in lo_que_dice
    assert "suma" not in lo_que_dice
    # Control: el otro, que sí pasa la revisión, dice cuánto suma.
    assert MURO_N1_AL_2 in _el_cambio(client, direccion, no_se_autorizaria.pasa)


# Si hoy la autorización lo rechazaría, el cambio dice por qué (ticket #851): debajo de lo que
# propone, «Hoy no se autorizaría: …» con el mensaje con que la autorización lo rechaza. Lo leen
# todos los que ven el cambio, y sus botones no cambian.


@dataclass(frozen=True)
class NoSeAutorizaria:
    cambio: CambioAlContrato  # el que hoy no se autorizaría
    razon: str  # con qué lo rechaza la autorización
    propone: str  # lo que dice que propone
    pasa: CambioAlContrato  # otro cambio por autorizar del C-1, que sí pasaría


def _la_linea(bloque: str) -> str:
    return texto(elemento(bloque, LA_LINEA))


def _autorizar(client, quien, cambio) -> list[str]:
    """Lo que contesta «Autorizar cambio» a `quien`."""
    client.force_login(quien)
    url = reverse("subcontratos:autorizar_cambio", args=[cambio.pk])
    return mensajes(client.post(url, follow=True).text)


@pytest.fixture
def no_se_autorizaria(request, control, c1, muros, cambio_1, time_machine):
    """El día 8, control de obra propone meter «Muro N1» en el Edificio 2 a $300.00, que pasa, y
    pasa lo del escenario: el fixture que nombra el parámetro, que devuelve el cambio que hoy no
    se autorizaría, su razón y lo que propone. Las pruebas siguen el día 9."""
    _hoy(time_machine, 8)
    n1 = muros["Muro N1"]
    pasa = contratos.proponer_cambio(
        control, c1, "Entra Muro N1", contratos.Entra(n1.clave, en_lotes(n1, 2), D("300"))
    )
    cambio, razon, propone = request.getfixturevalue(request.param)
    _hoy(time_machine, 9)
    return NoSeAutorizaria(cambio, razon, propone, pasa)


# Los escenarios de `no_se_autorizaria` (`ESCENARIOS`): el día 8, después de proponer el que pasa.


@pytest.fixture
def barda_pendiente(obra, cambio_1):
    """Una versión deja «Barda» pendiente para control de obra."""
    _deja_a_barda_pendiente(obra)
    return (
        cambio_1,
        "«Barda · Entrega de Edificio 1» está pendiente para control de obra tras la versión "
        "nueva del presupuesto: no entra al alcance hasta que la revise.",
        LO_PROPUESTO,
    )


@pytest.fixture
def otro_cambio_ya_metio_barda(control, direccion, c1, muros, cambio_1):
    """Otro cambio, que mete «Barda» a $1,200.00, se autoriza después de proponer el Cambio 1."""
    barda = muros["Barda"]
    otro = contratos.proponer_cambio(
        control, c1, "Barda", contratos.Entra(barda.clave, barda.partidas, D("1200"))
    )
    contratos.autorizar_cambio(direccion, otro)
    return (
        cambio_1,
        "«Barda · Entrega de Edificio 1» ya está en el alcance de este contrato.",
        LO_PROPUESTO,
    )


@pytest.fixture
def el_c2_tomo_barda(obra, control, direccion, muros, cambio_1):
    """El C-2, que toma «Barda» a $900.00, se autoriza después de proponer el Cambio 1."""
    c2 = con_alcance(contrato(obra, control, HERRERIA), muros["Barda"], D("900"), 1)
    autorizado(c2, control, direccion)
    return (
        cambio_1,
        f"«Barda · Entrega de Edificio 1» ya está en el alcance del contrato {c2}: una partida × "
        "lote es de un solo contrato vigente.",
        LO_PROPUESTO,
    )


@pytest.fixture
def otro_cambio_ya_quito_el_anticipo(control, direccion, c1):
    """Dos cambios quitan el anticipo de $30,000.00 del 5 de octubre, y se autoriza el segundo."""
    anticipo_por_cambio(c1, control, direccion, 30000, 5)
    (anticipo,) = c1.anticipos.all()
    quitan = [
        contratos.proponer_cambio(control, c1, que, contratos.SinAnticipo(anticipo))
        for que in ("Sin anticipo", "Sin anticipo otra vez")
    ]
    contratos.autorizar_cambio(direccion, quitan[1])
    return (
        quitan[0],
        "Un anticipo que el cambio quita ya no está en el contrato.",
        "Se quita el anticipo del 05/10/2026 por $30,000.00",
    )


@pytest.fixture
def otro_cambio_ya_saco_muros(control, direccion, c1, muros, capturar):
    """«Muros» va al 75 %, dos cambios la sacan y se autoriza el segundo: lo que ya salió conserva
    $1,500.00 devengados en el monto, y el cambio que hoy no se autorizaría no los dice."""
    de_muros = en_lotes(muros["Muros"], 1)
    capturar(de_muros, 75)
    sacan = [
        contratos.proponer_cambio(control, c1, que, contratos.Sale(de_muros))
        for que in ("Sale Muros", "Sale Muros otra vez")
    ]
    contratos.autorizar_cambio(direccion, sacan[1])
    return sacan[0], "«Muros» no está en el alcance de este contrato.", SALE_MUROS


@pytest.mark.parametrize("no_se_autorizaria", ESCENARIOS, indirect=True)
def test_el_cambio_que_hoy_no_se_autorizaria_dice_por_que_con_lo_que_propone(
    client, direccion, no_se_autorizaria
):
    bloque = _bloque(client, direccion, no_se_autorizaria.cambio)

    assert _la_linea(bloque) == f"Hoy no se autorizaría: {no_se_autorizaria.razon}"
    lo_que_dice = texto(bloque)
    assert no_se_autorizaria.propone in lo_que_dice
    assert "desde" not in lo_que_dice
    assert "suma" not in lo_que_dice
    assert "devengados" not in lo_que_dice


@pytest.mark.parametrize("no_se_autorizaria", ESCENARIOS, indirect=True)
def test_autorizarlo_contesta_la_misma_razon_sin_el_prefijo(client, direccion, no_se_autorizaria):
    linea = _la_linea(_bloque(client, direccion, no_se_autorizaria.cambio))

    contesta = _autorizar(client, direccion, no_se_autorizaria.cambio)

    assert contesta == [no_se_autorizaria.razon]
    assert linea == f"Hoy no se autorizaría: {contesta[0]}"
    no_se_autorizaria.cambio.refresh_from_db()
    assert no_se_autorizaria.cambio.estado == EstadoDeCambio.POR_AUTORIZAR


@pytest.mark.parametrize("no_se_autorizaria", ESCENARIOS, indirect=True)
def test_otro_cambio_del_contrato_que_si_pasaria_dice_cuanto_suma_y_no_la_linea(
    client, direccion, no_se_autorizaria
):
    del_que_pasa = _bloque(client, direccion, no_se_autorizaria.pasa)

    assert MURO_N1_AL_2 in texto(del_que_pasa)
    assert "Hoy no se autorizaría" not in del_que_pasa
    assert "Hoy no se autorizaría" in _bloque(client, direccion, no_se_autorizaria.cambio)


@pytest.mark.parametrize("no_se_autorizaria", [PENDIENTE], indirect=True)
def test_quien_propuso_el_cambio_lee_la_misma_linea_que_direccion(
    client, control, direccion, no_se_autorizaria
):
    de_control = _bloque(client, control, no_se_autorizaria.cambio)

    assert "Autorizar cambio" not in de_control  # no lo autoriza: lo propuso
    assert _la_linea(de_control) == _la_linea(_bloque(client, direccion, no_se_autorizaria.cambio))
    assert _la_linea(de_control) == f"Hoy no se autorizaría: {no_se_autorizaria.razon}"


@pytest.mark.parametrize("no_se_autorizaria", [PENDIENTE], indirect=True)
def test_quien_no_ve_costos_lee_la_linea_sin_cifras(client, obra, direccion, no_se_autorizaria):
    sin_costos = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")

    bloque = _bloque(client, sin_costos, no_se_autorizaria.cambio)

    assert _la_linea(bloque) == f"Hoy no se autorizaría: {no_se_autorizaria.razon}"
    assert "Entra «Barda» en Entrega de Edificio 1" in texto(bloque)
    assert "$" not in bloque
    assert "$1,000.00" in _bloque(client, direccion, no_se_autorizaria.cambio)  # control


@pytest.mark.parametrize("no_se_autorizaria", [PENDIENTE], indirect=True)
def test_con_una_razon_de_la_revision_los_botones_no_cambian(client, direccion, no_se_autorizaria):
    cambio = no_se_autorizaria.cambio
    bloque = _bloque(client, direccion, cambio)
    assert "Autorizar cambio" in bloque
    assert "Rechazar cambio" in bloque

    assert _autorizar(client, direccion, cambio) == [no_se_autorizaria.razon]
    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.POR_AUTORIZAR
    client.post(reverse("subcontratos:rechazar_cambio", args=[cambio.pk]), {"motivo": "No procede"})
    cambio.refresh_from_db()
    assert (cambio.estado, cambio.motivo) == (EstadoDeCambio.RECHAZADO, "No procede")


@pytest.mark.parametrize("no_se_autorizaria", [PENDIENTE], indirect=True)
def test_el_cambio_ya_rechazado_no_lleva_la_linea(client, direccion, no_se_autorizaria):
    assert "Hoy no se autorizaría" in _bloque(
        client, direccion, no_se_autorizaria.cambio
    )  # control

    contratos.rechazar_cambio(direccion, no_se_autorizaria.cambio, "No procede")

    bloque = _bloque(client, direccion, no_se_autorizaria.cambio)
    assert LO_PROPUESTO in texto(bloque)
    assert "Motivo del rechazo: No procede" in texto(bloque)
    assert "Hoy no se autorizaría" not in bloque


@pytest.mark.parametrize(
    "no_se_autorizaria, propuso",
    [
        (YA_ESTA, "Entra «Barda» en Entrega de Edificio 1 a $1,200.00 por lote"),
        (YA_SALIO, SALE_MUROS),
    ],
    indirect=["no_se_autorizaria"],
    ids=["metio-barda", "saco-muros"],
)
def test_el_cambio_ya_autorizado_no_lleva_la_linea(
    client, direccion, c1, no_se_autorizaria, propuso
):
    """El cambio ya autorizado es el que le ganó al otro: metió «Barda» o sacó «Muros». Revisado
    hoy tampoco pasaría, porque ya se aplicó: no se le pregunta."""
    ya_autorizado = c1.cambios.get(estado=EstadoDeCambio.AUTORIZADO)

    bloque = _bloque(client, direccion, ya_autorizado)

    assert propuso in texto(bloque)
    assert "Hoy no se autorizaría" not in bloque
    assert "Hoy no se autorizaría" in _bloque(
        client, direccion, no_se_autorizaria.cambio
    )  # control


# Con el saldo inicial de avance abierto, el cambio que mete partidas lo dice en la misma línea,
# una sola vez, y a dirección no se le ofrece autorizarlo.


@pytest.fixture
def con_el_saldo(obra, control, direccion, presupuesto, muros, time_machine):
    """El C-1 del caso base, autorizado el día 5, con la fecha de corte de la obra el 9. El día 6
    control de obra abre el saldo inicial de avance y guarda «Barda» del Edificio 1 al 50 %; el 7
    propone el Cambio 1. Devuelve el Cambio 1; las pruebas siguen el día 8."""
    _hoy(time_machine, 5)
    obra.fecha_de_corte = datetime.date(2026, 10, 9)
    obra.save(update_fields=["fecha_de_corte"])
    c1 = _el_c1_autorizado(obra, control, direccion, muros)
    _hoy(time_machine, 6)
    saldo_inicial.abrir(control, obra)
    (barda,) = en_lotes(muros["Barda"], 1)
    saldo_inicial.guardar(presupuesto, barda.lote, {barda: 50})
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Entra Barda",
        contratos.Entra(muros["Barda"].clave, muros["Barda"].partidas, D("1000")),
    )
    _hoy(time_machine, 8)
    return cambio


def test_con_el_saldo_abierto_el_cambio_que_mete_partidas_lo_dice_una_vez(
    client, control, direccion, con_el_saldo
):
    de_direccion = _bloque(client, direccion, con_el_saldo)
    de_control = _bloque(client, control, con_el_saldo)

    for bloque in (de_direccion, de_control):
        assert _la_linea(bloque) == f"Hoy no se autorizaría: {SALDO_ABIERTO}"
        assert texto(bloque).count(SALDO_ABIERTO) == 1
        assert LO_PROPUESTO in texto(bloque)
        assert "desde" not in texto(bloque)
        assert "suma" not in texto(bloque)
    assert "Autorizar cambio" not in de_direccion
    assert "Rechazar cambio" in de_direccion  # control: sí puede rechazarlo
    assert _autorizar(client, direccion, con_el_saldo) == [SALDO_ABIERTO]


@pytest.mark.parametrize("que", ["sale", "precio"])
def test_con_el_saldo_abierto_el_cambio_que_no_mete_partidas_no_lleva_la_linea(
    client, control, direccion, muros, con_el_saldo, que
):
    de_muros = muros["Muros"]
    modificacion = (
        contratos.Sale(en_lotes(de_muros, 1))
        if que == "sale"
        else contratos.Precio(de_muros.clave, D("2500"))
    )
    cambio = contratos.proponer_cambio(control, con_el_saldo.contrato, "Sin meter", modificacion)

    bloque = _bloque(client, direccion, cambio)

    assert "Hoy no se autorizaría" not in bloque
    assert SALDO_ABIERTO not in bloque
    assert "Autorizar cambio" in bloque
    assert "Rechazar cambio" in bloque
    assert "Hoy no se autorizaría" in _bloque(client, direccion, con_el_saldo)  # control


def test_con_el_saldo_abierto_y_barda_pendiente_la_razon_es_la_de_la_revision(
    client, obra, direccion, con_el_saldo
):
    _deja_a_barda_pendiente(obra)

    linea = _la_linea(_bloque(client, direccion, con_el_saldo))

    assert "está pendiente para control de obra" in linea
    assert SALDO_ABIERTO not in linea
    assert linea == f"Hoy no se autorizaría: {_autorizar(client, direccion, con_el_saldo)[0]}"


def test_con_el_saldo_abierto_y_barda_pendiente_los_botones_siguen_a_la_razon(
    client, obra, direccion, con_el_saldo
):
    """«Autorizar cambio» no se ofrece cuando la razón es el saldo abierto; con una razón de la
    revisión sí, como en cualquier cambio que la revisión rechazaría, aunque el saldo siga
    abierto: los botones siguen a la razón que el cambio dice."""
    solo_el_saldo = _bloque(client, direccion, con_el_saldo)
    assert "Autorizar cambio" not in solo_el_saldo
    assert "Rechazar cambio" in solo_el_saldo  # control: sus acciones sí se pintan

    _deja_a_barda_pendiente(obra)

    con_barda_pendiente = _bloque(client, direccion, con_el_saldo)
    assert "está pendiente para control de obra" in _la_linea(con_barda_pendiente)
    assert "Autorizar cambio" in con_barda_pendiente
    assert "Rechazar cambio" in con_barda_pendiente


def test_al_cerrar_el_saldo_la_linea_desaparece_y_el_cambio_dice_cuanto_suma(
    client, obra, control, direccion, con_el_saldo, time_machine
):
    assert "Hoy no se autorizaría" in _bloque(client, direccion, con_el_saldo)  # control

    _hoy(time_machine, 10)
    saldo_inicial.cerrar(control, obra)

    bloque = _bloque(client, direccion, con_el_saldo)
    assert "Hoy no se autorizaría" not in bloque
    assert (
        "Entra «Barda» en Entrega de Edificio 1 · desde 50 % hoy a $1,000.00 por lote: suma "
        "$500.00 al monto"
    ) in texto(bloque)
    assert "Autorizar cambio" in bloque
