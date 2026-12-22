"""Pagos de los contratos con contratistas (#228): contabilidad registra lo que pagó de cada
estimación autorizada y del anticipo, en parcialidades, y el saldo baja.

El contrato de las pruebas es de 100 000 («Muro PB» a 40 000 y «Muro N1» a 60 000 en el edificio
1) con anticipo de 30 000, IVA de 16 % y retención de 5 %: el anticipo con IVA son 34 800 y con
«Muro PB» al 25 % la estimación es de 10 000 - 3 000 de amortización + 1 120 de IVA - 500 de
retención = 7 620 de líquido.
"""

import datetime
import importlib
from decimal import Decimal as D

import pytest
from django.apps import apps
from django.db import IntegrityError, transaction
from django.utils import timezone

from compras import proveedores
from compras.models import EstadoDePedido, Pedido, Transferencia
from cuentas.acciones import Accion
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.models import AvisoRecibido
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from subcontratos import contratos, estimaciones, pagos
from subcontratos.models import ContratoConContratista, PagoDelContrato
from subcontratos.tests.utiles import (
    CAMBIA_EL_IVA,
    HERRERIA,
    PAGA,
    anticipo_por_cambio,
    autorizado,
    con_alcance,
    con_anticipo,
    con_los_pasos,
    contrato,
    del_c2,
    del_caso_base,
    en_lotes,
    estimacion_autorizada,
    iva_por_cambio,
    pago_del_anticipo,
    pago_del_anticipo_de_antes_del_alta,
    por_cada_caso_del_iva_del_anticipo,
    sin_anticipo_por_cambio,
)
from tests.fotos_de_avance import capturar_con_foto
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 5)


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def contabilidad(obra):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", obra)
    return usuario


@pytest.fixture
def por_autorizar(obra, control, muros, time_machine):
    """El contrato de 100 000 con anticipo de 30 000, aún en borrador."""
    _hoy(time_machine, 6)
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N1"], D("60000"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("30000"), datetime.date(2026, 10, 5))
    )
    return elegido


@pytest.fixture
def del_block(por_autorizar, control, direccion):
    return autorizado(por_autorizar, control, direccion)


def _al_25(archivos_en_memoria, obra, residente, muros):
    capturar_con_foto(archivos_en_memoria, residente, obra, en_lotes(muros["Muro PB"], 1), 25)


@pytest.fixture
def estimacion(
    obra, control, residente, direccion, muros, del_block, time_machine, archivos_en_memoria
):
    """La estimación 1, autorizada, con líquido de 7 620."""
    _hoy(time_machine, 8)
    _al_25(archivos_en_memoria, obra, residente, muros)
    _hoy(time_machine, 9)
    return estimacion_autorizada(del_block, control, direccion)


def _pagar(quien, elegido, monto, *, estimacion=None, referencia="SPEI 1"):
    return pagos.registrar(
        quien, elegido, estimacion=estimacion, fecha=HOY, monto=D(monto), referencia=referencia
    )


def test_una_estimacion_se_paga_en_parcialidades_hasta_su_liquido(
    contabilidad, del_block, estimacion, time_machine
):
    assert estimacion.liquido == D("7620.00")
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("7620.00")

    _pagar(contabilidad, del_block, "5000", estimacion=estimacion)
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("2620.00")
    pago = _pagar(contabilidad, del_block, "2620", estimacion=estimacion, referencia="SPEI 2")
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("0.00")

    with pytest.raises(pagos.PagoRechazado, match=r"rebasa el saldo por pagar de la Estimación 1"):
        _pagar(contabilidad, del_block, "0.01", estimacion=estimacion, referencia="SPEI 3")

    assert [p.monto for p in pagos.de(del_block)] == [D("5000.00"), D("2620.00")]
    assert (pago.registrado_por, pago.concepto) == (contabilidad, "Estimación 1")
    # El anticipo es otra cosa: sigue por pagar entero.
    assert pagos.saldo_por_pagar(del_block) == D("34800.00")


