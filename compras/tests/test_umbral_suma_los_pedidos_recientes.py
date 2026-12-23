"""Una compra partida en varios pedidos se mide junta (ADR 0036, `compras.umbral`): a lo que cuenta
un pedido nuevo se suma lo que cuentan hoy los demás pedidos de la misma obra al mismo proveedor de
los últimos 7 días naturales, en la hora de la app. Lo decide `pedidos.crear` una vez, al crearlo.

Umbral de $50,000.00, IVA de 16 % y hoy lunes 14 de diciembre de 2026 a las 10:00. Cada pedido es
un bulto de cemento al precio que da su total: $25,862.07 da $30,000.00; $21,551.72, $25,000.00;
$17,241.38, $20,000.00, y $17,241.39, $20,000.01.
"""

import datetime
from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, empresas, pedidos, proveedores, recepciones, umbral
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Pedido, TasaDeIva
from compras.tests import test_recepciones as de_recepciones
from compras.tests.utiles import (
    ahora_solo_con,
    arboleda,
    constructora_robledo,
    requisitar,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras import avisos
from obras.models import Obra
from obras.tests.utiles import crear_administrador
from tests.a_la_hora import a_las
from tests.elementos import elemento, etiqueta, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

URGENTE = "Urgente: colado del lunes"
HOY = datetime.date(2026, 12, 14)

almacenista, foto = de_recepciones.almacenista, de_recepciones.foto


def _dia(n: int) -> datetime.date:
    """El `n` de diciembre de 2026."""
    return datetime.date(2026, 12, n)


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


def _pedido(g, proveedor, empresa, precio, *, motivo=URGENTE, bultos="1", clave="MAT-CEM"):
    """`bultos` del insumo `clave` (cemento, si no se dice) a `precio`, pedidos a `proveedor` a
    nombre de `empresa` en la obra de `g`, ahora."""
    requisitar(g, (g.muros(1), clave, bultos))
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo(clave), D(precio))])
    return _crear(g, proveedor, empresa, motivo=motivo, clave=clave)


def _crear(g, proveedor, empresa, *, motivo=URGENTE, clave="MAT-CEM"):
    """El pedido de lo por pedir del insumo `clave` a `proveedor`."""
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        [r for r in pedidos.propuesta(g.obra, proveedor) if r.fila.insumo.clave == clave],
        motivo_de_autorizacion=motivo,
    )


def _el(time_machine, g, proveedor, empresa, precio, dia, hora=10, minuto=0, **opciones):
    """`_pedido` creado el `dia` a `hora`:`minuto`; después, hoy vuelve a ser el lunes 14."""
    a_las(time_machine, dia, hora, minuto)
    pedido = _pedido(g, proveedor, empresa, precio, **opciones)
    a_las(time_machine, HOY)
    return pedido


# 1 y 2: siete días naturales, hoy y los seis anteriores.


def test_b_suma_al_a_del_8_y_queda_por_autorizar(time_machine, client, g, cemex, robledo):
    a = _el(time_machine, g, cemex, robledo, "25862.07", _dia(8))
    assert (a.total, a.estado) == (D("30000.00"), EstadoDePedido.EMITIDO)

    with pytest.raises(pedidos.SinMotivo) as sin_motivo:
        _pedido(g, cemex, robledo, "21551.72", motivo="")
    assert str(sin_motivo.value) == (
        "Con los otros pedidos a este proveedor de los últimos 7 días, rebasa el umbral de la "
        "obra: escribe por qué."
    )
    assert list(Pedido.objects.all()) == [a]

    b = Pedido.objects.get(pk=_crear(g, cemex, robledo).pk)

    assert (b.total, b.estado) == (D("25000.00"), EstadoDePedido.POR_AUTORIZAR)
    assert (b.valor_para_el_umbral, b.recientes_para_el_umbral) == (D("25000.00"), D("30000.00"))
    assert list(b.sumados_al_umbral.all()) == [a]
    client.force_login(g.direccion)
    seccion = elemento(
        client.get(reverse("compras:pedido", args=[b.pk])).text, "[data-autorizacion]"
    )
    assert "rebasa por $5,000.00" in elemento(seccion, "[data-rebasa]")
    assert texto(elemento(seccion, "[data-cuenta-del-umbral]")) == (
        "Este pedido cuenta $25,000.00; el pedido a este proveedor de los últimos 7 días, "
        "$30,000.00;"
    )
    sumados = elemento(seccion, "[data-sumados-al-umbral]")
    assert a.folio in sumados and reverse("compras:pedido", args=[a.pk]) in sumados


