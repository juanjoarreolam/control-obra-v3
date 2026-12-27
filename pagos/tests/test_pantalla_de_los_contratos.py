"""La pantalla de Pagos con los contratos con contratista (#42): lo que la consulta no ve. Cada
renglón de un contrato como se lee, «Sin empresa» en el de un contrato que aún no la tiene, la
opción «Sin empresa» del filtro y lo a favor del anticipo, aparte.

Los datos están en `pagos.tests.casos_de_contratos`.
"""

import pytest
from django.urls import reverse

from pagos.tests.casos_de_contratos import AHORA, Base, Contratos
from subcontratos import contratos
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

URL = reverse("pagos:lo_por_pagar")

C1 = "C-1 Subcontrato Eléctricos Sur Constructora Robledo Arboleda"
D1 = "C-1 Destajo Albañilería Centro Sin empresa Cumbres"
D1_SIN_SU_EMPRESA = "C-1 Destajo Albañilería Centro Cumbres"  # con la empresa elegida, no se repite
# Su vencimiento, su programada y su color: autorizadas el 20 oct sin días de crédito.
EL_20_OCT = "20 Oct 2026 20 Oct 2026 Vencido"


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(AHORA, tick=False)


@pytest.fixture
def c(reloj):
    return Contratos(Base())


def _abrir(client, usuario, **filtros) -> str:
    client.force_login(usuario)
    respuesta = client.get(URL, filtros)
    assert respuesta.status_code == 200
    return respuesta.text


def _renglones(html: str) -> list[str]:
    return [texto(r) for r in elementos(html, "[data-renglon]")]


def _opciones(html: str) -> list[str]:
    return [
        texto(o) for o in elementos(elemento(html, "[data-filtro-de-empresa]"), "[data-opcion]")
    ]


def test_cada_renglon_de_un_contrato_dice_su_documento_contrato_contratista_empresa_y_obra(
    client, c
):
    assert sorted(_renglones(_abrir(client, c.contabilidad))) == sorted(
        [
            f"Anticipo al contratista del 1 Sep 2026 {C1} 1 Sep 2026 1 Sep 2026 Vencido $3,600.00"
            " Mover fechas",
            f"Anticipo al contratista del 15 Oct 2026 {C1} 15 Oct 2026 15 Oct 2026 Vencido"
            " $5,800.00 Mover fechas",
            f"Estimación de subcontrato 1 {C1} {EL_20_OCT} $5,120.00 Mover fechas",
            f"Estimación de subcontrato 2 {C1} {EL_20_OCT} $4,060.00 Mover fechas",
            f"Estimación de subcontrato 1 {D1} {EL_20_OCT} $1,500.00 Mover fechas",
        ]
    )


def test_la_estimacion_a_999_dias_el_tope_sale_con_su_vencimiento(client, c):
    """Los días de crédito de un contrato con contratista van de 0 a 999; con el tope, su
    estimación sale en Pagos con su vencimiento."""
    otro = c.otro("C-2", iva="16")
    contratos.cambiar_empresa_y_dias(c.control, otro, empresa=c.robledo, dias_de_credito=999)
    with pytest.raises(contratos.ContratoRechazado, match="de 0 a 999"):
        contratos.cambiar_empresa_y_dias(c.control, otro, empresa=c.robledo, dias_de_credito=1000)
    otro.refresh_from_db()
    # La estimación, hecha directo en la base, con los días que le tocan al autorizarla.
    suya = c._estimacion(otro, 1, importe="200", iva="32", liquido="232")
    type(suya).objects.filter(pk=suya.pk).update(dias_de_credito=otro.dias_de_credito)

    (renglon,) = [r for r in _renglones(_abrir(client, c.contabilidad)) if "$232.00" in r]
    assert "C-2 Subcontrato Eléctricos Sur" in renglon
    assert "15 Jul 2029 15 Jul 2029" in renglon  # el 20 oct 2026 más 999 días


def test_el_renglon_de_d1_dice_sin_empresa_y_los_de_c1_robledo(client, c):
    html = _abrir(client, c.contabilidad)

    empresas = [texto(elemento(r, "[data-empresa]")) for r in elementos(html, "[data-renglon]")]
    assert sorted(empresas) == ["Constructora Robledo"] * 4 + ["Sin empresa"]


def test_con_una_sola_empresa_el_renglon_no_la_dice(client, c):
    solo_robledo = _abrir(client, c.repartido)

    assert _opciones(solo_robledo) == ["Todas", "Constructora Robledo"]
    assert len(_renglones(solo_robledo)) == 4
    assert elementos(elemento(solo_robledo, "[data-por-pagar]"), "[data-empresa]") == []
    # Control: a contabilidad, que también ve el contrato sin empresa, sí se la dice.
    de_todos = elemento(_abrir(client, c.contabilidad), "[data-por-pagar]")
    assert len(elementos(de_todos, "[data-empresa]")) == 5


def test_el_filtro_ofrece_sin_empresa_y_con_ella_sale_solo_d1(client, c):
    html = _abrir(client, c.contabilidad)
    assert _opciones(html) == ["Todas", "Constructora Robledo", "Sin empresa"]

    html = _abrir(client, c.contabilidad, empresa="sin")

    assert _renglones(html) == [
        f"Estimación de subcontrato 1 {D1_SIN_SU_EMPRESA} {EL_20_OCT} $1,500.00 Mover fechas"
    ]
    assert "selected" in elemento(elemento(html, "[data-filtro-de-empresa]"), "[data-opcion=sin]")


def test_sin_ver_costos_en_cumbres_el_filtro_no_ofrece_sin_empresa(client, c):
    assert _opciones(_abrir(client, c.repartido)) == ["Todas", "Constructora Robledo"]
    # Control: a contabilidad sí.
    assert "Sin empresa" in _opciones(_abrir(client, c.contabilidad))


def test_lo_pagado_de_mas_al_anticipo_sale_aparte_a_favor_del_contrato(client, reloj):
    c = Contratos(Base(), pago_del_anticipo="17400.00")
    c.quitar(c.a2)

    html = _abrir(client, c.contabilidad)

    assert [
        texto(r) for r in elementos(elemento(html, "[data-a-favor]"), "[data-renglon-a-favor]")
    ] == [f"{C1} $5,800.00"]
    assert not any(r.startswith("Anticipo") for r in _renglones(html))
