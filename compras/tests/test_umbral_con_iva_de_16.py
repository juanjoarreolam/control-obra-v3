"""El umbral se compara siempre con IVA de 16 % y sin restar ajustes (ADR 0036, `compras.umbral`):
lo que cuenta un pedido es lo mayor entre lo pedido con IVA de 16 % por renglón, sin el ajuste de
IVA, y su total real. Solo cambia cuándo se pide autorización: el total, el PDF y lo por pagar
siguen con el IVA y el ajuste reales.

Umbral de $50,000.00 salvo que se diga, sin otros pedidos. Cada insumo es una unidad al precio que
se dice: el cemento (MAT-CEM) en bultos y la arena (MAT-ARE) en m3.
"""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, pagos, pedidos, proveedores, recepciones, umbral
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido, TasaDeIva
from compras.tests import test_recepciones as de_recepciones
from compras.tests.utiles import (
    ahora_solo_con,
    arboleda,
    clave_en_el_pedido_nuevo,
    constructora_robledo,
    requisitar,
    texto_del_pdf,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from tests.elementos import elemento, etiqueta, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

URGENTE = "Urgente: colado del lunes"

almacenista, foto = de_recepciones.almacenista, de_recepciones.foto


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


def _umbral(g, cifra: str) -> None:
    g.obra.umbral_de_autorizacion = D(cifra)
    g.obra.save()


def _pedido(g, cemex, robledo, *insumos, ajuste="0", motivo=URGENTE):
    """Un pedido a Cemex con una unidad de cada (clave, precio, tasa de IVA)."""
    requisitar(g, *[(g.muros(1), clave, "1") for clave, _, _ in insumos])
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo(clave), D(precio)) for clave, precio, _ in insumos],
    )
    tasas = {g.insumo(clave).pk: tasa for clave, _, tasa in insumos}
    renglones = [
        replace(r, tasa_de_iva=tasas[r.fila.insumo_id]) for r in pedidos.propuesta(g.obra, cemex)
    ]
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        renglones,
        ajuste_de_iva=D(ajuste),
        motivo_de_autorizacion=motivo,
    )


def _cemento(g, cemex, robledo, precio, tasa=TasaDeIva.DIECISEIS, **opciones):
    return _pedido(g, cemex, robledo, ("MAT-CEM", precio, tasa), **opciones)


def _rebasa(client, g, pedido) -> str:
    client.force_login(g.direccion)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    return texto(elemento(elemento(pantalla, "[data-autorizacion]"), "[data-rebasa]"))


# 1 y 2: las tasas de 0 y 8 % cuentan como 16 %.


def test_con_iva_de_0_cuenta_como_16_y_se_paga_lo_real(client, g, cemex, robledo):
    pedido = _cemento(g, cemex, robledo, "45000", TasaDeIva.CERO)

    assert (pedido.total, pedido.valor_para_el_umbral) == (D("45000.00"), D("52200.00"))
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    assert _rebasa(client, g, pedido) == "rebasa por $2,200.00"
    pedidos.autorizar(g.direccion, pedido)
    pedido = Pedido.objects.get(pk=pedido.pk)
    assert (pedido.total, pagos.saldo_por_pagar(pedido)) == (D("45000.00"), D("45000.00"))
    pdf = texto_del_pdf(pedidos.pdf(pedido))
    assert "45,000.00" in pdf and "52,200.00" not in pdf


def test_con_iva_de_8_cuenta_como_16(g, cemex, robledo):
    pedido = _cemento(g, cemex, robledo, "44000", TasaDeIva.OCHO)

    assert (pedido.total, pedido.valor_para_el_umbral) == (D("47520.00"), D("51040.00"))
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR


# 3 y 4: el ajuste de IVA negativo no resta; el positivo que deja el total arriba sí cuenta.


def test_un_ajuste_negativo_no_resta(g, cemex, robledo):
    _umbral(g, "49800.00")

    pedido = _cemento(g, cemex, robledo, "43000", ajuste="-100")

    assert (pedido.total, pedido.valor_para_el_umbral) == (D("49780.00"), D("49880.00"))
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR


@pytest.mark.parametrize(
    ("tope", "estado"),
    [("49900.00", EstadoDePedido.POR_AUTORIZAR), ("49980.00", EstadoDePedido.EMITIDO)],
    ids=["umbral-de-49-900", "umbral-de-49-980"],
)
def test_un_ajuste_positivo_cuenta(g, cemex, robledo, tope, estado):
    _umbral(g, tope)

    pedido = _cemento(g, cemex, robledo, "43000", ajuste="100")

    assert (pedido.total, pedido.valor_para_el_umbral) == (D("49980.00"), D("49980.00"))
    assert pedido.estado == estado


