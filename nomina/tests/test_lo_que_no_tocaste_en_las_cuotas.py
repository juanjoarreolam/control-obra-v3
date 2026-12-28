"""Las cuotas de mano de obra no reescriben lo que la persona no tocó (spec #186, #193), con las
reglas de la nómina semanal (`test_lo_que_no_tocaste_en_la_nomina`). Rosa abre octubre, Lupe
guarda, y Rosa manda después el formulario tal como se le pintó.

Hoy es el martes 20 de octubre de 2026 a las 9 h (`conftest._martes`)."""

import datetime
from decimal import Decimal as D

import pytest

from nomina import cuotas
from nomina.models import CuotaDeManoDeObra
from nomina.tests.personas import Persona
from obras.tests.utiles import crear_obra
from tests.elementos import elemento, mensajes
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

IMSS = CuotaDeManoDeObra.Tipo.IMSS
INFONAVIT = CuotaDeManoDeObra.Tipo.INFONAVIT
ISN = CuotaDeManoDeObra.Tipo.IMPUESTO_SOBRE_NOMINA
OCTUBRE = datetime.date(2026, 10, 1)
FORMULARIO = "[data-cuotas-del-mes]"
CUOTAS = "Cuotas de octubre de 2026"


@pytest.fixture
def obra():
    return crear_obra("Torre Arce", fecha_de_corte=datetime.date(2026, 10, 1))


class _Persona(Persona):
    DIRECCION = "nomina:cuotas"
    FORMULARIO = FORMULARIO

    @staticmethod
    def campo(tipo) -> str:
        return f"monto-{tipo.value}"

    def captura(self, montos) -> None:
        cuotas.guardar(self.usuario, self.obra, OCTUBRE, montos)


@pytest.fixture
def rosa(obra):
    return _Persona("rosa", obra)


@pytest.fixture
def lupe(obra):
    return _Persona("lupe", obra)


def _guardado(obra) -> dict:
    """{tipo: (monto, quién lo capturó)} de octubre."""
    return {
        r.tipo: (r.monto, r.capturada_por.username)
        for r in cuotas.del_mes(obra, OCTUBRE)
        if r.cuota
    }


def test_la_cuota_que_rosa_no_toco_se_queda_como_la_dejo_lupe(obra, rosa, lupe):
    abierta = rosa.abre()
    lupe.captura({IMSS: D("12345.67")})

    html = rosa.manda(abierta, {INFONAVIT: "4321.09"})

    assert mensajes(html) == [f"{CUOTAS} guardadas: 1 monto."]
    assert _guardado(obra) == {
        IMSS: (D("12345.67"), "lupe"),
        INFONAVIT: (D("4321.09"), "rosa"),
    }


@pytest.mark.parametrize(
    ("escribe", "queda", "dice"),
    [
        ("", {}, "1 borrado"),
        ("12900.00", {IMSS: (D("12900.00"), "rosa")}, "1 monto"),
    ],
    ids=["la-vacia", "escribe-otro-monto"],
)
def test_si_las_dos_cambian_la_misma_cuota_queda_lo_ultimo(obra, rosa, lupe, escribe, queda, dice):
    rosa.captura({IMSS: D("12345.67"), ISN: D("1500.00")})
    abierta = rosa.abre()
    lupe.captura({IMSS: D("13000.00")})

    html = rosa.manda(abierta, {IMSS: escribe})

    assert mensajes(html) == [f"{CUOTAS} guardadas: {dice}."]
    assert _guardado(obra) == {ISN: (D("1500.00"), "rosa"), **queda}


def test_las_cuotas_que_no_vienen_no_se_tocan(obra, rosa, lupe):
    lupe.captura({IMSS: D("12345.67"), ISN: D("1500.00")})

    rosa.manda({"monto-infonavit": "4321.09"})

    assert _guardado(obra) == {
        IMSS: (D("12345.67"), "lupe"),
        INFONAVIT: (D("4321.09"), "rosa"),
        ISN: (D("1500.00"), "lupe"),
    }


@pytest.mark.parametrize("mostrado", [None, "mil"], ids=["no-llega", "no-se-lee"])
def test_sin_lo_mostrado_se_guarda_lo_que_llega(obra, rosa, lupe, mostrado):
    lupe.captura({IMSS: D("12345.67")})
    envio = {"monto-imss": "", "monto-infonavit": "4321.09"}
    if mostrado:
        envio |= {f"initial-{campo}": mostrado for campo in list(envio)}

    rosa.manda(envio)

    assert _guardado(obra) == {INFONAVIT: (D("4321.09"), "rosa")}


def test_tras_un_error_lo_no_tocado_sigue_como_no_tocado(obra, rosa, lupe):
    abierta = rosa.abre()
    lupe.captura({IMSS: D("12345.67")})

    con_error = rosa.manda(abierta, {INFONAVIT: "-50.00"})
    antes = _guardado(obra)
    rosa.manda(como_datos(lo_que_manda(con_error, FORMULARIO)), {INFONAVIT: "4321.09"})

    assert "Revisa los montos marcados: no se guardó nada." in elemento(con_error, "[data-rechazo]")
    assert antes == {IMSS: (D("12345.67"), "lupe")}
    assert _guardado(obra) == {
        IMSS: (D("12345.67"), "lupe"),
        INFONAVIT: (D("4321.09"), "rosa"),
    }
