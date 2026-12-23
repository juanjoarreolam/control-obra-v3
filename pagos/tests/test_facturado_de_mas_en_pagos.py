"""Lo facturado de más en Pagos (`compras.facturado_de_mas`): lo que se le debe al proveedor se
sigue viendo completo, con sus fechas, y lo que se puede pagar ya es lo que se propone. En la lista
de Pagos y en «Registrar pago», cada factura detenida dice por qué: espera autorización ella, o la
detiene lo facturado de más de otra de su pedido (ADR 0029). Los datos, en
`compras.tests.facturado_de_mas`; los topes al registrar, en
`compras.tests.test_los_dos_topes_de_un_pago`.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import pagos, por_pagar
from compras.models import Transferencia
from compras.tests.facturado_de_mas import Caso, autorizar, dic, umbral
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from pagos import fechas, lo_por_pagar, registrar_pago
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir
from tests.pagos_por_factura import documentos_en_registrar_pago

pytestmark = pytest.mark.django_db


ESPERA = "Espera autorización"
SU_PEDIDO = "Su pedido tiene facturado de más por autorizar"


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


def _de_116000(a):
    return a.de("100", "1000")


def _pagar(a, factura, monto: str) -> None:
    pagos.registrar_transferencia(
        a.contabilidad,
        a.robledo,
        a.cima,
        fecha=datetime.date(2026, 10, 30),
        referencia="SPEI",
        monto=D(monto),
        renglones=[(factura, D(monto))],
    )


def test_8_la_factura_que_espera_conserva_su_fecha_programada(a):
    pedido = a.de_11600()
    a.factura(pedido, 1, "11600.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=dic(5))

    fechas.mover_programada(a.contabilidad, f2, datetime.date(2026, 12, 20))

    assert [d.factura for d in por_pagar.de(pedido).esperan] == [f2]
    f2.refresh_from_db()
    assert fechas.programada(f2) == datetime.date(2026, 12, 20)
    autorizar(a.g.direccion, pedido)
    f2.refresh_from_db()
    assert fechas.programada(f2) == datetime.date(2026, 12, 20)


def test_18_la_empresa_cuyo_unico_saldo_espera_sigue_en_el_filtro_de_pagos(a):
    pedido = a.de_11600()
    umbral(a, "70000.00")
    a.factura(pedido, 1, "58000.00")
    a.pagar(pedido, "30000.00")
    umbral(a, "50000.00")
    assert por_pagar.de(pedido).pagable == D("0.00")

    assert list(lo_por_pagar.con_algo(a.contabilidad)) == [a.robledo]


# La lista de Pagos: la nota va solo en las detenidas, cada una con lo suyo.


def _lista(client, usuario) -> str:
    client.force_login(usuario)
    return client.get(reverse("pagos:lo_por_pagar")).text


def _notas_de_la_lista(client, usuario) -> dict[str, tuple[str, str]]:
    """De cada renglón de la lista, por su saldo: lo que dice que espera autorización y lo que dice
    que lo detiene su pedido; vacío si no lo dice."""
    filas = elementos(_lista(client, usuario), "[data-renglon]")
    return {
        texto(elemento(f, "[data-saldo]")): (
            _nota(f, "[data-espera-autorizacion]"),
            _nota(f, "[data-lo-detiene-su-pedido]"),
        )
        for f in filas
    }


def _nota(html: str, marca: str) -> str:
    hallada = elementos(html, marca)
    return texto(hallada[0]) if hallada else ""


def test_lo_por_pagar_marca_solo_la_factura_que_espera_y_suma_todo_lo_que_se_debe(a, client):
    # De $11,600.00, facturado $58,000.00: F1 se paga y los $46,400.00 de F2 esperan. Otro pedido de
    # $4,640.00, facturado completo, no espera nada.
    pedido = a.de_11600()
    f1 = a.factura(pedido, 1, "11600.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=dic(5))
    otro = a.de("20", "200")
    f3 = a.factura(otro, 3, "4640.00", fecha=dic(3))

    lectura = lo_por_pagar.de(a.contabilidad)

    assert {r.factura: (r.saldo, r.espera, r.pagable_del_pedido) for r in lectura.renglones} == {
        f1: (D("11600.00"), None, None),
        f2: (D("46400.00"), D("46400.00"), None),
        f3: (D("4640.00"), None, None),
    }
    # El total, con lo que espera: $11,600.00 + $46,400.00 + $4,640.00.
    assert lectura.total == D("62640.00")
    total = elemento(_lista(client, a.contabilidad), "[data-total]")
    assert texto(total) == "Total por pagar $62,640.00"
    assert _notas_de_la_lista(client, a.contabilidad) == {
        "$11,600.00": ("", ""),
        "$46,400.00": ("$46,400.00 espera autorización", ""),
        "$4,640.00": ("", ""),
    }
    # Al cierre de un día, todo lo que se debía, sin marca.
    al_cierre = lo_por_pagar.al_cierre(a.contabilidad, timezone.localdate()).renglones
    assert {r.factura: (r.saldo, r.espera, r.pagable_del_pedido) for r in al_cierre} == {
        f1: (D("11600.00"), None, None),
        f2: (D("46400.00"), None, None),
        f3: (D("4640.00"), None, None),
    }


def test_la_lista_dice_de_las_que_detiene_su_pedido_cuanto_se_le_puede_pagar_hoy(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(10))
    _pagar(a, n, "100000.00")
    a.factura(pedido, 2, "12000.00", fecha=dic(1))
    a.factura(pedido, 3, "11200.00", fecha=dic(5))

    su_pedido = f"{SU_PEDIDO}: hoy se le pueden pagar $16,000.00"
    assert _notas_de_la_lista(client, a.contabilidad) == {
        "$12,000.00": ("", su_pedido),
        "$11,200.00": ("", su_pedido),
        "$16,000.00": ("$16,000.00 espera autorización", ""),  # N, por lo que le queda
    }


def test_la_lista_dice_de_la_que_detiene_su_pedido_que_hoy_no_se_le_paga_nada(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    _pagar(a, n, "116000.00")
    a.factura(pedido, 2, "23200.00", fecha=dic(1))

    assert _notas_de_la_lista(client, a.contabilidad) == {
        "$23,200.00": ("", f"{SU_PEDIDO}: hoy no se le puede pagar nada")
    }


def test_la_lista_dice_lo_que_queda_esperando_de_la_pagada_en_parte(a, client):
    pedido = a.de_11600()
    umbral(a, "70000.00")
    factura = a.factura(pedido, 1, "58000.00")
    _pagar(a, factura, "30000.00")
    umbral(a, "50000.00")

    # De más son $46,400.00, pero solo se deben $28,000.00.
    assert _notas_de_la_lista(client, a.contabilidad) == {
        "$28,000.00": ("$28,000.00 espera autorización", "")
    }


# «Registrar pago».


def _abrir(client, usuario, a, *marcados) -> str:
    client.force_login(usuario)
    respuesta = client.get(registrar_pago.direccion(a.robledo, a.cima, *marcados))
    assert respuesta.status_code == 200
    return respuesta.text


def _renglon(html: str, documento) -> str:
    return elemento(html, f"[data-documento={registrar_pago.clave(documento)}]")


def _con_campos(html: str, documento) -> bool:
    """¿Lleva su renglón la casilla y el campo del monto? Los dos o ninguno."""
    renglon = _renglon(html, documento)
    casilla, monto = 'name="documento"' in renglon, "data-monto-del-documento" in renglon
    assert casilla == monto
    return casilla


def _marcado_y_monto(html: str, documento) -> tuple[bool, str]:
    return documentos_en_registrar_pago(html)[registrar_pago.clave(documento)]


def _notas(html: str, documento) -> tuple[str, str]:
    renglon = _renglon(html, documento)
    return (
        _nota(renglon, "[data-espera-autorizacion]"),
        _nota(renglon, "[data-lo-detiene-su-pedido]"),
    )


@pytest.fixture
def a_y_b(a):
    """De $116,000.00: A, de $116,000.00, y B, más nueva, de $23,200.00, que espera completa."""
    pedido = _de_116000(a)
    fa = a.factura(pedido, 1, "116000.00", fecha=dic(1))
    fb = a.factura(pedido, 2, "23200.00", fecha=dic(5))
    return pedido, fa, fb


def test_la_que_espera_completa_sale_con_su_saldo_sin_casilla_ni_monto(a, a_y_b, client):
    _, fa, fb = a_y_b

    html = _abrir(client, a.contabilidad, a, fa, fb)

    assert _con_campos(html, fa)
    assert _marcado_y_monto(html, fa) == (True, "116000.00")
    assert _notas(html, fa) == ("", "")
    assert not _con_campos(html, fb)  # aunque la dirección la nombre
    assert texto(elemento(_renglon(html, fb), "[data-saldo]")) == "$23,200.00"
    assert _notas(html, fb) == (ESPERA, "")
    assert texto(elemento(html, "[data-suma]")) == "$116,000.00"


def test_autorizada_sale_con_su_casilla_y_su_monto(a, a_y_b, client):
    pedido, fa, fb = a_y_b
    autorizar(a.g.direccion, pedido)

    html = _abrir(client, a.contabilidad, a, fa, fb)

    assert _marcado_y_monto(html, fb) == (True, "23200.00")
    assert _notas(html, fb) == ("", "")
    assert texto(elemento(html, "[data-suma]")) == "$139,200.00"


def test_la_que_detiene_su_pedido_lo_dice_sin_casilla(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    _pagar(a, n, "116000.00")
    v = a.factura(pedido, 2, "23200.00", fecha=dic(1))

    html = _abrir(client, a.contabilidad, a, v)

    assert not _con_campos(html, v)
    assert _notas(html, v) == ("", SU_PEDIDO)
    # Nada más se debe: sin botón, con la razón.
    assert elementos(html, "[data-registrar]") == []
    assert "Por ahora no se puede pagar nada" in texto(elemento(html, "[data-nada-se-paga]"))


def test_la_que_espera_en_parte_y_la_detiene_su_pedido_dice_las_dos_cosas(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    _pagar(a, n, "116000.00")
    # De V, $23,999.99 pasan de lo pedido; el resto lo detiene lo de N, ya pagada.
    v = a.factura(pedido, 2, "139999.99", fecha=dic(1))
    registra = _registra_sin_costos(a)

    html = _abrir(client, a.contabilidad, a, v)
    sin_costos = _abrir(client, registra, a, v)

    assert not _con_campos(html, v)
    assert _notas(html, v) == ("$23,999.99 espera autorización", SU_PEDIDO)
    assert not _con_campos(sin_costos, v)
    assert _notas(sin_costos, v) == ("Parte espera autorización", SU_PEDIDO)


def test_la_que_espera_en_parte_propone_lo_que_ya_se_puede_pagar(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    v = a.factura(pedido, 2, "23200.00", fecha=dic(1))

    html = _abrir(client, a.contabilidad, a, n, v)

    assert _marcado_y_monto(html, v) == (True, "23200.00")
    assert _marcado_y_monto(html, n) == (True, "92800.00")
    assert _notas(html, n) == ("$23,200.00 espera autorización", "")
    assert _notas(html, v) == ("", "")
    assert elementos(html, "[data-registrar]") != []


def test_lo_propuesto_a_dos_marcadas_no_pasa_del_tope_de_su_pedido(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(10))
    _pagar(a, n, "100000.00")
    v1 = a.factura(pedido, 2, "12000.00", fecha=dic(1))
    v2 = a.factura(pedido, 3, "11200.00", fecha=dic(5))

    html = _abrir(client, a.contabilidad, a, v1, v2)

    assert _marcado_y_monto(html, v1) == (True, "12000.00")
    assert _marcado_y_monto(html, v2) == (True, "4000.00")
    su_pedido = f"{SU_PEDIDO}: hoy se le pueden pagar $16,000.00"
    assert _notas(html, v1) == _notas(html, v2) == ("", su_pedido)
    sola = _abrir(client, a.contabilidad, a, v2)
    assert _marcado_y_monto(sola, v1) == (False, "")
    assert _marcado_y_monto(sola, v2) == (True, "11200.00")


@pytest.fixture
def v1_agota_el_tope(a):
    """De $116,000.00, con $16,000.00 por pagar hoy: V1, de $16,000.00, se los lleva todos, y a V2,
    de $7,200.00, se le puede pagar solo si V1 no va."""
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(10))
    _pagar(a, n, "100000.00")
    v1 = a.factura(pedido, 2, "16000.00", fecha=dic(1))
    v2 = a.factura(pedido, 3, "7200.00", fecha=dic(5))
    return pedido, v1, v2


def test_si_la_primera_agota_el_tope_de_su_pedido_la_segunda_no_llega_marcada(
    a, v1_agota_el_tope, client
):
    _, v1, v2 = v1_agota_el_tope

    html = _abrir(client, a.contabilidad, a, v1, v2)

    assert _marcado_y_monto(html, v1) == (True, "16000.00")
    assert _marcado_y_monto(html, v2) == (False, "")
    assert texto(elemento(html, "[data-suma]")) == "$16,000.00"
    # Control: ella sola sí llega marcada.
    sola = _abrir(client, a.contabilidad, a, v2)
    assert _marcado_y_monto(sola, v2) == (True, "7200.00")


def _registra_sin_costos(a):
    registra = crear_usuario("registra-sin-costos")
    con_rol(a.admin, registra, a.obra, Accion.REGISTRAR_PAGOS)
    return registra


def test_a_quien_no_ve_costos_se_le_dice_lo_mismo_sin_cifras(a, client):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    v = a.factura(pedido, 2, "23200.00", fecha=dic(1))
    otro = _de_116000(a)
    fa = a.factura(otro, 3, "116000.00", fecha=dic(2))
    fb = a.factura(otro, 4, "23200.00", fecha=dic(6))
    # En el tercero, a W1 y a W2 las limita lo que se le puede pagar hoy a su pedido.
    tercero = _de_116000(a)
    m = a.factura(tercero, 5, "116000.00", fecha=dic(10))
    _pagar(a, m, "100000.00")
    w1 = a.factura(tercero, 6, "12000.00", fecha=dic(1))
    w2 = a.factura(tercero, 7, "11200.00", fecha=dic(5))
    registra = _registra_sin_costos(a)

    html = _abrir(client, registra, a, n, v, fa, fb, w1, w2)

    assert _notas(html, n) == ("Parte espera autorización", "")
    assert _notas(html, fb) == (ESPERA, "")
    assert not _con_campos(html, fb)
    assert _marcado_y_monto(html, n) == (True, "")  # marcada, sin monto propuesto
    assert _con_campos(html, w1) and _con_campos(html, w2)
    assert _notas(html, w1) == _notas(html, w2) == ("", SU_PEDIDO)  # la frase entera, sin cifra
    for renglon in (_renglon(html, d) for d in (n, v, fa, fb, m, w1, w2)):
        assert "$" not in renglon
        assert "data-propuesto" not in renglon and "data-tope-del-pedido" not in renglon
    # Control: a quien ve costos, las cifras sí salen.
    con_costos = _abrir(client, a.contabilidad, a)
    assert 'data-tope-del-pedido="116000.00"' in _renglon(con_costos, n)
    assert 'data-propuesto="92800.00"' in _renglon(con_costos, n)
    assert _notas(con_costos, w1) == ("", f"{SU_PEDIDO}: hoy se le pueden pagar $16,000.00")


def test_el_folio_del_pedido_liga_a_donde_se_autoriza_a_quien_abre_pedidos(a, a_y_b, client):
    pedido, fa, fb = a_y_b
    # En otro pedido, la que no espera ella: la detiene lo de más de N, ya pagada.
    otro = _de_116000(a)
    n = a.factura(otro, 3, "116000.00", fecha=dic(5))
    _pagar(a, n, "116000.00")
    v = a.factura(otro, 4, "23200.00", fecha=dic(1))
    abre, no_abre = crear_usuario("abre-pedidos"), crear_usuario("no-abre-pedidos")
    con_rol(a.admin, abre, a.obra, Accion.REGISTRAR_PAGOS, Accion.VER_PEDIDOS)
    con_rol(a.admin, no_abre, a.obra, Accion.REGISTRAR_PAGOS)

    html = _abrir(client, abre, a)
    liga = elemento(_renglon(html, fb), "[data-donde-se-autoriza]")
    donde = reverse("compras:pedido", args=[pedido.pk])
    assert f'href="{donde}#facturado-de-mas"' in liga
    assert texto(liga) == pedido.folio
    assert elementos(_renglon(html, fa), "[data-donde-se-autoriza]") == []  # la que sí se paga
    assert _notas(html, v) == ("", SU_PEDIDO)
    liga_de_v = elemento(_renglon(html, v), "[data-donde-se-autoriza]")
    assert f'href="{reverse("compras:pedido", args=[otro.pk])}#facturado-de-mas"' in liga_de_v
    assert texto(liga_de_v) == otro.folio
    assert 'id="facturado-de-mas"' in client.get(donde).text

    html = _abrir(client, no_abre, a)
    for detenida, suyo in ((fb, pedido), (v, otro)):
        assert elementos(_renglon(html, detenida), "[data-donde-se-autoriza]") == []
        assert texto(elemento(_renglon(html, detenida), "[data-pedido]")) == suyo.folio


def test_lo_enviado_de_una_que_dejo_de_pagarse_se_rechaza_diciendolo(a, client):
    """La pantalla se abrió con F1 por pagar completa; antes de enviar baja el umbral y lo de más
    espera."""
    pedido = a.de_11600()
    umbral(a, "70000.00")
    f1 = a.factura(pedido, 1, "11600.00", fecha=dic(1))
    f2 = a.factura(pedido, 2, "46400.00", fecha=dic(5))
    client.force_login(a.contabilidad)
    url = registrar_pago.direccion(a.robledo, a.cima, f1, f2)
    envio = envio_al_abrir(client, url) | {"referencia": ["SPEI-9"], "monto": ["58000.00"]}
    umbral(a, "50000.00")

    respuesta = client.post(reverse("pagos:registrar_pago", args=[a.robledo.pk, a.cima.pk]), envio)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-rechazo-del-pago]")) == (
        "El pago rebasa lo que se puede pagar ya de la factura A2: $0.00; $46,400.00 espera "
        "autorización."
    )
    assert _marcado_y_monto(respuesta.text, f1) == (True, "11600.00")  # lo escrito se conserva
    assert not _con_campos(respuesta.text, f2)
    # La suma es la de F1: los $46,400.00 que llegaron de F2 ya no están en la lista.
    assert texto(elemento(respuesta.text, "[data-suma]")) == "$11,600.00"
    assert Transferencia.objects.count() == 0


# Los pagos del pedido.


def test_registrar_pago_desde_el_pedido_marca_solo_lo_que_se_puede_pagar_ya(a, a_y_b, client):
    pedido, fa, fb = a_y_b
    client.force_login(a.contabilidad)

    pagina = client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk])).text

    liga = elemento(pagina, "[data-registrar-pago]")
    assert registrar_pago.clave(fa) in liga
    assert registrar_pago.clave(fb) not in liga


def test_registrar_pago_desde_el_pedido_no_marca_la_que_ya_no_cabe_en_su_tope(
    a, v1_agota_el_tope, client
):
    pedido, v1, v2 = v1_agota_el_tope
    client.force_login(a.contabilidad)

    pagina = client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk])).text

    liga = elemento(pagina, "[data-registrar-pago]")
    assert registrar_pago.clave(v1) in liga
    assert registrar_pago.clave(v2) not in liga
