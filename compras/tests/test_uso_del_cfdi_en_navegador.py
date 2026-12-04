"""El uso del CFDI al elegir otra empresa, en Chromium (fixture `navegador`): en el formulario del
pedido y en el de la solicitud de cotización, el campo pasa al uso habitual de la elegida, o a
«Sin uso del CFDI» si no tiene (static/js/uso-del-cfdi.js). Sin JavaScript se queda con lo que
muestra (`test_uso_del_cfdi`).

Robledo factura con G01, Norte con I01 y Sur no tiene uso habitual. Cemex pidió por última vez a
nombre de Robledo: el pedido llega con Robledo y G01; la solicitud, que no propone la empresa por
el proveedor (#655), llega en «Elige la empresa» y ahí se elige Robledo."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def empresas_del_grupo():
    admin = crear_administrador()
    datos = (
        ("Constructora Robledo SA de CV", "CA", "CAA010101AB1", "G01"),
        ("Edificaciones del Norte SA", "EN", "EDN020202CD2", "I01"),
        ("Obras del Sur SA", "OS", "OSU030303EF3", ""),
    )
    return [
        empresas.dar_de_alta(admin, nombre, clave=clave, rfc=rfc, uso_del_cfdi=uso)
        for nombre, clave, rfc, uso in datos
    ]


def _listo_para_pedir(g, proveedor):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("2"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo("MAT-CEM"), D("195"))])


@pytest.fixture
def cemex(g, empresas_del_grupo):
    robledo = empresas_del_grupo[0]
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    _listo_para_pedir(g, cemex)
    pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    _listo_para_pedir(g, cemex)
    return cemex


def _al_elegir_otra_empresa_el_uso_pasa_al_habitual(pagina, empresas_del_grupo):
    robledo, norte, sur = empresas_del_grupo
    empresa, uso = pagina.locator("#id_empresa"), pagina.locator("#id_uso_del_cfdi")
    expect(empresa).to_have_value(str(robledo.pk))
    expect(uso).to_have_value("G01")

    empresa.select_option(str(norte.pk))
    expect(uso).to_have_value("I01")
    empresa.select_option(str(sur.pk))
    expect(uso).to_have_value("")
    expect(uso.locator("option:checked")).to_have_text("Sin uso del CFDI")
    uso.select_option("I05")  # compras elige otro
    empresa.select_option(str(robledo.pk))
    expect(uso).to_have_value("G01")
    empresa.select_option("")  # «Elige la empresa»
    expect(uso).to_have_value("")


def test_en_el_pedido_el_uso_sigue_a_la_empresa_elegida_y_se_guarda_el_que_muestra(
    navegador, g, cemex, empresas_del_grupo
):
    norte = empresas_del_grupo[1]
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}")

    _al_elegir_otra_empresa_el_uso_pasa_al_habitual(pagina, empresas_del_grupo)

    pagina.locator("#id_empresa").select_option(str(norte.pk))
    expect(pagina.locator("#id_uso_del_cfdi")).to_have_value("I01")
    pagina.locator("#id_uso_del_cfdi").select_option("I08")
    pagina.get_by_role("button", name="Crear pedido").click()
    expect(pagina.locator("[data-uso-del-cfdi]")).to_have_text(
        "Uso del CFDI: I08 Otra maquinaria y equipo"
    )
    nuevo = Pedido.objects.latest("pk")
    assert (nuevo.empresa, nuevo.uso_del_cfdi) == (norte, "I08")


def test_en_la_solicitud_de_cotizacion_el_uso_sigue_a_la_empresa_elegida(
    navegador, g, cemex, empresas_del_grupo
):
    robledo = empresas_del_grupo[0]
    pagina = navegador(g.compras)
    pagina.goto(reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk]))
    expect(pagina.locator("#id_empresa")).to_have_value("")
    expect(pagina.locator("#id_uso_del_cfdi")).to_have_value("")
    pagina.locator("#id_empresa").select_option(str(robledo.pk))

    _al_elegir_otra_empresa_el_uso_pasa_al_habitual(pagina, empresas_del_grupo)