def test_la_cuenta_dice_lo_que_cuenta_el_pedido_a_0_no_su_total(
    time_machine, client, g, cemex, robledo
):
    """A, del 10, de $30,000.00. B, hoy, un bulto a $21,551.72 con IVA de 0 %: su total es
    $21,551.72 y para el umbral cuenta $25,000.00, como a 16 %. Quien lo autoriza lee lo que
    cuenta, no su total."""
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("21551.72"))])
    a_cero = [replace(r, tasa_de_iva=TasaDeIva.CERO) for r in pedidos.propuesta(g.obra, cemex)]

    b = pedidos.crear(g.compras, g.obra, cemex, robledo, a_cero, motivo_de_autorizacion=URGENTE)

    assert (b.total, b.valor_para_el_umbral, b.recientes_para_el_umbral) == (
        D("21551.72"),
        D("25000.00"),
        D("30000.00"),
    )
    client.force_login(g.direccion)
    seccion = elemento(
        client.get(reverse("compras:pedido", args=[b.pk])).text, "[data-autorizacion]"
    )
    assert texto(elemento(seccion, "[data-rebasa]")) == (
        "Este pedido cuenta $25,000.00; el pedido a este proveedor de los últimos 7 días, "
        "$30,000.00; rebasa por $5,000.00"
    )
    assert texto(elemento(seccion, "[data-valor-del-umbral]")) == (
        "Total del pedido $21,551.72; para el umbral cuenta $25,000.00, con IVA de 16 % y sin "
        "restar ajustes."
    )


def test_el_a_del_7_ya_no_suma(time_machine, g, cemex, robledo):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(7))

    b = _pedido(g, cemex, robledo, "21551.72", motivo="")

    assert b.estado == EstadoDePedido.EMITIDO
    assert (b.recientes_para_el_umbral, list(b.sumados_al_umbral.all())) == (D("0.00"), [])


# 3: igual al umbral no rebasa.


@pytest.mark.parametrize(
    ("precio", "estado"),
    [("17241.38", EstadoDePedido.EMITIDO), ("17241.39", EstadoDePedido.POR_AUTORIZAR)],
    ids=["b-de-20-mil-justos", "b-de-20-mil-y-un-centavo"],
)
def test_en_el_umbral_justo_se_emite(time_machine, g, cemex, robledo, precio, estado):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))

    b = _pedido(g, cemex, robledo, precio)

    assert b.estado == estado


# 4: la misma obra y el mismo proveedor, de cualquier empresa.


def test_a_otro_proveedor_no_suma(time_machine, g, cemex, robledo):
    otro = proveedores.obtener_o_dar_de_alta(g.compras, "Holcim")
    _el(time_machine, g, otro, robledo, "25862.07", _dia(10), clave="MAT-ARE")

    assert _pedido(g, cemex, robledo, "21551.72", motivo="").estado == EstadoDePedido.EMITIDO


def test_en_otra_obra_no_suma(time_machine, g, cemex, robledo):
    otra = arboleda(obra="Bosques del Norte", sufijo="-norte")
    otra.obra.umbral_de_autorizacion = D("50000.00")
    otra.obra.save()
    _el(time_machine, otra, cemex, robledo, "25862.07", _dia(10))

    assert _pedido(g, cemex, robledo, "21551.72", motivo="").estado == EstadoDePedido.EMITIDO


def test_a_nombre_de_otra_empresa_si_suma(time_machine, g, cemex, robledo):
    otra = empresas.dar_de_alta(
        crear_administrador("admin-de-la-otra"),
        "Obras del Valle SA de CV",
        clave="OV",
        rfc="OVA010101AB1",
    )
    _el(time_machine, g, cemex, otra, "25862.07", _dia(10))

    assert _pedido(g, cemex, robledo, "21551.72").estado == EstadoDePedido.POR_AUTORIZAR


# 5: los estados de A.


def _a_por_autorizar(time_machine, g, cemex, robledo):
    """A de $30,000.00 el 10 de diciembre, por autorizar porque entonces el umbral era de
    $20,000.00; hoy vuelve a ser de $50,000.00."""
    g.obra.umbral_de_autorizacion = D("20000.00")
    g.obra.save()
    a = _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    assert a.estado == EstadoDePedido.POR_AUTORIZAR
    return a