def test_el_tope_de_una_estimacion_sigue_siendo_su_saldo(
    contabilidad, del_block, estimacion, time_machine
):
    """Lo por pagar de un pedido (#40) cambió el tope de los pagos a proveedores; el de una
    estimación sigue siendo su saldo, con el mismo rechazo."""
    _pagar(contabilidad, del_block, "3560", estimacion=estimacion)
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("4060.00")

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        _pagar(contabilidad, del_block, "4060.01", estimacion=estimacion, referencia="SPEI 2")
    assert str(rechazo.value) == (
        "El pago rebasa el saldo por pagar de la Estimación 1 del C-1: $4,060.00."
    )

    _pagar(contabilidad, del_block, "4060", estimacion=estimacion, referencia="SPEI 3")
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("0.00")


def test_no_se_paga_una_estimacion_por_autorizar(
    obra, control, residente, contabilidad, muros, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    _al_25(archivos_en_memoria, obra, residente, muros)
    enviada = estimaciones.enviar(control, del_block)

    with pytest.raises(pagos.PagoRechazado, match="no se puede pagar: aún no está autorizada"):
        _pagar(contabilidad, del_block, "100", estimacion=enviada)

    assert pagos.de(del_block) == []


def test_ni_la_estimacion_de_otro_contrato(
    obra, control, direccion, contabilidad, muros, estimacion, time_machine
):
    otro = autorizado(
        con_alcance(contrato(obra, control, HERRERIA), muros["Muro N2"], D("1000"), 1),
        control,
        direccion,
    )

    with pytest.raises(pagos.PagoRechazado, match="no es del C-2"):
        _pagar(contabilidad, otro, "100", estimacion=estimacion)


def test_el_anticipo_se_paga_con_iva_sin_estimacion_y_solo_con_el_contrato_autorizado(
    contabilidad, control, direccion, por_autorizar
):
    with pytest.raises(pagos.PagoRechazado, match="no se puede pagar: aún no está autorizado"):
        _pagar(contabilidad, por_autorizar, "100")

    del_block = autorizado(por_autorizar, control, direccion)
    assert pagos.saldo_por_pagar(del_block) == D("34800.00")
    pago = _pagar(contabilidad, del_block, "34800")

    assert pago.concepto == "Anticipo"
    assert pagos.saldo_por_pagar(del_block) == D("0.00")
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        _pagar(contabilidad, del_block, "1", referencia="SPEI 2")
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar del anticipo del C-1: $0.00."


def test_el_anticipo_quitado_ya_pagado_dice_su_saldo_a_favor_con_palabras(
    obra, contabilidad, control, direccion, del_block
):
    # Registra pagos sin ver costos (ningún rol de serie es así).
    cajero = con_rol(
        crear_administrador("admin2"), crear_usuario("cajero"), obra, Accion.REGISTRAR_PAGOS
    )
    _pagar(contabilidad, del_block, "34800")
    sin_anticipo_por_cambio(del_block, control, direccion, del_block.anticipos.get())

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        _pagar(contabilidad, del_block, "1", referencia="SPEI 2")
    # Con palabras y sin signo, como la cuenta de al lado («a favor $34,800.00»).
    assert str(rechazo.value) == (
        "El anticipo del C-1 ya no tiene saldo por pagar: tiene $34,800.00 a favor."
    )

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        _pagar(cajero, del_block, "1", referencia="SPEI 2")
    assert str(rechazo.value) == "El anticipo del C-1 ya no tiene saldo por pagar."
    assert [p.monto for p in pagos.de(del_block)] == [D("34800.00")]


def test_el_anticipo_con_iva_va_a_centavos(obra, control, direccion, contabilidad, muros):
    elegido = contrato(obra, control, iva=D("16"))
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Anticipo(D("100.03"), datetime.date(2026, 10, 5)),
        contratos.Anticipo(D("0.01"), datetime.date(2026, 10, 6)),
    )
    elegido = autorizado(elegido, control, direccion)

    # 100.04 × 1.16 = 116.0464: a centavos, 116.05.
    assert pagos.saldo_por_pagar(elegido) == D("116.05")
    assert pagos.anticipos_por_pagar().get().anticipo == D("116.05")


