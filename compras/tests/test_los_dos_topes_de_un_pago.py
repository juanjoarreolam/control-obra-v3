"""Un pago cumple dos topes a la vez (`compras.por_pagar`, enmienda del ADR 0029): de cada factura,
su saldo menos lo que de ella espera autorización; de cada pedido, todo lo que la transferencia le
pone no pasa de su saldo menos lo que espera. Y lo autorizado de más vale mientras sigan contando
las facturas que contaban al autorizar.

Umbral de $50,000.00 y pedido de $116,000.00 salvo que se diga. A y N son facturas de $116,000.00,
B y V de $23,200.00; V es de fecha anterior a N. Cada tope se prueba con la transferencia de
verdad: entra lo que dice y un centavo más se rechaza.
"""

from decimal import Decimal as D

import pytest
from django.db import transaction

from cfdi.estatus import NO_ENCONTRADO, VIGENTE
from compras import devoluciones, facturas, pagos, por_pagar
from compras.models import Comprobante, Pedido, SituacionDeLaFactura
from compras.tests.facturado_de_mas import Caso, autorizar, dic, espera, umbral
from compras.tests.lo_por_pagar import DIA_DE_PAGO, en_el_sat
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario

pytestmark = pytest.mark.django_db

CENTAVO = D("0.01")


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


def _de_116000(a) -> Pedido:
    pedido = a.de("100", "1000")
    assert pedido.total == D("116000.00")
    return pedido


def _transferir(a, renglones: dict, *, quien=None):
    return pagos.registrar_transferencia(
        quien or a.contabilidad,
        a.robledo,
        a.cima,
        fecha=DIA_DE_PAGO,
        referencia="SPEI",
        monto=sum(D(m) for m in renglones.values()),
        renglones=[(documento, D(m)) for documento, m in renglones.items()],
    )


class _SeDeshace(Exception):
    pass


def _cabe(a, renglones: dict) -> bool:
    """¿Entra una transferencia con esos montos? La deshace, así que no mueve lo que sigue."""
    try:
        with transaction.atomic():
            _transferir(a, renglones)
            raise _SeDeshace
    except _SeDeshace:
        return True
    except pagos.PagoRechazado:
        return False


def _tope(a, documento) -> D:
    """Lo más que se le puede pagar hoy a `documento` él solo, comprobado con la transferencia:
    entra eso y no entra un centavo más."""
    pedido = documento if isinstance(documento, Pedido) else _hoy(documento).pedido
    lectura = por_pagar.de(Pedido.objects.get(pk=pedido.pk))
    suyo = next(
        d
        for d in lectura.documentos
        if (d.factura or pedido).pk == documento.pk and _es(d, documento)
    )
    tope = lectura.pagable_de(suyo)
    assert tope == 0 or _cabe(a, {documento: tope})
    assert not _cabe(a, {documento: tope + CENTAVO})
    return tope


def _es(d: por_pagar.Documento, documento) -> bool:
    return (d.factura is None) == isinstance(documento, Pedido)


def _hoy(factura: Comprobante) -> Comprobante:
    return Comprobante.objects.get(pk=factura.pk)


# La factura de más nueva espera; la que cubre lo pedido se paga.


@pytest.fixture
def a_y_b(a):
    pedido = _de_116000(a)
    fa = a.factura(pedido, 1, "116000.00", fecha=dic(1))
    fb = a.factura(pedido, 2, "23200.00", fecha=dic(5))
    return pedido, fa, fb


def test_a_se_paga_completa_y_b_espera(a, a_y_b):
    pedido, fa, fb = a_y_b

    assert (_tope(a, fa), _tope(a, fb)) == (D("116000.00"), D("0.00"))
    assert espera(pedido) == (D("116000.00"), D("23200.00"))
    assert not _cabe(a, {fa: "116000.00", fb: "23200.00"})