# Cancelado o rechazado, lo de A vuelve a por pedir y ya no cuenta nada: lo que lo deja fuera de
# los sumados es su estado, y eso lo dice la lista de los sumados de B, no solo su cifra.


def test_a_cancelado_no_suma(time_machine, g, cemex, robledo):
    a = _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    assert umbral.recientes(g.obra, cemex, HOY).pedidos == [a]  # control: antes, sí suma
    pedidos.cancelar(g.compras, a, "Se pidió dos veces")

    b = _pedido(g, cemex, robledo, "21551.72", motivo="")

    assert b.estado == EstadoDePedido.EMITIDO
    assert (b.recientes_para_el_umbral, list(b.sumados_al_umbral.all())) == (D("0.00"), [])


def test_a_rechazado_no_suma(time_machine, g, cemex, robledo):
    a = _a_por_autorizar(time_machine, g, cemex, robledo)
    assert umbral.recientes(g.obra, cemex, HOY).pedidos == [a]  # control: antes, sí suma
    pedidos.rechazar(g.direccion, a, "No hace falta")

    b = _pedido(g, cemex, robledo, "21551.72", motivo="")

    assert b.estado == EstadoDePedido.EMITIDO
    assert (b.recientes_para_el_umbral, list(b.sumados_al_umbral.all())) == (D("0.00"), [])


def test_a_por_autorizar_suma(time_machine, g, cemex, robledo):
    _a_por_autorizar(time_machine, g, cemex, robledo)

    b = _pedido(g, cemex, robledo, "21551.72")

    assert (b.estado, b.recientes_para_el_umbral) == (EstadoDePedido.POR_AUTORIZAR, D("30000.00"))


def test_a_emitido_suma(time_machine, g, cemex, robledo):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))

    b = _pedido(g, cemex, robledo, "21551.72")

    assert (b.estado, b.recientes_para_el_umbral) == (EstadoDePedido.POR_AUTORIZAR, D("30000.00"))


def test_a_autorizado_suma(time_machine, g, cemex, robledo):
    a = _a_por_autorizar(time_machine, g, cemex, robledo)
    pedidos.autorizar(g.direccion, a)

    b = _pedido(g, cemex, robledo, "21551.72")

    assert (b.estado, b.recientes_para_el_umbral) == (EstadoDePedido.POR_AUTORIZAR, D("30000.00"))


def test_a_cerrado_con_faltante_suma_lo_que_sigue_pedido(
    time_machine, g, cemex, robledo, almacenista, archivos_en_memoria, foto
):
    """A, de 3 bultos a $8,620.69 ($30,000.00), recibe 2 y se cierra con faltante: siguen pedidos
    $20,000.00. B, de un m3 de arena a $25,862.07 ($30,000.00), llega justo al umbral."""
    a = _el(time_machine, g, cemex, robledo, "8620.69", _dia(10), bultos="3")
    assert a.total == D("30000.00")
    (bultos,) = a.renglones.all()
    recepciones.recibir(almacenista, a, {bultos: D("2")}, ficha_de_la_foto=foto(a))
    recepciones.cerrar_con_faltante(g.compras, a, "No hay más")
    a.refresh_from_db()
    assert (a.estado, a.total) == (EstadoDePedido.CERRADO, D("20000.00"))

    b = _pedido(g, cemex, robledo, "25862.07", motivo="", clave="MAT-ARE")

    assert (b.estado, b.recientes_para_el_umbral) == (EstadoDePedido.EMITIDO, D("20000.00"))


# 6: los días son los de la obra, no los de UTC.


def test_el_del_7_a_las_23_30_no_suma_al_del_14_a_las_00_10(time_machine, g, cemex, robledo):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(7), 23, 30)
    a_las(time_machine, HOY, 0, 10)

    assert _pedido(g, cemex, robledo, "21551.72", motivo="").estado == EstadoDePedido.EMITIDO


def test_el_del_8_a_las_00_05_suma_al_del_14_a_las_23_55(time_machine, g, cemex, robledo):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(8), 0, 5)
    a_las(time_machine, HOY, 23, 55)

    assert _pedido(g, cemex, robledo, "21551.72").estado == EstadoDePedido.POR_AUTORIZAR


