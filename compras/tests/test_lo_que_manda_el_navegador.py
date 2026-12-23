"""El texto que el navegador manda en Compras (`cuentas.enviados.texto`): la búsqueda, los motivos y
el SKU se leen sin el carácter nulo, que la base no guarda ni busca. Y lo que no es una cifra que se
guarde, en el pedido nuevo, regresa la pantalla con el error en su campo."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.insumo_del_pedido import insumos_para_contar
from compras.models import EstadoDePedido, EstadoDeRenglon, Pedido, RenglonDeRequisicion
from compras.tests.utiles import (
    arboleda,
    cantidad_en_el_pedido_nuevo,
    constructora_robledo,
    otro_residente,
    requisitar,
)
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo
from tests.elementos import elemento
from tests.enviados import NO_SON_CIFRAS
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def pedido(g):
    """4 bultos de cemento pedidos a Cemex, ya emitidos."""
    requisitar(g, (g.muros(1), "MAT-CEM", "4"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))


def test_la_busqueda_de_otros_insumos_se_lee_sin_el_caracter_nulo(client, g):
    clavo = Insumo.objects.create(
        obra=g.obra, clave="MAT-CLA", descripcion="Clavo", unidad="kg", tipo=1, costo=40
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = reverse("compras:agregar", args=[requisicion.pk])
    cemento = g.insumo("MAT-CEM")

    def ofrecidos(buscado: str) -> set[str]:
        """Las casillas del paso «¿Qué insumos?»."""
        respuesta = client.get(
            url, {"p": g.muros(1).pk, "insumo": cemento.pk, "q": buscado, "buscar": "1"}
        )
        assert respuesta.status_code == 200
        return set(
            re.findall(r'<input type="checkbox" name="insumo" value="(\d+)"', respuesta.text)
        )

    assert str(clavo.pk) in ofrecidos("Cla\0v")
    assert str(clavo.pk) not in ofrecidos("Alam")  # control: solo sale al buscarlo


def test_el_motivo_de_un_renglon_y_el_de_un_articulo_se_guardan_sin_el_caracter_nulo(client, g):
    requisicion = requisitar(g, (g.muros(1), "MAT-CEM", "3"), (g.muros(2), "MAT-CEM", "2"))
    cancelado, rechazado = requisicion.renglones.order_by("pk")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    client.force_login(g.residente)
    client.post(reverse("compras:cancelar_renglon", args=[cancelado.pk]), {"motivo": "Ya\0 no"})
    client.force_login(g.compras)
    client.post(reverse("compras:rechazar", args=[rechazado.pk]), {"motivo": "Hay\0 en almacén"})
    client.post(reverse("compras:rechazar_articulo", args=[guantes.pk]), {"motivo": "So\0bran"})

    for uno in (cancelado, rechazado, guantes):
        uno.refresh_from_db()
    assert (cancelado.estado, cancelado.motivo) == (EstadoDeRenglon.CANCELADO, "Ya no")
    assert (rechazado.estado, rechazado.motivo) == (EstadoDeRenglon.RECHAZADO, "Hay en almacén")
    assert (guantes.estado, guantes.motivo) == (EstadoDeRenglon.RECHAZADO, "Sobran")


def test_el_motivo_de_lo_que_rebasa_se_guarda_sin_el_caracter_nulo(client, g):
    """Al enviar se pide el motivo del renglón que rebasa porque otra requisición se adelantó."""
    borrador = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("3"))
    requisitar(g, (g.muros(1), "MAT-CEM", "2"), por=otro_residente(g))
    client.force_login(g.residente)
    url = reverse("compras:enviar", args=[borrador.pk])

    client.post(url, {f"motivo-{renglon.pk}": "Se des\0perdició"})

    renglon.refresh_from_db()
    assert (renglon.exceso, renglon.motivo_de_exceso) == (D("1"), "Se desperdició")


def test_el_sku_y_el_motivo_del_pedido_se_guardan_sin_el_caracter_nulo(client, g, pedido):
    client.force_login(g.compras)
    (insumo,) = insumos_para_contar(pedido.renglones.all())

    client.post(
        reverse("compras:corregir_sku", args=[pedido.pk]),
        {"insumo": insumo.clave, "sku": "CEM\0-050"},
    )
    client.post(reverse("compras:cancelar_pedido", args=[pedido.pk]), {"motivo": "No\0 surte"})

    assert {r.sku for r in pedido.renglones.all()} == {"CEM-050"}
    pedido.refresh_from_db()
    assert (pedido.estado, pedido.motivo) == (EstadoDePedido.CANCELADO, "No surte")


@pytest.mark.parametrize("pantalla", ["corregir_sku", "tomar_sku"])
def test_la_clave_de_la_linea_del_pedido_se_lee_sin_el_caracter_nulo(client, g, pedido, pantalla):
    """El `insumo` que se manda al corregir o al tomar un SKU: la clave de su línea en el pedido."""
    client.force_login(g.compras)
    (insumo,) = insumos_para_contar(pedido.renglones.all())

    client.post(
        reverse(f"compras:{pantalla}", args=[pedido.pk]),
        {"insumo": f"{insumo.clave[0]}\0{insumo.clave[1:]}", "sku": "CEM-050"},
    )

    assert {r.sku for r in pedido.renglones.all()} == {"CEM-050"}


def test_el_motivo_de_la_correccion_de_una_unidad_se_guarda_sin_el_caracter_nulo(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.residente, cemento, "kilo", D("0.02"))
    propuesta = unidades.proponer(g.compras, kilo, D("0.025"), "Bulto de 40 kg.", obra=g.obra)
    client.force_login(crear_administrador())

    client.post(
        reverse("compras:rechazar_correccion", args=[cemento.pk, propuesta.pk]),
        {"motivo": "Es\0 otra clave."},
    )

    propuesta.refresh_from_db()
    assert propuesta.motivo_de_rechazo == "Es otra clave."


def _campo_del_pedido_nuevo(g, cual: str) -> str:
    """El nombre del campo de la cantidad de su única partida o el del total del cemento."""
    if cual == "total":
        return f"total-i{g.insumo('MAT-CEM').pk}"
    return cantidad_en_el_pedido_nuevo(RenglonDeRequisicion.objects.get())


@pytest.mark.parametrize("mala", [*NO_SON_CIFRAS, "abc"])
@pytest.mark.parametrize("cual", ["cantidad", "total"])
def test_lo_que_no_es_una_cifra_en_el_pedido_nuevo_regresa_con_su_error(client, g, cual, mala):
    requisitar(g, (g.muros(1), "MAT-CEM", "4"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    robledo = constructora_robledo()
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    envio = envio_al_abrir(client, url) | {"empresa": [robledo.pk], "uso_del_cfdi": ["G01"]}
    campo = _campo_del_pedido_nuevo(g, cual)

    respuesta = client.post(url, envio | {campo: [mala]})

    assert respuesta.status_code == 200
    # Uno solo, y en el insumo: el del campo.
    del_cemento = elemento(respuesta.text, f"[data-de-insumo=i{g.insumo('MAT-CEM').pk}]")
    assert del_cemento.count('class="errorlist"') == 1
    assert not Pedido.objects.exists()
    # Control: el mismo envío, con 3 en el campo, sí crea el pedido.
    client.post(url, envio | {campo: ["3"]})
    assert [r.cantidad for r in Pedido.objects.get().renglones.all()] == [D("3")]