def test_el_rechazo_de_b_la_nombra_con_lo_que_se_puede_pagar_ya_y_lo_que_espera(a, a_y_b):
    _, _, fb = a_y_b

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {fb: "23200.00"})

    assert str(rechazo.value) == (
        "El pago rebasa lo que se puede pagar ya de la factura A2: $0.00; $23,200.00 espera "
        "autorización."
    )
    assert rechazo.value.documento == fb


def test_el_rechazo_de_b_a_quien_no_ve_costos_no_dice_cifras(a, a_y_b):
    _, fa, fb = a_y_b
    registra = crear_usuario("registra-sin-costos")
    con_rol(a.admin, registra, a.obra, Accion.REGISTRAR_PAGOS)

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {fb: "23200.00"}, quien=registra)

    assert str(rechazo.value) == (
        "El pago rebasa lo que se puede pagar ya de la factura A2: parte de lo facturado espera "
        "autorización."
    )
    _transferir(a, {fa: "116000.00"}, quien=registra)  # control: la que no espera sí entra


def test_pagada_a_b_sigue_esperando(a, a_y_b):
    pedido, fa, fb = a_y_b
    _transferir(a, {fa: "116000.00"})

    assert _tope(a, fb) == D("0.00")
    assert espera(pedido) == (D("0.00"), D("23200.00"))


def test_autorizada_b_se_pagan_las_dos_juntas(a, a_y_b):
    pedido, fa, fb = a_y_b
    autorizar(a.g.direccion, pedido)

    assert (_tope(a, fa), _tope(a, fb)) == (D("116000.00"), D("23200.00"))
    assert _cabe(a, {fa: "116000.00", fb: "23200.00"})
    assert espera(pedido) == (D("139200.00"), D("0"))


# La de fecha anterior que se liga después: la detiene su pedido.


def _n_y_v(a, *, pagado: str | None = None):
    """N, pagada en `pagado`, y V, de fecha anterior, ligada después."""
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    if pagado:
        _transferir(a, {n: pagado})
    v = a.factura(pedido, 2, "23200.00", fecha=dic(1))
    return pedido, n, v


def test_pagada_n_a_v_la_detiene_su_pedido_hasta_que_se_autoriza(a):
    pedido, _, v = _n_y_v(a, pagado="116000.00")

    # Lo de más cae en N, la más nueva y ya pagada: de V misma no espera nada.
    (lo_de_v,) = [d for d in por_pagar.de(pedido).documentos if d.factura == v]
    assert (lo_de_v.saldo, lo_de_v.espera, lo_de_v.pagable) == (
        D("23200.00"),
        D("0"),
        D("23200.00"),
    )
    assert _tope(a, v) == D("0.00")
    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v: "23200.00"})
    assert str(rechazo.value) == (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: $0.00; $23,200.00 espera "
        "autorización."
    )

    autorizar(a.g.direccion, pedido)

    assert _tope(a, v) == D("23200.00")


def test_a_quien_no_ve_costos_el_rechazo_por_el_tope_del_pedido_no_dice_cifras(a):
    pedido, _, v = _n_y_v(a, pagado="116000.00")
    registra = crear_usuario("registra-sin-costos")
    con_rol(a.admin, registra, a.obra, Accion.REGISTRAR_PAGOS)

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v: "23200.00"}, quien=registra)

    assert str(rechazo.value) == (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: parte de lo facturado espera "
        "autorización."
    )
    assert rechazo.value.documento == v
    autorizar(a.g.direccion, pedido)
    _transferir(a, {v: "23200.00"}, quien=registra)  # control: autorizada, la paga


# El rechazo dice el tope que manda, el menor de los dos: la cifra que dice se acepta.


@pytest.mark.parametrize(
    "monto", ["130000.00", "116000.00"], ids=["pasa-de-los-dos", "solo-del-de-su-pedido"]
)
def test_el_rechazo_de_la_que_limita_su_pedido_dice_lo_que_si_se_le_acepta(a, monto):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(5))
    _transferir(a, {n: "50000.00"})
    v = a.factura(pedido, 2, "139999.99", fecha=dic(1))
    # El tope de V misma es mayor: su saldo menos los $23,999.99 que de ella esperan.
    (lo_de_v,) = [d for d in por_pagar.de(pedido).documentos if d.factura == v]
    assert (lo_de_v.pagable, lo_de_v.espera) == (D("116000.00"), D("23999.99"))

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v: monto})

    assert str(rechazo.value) == (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: $66,000.00; $139,999.99 espera "
        "autorización."
    )
    assert rechazo.value.documento == v
    assert _tope(a, v) == D("66000.00")