# 7 y 8: varios pedidos chicos, y lo ya autorizado.


def test_cuatro_de_14_500_de_lunes_a_jueves(time_machine, client, g, cemex, robledo):
    estados = []
    for dia in (14, 15, 16, 17):
        a_las(time_machine, _dia(dia))
        pedido = _pedido(g, cemex, robledo, "12500")
        estados.append(
            (
                pedido.total,
                pedido.valor_para_el_umbral + pedido.recientes_para_el_umbral,
                pedido.estado,
            )
        )

    assert estados == [
        (D("14500.00"), D("14500.00"), EstadoDePedido.EMITIDO),
        (D("14500.00"), D("29000.00"), EstadoDePedido.EMITIDO),
        (D("14500.00"), D("43500.00"), EstadoDePedido.EMITIDO),
        (D("14500.00"), D("58000.00"), EstadoDePedido.POR_AUTORIZAR),
    ]
    # Quien autoriza el del jueves lee las dos cifras de la cuenta.
    client.force_login(g.direccion)
    seccion = elemento(
        client.get(reverse("compras:pedido", args=[pedido.pk])).text, "[data-autorizacion]"
    )
    assert texto(elemento(seccion, "[data-rebasa]")) == (
        "Este pedido cuenta $14,500.00; los 3 pedidos a este proveedor de los últimos 7 días, "
        "$43,500.00; rebasa por $8,000.00"
    )


def test_tras_uno_autorizado_de_60_mil_uno_de_116_pide_autorizacion(
    time_machine, g, cemex, robledo
):
    grande = _el(time_machine, g, cemex, robledo, "51724.14", HOY)
    assert (grande.total, grande.estado) == (D("60000.00"), EstadoDePedido.POR_AUTORIZAR)
    pedidos.autorizar(g.direccion, grande)
    a_las(time_machine, _dia(15))

    chico = _pedido(g, cemex, robledo, "100")

    assert (chico.total, chico.estado) == (D("116.00"), EstadoDePedido.POR_AUTORIZAR)


# 12: se congela al crearlo.


def test_cancelar_a_despues_no_cambia_a_b_y_el_tercero_ya_no_lo_suma(
    time_machine, client, g, cemex, robledo
):
    a = _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    b = _el(time_machine, g, cemex, robledo, "21551.72", _dia(11))
    pedidos.cancelar(g.compras, a, "Se pidió dos veces")

    b.refresh_from_db()
    assert (b.estado, b.recientes_para_el_umbral) == (EstadoDePedido.POR_AUTORIZAR, D("30000.00"))
    client.force_login(g.direccion)
    seccion = elemento(
        client.get(reverse("compras:pedido", args=[b.pk])).text, "[data-autorizacion]"
    )
    assert "rebasa por $5,000.00" in elemento(seccion, "[data-rebasa]")
    assert f"{a.folio} (cancelado)" in texto(elemento(seccion, "[data-sumados-al-umbral]"))

    tercero = _pedido(g, cemex, robledo, "17241.38")

    assert tercero.recientes_para_el_umbral == D("25000.00")  # solo B
    assert list(tercero.sumados_al_umbral.all()) == [b]


# El aviso a quienes autorizan dice si es por la suma, sin montos.


def _avisos(usuario) -> list[str]:
    return [r.aviso.texto for r in avisos.bandeja(usuario) if "por autorizar" in r.aviso.texto]


def test_el_aviso_dice_que_rebasa_junto_con_otros_pedidos(time_machine, g, cemex, robledo):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))

    _pedido(g, cemex, robledo, "21551.72")

    assert _avisos(g.direccion) == [
        "Hay un pedido a Cemex por autorizar (de compras): rebasa el umbral de la obra junto con "
        "otros pedidos recientes a este proveedor."
    ]


def test_el_aviso_de_uno_que_rebasa_solo_no_habla_de_otros(g, cemex, robledo):
    _pedido(g, cemex, robledo, "51724.14")

    assert _avisos(g.direccion) == [
        "Hay un pedido a Cemex por autorizar (de compras): rebasa el umbral de la obra."
    ]


# `umbral.recientes` cuenta por lo que sigue pedido hoy.