# 5 y 6: los bordes, al centavo y por renglón.


@pytest.mark.parametrize(
    ("precio", "valor", "estado"),
    [
        ("43103.45", D("50000.00"), EstadoDePedido.EMITIDO),
        ("43103.46", D("50000.01"), EstadoDePedido.POR_AUTORIZAR),
    ],
    ids=["50-mil-justos", "50-mil-y-un-centavo"],
)
def test_los_bordes_a_16(g, cemex, robledo, precio, valor, estado):
    pedido = _cemento(g, cemex, robledo, precio)

    assert (pedido.valor_para_el_umbral, pedido.estado) == (valor, estado)


def test_el_iva_de_16_se_redondea_por_renglon(g, cemex, robledo):
    """Dos renglones de $10.03: $11.63 cada uno, $23.26; redondear el total daría $23.27."""
    _umbral(g, "23.26")

    pedido = _pedido(
        g,
        cemex,
        robledo,
        ("MAT-CEM", "10.03", TasaDeIva.CERO),
        ("MAT-ARE", "10.03", TasaDeIva.CERO),
        motivo="",
    )

    assert (pedido.valor_para_el_umbral, pedido.estado) == (D("23.26"), EstadoDePedido.EMITIDO)


# 7: tasas mezcladas en un pedido.


def test_tasas_mezcladas(g, cemex, robledo):
    pedido = _pedido(
        g,
        cemex,
        robledo,
        ("MAT-CEM", "20000", TasaDeIva.DIECISEIS),
        ("MAT-ARE", "23200", TasaDeIva.CERO),
    )

    assert (pedido.total, pedido.valor_para_el_umbral) == (D("46400.00"), D("50112.00"))
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR


# 8: con los pedidos recientes.


def test_con_un_reciente_a_16_y_otro_a_0(g, cemex, robledo):
    """A, de $4,640.00, y B, de $40,000.00 a 0 %: cuentan 46,400 + 4,640 = $51,040.00; con los
    totales reales ($44,640.00) no rebasaría."""
    a = _cemento(g, cemex, robledo, "4000")
    assert a.total == D("4640.00")

    b = _pedido(g, cemex, robledo, ("MAT-ARE", "40000", TasaDeIva.CERO))

    assert (b.total, b.valor_para_el_umbral, b.recientes_para_el_umbral) == (
        D("40000.00"),
        D("46400.00"),
        D("4640.00"),
    )
    assert b.estado == EstadoDePedido.POR_AUTORIZAR


@pytest.mark.parametrize(
    ("tasa", "ajuste", "total"),
    [
        (TasaDeIva.CERO, "0", D("22000.00")),
        (TasaDeIva.OCHO, "0", D("23760.00")),
        (TasaDeIva.DIECISEIS, "-100", D("25420.00")),
    ],
    ids=["reciente-a-0", "reciente-a-8", "reciente-con-ajuste-negativo"],
)
def test_un_reciente_cuenta_a_16_y_sin_restar_su_ajuste(g, cemex, robledo, tasa, ajuste, total):
    """A, de $22,000.00 sin IVA, cuenta $25,520.00 con cualquier tasa y con un ajuste negativo. B,
    igual y a 0 %, cuenta otros $25,520.00: juntos, $51,040.00. Con el total real de A no llegaría
    a esa cifra."""
    a = _cemento(g, cemex, robledo, "22000", tasa, ajuste=ajuste, motivo="")
    assert (a.total, a.estado) == (total, EstadoDePedido.EMITIDO)

    b = _pedido(g, cemex, robledo, ("MAT-ARE", "22000", TasaDeIva.CERO))

    assert (b.total, b.valor_para_el_umbral, b.recientes_para_el_umbral) == (
        D("22000.00"),
        D("25520.00"),
        D("25520.00"),
    )
    assert b.estado == EstadoDePedido.POR_AUTORIZAR


# 10 y 11: sin ver costos, y los pedidos de antes.


