"""El SKU del proveedor en el pedido nuevo (spec #86, ticket #88): cada insumo del pedido trae su
campo SKU con el recordado (de ese proveedor, esa clave de insumo y esa unidad) ya escrito; lo
escrito se copia al pedido y sale en el PDF y, si no está vacío, se vuelve el recordado. En un
artículo de la bolsa se escribe y sale en el PDF, pero no se recuerda. La solicitud de cotización
no lleva SKU.

Caso base: en Bosques Arboleda, R-1 pide varilla corrugada (ACE-038, en TON, con «1 PZA = 0.00672
TON») 10 PZA y cemento gris (CEM-50) 4 bultos para los muros del Edificio 1. Proveedor A cotiza la
varilla a 95 la PZA y el cemento a 195 el bulto. Las pantallas se prueban con el cliente de Django,
como las ve quien no corre JavaScript, y los envíos se arman con lo que pinta la pantalla
(`tests.envio`).
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, skus
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import (
    arboleda,
    clave_en_el_pedido_nuevo,
    requisitar,
    tabla_del_pdf,
    texto_del_pdf,
    varilla_en_ton_con_pza,
    varilla_y_cemento_del_sku,
)
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo
from tests.elementos import elemento
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def insumos(g):
    """(la varilla, el cemento, PZA)."""
    return varilla_en_ton_con_pza(g)


@pytest.fixture
def varilla(insumos):
    return insumos[0]


@pytest.fixture
def cemento(insumos):
    return insumos[1]


@pytest.fixture
def pza(insumos):
    return insumos[2]


@pytest.fixture
def proveedor_a(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Proveedor A")


@pytest.fixture
def proveedor_b(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Proveedor B")


def _requisitar(g, pza, *, cemento: bool = True):
    """Una requisición de la varilla, 10 PZA, y (con `cemento`) del cemento, 4 bultos."""
    renglones = [(g.muros(1), "ACE-038", "10", pza)]
    if cemento:
        renglones.append((g.muros(1), "CEM-50", "4"))
    requisitar(g, *renglones)


def _cotizar(g, proveedor, varilla, cemento, *, en=None):
    """`proveedor` cotiza la varilla en `en` (95 la PZA; sin `en`, 14,000 la TON) y el cemento a
    195 el bulto."""
    de_la_varilla = Precio(varilla, D("95"), en) if en else Precio(varilla, D("14000"))
    cotizaciones.capturar(g.compras, g.obra, proveedor, [de_la_varilla, Precio(cemento, D("195"))])


def _url(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def _campo_sku(html: str, de) -> str:
    """Lo que dice el campo SKU del insumo del pedido `de` (un insumo de Opus o un artículo de la
    bolsa) en la ventana, dentro de su sección."""
    seccion = elemento(html, f"[data-de-insumo={clave_en_el_pedido_nuevo(de)}]")
    campo = re.search(
        r'<input[^>]*name="sku-[^"]*"[^>]*>', elemento(seccion, "[data-sku-del-insumo]")
    )
    assert campo is not None, "La sección no trae el campo SKU."
    valor = re.search(r'value="([^"]*)"', campo.group(0))
    return valor.group(1) if valor else ""


def _ventana(client, g, proveedor) -> str:
    client.force_login(g.compras)
    respuesta = client.get(_url(g, proveedor))
    assert respuesta.status_code == 200
    return respuesta.text


# La ventana trae el campo SKU de cada insumo del pedido, con el recordado ya escrito.


def test_trae_el_recordado_de_su_proveedor_clave_y_unidad_y_el_cemento_vacio(
    client, g, varilla, cemento, pza, proveedor_a
):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    _requisitar(g, pza)
    _cotizar(g, proveedor_a, varilla, cemento, en=pza)

    html = _ventana(client, g, proveedor_a)

    assert _campo_sku(html, varilla) == "VAR-38"
    assert _campo_sku(html, cemento) == ""


def test_la_misma_varilla_cotizada_en_ton_trae_el_campo_vacio(
    client, g, varilla, cemento, pza, proveedor_a
):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    _requisitar(g, pza)
    _cotizar(g, proveedor_a, varilla, cemento)

    html = _ventana(client, g, proveedor_a)

    assert _campo_sku(html, varilla) == ""
    assert "Varilla corrugada" in elemento(html, f"[data-de-insumo=i{varilla.pk}]")


def test_el_pedido_de_la_varilla_a_otro_proveedor_trae_el_campo_vacio(
    client, g, varilla, cemento, pza, proveedor_a, proveedor_b
):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    _requisitar(g, pza)
    _cotizar(g, proveedor_b, varilla, cemento, en=pza)

    html = _ventana(client, g, proveedor_b)

    assert _campo_sku(html, varilla) == ""
    assert "Varilla corrugada" in elemento(html, f"[data-de-insumo=i{varilla.pk}]")


def test_el_pedido_desde_otra_obra_con_la_clave_trae_el_recordado(
    client, g, varilla, pza, proveedor_a
):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    otra = arboleda(obra="Bosques Encino", sufijo="-encino")
    varilla_de_la_otra, cemento_de_la_otra = _de_la_otra_obra(otra)
    _requisitar(otra, pza)
    _cotizar(otra, proveedor_a, varilla_de_la_otra, cemento_de_la_otra, en=pza)

    html = _ventana(client, otra, proveedor_a)

    assert _campo_sku(html, varilla_de_la_otra) == "VAR-38"
    assert _campo_sku(html, cemento_de_la_otra) == ""


def _de_la_otra_obra(otra):
    """La varilla (ACE-038 en TON, que ve la PZA de Arboleda) y el cemento de `otra`."""
    varilla, cemento = varilla_y_cemento_del_sku(otra)
    Insumo.objects.filter(pk=varilla.pk).update(unidad="TON")
    varilla.refresh_from_db()
    return varilla, cemento


def _de_la_otra_obra_en_kg(otra):
    """La varilla de `otra` con la misma clave, ACE-038, pero en KG, con su «1 PZA = 6.72 KG», y
    su cemento: (la varilla, el cemento, esa PZA)."""
    varilla, cemento = varilla_y_cemento_del_sku(otra)
    Insumo.objects.filter(pk=varilla.pk).update(unidad="KG")
    varilla.refresh_from_db()
    return varilla, cemento, unidades.definir(otra.compras, varilla, "PZA", D("6.72"))


def _envio(client, g, proveedor, robledo, **cambios) -> dict:
    """Lo que manda la ventana recién abierta, sin JavaScript, con la empresa elegida y `cambios`
    encima."""
    client.force_login(g.compras)
    datos = envio_al_abrir(client, _url(g, proveedor))
    datos["empresa"] = [str(robledo.pk)]
    datos.update({nombre: [valor] for nombre, valor in cambios.items()})
    return datos


def _pedir(client, g, proveedor, robledo, **cambios) -> Pedido:
    """Crea desde la ventana el pedido a `proveedor` de todo lo listo para pedirle."""
    antes = set(Pedido.objects.values_list("pk", flat=True))
    respuesta = client.post(_url(g, proveedor), _envio(client, g, proveedor, robledo, **cambios))
    assert respuesta.status_code == 302, respuesta.content.decode()[:2000]
    return Pedido.objects.exclude(pk__in=antes).get()


def _sku(insumo) -> str:
    """El nombre del campo SKU de `insumo` en la ventana."""
    return f"sku-{clave_en_el_pedido_nuevo(insumo)}"


def _skus_del_pedido(pedido, insumo) -> set[str]:
    """El SKU de cada renglón de `insumo` en `pedido` (todos llevan el mismo)."""
    return set(
        pedido.renglones.filter(renglon_de_requisicion__insumo=insumo).values_list("sku", flat=True)
    )


def _sku_en_el_pdf(pedido, descripcion: str) -> str:
    """Lo que dice la celda SKU de la fila del PDF de `pedido` cuya descripción es `descripcion`;
    "" si no lleva (una celda vacía no da línea: la descripción queda segunda)."""
    pedido.refresh_from_db()
    (fila,) = [f for f in tabla_del_pdf(pedidos.pdf(pedido)) if descripcion in f[1:3]]
    return fila[1] if fila[2] == descripcion else ""


@pytest.fixture
def caso(g, varilla, cemento, pza, proveedor_a):
    """El caso base con «VAR-38» recordado para Proveedor A, la varilla y PZA."""
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    _requisitar(g, pza)
    _cotizar(g, proveedor_a, varilla, cemento, en=pza)
    return g


# Lo escrito se copia al pedido, sin espacios sobrantes, con un tope de 60 caracteres.


def test_lo_escrito_con_espacios_se_copia_al_pedido_y_al_pdf_sin_ellos(
    client, caso, varilla, proveedor_a, robledo
):
    pedido = _pedir(client, caso, proveedor_a, robledo, **{_sku(varilla): " VAR-38 "})

    assert _skus_del_pedido(pedido, varilla) == {"VAR-38"}
    assert _sku_en_el_pdf(pedido, "Varilla corrugada") == "VAR-38"


def test_con_60_caracteres_se_crea_el_pedido(client, caso, varilla, proveedor_a, robledo):
    sesenta = "V" * 60

    pedido = _pedir(client, caso, proveedor_a, robledo, **{_sku(varilla): sesenta})

    assert _skus_del_pedido(pedido, varilla) == {sesenta}


def test_con_61_caracteres_el_campo_muestra_un_mensaje_y_no_se_crea_ningun_pedido(
    client, caso, varilla, proveedor_a, robledo
):
    datos = _envio(client, caso, proveedor_a, robledo, **{_sku(varilla): "V" * 61})

    respuesta = client.post(_url(caso, proveedor_a), datos)

    assert respuesta.status_code == 200
    seccion = elemento(respuesta.text, f"[data-de-insumo={clave_en_el_pedido_nuevo(varilla)}]")
    assert "El SKU lleva a lo más 60 caracteres." in elemento(seccion, "[data-sku-del-insumo]")
    assert not Pedido.objects.exists()


# Escribir un SKU distinto cambia el recordado; dejarlo vacío no lo borra; los pedidos anteriores
# no cambian.


def test_otro_sku_en_el_pedido_2_cambia_el_recordado_y_no_toca_el_pedido_1(
    client, caso, varilla, pza, proveedor_a, robledo
):
    pedido_1 = _pedir(client, caso, proveedor_a, robledo)
    _requisitar(caso, pza, cemento=False)

    pedido_2 = _pedir(client, caso, proveedor_a, robledo, **{_sku(varilla): "VAR-038"})
    _requisitar(caso, pza, cemento=False)

    assert _skus_del_pedido(pedido_1, varilla) == {"VAR-38"}
    assert _skus_del_pedido(pedido_2, varilla) == {"VAR-038"}
    assert _campo_sku(_ventana(client, caso, proveedor_a), varilla) == "VAR-038"
    assert _sku_en_el_pdf(pedido_1, "Varilla corrugada") == "VAR-38"


def test_borrar_el_campo_deja_el_pedido_sin_sku_y_no_borra_el_recordado(
    client, caso, varilla, cemento, pza, proveedor_a, robledo
):
    pedido = _pedir(client, caso, proveedor_a, robledo, **{_sku(varilla): ""})
    _requisitar(caso, pza, cemento=False)

    assert _skus_del_pedido(pedido, varilla) == {""}
    assert _sku_en_el_pdf(pedido, "Varilla corrugada") == ""
    assert _campo_sku(_ventana(client, caso, proveedor_a), varilla) == "VAR-38"


def test_sin_nada_recordado_lo_escrito_se_vuelve_el_recordado(
    client, g, varilla, cemento, pza, proveedor_a, robledo
):
    _requisitar(g, pza)
    _cotizar(g, proveedor_a, varilla, cemento, en=pza)
    assert _campo_sku(_ventana(client, g, proveedor_a), varilla) == ""  # nada recordado

    _pedir(client, g, proveedor_a, robledo, **{_sku(varilla): "VAR-38"})
    _requisitar(g, pza)

    html = _ventana(client, g, proveedor_a)
    assert _campo_sku(html, varilla) == "VAR-38"
    assert _campo_sku(html, cemento) == ""


def test_la_misma_clave_con_otra_unidad_de_opus_lleva_su_propio_sku(
    client, g, varilla, cemento, pza, proveedor_a, robledo
):
    """En Bosques Encino la ACE-038 viene en KG: para el SKU recordado es otro insumo, aunque la
    clave, el proveedor y el nombre de la unidad en que se pide (PZA) sean los mismos."""
    otra = arboleda(obra="Bosques Encino", sufijo="-encino")
    otra.obra.umbral_de_autorizacion = D("100000")
    otra.obra.save()
    varilla_en_kg, cemento_de_la_otra, pza_de_kg = _de_la_otra_obra_en_kg(otra)
    _requisitar(g, pza)
    _cotizar(g, proveedor_a, varilla, cemento, en=pza)
    _requisitar(otra, pza_de_kg)
    _cotizar(otra, proveedor_a, varilla_en_kg, cemento_de_la_otra, en=pza_de_kg)

    _pedir(client, g, proveedor_a, robledo, **{_sku(varilla): "VAR-38"})

    assert _campo_sku(_ventana(client, otra, proveedor_a), varilla_en_kg) == ""

    _pedir(client, otra, proveedor_a, robledo, **{_sku(varilla_en_kg): "VAR-6M"})
    _requisitar(g, pza, cemento=False)
    _requisitar(otra, pza_de_kg, cemento=False)

    # Cada una trae el suyo: el de Encino no reemplazó al de Arboleda.
    assert _campo_sku(_ventana(client, g, proveedor_a), varilla) == "VAR-38"
    assert _campo_sku(_ventana(client, otra, proveedor_a), varilla_en_kg) == "VAR-6M"


# En un artículo de la bolsa, el SKU se escribe y sale en el PDF, pero no se recuerda.


def test_en_un_articulo_de_la_bolsa_sale_en_el_pdf_y_no_se_recuerda(
    client, g, varilla, cemento, pza, proveedor_a, robledo
):
    """Se piden 1 de los 2 pares de guantes con «GU-10» y la varilla con «VAR-38»: en el pedido
    nuevo de lo que queda, la varilla (control) trae el suyo y los guantes, nada."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    _requisitar(g, pza, cemento=False)
    cotizaciones.capturar(
        g.compras, g.obra, proveedor_a, [Precio(varilla, D("95"), pza), Precio(guantes, D("85"))]
    )
    clave = clave_en_el_pedido_nuevo(guantes)

    pedido = _pedir(
        client,
        g,
        proveedor_a,
        robledo,
        **{_sku(guantes): "GU-10", f"cantidad-{clave}": "1", _sku(varilla): "VAR-38"},
    )
    _requisitar(g, pza, cemento=False)

    assert _sku_en_el_pdf(pedido, "Guantes de carnaza") == "GU-10"
    assert _sku_en_el_pdf(pedido, "Varilla corrugada") == "VAR-38"
    html = _ventana(client, g, proveedor_a)
    assert _campo_sku(html, guantes) == ""
    assert _campo_sku(html, varilla) == "VAR-38"