def test_el_rechazo_de_la_que_detiene_su_pedido_no_ofrece_su_saldo(a):
    pedido, _, v = _n_y_v(a, pagado="116000.00")

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v: "23200.01"})  # pasa también de su saldo, del que nada espera

    assert str(rechazo.value) == (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: $0.00; $23,200.00 espera "
        "autorización."
    )


def test_sin_pagar_n_ni_v_v_se_paga_completa_y_de_n_lo_que_queda_de_lo_pedido(a):
    pedido, n, v = _n_y_v(a)

    assert (_tope(a, v), _tope(a, n)) == (D("23200.00"), D("92800.00"))
    assert espera(pedido) == (D("116000.00"), D("23200.00"))
    assert _cabe(a, {v: "23200.00", n: "92800.00"})
    assert not _cabe(a, {v: "23200.00", n: "92800.01"})


@pytest.fixture
def n_v1_v2(a):
    pedido = _de_116000(a)
    n = a.factura(pedido, 1, "116000.00", fecha=dic(10))
    _transferir(a, {n: "100000.00"})
    v1 = a.factura(pedido, 2, "12000.00", fecha=dic(1))
    v2 = a.factura(pedido, 3, "11200.00", fecha=dic(5))
    return pedido, n, v1, v2


def test_dos_anteriores_caben_cada_una_sola_y_juntas_solo_hasta_el_tope_del_pedido(a, n_v1_v2):
    pedido, n, v1, v2 = n_v1_v2

    assert (_tope(a, v1), _tope(a, v2), _tope(a, n)) == (D("12000.00"), D("11200.00"), D("0.00"))
    assert espera(pedido) == (D("16000.00"), D("23200.00"))
    assert _cabe(a, {v1: "12000.00", v2: "4000.00"})
    assert _cabe(a, {v1: "4800.00", v2: "11200.00"})
    assert not _cabe(a, {v1: "12000.00", v2: "4000.01"})
    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v1: "12000.00", v2: "11200.00"})
    # Lo que ya no cabe en el pedido es el renglón de V2, el segundo.
    assert rechazo.value.documento == v2
    del_pedido = (
        f"El pago rebasa lo que se puede pagar ya del {pedido}: $16,000.00; $23,200.00 espera "
        "autorización."
    )
    assert str(rechazo.value) == del_pedido
    # Aunque V2 pase también de su saldo: con V1 en la transferencia, sus $11,200.00 no entran.
    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v1: "12000.00", v2: "20000.00"})
    assert (rechazo.value.documento, str(rechazo.value)) == (v2, del_pedido)
    # Sola, su tope es su saldo.
    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {v2: "20000.00"})
    assert str(rechazo.value) == ("El pago rebasa el saldo por pagar de la factura A3: $11,200.00.")


def test_lo_propuesto_a_dos_anteriores_reparte_el_tope_del_pedido(a, n_v1_v2):
    pedido, _, v1, v2 = n_v1_v2
    lectura = por_pagar.de(pedido)
    los_dos = [d for d in lectura.documentos if d.factura in (v1, v2)]

    assert [(d.factura, cuanto) for d, cuanto in lectura.propuestas(los_dos)] == [
        (v1, D("12000.00")),
        (v2, D("4000.00")),
    ]
    assert [(d.factura, c) for d, c in lectura.propuestas(los_dos[1:])] == [(v2, D("11200.00"))]


# Una sola factura, anticipos y egresos.