def test_recientes_no_se_cuenta_a_si_mismo(time_machine, g, cemex, robledo):
    a = _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))

    con_a = umbral.recientes(g.obra, cemex, HOY)
    sin_a = umbral.recientes(g.obra, cemex, HOY, excepto=a)

    assert (con_a.pedidos, con_a.suma) == ([a], D("30000.00"))
    assert (sin_a.pedidos, sin_a.suma) == ([], D("0.00"))


# 13: el doble envío del mismo formulario no se suma consigo mismo.


def _url(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def test_el_doble_envio_crea_uno_y_no_se_suma_consigo_mismo(client, g, cemex, robledo):
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("25862.07"))])
    client.force_login(g.compras)
    envio = envio_al_abrir(client, _url(g, cemex)) | {"empresa": [robledo.pk]}

    primero = client.post(_url(g, cemex), envio)
    segundo = client.post(_url(g, cemex), envio)

    pedido = Pedido.objects.get()
    assert primero.status_code == segundo.status_code == 302
    assert (pedido.estado, pedido.recientes_para_el_umbral) == (EstadoDePedido.EMITIDO, D("0.00"))
    assert list(pedido.sumados_al_umbral.all()) == []


# 14: el pedido nuevo, con y sin ver costos.


def _pantalla_del_b(time_machine, client, g, cemex, robledo, usuario) -> str:
    """A, de $30,000.00, del 10 de diciembre; B, de $25,000.00 por pedir, en la pantalla."""
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("21551.72"))])
    client.force_login(usuario)
    respuesta = client.get(_url(g, cemex))
    assert respuesta.status_code == 200
    return respuesta.text


def test_a_quien_ve_costos_el_pedido_nuevo_le_avisa_con_la_cuenta(
    time_machine, client, g, cemex, robledo
):
    pantalla = _pantalla_del_b(time_machine, client, g, cemex, robledo, g.compras)

    aviso = elemento(pantalla, "[data-rebasa-el-umbral]")
    assert "hidden" not in etiqueta(pantalla, "[data-rebasa-el-umbral]")
    assert texto(elemento(aviso, "[data-de-otros-pedidos]")) == (
        "De otro pedido a este proveedor de los últimos 7 días vienen $30,000.00."
    )
    assert 'data-recientes="30000.00"' in etiqueta(pantalla, "[data-total-del-pedido]")
    # Lo que cuenta es el total: no se dice aparte.
    assert "hidden" in etiqueta(aviso, "[data-valor-del-umbral]")


def test_sin_ver_costos_el_pedido_nuevo_no_trae_ni_lo_suyo_ni_lo_de_los_recientes(
    time_machine, client, g, cemex, robledo
):
    sin_costos = ahora_solo_con(g.compras, g.obra, Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS)

    pantalla = _pantalla_del_b(time_machine, client, g, cemex, robledo, sin_costos)

    assert "Por qué rebasa el umbral" in elemento(pantalla, "[data-motivo-de-autorizacion]")
    assert "data-recientes" not in pantalla and "data-rebasa-el-umbral" not in pantalla
    assert not muestra_monto(pantalla, D("30000.00"))
    assert not muestra_monto(pantalla, D("25000.00"))


def test_sin_ver_costos_al_enviar_dice_que_rebasa_por_la_suma(
    time_machine, client, g, cemex, robledo
):
    sin_costos = ahora_solo_con(g.compras, g.obra, Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS)
    _pantalla_del_b(time_machine, client, g, cemex, robledo, sin_costos)
    envio = envio_al_abrir(client, _url(g, cemex)) | {"empresa": [robledo.pk]}

    respuesta = client.post(_url(g, cemex), envio)

    assert respuesta.status_code == 200
    assert "Con los otros pedidos a este proveedor de los últimos 7 días" in elemento(
        respuesta.text, "[data-motivo-de-autorizacion]"
    )
    assert Pedido.objects.count() == 1  # solo A

    respuesta = client.post(_url(g, cemex), envio | {"motivo_de_autorizacion": [URGENTE]})

    assert respuesta.status_code == 302
    assert Pedido.objects.latest("pk").estado == EstadoDePedido.POR_AUTORIZAR


# Al crearlo, el mensaje dice si quedó por autorizar por la suma con los recientes: B de $25,000.00
# rebasa solo con A; uno de $60,000.00 rebasa solo, con A o sin él.

POR_LA_SUMA = (
    "Con los otros pedidos a este proveedor de los últimos 7 días, el pedido rebasa el umbral de "
    "la obra: quedó por autorizar."
)
SOLO = "El pedido rebasa el umbral de la obra: quedó por autorizar."


