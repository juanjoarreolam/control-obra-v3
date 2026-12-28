"""Lo facturado de más de un pedido espera a quien autoriza pedidos en su obra
(`compras.facturado_de_mas`): cuando lo facturado rebasa el umbral de la obra y lo que sigue
pedido, lo que sus facturas cobran por encima de lo pedido espera autorización. Lo que se debe se
sigue viendo completo; lo que se puede pagar ya (`PorPagar.pagable`) es el tope del pedido y de ahí
sale lo que se propone. Los dos topes juntos, el de cada factura y el del pedido, en
`test_los_dos_topes_de_un_pago`.

Umbral de $50,000.00 salvo que se diga. Los pedidos son de la Constructora Robledo a Materiales CIMA
(`compras.tests.lo_por_pagar`), de bultos de cemento a un precio que da su total: 50 a $200.00 dan
$11,600.00. Las facturas llevan IVA de 16 %: la de $58,000.00 es $50,000.00 más $8,000.00.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import (
    cuadre,
    devoluciones,
    facturado_de_mas,
    facturas,
    pagos,
    pedidos,
    por_pagar,
    recepciones,
)
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.facturado_de_mas import Caso, autorizar, dic, espera, huella, umbral
from compras.tests.facturas_con_conceptos import Concepto, Escenario, Linea, en_la_app
from compras.tests.lo_por_pagar import en_el_sat
from config import pendientes
from cuentas.acciones import Accion
from cuentas.models import Cambio
from cuentas.tests.montos import muestra_monto
from obras import avisos
from obras.tests.utiles import asignar, con_rol, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

SECCION = "[data-facturado-de-mas]"


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


# 1 y 2: lo que pasa de lo pedido espera, solo si lo facturado rebasa el umbral.


def test_1_lo_pedido_se_paga_y_lo_facturado_de_mas_espera_a_direccion(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")

    assert espera(pedido) == (D("11600.00"), D("46400.00"))
    lectura = por_pagar.de(pedido)
    assert (lectura.por_pagar, lectura.saldo) == (D("58000.00"), D("58000.00"))  # lo que se debe
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        a.pagar(pedido, "11600.01")
    assert str(rechazo.value) == (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: $11,600.00; $46,400.00 espera "
        "autorización."
    )
    a.pagar(pedido, "11600.00")
    assert espera(pedido) == (D("0.00"), D("46400.00"))

    autorizar(a.g.direccion, pedido)

    assert espera(pedido) == (D("46400.00"), D("0"))
    a.pagar(pedido, "46400.00")
    assert por_pagar.de(pedido).saldo == D("0.00")


def test_el_rechazo_sin_ver_costos_no_dice_cifras(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    registra = crear_usuario("registra-sin-costos")
    con_rol(a.admin, registra, a.obra, Accion.REGISTRAR_PAGOS)

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        a.pagar(pedido, "11600.01", quien=registra)

    assert str(rechazo.value) == (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: parte de lo facturado espera "
        "autorización."
    )
    a.pagar(pedido, "11600.00", quien=registra)  # control: lo pagable sí entra


def test_2_la_factura_bajo_el_umbral_se_paga_completa(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "14000.00")

    assert espera(pedido) == (D("14000.00"), D("0"))
    assert facturado_de_mas.por_autorizar(pedido) is None
    a.pagar(pedido, "14000.00")


# 3 y 4: bordes del umbral y del peso.


@pytest.mark.parametrize(("factura", "espera"), [("50000.00", "0"), ("50000.01", "10000.01")])
def test_3_lo_facturado_igual_al_umbral_no_rebasa(a, factura, espera):
    pedido = a.de("1", "34482.76")
    assert pedido.total == D("40000.00")
    a.factura(pedido, 1, factura)

    assert por_pagar.de(pedido).en_espera == D(espera)


@pytest.mark.parametrize(
    ("factura", "espera"),
    [("50000.40", "0"), ("50000.50", "0"), ("50000.51", "1.01"), ("50001.00", "1.50")],
    ids=["90-centavos", "un-peso-exacto", "un-peso-y-un-centavo", "peso-y-medio"],
)
def test_4_un_peso_o_menos_de_mas_no_espera(a, factura, espera):
    pedido = a.de("1", "43103.02")
    assert pedido.total == D("49999.50")
    a.factura(pedido, 1, factura)

    assert por_pagar.de(pedido).en_espera == D(espera)


# 5: un pedido autorizado sobre el umbral solo espera lo que pasa de lo pedido.


@pytest.mark.parametrize(("factura", "espera"), [("60000.00", "0"), ("65000.00", "5000.00")])
def test_5_el_pedido_autorizado_sobre_el_umbral_espera_solo_lo_de_mas(a, factura, espera):
    pedido = a.de("1", "51724.14")
    assert (pedido.total, pedido.estado) == (D("60000.00"), EstadoDePedido.EMITIDO)
    a.factura(pedido, 1, factura)

    assert por_pagar.de(pedido).en_espera == D(espera)


# 6 y 7: la retención y los egresos.


def test_6_con_retencion_espera_lo_de_mas_y_se_paga_lo_demas(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00", retenido="500.00")
    assert factura.total == D("57500.00")

    assert espera(pedido) == (D("11100.00"), D("46400.00"))


def test_6_la_que_espera_con_retencion_espera_a_lo_mas_lo_que_cobra(a):
    """B cae completa fuera de lo pedido: consume $23,200.00 y cobra $21,200.00. Espera lo que
    cobra, y los $2,000.00 que retiene no bajan lo que se puede pagar ya de A."""
    pedido = a.de("100", "1000")
    assert pedido.total == D("116000.00")
    fa = a.factura(pedido, 1, "116000.00", fecha=dic(1))
    fb = a.factura(pedido, 2, "23200.00", retenido="2000.00", fecha=dic(5))
    assert (fa.total, fb.total) == (D("116000.00"), D("21200.00"))

    lectura = por_pagar.de(pedido)
    assert [(d.factura, d.espera) for d in lectura.esperan] == [(fb, D("21200.00"))]
    assert espera(pedido) == (D("116000.00"), D("21200.00"))
    a.pagar(pedido, "116000.00")
    assert espera(pedido) == (D("0.00"), D("21200.00"))


def test_7_el_egreso_baja_lo_facturado_de_mas(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")
    a.egreso(88, "5000.00", factura)

    assert espera(pedido) == (D("11600.00"), D("41400.00"))


def test_7_con_el_egreso_de_lo_de_mas_nada_espera(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")
    a.egreso(88, "46400.00", factura)

    assert espera(pedido) == (D("11600.00"), D("0"))


# 8 y 9: varias facturas; lo autorizado es un monto por factura.


def test_8_la_factura_nueva_espera_sola(a):
    """Su fecha programada se conserva: `pagos/tests/test_facturado_de_mas_en_pagos.py`."""
    pedido = a.de_11600()
    a.factura(pedido, 1, "11600.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=dic(5))
    lectura = por_pagar.de(pedido)
    assert lectura.en_espera == D("46400.00")
    assert [(d.factura, d.espera) for d in lectura.esperan] == [(f2, D("46400.00"))]

    autorizar(a.g.direccion, pedido)
    f3 = a.factura(pedido, 3, "1000.00", fecha=dic(10))

    lectura = por_pagar.de(pedido)
    assert lectura.en_espera == D("1000.00")
    assert [(d.factura, d.espera) for d in lectura.esperan] == [(f3, D("1000.00"))]


def test_8_autorizar_otra_vez_guarda_de_cada_factura_su_parte_de_mas_completa(a):
    """Lo ya autorizado de una factura no se pierde al autorizar lo nuevo de otra: se guarda la
    parte de más completa de cada una, no solo lo que esperaba."""
    pedido = a.de_11600()
    f1 = a.factura(pedido, 1, "58000.00", fecha=dic(1))
    autorizar(a.g.direccion, pedido)
    f2 = a.factura(pedido, 2, "1000.00", fecha=dic(10))
    lectura = por_pagar.de(pedido)
    assert [(d.factura, d.espera) for d in lectura.esperan] == [(f2, D("1000.00"))]

    autorizar(a.g.direccion, pedido)

    assert espera(pedido) == (D("59000.00"), D("0"))
    autorizado = dict(
        Comprobante.objects.filter(pedido=pedido).values_list("pk", "de_mas_autorizado")
    )
    assert autorizado == {f1.pk: D("46400.00"), f2.pk: D("1000.00")}


def test_9_la_factura_de_fecha_anterior_deja_esperando_a_otra_y_quien_la_ligo_no_autoriza(a):
    pedido = a.de_11600()
    f1 = a.factura(pedido, 1, "11600.00", fecha=dic(1))
    a.factura(pedido, 2, "46400.00", fecha=dic(5))
    autorizar(a.g.direccion, pedido)
    liga = crear_usuario("liga")
    asignar(liga, "compras", a.obra)
    con_rol(a.admin, liga, a.obra, Accion.AUTORIZAR_PEDIDOS)
    f3 = a.sin_ligar(3, "1000.00", fecha="2026-11-30T12:00:00")
    facturas.ligar(liga, f3, pedido)

    lectura = por_pagar.de(pedido)
    assert lectura.en_espera == D("1000.00")
    assert [d.factura for d in lectura.esperan] == [f1]  # marcada f1, no f3
    assert not facturado_de_mas.puede_autorizar(liga, pedido, lectura)
    with pytest.raises(facturado_de_mas.FacturadoDeMasRechazado):
        autorizar(liga, pedido)
    otro = crear_usuario("autoriza-otro")
    con_rol(a.admin, otro, a.obra, Accion.AUTORIZAR_PEDIDOS)
    assert facturado_de_mas.puede_autorizar(otro, pedido, lectura)  # control


# La que sustituye a una ligada no se liga sola si con ella algo esperaría autorización (ADR 0035):
# ligada sola no la liga nadie, y quien ligó la sustituida, al desligarla, autorizaría lo que causó.

CON_ELLA_ESPERARIA = "Con ella, lo facturado de más del pedido esperaría autorización."


@pytest.fixture
def pablo_y_marta(a):
    """Pablo liga facturas y autoriza pedidos en la obra; Marta solo autoriza pedidos."""
    pablo, marta = crear_usuario("pablo"), crear_usuario("marta")
    asignar(pablo, "compras", a.obra)
    for usuario in (pablo, marta):
        con_rol(a.admin, usuario, a.obra, Accion.AUTORIZAR_PEDIDOS)
    return pablo, marta


def _con_a1_de_pablo(a, pablo, con_iva: str):
    """El pedido de $11,600.00 con A1, de `con_iva`, ligada por Pablo."""
    pedido = a.de_11600()
    a1 = a.sin_ligar(1, con_iva, fecha=dic(1))
    facturas.ligar(pablo, a1, pedido)
    return pedido, Comprobante.objects.get(pk=a1.pk)


def _sustituta_de(a, a1, con_iva: str) -> Comprobante:
    """S, del mismo emisor y la misma empresa que A1, vigente, en pesos: la sustituye (04)."""
    return a.sin_ligar(2, con_iva, fecha=dic(5), relaciona=(("04", a1.uuid),))


def test_la_sustituta_que_dejaria_facturado_de_mas_esperando_queda_por_ligar(a, pablo_y_marta):
    pablo, marta = pablo_y_marta
    pedido, a1 = _con_a1_de_pablo(a, pablo, "57000.00")
    assert por_pagar.de(pedido).en_espera == D("45400.00")

    s = _sustituta_de(a, a1, "57000.00")

    assert (s.situacion, s.pedido) == (SituacionDeLaFactura.POR_LIGAR, None)
    assert facturas.por_que_no_se_liga_sola(pablo, s) == CON_ELLA_ESPERARIA
    assert cuadre.de(pedido).facturado == D("57000.00")  # A1 sigue contando
    lectura = por_pagar.de(pedido)
    assert [(d.factura, d.espera) for d in lectura.esperan] == [(a1, D("45400.00"))]
    assert not facturado_de_mas.puede_autorizar(pablo, pedido, lectura)
    assert facturado_de_mas.puede_autorizar(marta, pedido, lectura)  # control


def test_con_lo_de_mas_ya_autorizado_tampoco_se_liga_sola_porque_no_hereda_la_autorizacion(
    a, pablo_y_marta
):
    """Lo autorizado es de A1: con S ligada en su lugar, sus $45,400.00 volverían a esperar."""
    pablo, marta = pablo_y_marta
    pedido, a1 = _con_a1_de_pablo(a, pablo, "57000.00")
    autorizar(marta, pedido)
    assert por_pagar.de(pedido).en_espera == D("0")

    s = _sustituta_de(a, a1, "57000.00")

    assert (s.situacion, s.pedido) == (SituacionDeLaFactura.POR_LIGAR, None)
    assert facturas.por_que_no_se_liga_sola(pablo, s) == CON_ELLA_ESPERARIA
    assert espera(pedido) == (D("57000.00"), D("0"))  # A1 cuenta, autorizada


def test_sin_facturado_de_mas_la_sustituta_se_liga_sola(a, pablo_y_marta):
    pablo, _ = pablo_y_marta
    pedido, a1 = _con_a1_de_pablo(a, pablo, "11600.00")

    s = _sustituta_de(a, a1, "11600.00")

    assert (s.situacion, s.pedido, s.decidida_por) == (
        SituacionDeLaFactura.LIGADA,
        pedido,
        a.admin,
    )
    assert cuadre.de(pedido).facturado == D("11600.00")
    assert por_pagar.de(pedido).en_espera == D("0")


def test_quien_liga_a_mano_la_sustituta_no_autoriza_lo_de_mas_aunque_desligue_la_sustituida(
    a, pablo_y_marta
):
    pablo, marta = pablo_y_marta
    pedido, a1 = _con_a1_de_pablo(a, pablo, "57000.00")
    s = _sustituta_de(a, a1, "57000.00")

    facturas.ligar(pablo, s, pedido)
    facturas.desligar(pablo, Comprobante.objects.get(pk=a1.pk), pedido)

    lectura = por_pagar.de(pedido)
    assert [(d.factura, d.espera) for d in lectura.esperan] == [(s, D("45400.00"))]
    assert not facturado_de_mas.puede_autorizar(pablo, pedido, lectura)
    with pytest.raises(facturado_de_mas.FacturadoDeMasRechazado):
        autorizar(pablo, pedido)
    autorizar(marta, pedido)  # control: Marta no ligó nada
    assert por_pagar.de(pedido).en_espera == D("0")


# 10 a 12: lo que baja lo pedido vuelve a esperar.


def test_10_una_devolucion_que_baja_lo_pedido_vuelve_a_esperar(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    autorizar(a.g.direccion, pedido)
    assert por_pagar.de(pedido).en_espera == D("0")
    recepcion = a.recibir(pedido, "50")

    devoluciones.devolver(
        a.almacenista, recepcion, {recepcion.renglones.get(): D("25")}, motivo="Rotos"
    )

    pedido = Pedido.objects.get(pk=pedido.pk)
    assert pedido.total == D("5800.00")
    assert por_pagar.de(pedido).en_espera == D("5800.00")


def test_11_desligar_la_autorizada_y_volver_a_ligarla_espera_otra_vez(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")
    autorizar(a.g.direccion, pedido)
    factura.refresh_from_db()
    assert factura.de_mas_autorizado == D("46400.00")

    facturas.desligar(a.g.compras, factura, pedido)
    factura.refresh_from_db()
    assert (factura.de_mas_autorizado, factura.de_mas_autorizado_por) == (None, None)
    facturas.ligar(a.g.compras, factura, pedido)

    assert por_pagar.de(pedido).en_espera == D("46400.00")


def test_11_tras_cancelar_el_pedido_en_otro_pedido_espera_otra_vez(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")
    autorizar(a.g.direccion, pedido)

    pedidos.cancelar(a.g.compras, pedido, "Lo surte otro")
    otro = a.de_11600()
    factura.refresh_from_db()
    facturas.ligar(a.g.compras, factura, otro)

    assert por_pagar.de(otro).en_espera == D("46400.00")


def test_12_cerrado_con_faltante_espera_lo_que_ya_no_sigue_pedido(a):
    pedido = a.de("100", "862.069")
    assert pedido.total == D("100000.00")
    a.recibir(pedido, "60")
    recepciones.cerrar_con_faltante(a.g.compras, pedido, "El proveedor ya no tiene")
    a.factura(pedido, 1, "100000.00")

    pedido = Pedido.objects.get(pk=pedido.pk)
    assert pedido.total == D("60000.00")
    assert por_pagar.de(pedido).en_espera == D("40000.00")


# 13: lo ya pagado no se reclama.


def test_13_con_lo_pagado_todo_lo_por_pagar_espera_y_nada_se_reclama(a):
    pedido = a.de_11600()
    umbral(a, "70000.00")
    a.factura(pedido, 1, "58000.00")
    a.pagar(pedido, "30000.00")
    umbral(a, "50000.00")

    lectura = por_pagar.de(pedido)
    assert (lectura.saldo, lectura.en_espera, lectura.pagable) == (
        D("28000.00"),
        D("28000.00"),
        D("0.00"),
    )
    assert (lectura.pagado, lectura.a_favor) == (D("30000.00"), D("0"))


# 14: quién autoriza.


@pytest.fixture
def ana_y_beto(a):
    """Ana creó el pedido de $11,600.00 y Beto le ligó la factura de $58,000.00; los dos con el
    permiso y sin dirección. Carla tiene el permiso."""
    ana, beto, carla = (crear_usuario(n) for n in ("ana", "beto", "carla"))
    for u in (ana, beto):
        asignar(u, "compras", a.obra)
    for u in (ana, beto, carla):
        con_rol(a.admin, u, a.obra, Accion.AUTORIZAR_PEDIDOS, Accion.VER_PEDIDOS)
    pedido = a.de_11600(quien=ana)
    factura = a.sin_ligar(1, "58000.00")
    facturas.ligar(beto, factura, pedido)
    return pedido, ana, beto, carla


def _de_mas_en_pendientes(usuario) -> list[str]:
    return [p.url for p in pendientes.de(usuario) if p.que == "Facturado de más por autorizar"]


def test_14_ni_quien_creo_el_pedido_ni_quien_ligo_lo_autorizan(a, ana_y_beto, client):
    pedido, ana, beto, carla = ana_y_beto
    url = reverse("compras:pedido", args=[pedido.pk])

    for autor in (ana, beto):
        assert _de_mas_en_pendientes(autor) == []
        with pytest.raises(facturado_de_mas.FacturadoDeMasRechazado):
            autorizar(autor, pedido)
    client.force_login(beto)
    seccion = elemento(client.get(url).text, SECCION)
    assert "Autorizar lo facturado de más" not in seccion
    assert "espera a quien autoriza pedidos en la obra" in texto(seccion)

    assert _de_mas_en_pendientes(carla) == [url]  # control
    assert pendientes.contar(carla) == len(pendientes.de(carla))
    autorizar(carla, pedido)
    assert por_pagar.de(pedido).en_espera == D("0")


def test_14_direccion_autoriza_aunque_haya_ligado_ella(a):
    pedido = a.de_11600()
    factura = a.sin_ligar(1, "58000.00")
    asignar(a.g.direccion, "compras", a.obra)  # para ligar
    facturas.ligar(a.g.direccion, factura, pedido)

    assert _de_mas_en_pendientes(a.g.direccion) == [reverse("compras:pedido", args=[pedido.pk])]
    autorizar(a.g.direccion, pedido)
    assert por_pagar.de(pedido).en_espera == D("0")


def test_14_con_el_permiso_solo_en_otra_obra_403(a, client):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    otra = crear_obra("Otra obra")
    de_otra = crear_usuario("de-otra")
    con_rol(a.admin, de_otra, otra, Accion.AUTORIZAR_PEDIDOS, Accion.VER_PEDIDOS)
    vista = huella(pedido)
    url = reverse("compras:autorizar_facturado_de_mas", args=[pedido.pk])
    client.force_login(de_otra)

    assert client.post(url, {"huella": vista}).status_code == 403
    assert por_pagar.de(pedido).en_espera == D("46400.00")
    client.force_login(a.g.direccion)  # control
    assert client.post(url, {"huella": vista}).status_code == 302
    assert por_pagar.de(pedido).en_espera == D("0")


# 15: sin ver costos, sin cifras.


def test_15_sin_ver_costos_la_seccion_sale_sin_ninguna_cifra(a, client):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    url = reverse("compras:pedido", args=[pedido.pk])
    sin_costos = crear_usuario("sin-costos")
    con_rol(a.admin, sin_costos, a.obra, Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)
    client.force_login(sin_costos)

    pagina = client.get(url).text
    seccion = elemento(pagina, SECCION)
    assert "A1" in texto(seccion)  # el folio de la factura
    assert "Autorizar lo facturado de más" in seccion
    assert not muestra_monto(pagina, "46400.00")
    assert not muestra_monto(pagina, "58000.00")
    assert "46400" not in pagina and "46,400" not in pagina

    client.force_login(a.g.direccion)  # control: quien ve costos sí lee lo que espera
    seccion = elemento(client.get(url).text, SECCION)
    assert "Espera autorización $46,400.00" in texto(seccion)
    assert "$46,400.00" in texto(elemento(seccion, "[data-facturas-que-esperan]"))


def _pedido_con_diferencias(archivos_en_memoria):
    """La ACN-8812 cobra la malla tal como se pidió; la ACN-8813, que es la que espera, cobra la
    varilla más cara, 5 codos de más y una maniobra que nadie pidió."""
    e = Escenario(archivos_en_memoria)
    pedido = e.pedido(
        Linea('Varilla corrugada de 3/8"', "2.2", "tonelada", "23900.00", sku="VAR-38"),
        Linea('Codo PVC 2" 90°', "40", "pza", "18.90", sku="CODO-2-90"),
        Linea("Malla electrosoldada", "5", "rollo", "1850.00", sku="MALLA-66"),
    )
    con_diferencias = e.factura(
        "ACN-8813",
        Concepto("VARILLA 3/8", "2.2", "24100.00", "ton", "TNE", numero="VAR-38"),
        Concepto("CODO PVC", "45", "18.90", "pza", "H87", numero="CODO-2-90"),
        Concepto("MANIOBRA DE DESCARGA", "1", "310.00", "servicio", "E48", numero=""),
        emitida=en_la_app(3),
    )
    tal_cual = e.factura(
        "ACN-8812",
        Concepto("MALLA 6-6", "5", "1850.00", "rollo", "XRO", numero="MALLA-66"),
        emitida=en_la_app(2),
    )
    e.ligar(tal_cual, pedido, en_la_app(4, 10))
    e.ligar(con_diferencias, pedido, en_la_app(4, 11))
    e.obra.umbral_de_autorizacion = D("50000")
    e.obra.save()
    return e, pedido


def test_bajo_la_factura_que_espera_se_lee_en_que_difiere_de_lo_pedido(archivos_en_memoria, client):
    e, pedido = _pedido_con_diferencias(archivos_en_memoria)
    direccion = crear_usuario("direccion-de-los-olmos")
    asignar(direccion, "direccion", e.obra)
    client.force_login(direccion)

    seccion = elemento(client.get(reverse("compras:pedido", args=[pedido.pk])).text, SECCION)

    # 200 de varilla de más por tonelada, 5 codos y la maniobra, con su IVA.
    assert "Factura ACN-8813 del 3 Dic 2026: $979.62" in texto(seccion)
    assert "ACN-8812" not in seccion  # la que se pidió tal cual no espera
    assert texto(elemento(seccion, "[data-diferencias]")) == (
        'Varilla corrugada de 3/8": se facturó a $24,100.00 / tonelada y se pidió a $23,900.00 '
        'Codo PVC 2" 90°: 45 y quedan 40 pza: rebasa por 5 '
        "MANIOBRA DE DESCARGA: no está en el pedido ($310.00 sin IVA)"
    )
    assert texto(elemento(seccion, "[data-si-no-procede]")) == (
        "Si no procede, no la autorices y pídele a compras que la desligue; lo demás sí se puede "
        "pagar."
    )


def _las_diferencias_de(archivos_en_memoria, client, *lineas_y_conceptos, antes=()) -> str:
    """Lo que dirección lee que difiere en la factura que espera de un pedido: cada (`Linea`, sus
    `Concepto`) es una línea del pedido y lo que la factura cobra de ella. Va sola en él o, con
    `antes`, después de otra ligada, del día anterior, con esos conceptos."""
    e = Escenario(archivos_en_memoria)
    pedido = e.pedido(*(linea for linea, _ in lineas_y_conceptos))
    if antes:
        e.ligar(e.factura("ACN-8819", *antes, emitida=en_la_app(2)), pedido, en_la_app(4, 9))
    conceptos = [concepto for _, suyos in lineas_y_conceptos for concepto in suyos]
    e.ligar(e.factura("ACN-8820", *conceptos), pedido, en_la_app(4))
    e.obra.umbral_de_autorizacion = D("50000")
    e.obra.save()
    direccion = crear_usuario("direccion-de-los-olmos")
    asignar(direccion, "direccion", e.obra)
    client.force_login(direccion)
    seccion = elemento(client.get(reverse("compras:pedido", args=[pedido.pk])).text, SECCION)
    return texto(elemento(seccion, "[data-diferencias]"))


# Tal como se pidió y con su mismo IVA: pasa del umbral ella sola y no difiere en nada.
VARILLA_TAL_CUAL = (
    Linea('Varilla corrugada de 3/8"', "2.2", "tonelada", "23900.00", sku="VAR-38"),
    [Concepto("VARILLA 3/8", "2.2", "23900.00", "ton", "TNE", numero="VAR-38")],
)
CUARENTA_CODOS = Linea('Codo PVC 2" 90°', "40", "pza", "18.90", sku="CODO-2-90")


def _codos(cantidad: str, precio: str = "18.90", iva: str = "16") -> Concepto:
    return Concepto("CODO PVC", cantidad, precio, "pza", "H87", numero="CODO-2-90", iva=iva)


def test_la_factura_que_espera_dice_el_concepto_que_cobra_el_iva_a_otra_tasa(
    archivos_en_memoria, client
):
    dichas = _las_diferencias_de(
        archivos_en_memoria, client, VARILLA_TAL_CUAL, (CUARENTA_CODOS, [_codos("45", iva="8")])
    )

    # De los codos, pedidos al 16 %. Control: la varilla, al 16 % en los dos lados, no lo dice.
    assert dichas == (
        'Codo PVC 2" 90°: 45 y quedan 40 pza: rebasa por 5 Codo PVC 2" 90°: IVA a otra tasa'
    )


def test_dos_conceptos_de_la_misma_linea_dicen_una_vez_la_cantidad_que_rebasan_juntos(
    archivos_en_memoria, client
):
    dichas = _las_diferencias_de(
        archivos_en_memoria,
        client,
        VARILLA_TAL_CUAL,
        (CUARENTA_CODOS, [_codos("25", precio="19.40"), _codos("20", precio="19.60")]),
    )

    # Control: lo que cada uno trae distinto, su precio, sí se lee de los dos.
    assert dichas == (
        'Codo PVC 2" 90°: se facturó a $19.40 / pza y se pidió a $18.90 '
        'Codo PVC 2" 90°: con el otro concepto de esta factura: 45 y quedan 40 pza: rebasa por 5 '
        'Codo PVC 2" 90°: se facturó a $19.60 / pza y se pidió a $18.90'
    )


# Si a la línea le llegó algo en dos unidades, no se sabe cuánto queda de ella, y se dice.


@pytest.mark.parametrize(
    ("antes", "dice"),
    [
        (
            [Concepto("MALLA 6-6", "40", "92.50", "m2", "MTK", numero="MALLA-66")],
            "Malla electrosoldada: no se sabe cuánto queda: dos cantidades",
        ),
        ([], "Malla electrosoldada: 9 y quedan 5 rollo: rebasa por 4"),  # control
    ],
)
def test_con_algo_ya_ligado_en_otra_unidad_dice_que_no_se_sabe_cuanto_queda(
    archivos_en_memoria, client, antes, dice
):
    dichas = _las_diferencias_de(
        archivos_en_memoria,
        client,
        VARILLA_TAL_CUAL,
        (
            Linea("Malla electrosoldada", "5", "rollo", "1850.00", sku="MALLA-66"),
            [Concepto("MALLA 6-6", "9", "1850.00", "rollo", "XRO", numero="MALLA-66")],
        ),
        antes=antes,
    )

    assert dichas == dice


def test_si_ella_misma_trae_dos_unidades_lo_dice_una_vez(archivos_en_memoria, client):
    una_caja = Concepto("CODO PVC EN CAJA", "1", "850.00", "caja", "XBX", numero="CODO-2-90")

    dichas = _las_diferencias_de(
        archivos_en_memoria, client, VARILLA_TAL_CUAL, (CUARENTA_CODOS, [_codos("45"), una_caja])
    )

    # Sin la caja, los 45 codos rebasan por 5 (las pruebas de arriba).
    assert dichas == 'Codo PVC 2" 90°: no se sabe cuánto queda: dos cantidades'


def test_el_precio_en_que_difiere_se_lee_con_sus_cuatro_decimales(archivos_en_memoria, client):
    dichas = _las_diferencias_de(
        archivos_en_memoria,
        client,
        VARILLA_TAL_CUAL,
        (
            Linea("Taquete de plástico", "1000", "pza", "0.121", sku="TAQ-1"),
            [Concepto("TAQUETE", "1000", "0.1249", "pza", "H87", numero="TAQ-1")],
        ),
    )

    assert dichas == "Taquete de plástico: se facturó a $0.1249 / pza y se pidió a $0.121"


def test_sin_ver_costos_las_diferencias_no_dicen_precios(archivos_en_memoria, client):
    e, pedido = _pedido_con_diferencias(archivos_en_memoria)
    sin_costos = crear_usuario("sin-costos")
    con_rol(e.admin, sin_costos, e.obra, Accion.VER_PEDIDOS)
    client.force_login(sin_costos)

    pagina = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    seccion = elemento(pagina, SECCION)

    # Lo que rebasa en cantidad sí se lee; ningún precio ni importe, ni la salida de quien autoriza.
    assert texto(elemento(seccion, "[data-diferencias]")) == (
        'Codo PVC 2" 90°: 45 y quedan 40 pza: rebasa por 5'
    )
    for monto in ("24100.00", "23900.00", "310.00"):
        assert not muestra_monto(pagina, monto), monto
    assert "data-si-no-procede" not in seccion


def test_15_la_pantalla_autoriza_y_lo_dice(a, client):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    client.force_login(a.g.direccion)
    url = reverse("compras:pedido", args=[pedido.pk])
    formulario = elemento(client.get(url).text, "[data-autorizar-de-mas]")
    vista = huella(pedido)
    assert f'value="{vista}"' in formulario

    respuesta = client.post(
        reverse("compras:autorizar_facturado_de_mas", args=[pedido.pk]),
        {"huella": vista},
        follow=True,
    )

    assert f"Se autorizó lo facturado de más del {pedido}." in texto(
        elemento(respuesta.text, "[data-mensajes]")
    )
    assert "data-facturado-de-mas" not in respuesta.text


# 16 y 17: lo que se vio y el doble clic.


def test_16_si_ligan_otra_factura_entre_ver_y_autorizar_no_autoriza(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    vista = huella(pedido)
    a.factura(pedido, 2, "1000.00", fecha=dic(10))

    with pytest.raises(facturado_de_mas.FacturadoDeMasRechazado) as rechazo:
        facturado_de_mas.autorizar(a.g.direccion, pedido, vista)

    assert str(rechazo.value) == (
        f"Lo facturado de más del {pedido} cambió desde que abriste la pantalla: revísalo y "
        "vuelve a autorizar."
    )
    assert por_pagar.de(pedido).en_espera == D("47400.00")


def test_17_doble_clic_una_autorizacion_y_un_renglon_en_el_historial(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")
    vista = huella(pedido)

    facturado_de_mas.autorizar(a.g.direccion, pedido, vista)
    with pytest.raises(facturado_de_mas.FacturadoDeMasRechazado) as rechazo:
        facturado_de_mas.autorizar(a.g.direccion, pedido, vista)

    assert str(rechazo.value) == f"El {pedido} ya no tiene facturado de más por autorizar."
    (cambio,) = Cambio.objects.filter(descripcion__startswith="Autorizó lo facturado de más")
    assert cambio.detalle["facturas"] == [
        {"factura": factura.pk, "folio": "A1", "espera": "46400.00"}
    ]
    assert cambio.detalle["en_espera"] == "46400.00"


def test_el_historial_guarda_cada_factura_aunque_dos_traigan_el_mismo_folio(a):
    """El SAT no exige folios distintos: dos facturas del mismo emisor pueden traer la misma serie
    y el mismo folio. El detalle guarda cada una con su cifra, sin que una pise a la otra."""
    pedido = a.de_11600()
    f1 = a.factura(pedido, 1, "30000.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "28000.00", fecha=dic(5))
    Comprobante.objects.filter(pk=f2.pk).update(serie=f1.serie, folio=f1.folio)

    autorizar(a.g.direccion, pedido)

    (cambio,) = Cambio.objects.filter(descripcion__startswith="Autorizó lo facturado de más")
    assert cambio.detalle["facturas"] == [
        {"factura": f1.pk, "folio": "A1", "espera": "18400.00"},
        {"factura": f2.pk, "folio": "A1", "espera": "28000.00"},
    ]
    assert cambio.detalle["en_espera"] == "46400.00"


def test_al_autorizar_avisa_sin_montos_a_quien_creo_el_pedido_y_a_quien_registra_pagos(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")

    autorizar(a.g.direccion, pedido)

    for usuario in (a.g.compras, a.contabilidad):
        (aviso,) = [
            r.aviso.texto for r in avisos.bandeja(usuario) if "facturado de más" in r.aviso.texto
        ]
        assert aviso == (
            f"{a.g.direccion} autorizó lo facturado de más del {pedido}: ya se puede pagar "
            "completo."
        )


def test_al_ligar_lo_que_queda_en_espera_avisa_sin_montos_a_quien_autoriza(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "11600.00")
    assert [r for r in avisos.bandeja(a.g.direccion) if "facturado de más" in r.aviso.texto] == []

    a.factura(pedido, 2, "46400.00", fecha=dic(10))

    (aviso,) = [
        r.aviso.texto for r in avisos.bandeja(a.g.direccion) if "facturado de más" in r.aviso.texto
    ]
    assert aviso == (
        f"El {pedido} tiene facturado de más por autorizar: lo que pasa de lo pedido espera "
        "autorización."
    )


def _avisos_de_que_espera(usuario) -> list[str]:
    return [
        r.aviso.texto
        for r in avisos.bandeja(usuario)
        if "tiene facturado de más por autorizar" in r.aviso.texto
    ]


def test_al_ligar_varias_juntas_avisa_una_sola_vez_a_quien_autoriza(a):
    pedido = a.de_11600()
    f1 = a.sin_ligar(1, "30000.00", fecha=dic(1))
    f2 = a.sin_ligar(2, "28000.00", fecha=dic(5))

    facturas.ligar_varias(a.g.compras, pedido, [f1.pk, f2.pk], facturas.huella(cuadre.de(pedido)))

    assert por_pagar.de(pedido).en_espera == D("46400.00")
    assert _avisos_de_que_espera(a.g.direccion) == [
        f"El {pedido} tiene facturado de más por autorizar: lo que pasa de lo pedido espera "
        "autorización."
    ]


def test_el_aviso_de_lo_que_espera_solo_le_llega_a_quien_puede_autorizarlo(a):
    """Ana creó el pedido, Dani le ligó la primera factura y Beto la que lo pasa: los tres tienen
    el permiso, pero no autorizan lo facturado de más, así que no reciben el aviso."""
    ana, dani, beto, carla = (crear_usuario(n) for n in ("ana", "dani", "beto", "carla"))
    for u in (ana, dani, beto):
        asignar(u, "compras", a.obra)
    for u in (ana, dani, beto, carla):
        con_rol(a.admin, u, a.obra, Accion.AUTORIZAR_PEDIDOS, Accion.VER_PEDIDOS)
    pedido = a.de_11600(quien=ana)
    facturas.ligar(dani, a.sin_ligar(1, "11600.00", fecha=dic(1)), pedido)
    assert por_pagar.de(pedido).en_espera == D("0")

    facturas.ligar(beto, a.sin_ligar(2, "46400.00", fecha=dic(5)), pedido)

    assert por_pagar.de(pedido).en_espera == D("46400.00")
    for autor in (ana, dani, beto):
        assert _avisos_de_que_espera(autor) == []
    aviso = [
        f"El {pedido} tiene facturado de más por autorizar: lo que pasa de lo pedido espera "
        "autorización."
    ]
    assert _avisos_de_que_espera(carla) == aviso  # control: no creó ni ligó nada
    assert _avisos_de_que_espera(a.g.direccion) == aviso


def test_ligar_la_que_no_agrega_nada_a_lo_que_espera_no_avisa_otra_vez(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00", fecha=dic(1))
    assert len(_avisos_de_que_espera(a.g.direccion)) == 1

    a.factura(pedido, 2, "1000.00", fecha=dic(5), moneda="USD")  # en dólares: no cuenta

    assert por_pagar.de(pedido).en_espera == D("46400.00")
    assert len(_avisos_de_que_espera(a.g.direccion)) == 1
    a.factura(pedido, 3, "1000.00", fecha=dic(10))  # control: la que agrega a lo que espera, sí
    assert por_pagar.de(pedido).en_espera == D("47400.00")
    assert len(_avisos_de_que_espera(a.g.direccion)) == 2


# 18: lo que se debe se sigue viendo.


def test_lo_por_pagar_cuenta_solo_lo_pagable_en_pendientes(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")

    (por_pagar_,) = [p for p in pendientes.de(a.contabilidad) if p.que == "Lo por pagar"]
    assert por_pagar_.cifra == "$11,600.00"

    a.pagar(pedido, "11600.00")  # lo que queda espera completo: sale del pendiente
    assert [p for p in pendientes.de(a.contabilidad) if p.que == "Lo por pagar"] == []
    assert pendientes.contar(a.contabilidad) == len(pendientes.de(a.contabilidad))


def test_los_pagos_del_pedido_dicen_lo_que_se_puede_pagar_ya_y_lo_que_espera(a, client):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    client.force_login(a.contabilidad)
    url = reverse("compras:pagos_del_pedido", args=[pedido.pk])

    pagina = client.get(url).text
    assert texto(elemento(pagina, "[data-pagable]")) == "$11,600.00"
    assert texto(elemento(pagina, "[data-en-espera]")) == "$46,400.00"
    assert texto(elemento(pagina, "[data-espera-autorizacion]")) == (
        "Parte de lo facturado es de más y espera autorización: solo se puede pagar lo demás."
    )
    assert elementos(pagina, "[data-registrar-pago]") != []

    a.pagar(pedido, "11600.00")
    pagina = client.get(url).text
    assert "Por ahora no se puede pagar nada" in texto(
        elemento(pagina, "[data-espera-autorizacion]")
    )

    autorizar(a.g.direccion, pedido)  # control: sin nada en espera, ni aviso ni cifras
    pagina = client.get(url).text
    for marca in ("[data-espera-autorizacion]", "[data-pagable]", "[data-en-espera]"):
        assert elementos(pagina, marca) == []


def test_los_pagos_del_pedido_avisan_sin_cifras_a_quien_no_ve_costos(a, client):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    registra = crear_usuario("registra-sin-costos")
    con_rol(a.admin, registra, a.obra, Accion.VER_PAGOS, Accion.REGISTRAR_PAGOS)
    url = reverse("compras:pagos_del_pedido", args=[pedido.pk])

    def aviso() -> str:
        """El aviso que le sale a `registra`, con su página sin ninguna de las cifras que sí
        trae la de contabilidad."""
        client.force_login(a.contabilidad)
        con_costos = client.get(url).text
        client.force_login(registra)
        sin_costos = client.get(url).text
        for monto in ("11600.00", "46400.00", "58000.00"):
            assert muestra_monto(con_costos, monto), monto  # control
            assert not muestra_monto(sin_costos, monto), monto
        return texto(elemento(sin_costos, "[data-espera-autorizacion]"))

    assert aviso() == (
        "Parte de lo facturado es de más y espera autorización: solo se puede pagar lo demás."
    )

    a.pagar(pedido, "11600.00")
    assert aviso() == (
        "Por ahora no se puede pagar nada: lo que se debe es facturado de más y espera "
        "autorización."
    )

    autorizar(a.g.direccion, pedido)  # control: sin nada en espera, sin aviso
    client.force_login(registra)
    assert elementos(client.get(url).text, "[data-espera-autorizacion]") == []


# 19 y 20: el umbral de hoy, y solo lo que cuenta.


def test_19_con_el_umbral_mas_alto_nada_espera(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    assert por_pagar.de(pedido).en_espera == D("46400.00")

    umbral(a, "70000.00")

    assert espera(pedido) == (D("58000.00"), D("0"))


def test_20_la_factura_en_dolares_no_cuenta(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00", moneda="USD")

    assert por_pagar.de(pedido).en_espera == D("0")


def test_20_la_factura_cancelada_no_cuenta(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")
    assert por_pagar.de(pedido).en_espera == D("46400.00")

    en_el_sat(factura)

    assert por_pagar.de(pedido).en_espera == D("0")


def test_20_la_factura_sustituida_no_cuenta(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "58000.00")

    a.factura(pedido, 2, "11600.00", relaciona=(("04", factura.uuid),))

    assert por_pagar.de(pedido).en_espera == D("0")