def test_de_una_sola_factura_que_pasa_de_lo_pedido_se_paga_lo_pedido(a):
    pedido = _de_116000(a)
    factura = a.factura(pedido, 1, "139200.00")

    assert _tope(a, factura) == D("116000.00")
    assert espera(pedido) == (D("116000.00"), D("23200.00"))
    _transferir(a, {factura: "50000.00"})
    assert _tope(a, factura) == D("66000.00")
    assert espera(pedido) == (D("66000.00"), D("23200.00"))


def test_con_un_anticipo_sin_factura_a_solo_admite_lo_que_le_falta(a):
    pedido = _de_116000(a)
    _transferir(a, {pedido: "40000.00"})
    fa = a.factura(pedido, 1, "116000.00", fecha=dic(1))
    fb = a.factura(pedido, 2, "23200.00", fecha=dic(5))

    assert (_tope(a, fa), _tope(a, fb)) == (D("76000.00"), D("0.00"))
    assert espera(pedido) == (D("76000.00"), D("23200.00"))


def test_el_egreso_que_acredita_a_deja_pagar_lo_mismo_de_b(a, a_y_b):
    pedido, fa, fb = a_y_b
    a.egreso(88, "10000.00", fa)

    assert (_tope(a, fa), _tope(a, fb)) == (D("106000.00"), D("10000.00"))
    assert espera(pedido) == (D("116000.00"), D("13200.00"))
    assert _cabe(a, {fa: "106000.00", fb: "10000.00"})


def test_el_egreso_que_acredita_b_baja_lo_que_espera_de_b(a, a_y_b):
    pedido, fa, fb = a_y_b
    a.egreso(88, "10000.00", fb)

    assert (_tope(a, fa), _tope(a, fb)) == (D("116000.00"), D("0.00"))
    assert espera(pedido) == (D("116000.00"), D("13200.00"))


@pytest.mark.parametrize(
    ("con_iva", "tope", "en_espera"),
    [("116001.00", "116001.00", "0"), ("116001.01", "116000.00", "1.01")],
    ids=["un-peso", "un-peso-y-un-centavo"],
)
def test_un_peso_de_mas_se_paga_y_un_peso_y_un_centavo_espera(a, con_iva, tope, en_espera):
    pedido = _de_116000(a)
    factura = a.factura(pedido, 1, con_iva)

    assert _tope(a, factura) == D(tope)
    assert espera(pedido) == (D(tope), D(en_espera))


# El umbral que baja y lo ya pagado.


def test_si_el_umbral_baja_con_b_ya_pagada_a_la_detiene_su_pedido(a):
    pedido = _de_116000(a)
    umbral(a, "200000.00")
    fa = a.factura(pedido, 1, "116000.00", fecha=dic(1))
    fb = a.factura(pedido, 2, "23200.00", fecha=dic(5))
    _transferir(a, {fb: "23200.00"})
    assert _tope(a, fa) == D("116000.00")  # control: con el umbral de antes, completa

    umbral(a, "50000.00")

    assert _tope(a, fa) == D("92800.00")
    assert espera(pedido) == (D("92800.00"), D("23200.00"))


def test_pagada_en_parte_el_rechazo_dice_lo_que_queda_esperando_y_no_toda_su_parte_de_mas(a):
    pedido = a.de_11600()
    umbral(a, "70000.00")
    factura = a.factura(pedido, 1, "58000.00")
    _transferir(a, {factura: "30000.00"})
    umbral(a, "50000.00")

    assert _tope(a, factura) == D("0.00")
    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {factura: "1.00"})
    assert str(rechazo.value) == (
        "El pago rebasa lo que se puede pagar ya de la factura A1: $0.00; $28,000.00 espera "
        "autorización."
    )


# Varios pedidos en una transferencia.


def test_lo_que_espera_en_un_pedido_no_baja_lo_que_se_paga_de_otro(a, a_y_b):
    _, fa, fb = a_y_b
    otro = a.de("1", "68965.52")
    assert otro.total == D("80000.00")
    fc = a.factura(otro, 3, "30000.00", fecha=dic(8))

    assert (_tope(a, fc), _tope(a, otro)) == (D("30000.00"), D("50000.00"))
    completa = {fa: "116000.00", fc: "30000.00", otro: "50000.00"}
    assert not _cabe(a, completa | {fb: "0.01"})
    _transferir(a, completa)
    assert por_pagar.de(otro).saldo == D("0.00")
    assert _tope(a, fb) == D("0.00")


