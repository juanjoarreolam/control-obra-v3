"""Pantalla del reporte de costo de la obra (#240, ADR 0016): la tabla por tipo de insumo, el
cuadre del almacén, la bolsa, los contratistas y la nómina acumulados a una fecha (`?al=`, hoy por
omisión). ADR 0004: sin «ver reportes» no se entra; con «ver reportes» y sin «ver costos»
tampoco."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from nomina import previa
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_administrador, crear_usuario
from reportes.tests import accesos
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 20)
PREVIA = D("987654.32")


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def con_nomina_previa(g):
    """La nómina previa del 30/09: 987,654.32."""
    previa.guardar(crear_usuario("recursos-humanos"), g.obra, datetime.date(2026, 9, 30), PREVIA)
    return g


def test_la_obra_muestra_ganado_y_real_por_tipo_con_la_nota_de_la_mano_de_obra(
    client, con_nomina_previa
):
    client.force_login(con_nomina_previa.direccion)

    html = client.get(_url(con_nomina_previa.obra)).text

    for rotulo in ("Materiales y equipo", "Mano de obra", "Subcontrato", "Bolsa de la obra"):
        assert rotulo in html
    assert "Sin partida de control" in html
    (mano_de_obra,) = [r for r in elementos(html, "[data-tipo-de-insumo]") if "Mano de obra" in r]
    assert "trae factor de salario real; el real es la nómina más las cuotas" in mano_de_obra
    assert "Cuadre del almacén" in html
    assert "Pagado de pedidos, con IVA" in html
    assert muestra_monto(html, PREVIA)  # en mano de obra y en la nómina
    # El presupuesto total, con la bolsa al centavo: 53,691.7332.
    assert muestra_monto(elemento(html, "[data-total]"), D("53691.73"))
    assert "al 20/10/2026" in html


def test_lo_posterior_a_la_fecha_del_acumulado_queda_fuera(client, con_nomina_previa):
    client.force_login(con_nomina_previa.direccion)

    html = client.get(_url(con_nomina_previa.obra, al="2026-09-29")).text

    assert "al 29/09/2026" in html
    # La fecha de corte es la de la obra en curso; la de la consulta es la del acumulado.
    assert '<label for="al">Acumulado al</label>' in html
    assert "Fecha de corte" not in html
    assert not muestra_monto(html, PREVIA)


def test_una_fecha_futura_es_hoy_y_una_que_no_es_fecha_no_existe(client, g):
    client.force_login(g.direccion)

    assert "al 20/10/2026" in client.get(_url(g.obra, al="2026-12-31")).text
    assert client.get(_url(g.obra, al="ayer")).status_code == 404


def test_sin_contratos_autorizados_dice_cuando_aparecen(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "no tiene contratos autorizados con contratistas" in html


def _url(obra, **parametros):
    url = reverse("reportes:obra", args=[obra.pk])
    if parametros:
        url += "?" + "&".join(f"{k}={v}" for k, v in parametros.items())
    return url


def test_entra_quien_ve_los_reportes(client, g):
    """ADR 0004. Una sola obra para toda la matriz de roles: los 200 y los 403 son control uno del
    otro."""
    quienes = {
        **{c: (accesos.con_el_rol(c, g.obra), 200) for c in ["direccion", "contabilidad"]},
        **{
            c or "sin rol": (accesos.con_el_rol(c, g.obra), 403)
            for c in ["residente", "compras", "almacenista", "recursos-humanos", None]
        },
    }

    fallas = accesos.fallas(client, quienes, {"reportes:obra": _url(g.obra)})
    assert not fallas, "\n".join(fallas)


def test_en_el_menu_por_modulos_el_reporte_lleva_su_icono(client, g):
    client.force_login(g.direccion)

    html = client.get(reverse("obras:obra", args=[g.obra.pk])).text

    assert '<svg class="icono" viewBox="0 0 24 24" aria-hidden="true"></svg>' not in html


def test_en_el_menu_el_reporte_no_repite_el_icono_de_otro_modulo(client, g):
    client.force_login(g.direccion)

    modulos = client.get(reverse("obras:obra", args=[g.obra.pk])).context["nav_modulos"]

    iconos = {grupo.titulo: grupo.icono for grupo in modulos}
    del_reporte = iconos.pop("Reportes")
    assert "Avance" in iconos
    assert del_reporte not in iconos.values()


# ADR 0004: sin «ver reportes» no se entra; sin «ver costos», tampoco.


def test_con_ver_reportes_y_sin_ver_costos_no_se_entra(client, g):
    """El menú lo vigila la prueba genérica (`config/tests/test_la_navegacion_ofrece_lo_que_
    abre.py`)."""
    admin = crear_administrador()
    rol = Rol.objects.create(
        clave="solo-reportes", nombre="Solo reportes", permisos=["reportes.ver"]
    )
    usuario = crear_usuario("solo-reportes")
    asignar_rol(admin, usuario, rol, g.obra)
    con_costos = Rol.objects.create(
        clave="reportes-y-costos",
        nombre="Reportes y costos",
        permisos=["reportes.ver", "costos.ver"],
    )
    gerente = crear_usuario("gerente")
    asignar_rol(admin, gerente, con_costos, g.obra)

    client.force_login(usuario)
    assert client.get(_url(g.obra)).status_code == 403
    client.force_login(gerente)
    assert client.get(_url(g.obra)).status_code == 200