def test_sin_ver_costos_ni_el_aviso_ni_lo_que_cuenta_y_al_enviar_pide_el_motivo(
    client, g, cemex, robledo
):
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("45000"))])
    sin_costos = ahora_solo_con(g.compras, g.obra, Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS)
    client.force_login(sin_costos)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    envio = envio_al_abrir(client, url)
    pantalla = client.get(url).text

    assert "data-rebasa-el-umbral" not in pantalla
    assert "data-recientes" not in pantalla
    assert not muestra_monto(pantalla, D("52200.00"))
    assert not muestra_monto(pantalla, D("45000.00"))

    insumo = clave_en_el_pedido_nuevo(g.insumo("MAT-CEM"))
    respuesta = client.post(url, envio | {"empresa": [robledo.pk], f"iva-{insumo}": ["0"]})

    assert respuesta.status_code == 200
    assert "escribe por qué" in elemento(respuesta.text, "[data-motivo-de-autorizacion]")
    assert not Pedido.objects.exists()


def test_un_pedido_de_antes_con_iva_de_0_sigue_emitido(client, g, cemex, robledo):
    """Emitido bajo la regla de antes (su total de $45,000.00 bajo el umbral), sin la medida: no se
    reevalúa."""
    _umbral(g, "60000.00")
    pedido = _cemento(g, cemex, robledo, "45000", TasaDeIva.CERO, motivo="")
    Pedido.objects.filter(pk=pedido.pk).update(valor_para_el_umbral=None)
    _umbral(g, "50000.00")

    client.force_login(g.direccion)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk]))

    pedido.refresh_from_db()
    assert (pedido.estado, pedido.folio) == (EstadoDePedido.EMITIDO, "CA-1")
    assert pantalla.status_code == 200
    assert texto(elemento(pantalla.text, "[data-folio-del-pedido]")) == "CA-1"  # control
    assert "data-autorizacion" not in pantalla.text


# `umbral.valor` y el formulario hacen la misma cuenta.


def test_valor_cuenta_lo_que_sigue_pedido(
    g, cemex, robledo, almacenista, archivos_en_memoria, foto
):
    """3 bultos a $15,000.00 con IVA de 0 % cuentan $52,200.00. Llegan 2 y se cierra con
    faltante: sigue pedido lo de 2, que cuenta $34,800.00 (su total, $30,000.00)."""
    requisitar(g, (g.muros(1), "MAT-CEM", "3"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("15000"))])
    renglones = [replace(r, tasa_de_iva=TasaDeIva.CERO) for r in pedidos.propuesta(g.obra, cemex)]
    pedido = pedidos.crear(
        g.compras, g.obra, cemex, robledo, renglones, motivo_de_autorizacion=URGENTE
    )
    assert umbral.valor(pedido) == D("52200.00")
    pedidos.autorizar(g.direccion, pedido)
    pedido = Pedido.objects.get(pk=pedido.pk)
    (bultos,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {bultos: D("2")}, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido, "No hay más")

    pedido = Pedido.objects.get(pk=pedido.pk)

    assert (pedido.total, umbral.valor(pedido)) == (D("30000.00"), D("34800.00"))


def test_el_formulario_cuenta_lo_escrito_como_el_pedido_que_crea(client, g, cemex, robledo):
    """Un bulto de $45,000.00 con IVA de 0 %: el total, $45,000.00, no llega al umbral, pero lo
    escrito cuenta $52,200.00 y el formulario avisa con esa cifra; el pedido que crea con eso
    cuenta lo mismo."""
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("45000"))])
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    insumo = clave_en_el_pedido_nuevo(g.insumo("MAT-CEM"))
    envio = envio_al_abrir(client, url) | {"empresa": [robledo.pk], f"iva-{insumo}": ["0"]}

    pantalla = client.post(url, envio).text  # sin motivo: vuelve, con el aviso

    aviso = elemento(pantalla, "[data-rebasa-el-umbral]")
    assert "hidden" not in etiqueta(pantalla, "[data-rebasa-el-umbral]")
    assert "hidden" not in etiqueta(aviso, "[data-valor-del-umbral]")
    assert texto(elemento(aviso, "[data-valor]")) == "$52,200.00"
    total = elemento(elemento(pantalla, "[data-total-del-pedido]"), "[data-total]")
    assert texto(total) == "$45,000.00"
    assert not Pedido.objects.exists()

    client.post(url, envio | {"motivo_de_autorizacion": [URGENTE]})

    pedido = Pedido.objects.get()
    assert (pedido.total, pedido.valor_para_el_umbral) == (D("45000.00"), D("52200.00"))