def test_la_amortizacion_no_depende_de_si_el_anticipo_esta_pagado(
    obra, residente, contabilidad, muros, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    _al_25(archivos_en_memoria, obra, residente, muros)
    antes = estimaciones.borrador(del_block).caratula.actual

    _pagar(contabilidad, del_block, "34800")

    despues = estimaciones.borrador(del_block).caratula.actual
    assert antes.amortizacion.aplicada == despues.amortizacion.aplicada == D("3000.00")
    assert despues.liquido == D("7620.00")


def test_solo_quien_tiene_el_permiso_registra_pagos(
    obra, control, residente, direccion, contabilidad, del_block
):
    for usuario in (control, residente, direccion):
        with pytest.raises(pagos.PagoRechazado, match="No puedes registrar pagos"):
            _pagar(usuario, del_block, "100")

    tesoreria = Rol.objects.create(nombre="Tesorería", permisos=[Accion.REGISTRAR_PAGOS])
    tesorera = crear_usuario("tesorera")
    asignar_rol(crear_administrador("admin2"), tesorera, tesoreria, obra)
    _pagar(tesorera, del_block, "100")

    # Sin «ver costos» no se le dice el saldo.
    with pytest.raises(pagos.PagoRechazado) as rechazo:
        _pagar(tesorera, del_block, "40000", referencia="SPEI 2")
    assert "$" not in str(rechazo.value)
    assert pagos.saldo_por_pagar(del_block) == D("34700.00")


@pytest.mark.parametrize(
    ("cambio", "mensaje"),
    [
        ({"monto": D("0")}, "mayor que cero"),
        ({"monto": D("10.001")}, "centavos"),
        ({"referencia": "  "}, "referencia"),
        ({"fecha": timezone.localdate() + datetime.timedelta(days=1)}, "futura"),
    ],
)
def test_un_pago_lleva_monto_referencia_y_una_fecha_que_ya_paso(
    contabilidad, del_block, cambio, mensaje
):
    datos = {"fecha": HOY, "monto": D("100"), "referencia": "SPEI 1"} | cambio

    with pytest.raises(pagos.PagoRechazado, match=mensaje):
        pagos.registrar(contabilidad, del_block, **datos)

    assert pagos.de(del_block) == []


def test_la_cuenta_del_contrato_trae_el_anticipo_y_sus_estimaciones_autorizadas(
    obra, contabilidad, del_block, estimacion
):
    _pagar(contabilidad, del_block, "34800")
    _pagar(contabilidad, del_block, "5000", estimacion=estimacion, referencia="SPEI 2")

    la_cuenta = pagos.cuenta(del_block)
    assert [(d.concepto, d.total, d.pagado, d.saldo) for d in la_cuenta.documentos] == [
        ("Anticipo", D("34800.00"), D("34800.00"), D("0.00")),
        ("Estimación 1", D("7620.00"), D("5000.00"), D("2620.00")),
    ]
    assert (la_cuenta.total, la_cuenta.pagado, la_cuenta.por_pagar) == (
        D("42420.00"),
        D("39800.00"),
        D("2620.00"),
    )
    assert [c.contrato for c in pagos.cuentas(obra)] == [del_block]


def test_registrar_un_pago_no_avisa_a_los_usuarios_del_contratista(
    contabilidad, del_block, estimacion
):
    """ADR 0017: nadie del contratista entra a la app."""
    _pagar(contabilidad, del_block, "5000", estimacion=estimacion)
    _pagar(contabilidad, del_block, "100", referencia="SPEI 2")

    assert pagos.cuenta(del_block).pagado == D("5100.00")  # los dos pagos quedaron
    assert not AvisoRecibido.objects.filter(aviso__texto__contains="pago").exists()


# El anticipo de un contrato que ya iba (spec #805, F1): Pagos cuenta solo los anticipos con fecha
# posterior al día de su alta; uno nuevo, todos. El C-1 es nuevo y el C-2 ya iba (`el_c1` y `el_c2`
# de `conftest`).


def _anticipo(elegido) -> tuple | None:
    """El documento «Anticipo» de Pagos del contrato: (total, pagado, saldo), o None."""
    documentos = [d for d in pagos.cuenta(elegido).documentos if d.estimacion is None]
    return (documentos[0].total, documentos[0].pagado, documentos[0].saldo) if documentos else None


def test_en_un_contrato_que_ya_iba_pagos_no_cuenta_el_anticipo_de_antes_del_alta(el_c1, el_c2):
    assert el_c2.folio == "C-2"
    assert _anticipo(el_c2) is None
    assert pagos.saldo_por_pagar(el_c2) == D("0.00")
    assert pagos.cuenta(el_c2).por_pagar == D("0.00")

    # Control: el C-1, nuevo, con el mismo anticipo del 5 oct.
    assert _anticipo(el_c1) == (D("34800.00"), D("0.00"), D("34800.00"))
    assert pagos.saldo_por_pagar(el_c1) == D("34800.00")
    assert list(pagos.anticipos_por_pagar()) == [el_c1]


def test_el_anticipo_posterior_al_alta_si_cuenta_y_el_de_antes_sigue_fuera(
    control, direccion, el_c2
):
    anticipo_por_cambio(el_c2, control, direccion, 5000, 7)

    assert _anticipo(el_c2) == (D("5800.00"), D("0.00"), D("5800.00"))
    assert pagos.saldo_por_pagar(el_c2) == D("5800.00")
    assert pagos.anticipos_por_pagar().get(pk=el_c2.pk).anticipo == D("5800.00")


def test_el_anticipo_del_dia_del_alta_es_de_antes_del_alta(control, direccion, el_c2):
    anticipo_por_cambio(el_c2, control, direccion, 5000, 6)

    assert _anticipo(el_c2) is None
    assert pagos.saldo_por_pagar(el_c2) == D("0.00")


@pytest.mark.parametrize(
    "saldos",
    [
        {"retencion_acumulada": D("2000")},
        {"ya_estimado": D("40000")},
        {"anticipo_por_amortizar": D("30000")},
    ],
)
def test_basta_un_saldo_a_la_fecha_de_alta_para_que_ya_iba(
    obra, control, direccion, muros, time_machine, saldos
):
    _hoy(time_machine, 6)
    elegido = del_caso_base(obra, control, direccion, muros, HERRERIA, 3, **saldos)

    assert _anticipo(elegido) is None
    assert pagos.saldo_por_pagar(elegido) == D("0.00")
    assert pagos.tiene_anticipos_de_antes_del_alta(elegido)


def test_el_dia_del_alta_es_el_de_la_app_no_el_de_utc(
    obra, control, direccion, muros, time_machine
):
    # El 6 oct a las 23:30 en la app son las 05:30 del 7 en UTC.
    time_machine.move_to(datetime.datetime(2026, 10, 7, 5, 30, tzinfo=datetime.UTC), tick=False)
    elegido = del_c2(obra, control, direccion, muros, anticipos=((30000, 5), (5000, 7)))

    assert _anticipo(elegido) == (D("5800.00"), D("0.00"), D("5800.00"))

    del_6 = del_caso_base(
        obra,
        control,
        direccion,
        muros,
        HERRERIA,
        3,
        ya_estimado=D("40000"),
        anticipo_por_amortizar=D("12000"),
        anticipos=((30000, 5), (5000, 6)),
    )
    assert _anticipo(del_6) is None


def test_un_pago_del_anticipo_topa_en_el_mismo_saldo(
    control, direccion, contabilidad, el_c1, el_c2
):
    with pytest.raises(
        pagos.PagoRechazado,
        match=r"^El pago rebasa el saldo por pagar del anticipo del C-2: \$0\.00\.$",
    ):
        _pagar(contabilidad, el_c2, "0.01")
    assert pagos.de(el_c2) == []

    anticipo_por_cambio(el_c2, control, direccion, 5000, 7)
    with pytest.raises(
        pagos.PagoRechazado,
        match=r"^El pago rebasa el saldo por pagar del anticipo del C-2: \$5,800\.00\.$",
    ):
        _pagar(contabilidad, el_c2, "5800.01")
    _pagar(contabilidad, el_c2, "5800")
    assert pagos.saldo_por_pagar(el_c2) == D("0.00")

    # Control: en el C-1, nuevo, el anticipo entero.
    _pagar(contabilidad, el_c1, "34800")
    assert [p.monto for p in pagos.de(el_c1)] == [D("34800.00")]


def test_el_pago_ya_registrado_del_anticipo_de_antes_del_alta_queda_a_favor(contabilidad, el_c2):
    pago_del_anticipo_de_antes_del_alta(el_c2, contabilidad)

    assert _anticipo(el_c2) == (D("0.00"), D("34800.00"), D("-34800.00"))
    assert pagos.cuenta(el_c2).por_pagar == D("0.00")
    assert not pagos.anticipos_por_pagar().filter(pk=el_c2.pk).exists()


def test_solo_un_contrato_que_ya_iba_con_anticipos_hasta_su_alta_los_tiene_fuera(
    obra, control, direccion, muros, el_c1, el_c2
):
    assert pagos.tiene_anticipos_de_antes_del_alta(el_c2)
    assert not pagos.tiene_anticipos_de_antes_del_alta(el_c1)

    del_7 = del_caso_base(
        obra,
        control,
        direccion,
        muros,
        HERRERIA,
        3,
        ya_estimado=D("40000"),
        anticipo_por_amortizar=D("12000"),
        anticipos=((5000, 7),),
    )
    assert not pagos.tiene_anticipos_de_antes_del_alta(del_7)


# Lo ya pagado del anticipo conserva el IVA con que se pagó y lo que falta lleva el de hoy (spec
# #846, ADR 0028). El C-1 del caso base y los casos, en `utiles` (`con_anticipo`,
# `CASOS_DEL_IVA_DEL_ANTICIPO`).


@por_cada_caso_del_iva_del_anticipo
def test_lo_pagado_del_anticipo_conserva_su_iva_y_lo_que_falta_lleva_el_de_hoy(
    obra, control, direccion, contabilidad, muros, anticipo, iva, pasos, documento
):
    elegido = con_anticipo(obra, control, direccion, muros, anticipo, iva=iva)

    con_los_pasos(elegido, control, direccion, contabilidad, pasos)

    total, pagado, saldo = (D(cifra) for cifra in documento)
    assert _anticipo(elegido) == (total, pagado, saldo)
    # La misma cuenta en el tope de un pago y en la base, la que lee «Lo por pagar».
    assert pagos.saldo_por_pagar(elegido) == saldo
    en_la_base = pagos.anticipos_por_pagar().filter(pk=elegido.pk)
    assert [(c.anticipo, c.pagado) for c in en_la_base] == ([(total, pagado)] if saldo else [])


def test_cada_pago_del_anticipo_guarda_el_iva_del_contrato_al_registrarse(
    obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    pago_del_anticipo(contabilidad, elegido, "54000")
    iva_por_cambio(elegido, control, direccion, "16")

    pago_del_anticipo(contabilidad, elegido, "58000", "SPEI 2")

    assert [(p.monto, p.tasa_de_iva) for p in pagos.de(elegido)] == [
        (D("54000.00"), D("8.00")),
        (D("58000.00"), D("16.00")),
    ]
    assert pagos.saldo_por_pagar(elegido) == D("0.00")


def test_el_pago_del_anticipo_guarda_el_iva_que_el_contrato_tiene_bajo_su_candado(
    obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    # Quien registra trae el contrato como lo leyó antes del cambio de IVA: a 8 %.
    leido_antes = ContratoConContratista.objects.get(pk=elegido.pk)
    iva_por_cambio(elegido, control, direccion, "16")
    assert leido_antes.iva == D("8.00")

    pago = pago_del_anticipo(contabilidad, leido_antes, "58000")

    assert pago.tasa_de_iva == D("16.00")
    # Cubre $50,000.00 del anticipo: faltan los otros $50,000.00 a 16 %.
    assert pagos.saldo_por_pagar(elegido) == D("58000.00")


def test_un_pago_de_una_estimacion_no_guarda_tasa(contabilidad, del_block, estimacion):
    _pagar(contabilidad, del_block, "5000", estimacion=estimacion)
    # Control: el del anticipo del mismo contrato sí la guarda.
    _pagar(contabilidad, del_block, "100", referencia="SPEI 2")

    assert [(p.concepto, p.tasa_de_iva) for p in pagos.de(del_block)] == [
        ("Estimación 1", None),
        ("Anticipo", D("16.00")),
    ]


_LA_BASE_LO_RECHAZA = "tasa_de_iva_solo_del_pago_del_anticipo"


def _guardar_el_pago(elegido, quien, referencia, **datos):
    """Guarda un pago de $100.00 sin pasar por `pagos.registrar`: lo que la base deja guardar."""
    with transaction.atomic():
        return PagoDelContrato.objects.create(
            contrato=elegido,
            fecha=HOY,
            monto=D("100"),
            referencia=referencia,
            registrado_por=quien,
            **datos,
        )


def test_la_base_exige_la_tasa_en_el_pago_del_anticipo(contabilidad, del_block):
    with pytest.raises(IntegrityError, match=_LA_BASE_LO_RECHAZA):
        _guardar_el_pago(del_block, contabilidad, "SPEI 1")

    # Control: el mismo pago, con su tasa, sí se guarda.
    _guardar_el_pago(del_block, contabilidad, "SPEI 2", tasa_de_iva=D("16"))
    assert [(p.referencia, p.tasa_de_iva) for p in pagos.de(del_block)] == [("SPEI 2", D("16.00"))]


def test_la_base_no_deja_guardar_la_tasa_en_el_pago_de_una_estimacion(
    contabilidad, del_block, estimacion
):
    with pytest.raises(IntegrityError, match=_LA_BASE_LO_RECHAZA):
        _guardar_el_pago(
            del_block, contabilidad, "SPEI 1", estimacion=estimacion, tasa_de_iva=D("16")
        )

    # Control: el mismo pago, sin la tasa, sí se guarda.
    _guardar_el_pago(del_block, contabilidad, "SPEI 2", estimacion=estimacion)
    assert [(p.referencia, p.concepto, p.tasa_de_iva) for p in pagos.de(del_block)] == [
        ("SPEI 2", "Estimación 1", None)
    ]


def test_un_pago_del_anticipo_topa_en_lo_que_falta_con_el_iva_de_hoy(
    obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    pago_del_anticipo(contabilidad, elegido, "54000")
    iva_por_cambio(elegido, control, direccion, "16")

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pago_del_anticipo(contabilidad, elegido, "58000.01", "SPEI 2")
    assert str(rechazo.value) == (
        "El pago rebasa el saldo por pagar del anticipo del C-1: $58,000.00."
    )
    assert pagos.saldo_por_pagar(elegido) == D("58000.00")

    pago_del_anticipo(contabilidad, elegido, "58000", "SPEI 3")
    assert [p.monto for p in pagos.de(elegido)] == [D("54000.00"), D("58000.00")]


def test_el_anticipo_pagado_completo_no_deja_pagar_lo_que_subio_el_iva(
    obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    pago_del_anticipo(contabilidad, elegido, "108000")
    iva_por_cambio(elegido, control, direccion, "16")

    with pytest.raises(pagos.PagoRechazado) as rechazo:
        pago_del_anticipo(contabilidad, elegido, "0.01", "SPEI 2")
    assert str(rechazo.value) == "El pago rebasa el saldo por pagar del anticipo del C-1: $0.00."
    assert [p.monto for p in pagos.de(elegido)] == [D("108000.00")]


@pytest.mark.parametrize(
    "pasos",
    [[(PAGA, "108000"), (CAMBIA_EL_IVA, "16")], [(PAGA, "108000")]],
    ids=["despues-del-cambio-a-16", "sin-cambio-de-iva"],
)
def test_el_anticipo_quitado_ya_pagado_queda_a_favor_por_lo_que_se_pago(
    obra, control, direccion, contabilidad, muros, pasos
):
    elegido = con_los_pasos(
        con_anticipo(obra, control, direccion, muros), control, direccion, contabilidad, pasos
    )
    # Otro contrato de la obra, el C-2, con su anticipo de 30 000 sin pagar.
    sin_pagar = del_caso_base(obra, control, direccion, muros, HERRERIA, 2)

    sin_anticipo_por_cambio(elegido, control, direccion, elegido.anticipos.get())

    # A favor $108,000.00, no $116,000.00: lo pagado no se vuelve a medir con el IVA de hoy.
    assert _anticipo(elegido) == (D("0.00"), D("108000.00"), D("-108000.00"))
    assert pagos.saldo_por_pagar(elegido) == D("-108000.00")
    # No queda por pagar; el C-2 sí (control).
    assert list(pagos.anticipos_por_pagar()) == [sin_pagar]


def test_el_anticipo_quitado_de_pagos_a_tasas_distintas_queda_a_favor_en_proporcion(
    obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    anticipo_por_cambio(elegido, control, direccion, 100000, 6)
    pago_del_anticipo(contabilidad, elegido, "108000")
    iva_por_cambio(elegido, control, direccion, "16")
    pago_del_anticipo(contabilidad, elegido, "116000", "SPEI 2")
    assert pagos.saldo_por_pagar(elegido) == D("0.00")

    sin_anticipo_por_cambio(
        elegido, control, direccion, elegido.anticipos.order_by("fecha").first()
    )

    # Los pagos cubren 200 000 sin IVA con $224,000.00: los 100 000 de más, a 1.12, son
    # $112,000.00 a favor.
    assert _anticipo(elegido) == (D("112000.00"), D("224000.00"), D("-112000.00"))


def test_sin_cambio_de_iva_el_anticipo_es_su_monto_con_iva_al_centavo(
    obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros, "100.01", iva="16")

    pago_del_anticipo(contabilidad, elegido, "50")

    # 100.01 × 1.16 = 116.0116: con IVA, 116.01. Redondear a centavos lo que cubre el pago
    # (50 / 1.16 = 43.10) daría (100.01 - 43.10) × 1.16 = 66.0156: 66.02.
    assert _anticipo(elegido) == (D("116.01"), D("50.00"), D("66.01"))
    assert pagos.saldo_por_pagar(elegido) == D("66.01")


def test_la_caratula_amortiza_desde_el_anticipo_sin_iva_aunque_cambie_el_iva(
    obra, control, direccion, residente, contabilidad, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = con_anticipo(obra, control, direccion, muros)
    _hoy(time_machine, 8)
    _al_25(archivos_en_memoria, obra, residente, muros)
    antes = _amortizacion_del_borrador(elegido)

    con_los_pasos(
        elegido, control, direccion, contabilidad, [(PAGA, "54000"), (CAMBIA_EL_IVA, "16")]
    )

    # 100 000 de anticipo / 1 000 000 del contrato × 100 000 de importe: sin IVA.
    assert antes == _amortizacion_del_borrador(elegido) == D("10000.00")


def _amortizacion_del_borrador(elegido) -> D:
    """La amortización que aplica la carátula del borrador de la siguiente estimación."""
    return estimaciones.borrador(elegido).caratula.actual.amortizacion.aplicada


def test_la_estimacion_enviada_antes_del_cambio_de_iva_conserva_su_liquido_y_su_saldo(
    obra, control, direccion, residente, contabilidad, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    elegido = con_anticipo(obra, control, direccion, muros)
    _hoy(time_machine, 8)
    _al_25(archivos_en_memoria, obra, residente, muros)
    _hoy(time_machine, 9)
    enviada = estimacion_autorizada(elegido, control, direccion)
    _pagar(contabilidad, elegido, "50000", estimacion=enviada)

    iva_por_cambio(elegido, control, direccion, "16")

    enviada.refresh_from_db()
    # 100 000 - 10 000 de amortización + 7 200 de IVA a 8 % - 5 000 de retención.
    assert (enviada.tasa_de_iva, enviada.liquido) == (D("8.00"), D("92200.00"))
    assert pagos.saldo_por_pagar(elegido, enviada) == D("42200.00")


# La migración de datos de la spec #846 (`0005_tasa_de_iva_de_los_pagos_del_anticipo`), como las
# demás de la casa: su `llenar` sobre la base de hoy, sin regresarla de migración. La base ya exige
# la tasa en un pago del anticipo: antes de llenar, el de la prueba lleva una que no es la de
# ningún contrato (`_OTRA_TASA`); el de una estimación, ninguna. Si `llenar` le pusiera tasa al de
# la estimación, o vacía al del anticipo, la base no lo dejaría.

_OTRA_TASA = D("1")


def _llenar():
    migracion = importlib.import_module(
        "subcontratos.migrations.0005_tasa_de_iva_de_los_pagos_del_anticipo"
    )
    migracion.llenar(apps, None)


def _pago_de_antes(elegido, quien, monto, estimacion=None):
    """Un pago guardado sin pasar por `pagos`, a la espera de la migración."""
    PagoDelContrato.objects.create(
        contrato=elegido,
        estimacion=estimacion,
        fecha=HOY,
        monto=D(monto),
        tasa_de_iva=None if estimacion else _OTRA_TASA,
        referencia=f"SPEI {monto}",
        registrado_por=quien,
    )


def test_la_migracion_llena_la_tasa_de_los_pagos_del_anticipo_con_el_iva_del_contrato(
    obra, control, direccion, contabilidad, muros, del_block, estimacion
):
    # Dos contratos con IVA distinto, el primero y el último de la base: cada pago toma el IVA
    # del suyo.
    a_8 = del_c2(obra, control, direccion, muros, iva=D("8"))
    _pago_de_antes(del_block, contabilidad, "10000")
    _pago_de_antes(del_block, contabilidad, "5000", estimacion)
    _pago_de_antes(del_block, contabilidad, "2000")
    _pago_de_antes(a_8, contabilidad, "3000")

    _llenar()

    assert [(p.concepto, p.monto, p.tasa_de_iva) for p in pagos.de(del_block)] == [
        ("Anticipo", D("10000.00"), D("16.00")),
        ("Estimación 1", D("5000.00"), None),
        ("Anticipo", D("2000.00"), D("16.00")),
    ]
    assert [(p.concepto, p.monto, p.tasa_de_iva) for p in pagos.de(a_8)] == [
        ("Anticipo", D("3000.00"), D("8.00")),
    ]


def test_la_migracion_le_pone_cero_al_pago_del_anticipo_de_un_contrato_sin_iva(
    obra, control, direccion, contabilidad, muros
):
    sin_iva = con_anticipo(obra, control, direccion, muros, iva="0")
    _pago_de_antes(sin_iva, contabilidad, "100")

    _llenar()

    assert [p.tasa_de_iva for p in pagos.de(sin_iva)] == [D("0.00")]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_los_pagos_de_las_estimaciones_no_pasan_a_transferencias_a_proveedor(
    contabilidad, del_block, estimacion
):
    """La migración que pasa los pagos de los pedidos a transferencias (spec #172, ticket #173)
    no toca los de los contratos: el de $1,500.00 a la estimación 1 sigue ahí con su mismo saldo,
    y la única transferencia a proveedor es la del pago de $2,300.00 a un pedido de la misma
    empresa, el control de que la migración sí corrió sobre los pagos de antes. Regresa la base a
    antes de las transferencias, guarda ese pago con el modelo de entonces y la migra otra vez
    (`tests.migraciones.como_antes`)."""
    _pagar(contabilidad, del_block, "1500", estimacion=estimacion)
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("6120.00")
    pedido = Pedido.objects.create(
        obra=del_block.obra,
        proveedor=proveedores.dar_de_alta(contabilidad, "Materiales del Bajío"),
        empresa=del_block.empresa,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=contabilidad,
    )

    with como_antes(
        ("compras", "0039_vigencia_de_la_cotizacion_en_el_renglon_de_pedido")
    ) as entonces:
        entonces.get_model("compras", "Pago").objects.create(
            pedido_id=pedido.pk,
            fecha=HOY,
            monto=D("2300"),
            referencia="TR-1",
            registrado_por_id=contabilidad.pk,
        )

    assert [(p.concepto, p.monto) for p in pagos.de(del_block)] == [("Estimación 1", D("1500.00"))]
    assert pagos.saldo_por_pagar(del_block, estimacion) == D("6120.00")
    assert [
        (t.referencia, t.monto, [(r.pedido, r.monto) for r in t.renglones.all()])
        for t in Transferencia.objects.all()
    ] == [("TR-1", D("2300.00"), [(pedido, D("2300.00"))])]
