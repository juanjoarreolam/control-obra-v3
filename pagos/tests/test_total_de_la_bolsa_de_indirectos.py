"""El total de la bolsa de indirectos (spec #36, ticket #50): el % de indirectos de la obra por el
importe de Opus de la obra sin la bolsa de la obra, redondeado a centavos una sola vez. Sigue a los
presupuestos vigentes: cambia al publicar uno, sin volver a fijar el %.

    Obra       presupuestos vigentes                  importe de Opus sin la bolsa
    Arboleda   el sintético, como vivienda            53,317.3332 (el visor dice 53,317.33)
    Cumbres    el sintético como vivienda             106,634.6664
               («Edificios») y como urbanización

Arboleda al 6.03 % da $3,215.04. Con otra base, o redondeando antes, daría otra cifra: $3,215.03
(redondeando la base a $53,317.33 o truncando $3,215.035192), $3,237.53 (con la bolsa, $53,690.40),
$3,237.61 (sobre la explosión con la bolsa, $53,691.73608) o $3,214.95 (restándole la bolsa de la
obra, $374.40288, al total de Opus)."""

import datetime
from decimal import Decimal as D

import pytest

from obras.models import Obra
from obras.tests.utiles import crear_obra
from pagos import bolsa_de_indirectos
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db


def _al(obra: Obra, porcentaje: str) -> Obra:
    Obra.objects.filter(pk=obra.pk).update(porcentaje_de_indirectos=D(porcentaje))
    obra.refresh_from_db()
    return obra


@pytest.fixture
def arboleda():
    obra = crear_obra("Bosques Arboleda")
    publicar_sintetico(obra, nivel_de_lotificacion=2)
    return obra


@pytest.mark.parametrize(
    ("porcentaje", "total"),
    [
        ("6.03", D("3215.04")),
        ("100", D("53317.33")),
        ("0", D("0.00")),
        ("1.00", D("533.17")),
    ],
)
def test_arboleda_es_el_porcentaje_del_importe_de_opus_sin_la_bolsa(arboleda, porcentaje, total):
    assert bolsa_de_indirectos.total(_al(arboleda, porcentaje)) == total


def test_cumbres_suma_los_dos_presupuestos_y_redondea_una_vez():
    cumbres = crear_obra("Cumbres")
    publicar_sintetico(cumbres, nivel_de_lotificacion=2, nombre="Edificios")
    publicar_sintetico(cumbres, de_otro_archivo())

    # No $6,430.08, que da redondear cada uno, ni $3,215.04, que da uno solo.
    assert bolsa_de_indirectos.total(_al(cumbres, "6.03")) == D("6430.07")


def test_al_publicar_la_urbanizacion_el_total_la_suma_sin_volver_a_fijar_el_porcentaje():
    cumbres = crear_obra("Cumbres")
    publicar_sintetico(cumbres, nivel_de_lotificacion=2, nombre="Edificios")
    _al(cumbres, "6.03")
    assert bolsa_de_indirectos.total(cumbres) == D("3215.04")

    publicar_sintetico(cumbres, de_otro_archivo())

    assert bolsa_de_indirectos.total(cumbres) == D("6430.07")


def test_una_obra_sin_presupuestos_da_cero_aunque_tenga_porcentaje():
    assert bolsa_de_indirectos.total(_al(crear_obra("Los Fresnos"), "6.03")) == D("0.00")


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_una_obra_que_ya_existia_antes_de_la_migracion_queda_en_cero_y_su_total_en_cero():
    """La obra se crea como estaba antes de la migración del % (`obras` 0009), con sus modelos de
    entonces, y se le publica el sintético después."""
    with como_antes(("obras", "0008_residente_de_la_obra")) as entonces:
        vieja = entonces.get_model("obras", "Obra").objects.create(
            nombre="Bosques Arboleda",
            fecha_de_corte=datetime.date(2026, 10, 1),
            umbral_de_autorizacion=D("50000.00"),
        )
    arboleda = Obra.objects.get(pk=vieja.pk)
    publicar_sintetico(arboleda, nivel_de_lotificacion=2)

    assert arboleda.porcentaje_de_indirectos == D("0.00")
    assert bolsa_de_indirectos.total(arboleda) == D("0.00")
    # Control: con el mismo presupuesto, al 6.03 % da $3,215.04.
    assert bolsa_de_indirectos.total(_al(arboleda, "6.03")) == D("3215.04")