# Lo que el SAT no encuentra no se paga hasta que lo reconozca.


def test_la_que_el_sat_no_encuentra_no_se_paga(a):
    pedido = a.de_11600()
    factura = a.factura(pedido, 1, "11600.00")
    assert _cabe(a, {factura: "11600.00"})  # control: vigente, sí
    en_el_sat(factura, NO_ENCONTRADO)

    with pytest.raises(pagos.RenglonRechazado) as rechazo:
        _transferir(a, {factura: "11600.00"})

    assert str(rechazo.value) == (
        "El SAT no encuentra la factura A1: no se paga hasta que la reconozca."
    )
    # Su pedido vuelve a deber lo pedido, como por facturar.
    assert _tope(a, pedido) == D("11600.00")


# Lo autorizado vale mientras cuenten las que contaban al autorizar.


@pytest.fixture
def autorizado(a):
    """N pagada y V de fecha anterior, con los $23,200.00 de más autorizados (se guardan en N)."""
    pedido, n, v = _n_y_v(a, pagado="116000.00")
    autorizar(a.g.direccion, pedido)
    assert dict(
        Comprobante.objects.filter(pedido=pedido).values_list("pk", "de_mas_autorizado")
    ) == {n.pk: D("23200.00"), v.pk: D("0")}
    assert _hoy(n).de_mas_autorizado_con == sorted([n.pk, v.pk])
    return pedido, n, v


def _otra(a, folio: int = 3, **opciones) -> Comprobante:
    """Otra factura de $23,200.00 de fecha anterior a N, por ligar."""
    return a.sin_ligar(folio, "23200.00", fecha=dic(2), **opciones)


def test_mientras_no_se_va_ninguna_lo_autorizado_se_paga(a, autorizado):
    pedido, _, v = autorizado

    assert _tope(a, v) == D("23200.00")
    assert espera(pedido) == (D("23200.00"), D("0"))


def test_si_se_desliga_v_y_se_liga_w_w_espera(a, autorizado):
    pedido, _, v = autorizado
    w = _otra(a)

    facturas.desligar(a.g.compras, _hoy(v), pedido)
    facturas.ligar(a.g.compras, w, pedido)

    assert _tope(a, w) == D("0.00")
    assert espera(pedido) == (D("0.00"), D("23200.00"))


@pytest.mark.parametrize("como", ["se-desliga", "la-cancela-el-sat"])
def test_si_se_liga_w_y_despues_se_va_v_w_espera(a, autorizado, como):
    pedido, _, v = autorizado
    w = _otra(a)
    facturas.ligar(a.g.compras, w, pedido)
    assert por_pagar.de(pedido).en_espera == D("23200.00")  # W es de más; lo de V sigue autorizado

    if como == "se-desliga":
        facturas.desligar(a.g.compras, _hoy(v), pedido)
    else:
        en_el_sat(v)

    assert _tope(a, w) == D("0.00")
    assert espera(pedido) == (D("0.00"), D("23200.00"))


def test_la_que_sustituye_a_v_no_se_liga_sola_y_ligada_a_mano_espera(a, autorizado):
    pedido, _, v = autorizado
    v2 = _otra(a, relaciona=(("04", v.uuid),))
    assert v2.situacion == SituacionDeLaFactura.POR_LIGAR  # con ella, lo de más esperaría
    assert _tope(a, v) == D("23200.00")  # y V sigue contando, autorizada

    facturas.ligar(a.g.compras, v2, pedido)

    assert _tope(a, v2) == D("0.00")
    assert espera(pedido) == (D("0.00"), D("23200.00"))