# Un pedido que rebasa el umbral también guarda el SKU.


def test_sobre_el_umbral_sin_motivo_regresa_con_el_sku_escrito_y_con_motivo_lo_guarda(
    client, caso, varilla, proveedor_a, robledo
):
    caso.obra.umbral_de_autorizacion = D("100")
    caso.obra.save()
    datos = _envio(client, caso, proveedor_a, robledo, **{_sku(varilla): "VAR-038"})

    respuesta = client.post(_url(caso, proveedor_a), datos)

    assert respuesta.status_code == 200
    assert "escribe por qué" in elemento(respuesta.text, "[data-motivo-de-autorizacion]")
    assert _campo_sku(respuesta.text, varilla) == "VAR-038"
    assert not Pedido.objects.exists()

    datos["motivo_de_autorizacion"] = ["Urgente para el colado"]
    respuesta = client.post(_url(caso, proveedor_a), datos)

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    assert _skus_del_pedido(pedido, varilla) == {"VAR-038"}


# La solicitud de cotización no lleva SKU.


def test_la_solicitud_de_cotizacion_no_lleva_el_sku_y_el_pdf_del_pedido_si(
    client, caso, varilla, proveedor_a, robledo
):
    url = reverse("compras:solicitud_de_cotizacion", args=[caso.obra.pk])
    client.force_login(caso.compras)
    datos = {
        "empresa": robledo.pk,
        "proveedor": proveedor_a.pk,
        "lugar_de_entrega": "Calle Pino 12, Durango",
        "fecha_limite": "2026-12-20",
        "condiciones": "",
        "contacto": "Compras",
        f"incluir-i{varilla.pk}": "on",
        f"cantidad-i{varilla.pk}": "10",
    }

    respuesta = client.post(f"{url}?proveedor={proveedor_a.pk}", datos)

    assert respuesta["Content-Type"] == "application/pdf"
    solicitud = texto_del_pdf(respuesta.content)
    assert "Varilla corrugada" in solicitud
    assert "VAR-38" not in solicitud
    # Control: el PDF del pedido de la misma varilla al mismo proveedor sí lo dice.
    pedido = _pedir(client, caso, proveedor_a, robledo)
    assert _sku_en_el_pdf(pedido, "Varilla corrugada") == "VAR-38"