@pytest.mark.parametrize(
    ("con_a", "precio", "mensaje"),
    [(True, "21551.72", POR_LA_SUMA), (True, "51724.14", SOLO), (False, "51724.14", SOLO)],
    ids=["b-de-25-mil-con-a", "b-de-60-mil-con-a", "b-de-60-mil-sin-a"],
)
def test_al_crearlo_el_mensaje_dice_si_rebasa_por_la_suma(
    time_machine, client, g, cemex, robledo, con_a, precio, mensaje
):
    if con_a:
        _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D(precio))])
    client.force_login(g.compras)
    envio = envio_al_abrir(client, _url(g, cemex)) | {
        "empresa": [robledo.pk],
        "motivo_de_autorizacion": [URGENTE],
    }

    respuesta = client.post(_url(g, cemex), envio, follow=True)

    assert Pedido.objects.latest("pk").estado == EstadoDePedido.POR_AUTORIZAR
    assert mensajes_con_su_nivel(respuesta.content.decode()) == [(mensaje, "success")]


def test_el_mensaje_sale_con_el_umbral_con_que_se_midio(
    monkeypatch, time_machine, client, g, cemex, robledo
):
    """El umbral baja a $20,000.00 entre que la vista lee la obra y `pedidos.crear` la toma: B,
    de $25,000.00, ya rebasa solo, y el mensaje lo dice con el umbral con que se midió, no con el
    que leyó la vista."""
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("21551.72"))])
    client.force_login(g.compras)
    envio = envio_al_abrir(client, _url(g, cemex)) | {
        "empresa": [robledo.pk],
        "motivo_de_autorizacion": [URGENTE],
    }
    crear = pedidos.crear

    def con_el_umbral_cambiado(*args, **kwargs):
        Obra.objects.filter(pk=g.obra.pk).update(umbral_de_autorizacion=D("20000.00"))
        return crear(*args, **kwargs)

    monkeypatch.setattr(pedidos, "crear", con_el_umbral_cambiado)

    respuesta = client.post(_url(g, cemex), envio, follow=True)

    b = Pedido.objects.latest("pk")
    assert (b.valor_para_el_umbral, b.recientes_para_el_umbral) == (D("25000.00"), D("30000.00"))
    assert mensajes_con_su_nivel(respuesta.content.decode()) == [(SOLO, "success")]


def test_sin_ver_costos_la_autorizacion_dice_que_rebasa_por_la_suma_sin_cifras(
    time_machine, client, g, cemex, robledo
):
    a = _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    b = _pedido(g, cemex, robledo, "21551.72")
    sin_costos = ahora_solo_con(g.direccion, g.obra, Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)
    client.force_login(sin_costos)

    pantalla = client.get(reverse("compras:pedido", args=[b.pk])).text

    seccion = elemento(pantalla, "[data-autorizacion]")
    assert texto(elemento(seccion, "[data-rebasa]")) == (
        "Rebasa el umbral junto con otros pedidos recientes a este proveedor."
    )
    assert a.folio in elemento(seccion, "[data-sumados-al-umbral]")
    assert not muestra_monto(pantalla, D("30000.00"))
    assert not muestra_monto(pantalla, D("5000.00"))


# 15: los por autorizar de antes, sin la medida guardada.


def test_el_de_antes_se_lee_con_su_total_menos_el_umbral_y_sin_lista(
    time_machine, client, g, cemex, robledo
):
    _el(time_machine, g, cemex, robledo, "25862.07", _dia(10))
    b = _pedido(g, cemex, robledo, "21551.72")
    Pedido.objects.filter(pk=b.pk).update(valor_para_el_umbral=None, recientes_para_el_umbral=None)
    b.sumados_al_umbral.clear()
    client.force_login(g.direccion)

    seccion = elemento(
        client.get(reverse("compras:pedido", args=[b.pk])).text, "[data-autorizacion]"
    )

    # $25,000.00 contra $50,000.00: con la cuenta de antes ya no lo rebasa.
    assert texto(elemento(seccion, "[data-rebasa]")) == (
        "ya no lo rebasa: el umbral cambió después de crearlo"
    )
    assert "data-sumados-al-umbral" not in seccion
    assert "data-valor-del-umbral" not in seccion