def _baja_lo_pedido(a, pedido, bultos: str) -> None:
    """Recibe todo el pedido y devuelve `bultos`: lo que sigue pedido baja."""
    recepcion = a.recibir(pedido, "100")
    devoluciones.devolver(
        a.almacenista, recepcion, {recepcion.renglones.get(): D(bultos)}, motivo="Rotos"
    )


def test_lo_autorizado_con_v_no_cubre_lo_que_despues_se_deja_de_pedir(a):
    pedido, n, v = _n_y_v(a)
    autorizar(a.g.direccion, pedido)
    assert _tope(a, n) == D("116000.00")

    facturas.desligar(a.g.compras, _hoy(v), pedido)
    _baja_lo_pedido(a, pedido, "20")

    pedido = Pedido.objects.get(pk=pedido.pk)
    assert pedido.total == D("92800.00")
    assert _tope(a, n) == D("92800.00")
    assert espera(pedido) == (D("92800.00"), D("23200.00"))


@pytest.mark.parametrize("primero", ["egreso", "devolucion"])
def test_un_egreso_no_acaba_lo_autorizado(a, primero):
    pedido = _de_116000(a)
    factura = a.factura(pedido, 1, "139200.00")
    autorizar(a.g.direccion, pedido)
    pasos = [
        lambda: a.egreso(88, "11600.00", factura),
        lambda: _baja_lo_pedido(a, pedido, "10"),
    ]

    for paso in pasos if primero == "egreso" else reversed(pasos):
        paso()

    pedido = Pedido.objects.get(pk=pedido.pk)
    assert pedido.total == D("104400.00")
    assert _tope(a, factura) == D("127600.00")
    assert espera(pedido) == (D("127600.00"), D("0"))


def test_al_desligar_una_de_tres_autorizadas_vuelve_a_esperar_la_que_queda_de_mas(a, a_y_b):
    pedido, fa, fb = a_y_b
    fc = a.factura(pedido, 3, "5000.00", fecha=dic(8))
    autorizar(a.g.direccion, pedido)
    assert (_tope(a, fb), _tope(a, fc)) == (D("23200.00"), D("5000.00"))

    facturas.desligar(a.g.compras, _hoy(fc), pedido)

    assert (_tope(a, fa), _tope(a, fb)) == (D("116000.00"), D("0.00"))
    assert espera(pedido) == (D("116000.00"), D("23200.00"))


# Si la misma factura que se fue vuelve a contar, el pedido es otra vez el que se autorizó.


@pytest.mark.parametrize("como", ["se-desliga", "el-sat-no-la-encuentra"])
def test_si_v_se_va_y_vuelve_a_contar_lo_autorizado_en_n_vuelve_a_valer(a, autorizado, como):
    pedido, _, v = autorizado
    if como == "se-desliga":
        facturas.desligar(a.g.compras, _hoy(v), pedido)
    else:
        en_el_sat(v, NO_ENCONTRADO)
    assert not _cabe(a, {v: "23200.00"})  # mientras no cuenta, no se paga

    if como == "se-desliga":
        facturas.ligar(a.g.compras, _hoy(v), pedido)
    else:
        en_el_sat(v, VIGENTE)

    assert _tope(a, v) == D("23200.00")
    assert espera(pedido) == (D("23200.00"), D("0"))


def test_lo_autorizado_en_la_que_se_desliga_no_revive_al_ligarla(a, a_y_b):
    pedido, fa, fb = a_y_b
    autorizar(a.g.direccion, pedido)
    # Lo autorizado se guarda en B, la que tiene lo de más.
    assert (_hoy(fa).de_mas_autorizado, _hoy(fb).de_mas_autorizado) == (D("0"), D("23200.00"))
    assert _tope(a, fb) == D("23200.00")

    facturas.desligar(a.g.compras, _hoy(fb), pedido)
    facturas.ligar(a.g.compras, _hoy(fb), pedido)

    assert (_tope(a, fa), _tope(a, fb)) == (D("116000.00"), D("0.00"))
    assert espera(pedido) == (D("116000.00"), D("23200.00"))
