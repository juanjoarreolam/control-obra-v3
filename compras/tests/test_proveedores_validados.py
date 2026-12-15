"""La validación del proveedor y la regla de qué comprobante puede llegar a la app (spec #110,
ticket #113; ADR 0033): `compras.proveedores.validar`, `pares_permitidos`, `permite` y
`por_validar`.

Empresas: «Constructora Alfa» (RFC CAL100101AB1) e «Inmobiliaria Beta» (RFC IBE100202CD2). Obras:
«Torre Norte» y «Casa Pino». Proveedores: «Cementos del Valle» (CVA010101AB1), «Aceros del Norte»
(ANO020202CD2) y «Papelería Centro» (PCE030303EF3, o sin RFC). Ana y Beto son administradores. Los
pedidos se arman directo en la base con el estado y la fecha de emisión de cada caso, salvo los de
`test_por_autorizar_rechazado_y_cancelado_con_los_servicios`, que salen de `compras.pedidos`.
"""

import datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone

from compras import empresas, pedidos, proveedores
from compras.models import Empresa, EstadoDePedido, Pedido, Proveedor
from compras.tests.utiles import arboleda, pedido_de_cemento
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests.a_la_hora import a_las
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db

ALFA, BETA = "CAL100101AB1", "IBE100202CD2"
CEMENTOS, ACEROS, PAPELERIA = "CVA010101AB1", "ANO020202CD2", "PCE030303EF3"

EMITIDO, CERRADO, CANCELADO = (
    EstadoDePedido.EMITIDO,
    EstadoDePedido.CERRADO,
    EstadoDePedido.CANCELADO,
)
POR_AUTORIZAR, RECHAZADO = EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.RECHAZADO


def _en_la_app(dia: datetime.date, hora: int, minuto: int = 0) -> datetime.datetime:
    return datetime.datetime.combine(
        dia, datetime.time(hora, minuto), tzinfo=ZoneInfo(settings.TIME_ZONE)
    )


EL_1_DE_DIC = _en_la_app(datetime.date(2026, 12, 1), 10)
EL_2_DE_DIC = _en_la_app(datetime.date(2026, 12, 2), 10)
AL_DESPLEGAR = _en_la_app(datetime.date(2026, 12, 15), 12)


@pytest.fixture
def ana():
    return crear_administrador("ana")


@pytest.fixture
def beto():
    return crear_administrador("beto")


@pytest.fixture
def compras():
    return crear_usuario("compras")


@pytest.fixture
def alfa(ana):
    return empresas.dar_de_alta(ana, "Constructora Alfa", clave="ALFA", rfc=ALFA)


@pytest.fixture
def beta(ana):
    return empresas.dar_de_alta(ana, "Inmobiliaria Beta", clave="BETA", rfc=BETA)


@pytest.fixture
def torre():
    return crear_obra("Torre Norte")


@pytest.fixture
def pino():
    return crear_obra("Casa Pino")


@pytest.fixture
def cementos(compras):
    return proveedores.dar_de_alta(compras, "Cementos del Valle", rfc=CEMENTOS)


@pytest.fixture
def aceros(compras):
    return proveedores.dar_de_alta(
        compras, "Aceros del Norte", correo="ventas@aceros-norte.example", rfc=ACEROS
    )


def _validado(proveedor, quien=None, cuando=AL_DESPLEGAR):
    """Validado directo en la base: con `quien` vacío, como lo deja la migración del despliegue."""
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=cuando, validado_por=quien)
    proveedor.refresh_from_db()
    return proveedor


def _pedido(empresa, proveedor, obra, estado=EMITIDO, emitido_en=EL_1_DE_DIC):
    """Un pedido armado a mano, con ese estado y esa fecha de emisión (None: nunca se emitió)."""
    return Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        estado=estado,
        emitido_en=emitido_en,
        creado_por=proveedor.dado_de_alta_por,
    )


def _renglones_de_validacion() -> list[tuple[str, str]]:
    return [
        (c.quien.username, c.descripcion)
        for c in Cambio.objects.filter(descripcion__startswith="Validó").order_by("pk")
    ]


# La validación del proveedor.


def test_un_proveedor_dado_de_alta_hoy_esta_sin_validar(cementos):
    cementos.refresh_from_db()
    assert (cementos.validado_en, cementos.validado_por, cementos.validado) == (None, None, False)


def test_un_proveedor_sin_rfc_tambien_existe_sin_validar(compras):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro")

    papeleria.refresh_from_db()
    assert (papeleria.rfc, papeleria.validado_en, papeleria.validado) == ("", None, False)


def test_basta_la_fecha_para_estar_validado_con_o_sin_quien(ana, cementos, aceros, compras):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=PAPELERIA)

    _validado(cementos)  # como la de la migración: sin quien
    _validado(aceros, quien=ana)

    assert (cementos.validado_por, cementos.validado) == (None, True)
    assert (aceros.validado_por, aceros.validado) == (ana, True)
    assert papeleria.validado is False


def test_no_queda_migracion_pendiente_del_esquema():
    call_command("makemigrations", "compras", "--check", "--dry-run", verbosity=0)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_los_proveedores_que_ya_existian_quedan_sin_validar_con_sus_datos():
    compras = crear_usuario("compras")
    with como_antes(("compras", "0036_sku_del_proveedor")) as entonces:
        entonces.get_model("compras", "Proveedor").objects.create(
            nombre="Aceros del Norte",
            rfc=ACEROS,
            correo="ventas@aceros-norte.example",
            dado_de_alta_por_id=compras.pk,
        )

    aceros = Proveedor.objects.get()
    assert (aceros.nombre, aceros.rfc, aceros.correo, aceros.dado_de_alta_por) == (
        "Aceros del Norte",
        ACEROS,
        "ventas@aceros-norte.example",
        compras,
    )
    assert (aceros.validado_en, aceros.validado_por) == (None, None)


# Validar.


def test_ana_valida_a_cementos_con_quien_y_cuando_y_queda_en_el_historial(
    time_machine, ana, cementos, aceros
):
    a_las(time_machine, datetime.date(2026, 12, 16), 9, 30)
    antes = Cambio.objects.count()

    proveedores.validar(ana, cementos)

    cementos.refresh_from_db()
    assert (cementos.validado_en, cementos.validado_por) == (
        _en_la_app(datetime.date(2026, 12, 16), 9, 30),
        ana,
    )
    assert [(c.quien, c.descripcion) for c in Cambio.objects.order_by("pk")[antes:]] == [
        (ana, "Validó al proveedor «Cementos del Valle» (RFC CVA010101AB1).")
    ]
    # Control de que es de uno solo: a Aceros del Norte nadie lo validó.
    aceros.refresh_from_db()
    assert (aceros.validado_en, aceros.validado_por) == (None, None)
    assert not Cambio.objects.filter(descripcion__contains="Aceros del Norte").exists()


def test_se_valida_sin_pedidos_pero_sin_pedido_no_entra_a_la_regla(ana, compras, alfa):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=PAPELERIA)

    proveedores.validar(ana, papeleria)

    papeleria.refresh_from_db()
    assert papeleria.validado
    assert proveedores.permite(ALFA, PAPELERIA) is False
    assert proveedores.pares_permitidos() == []


def test_el_rfc_capturado_con_espacios_queda_limpio_en_el_historial(ana, compras):
    cementos = proveedores.dar_de_alta(compras, "Cementos del Valle", rfc=" cva 010101 ab1 ")

    proveedores.validar(ana, cementos)

    cementos.refresh_from_db()
    assert cementos.rfc == CEMENTOS
    assert _renglones_de_validacion() == [
        ("ana", "Validó al proveedor «Cementos del Valle» (RFC CVA010101AB1).")
    ]


SIN_RFC = (
    "Para validar al proveedor «Papelería Centro» primero captura su RFC: sin RFC no hay con qué "
    "reconocer sus comprobantes."
)


@pytest.mark.parametrize("rfc", ["", "   "])
def test_sin_rfc_no_se_valida_y_no_cambia_nada(ana, compras, rfc):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=rfc)
    antes = Cambio.objects.count()

    with pytest.raises(proveedores.ProveedorRechazado) as rechazo:
        proveedores.validar(ana, papeleria)

    assert (str(rechazo.value), rechazo.value.campo) == (SIN_RFC, "rfc")
    papeleria.refresh_from_db()
    assert (papeleria.rfc, papeleria.validado_en, papeleria.validado_por) == ("", None, None)
    assert Cambio.objects.count() == antes
    # Control: con su RFC capturado, sí se valida.
    proveedores.cambiar(compras, papeleria, papeleria.nombre, rfc=PAPELERIA)
    proveedores.validar(ana, papeleria)
    papeleria.refresh_from_db()
    assert (papeleria.validado, papeleria.validado_por) == (True, ana)


def test_validar_a_uno_ya_validado_no_cambia_nada(time_machine, ana, beto, cementos, aceros):
    a_las(time_machine, datetime.date(2026, 12, 16), 9, 30)
    proveedores.validar(ana, cementos)
    a_las(time_machine, datetime.date(2026, 12, 17), 10)

    proveedores.validar(beto, cementos)
    proveedores.validar(beto, aceros)  # control: a uno sin validar, sí

    cementos.refresh_from_db()
    assert (cementos.validado_en, cementos.validado_por) == (
        _en_la_app(datetime.date(2026, 12, 16), 9, 30),
        ana,
    )
    aceros.refresh_from_db()
    assert (aceros.validado_en, aceros.validado_por) == (
        _en_la_app(datetime.date(2026, 12, 17), 10),
        beto,
    )
    assert _renglones_de_validacion() == [
        ("ana", "Validó al proveedor «Cementos del Valle» (RFC CVA010101AB1)."),
        ("beto", "Validó al proveedor «Aceros del Norte» (RFC ANO020202CD2)."),
    ]


def test_validar_al_que_valido_la_migracion_no_cambia_nada(time_machine, ana, cementos):
    _validado(cementos)
    a_las(time_machine, datetime.date(2026, 12, 17), 10)

    proveedores.validar(ana, cementos)

    cementos.refresh_from_db()
    assert (cementos.validado_en, cementos.validado_por) == (AL_DESPLEGAR, None)
    assert _renglones_de_validacion() == []


# La regla: cuenta la fecha de emisión.


@pytest.fixture
def aceros_con_par(alfa, aceros, torre):
    """El control de los casos: Aceros del Norte validado, con un pedido emitido de Alfa en Torre
    Norte."""
    _validado(aceros)
    _pedido(alfa, aceros, torre)
    return aceros


def test_por_autorizar_rechazado_y_cancelado_con_los_servicios(alfa, aceros_con_par):
    g = arboleda(sufijo="-de-arboleda")
    g.obra.umbral_de_autorizacion = D("500")  # 3 bultos de cemento (678.60) lo rebasan
    g.obra.save()
    cementos = _validado(proveedores.dar_de_alta(g.compras, "Cementos del Valle", rfc=CEMENTOS))
    control = (ALFA, ACEROS)

    por_autorizar = pedido_de_cemento(g, alfa, "3", cementos)
    assert por_autorizar.estado == POR_AUTORIZAR
    assert proveedores.permite(ALFA, CEMENTOS) is False
    assert proveedores.pares_permitidos() == [control]

    rechazado = pedido_de_cemento(g, alfa, "3", cementos)
    pedidos.rechazar(g.direccion, rechazado, "Muy caro")
    cancelado_por_autorizar = pedido_de_cemento(g, alfa, "3", cementos)
    pedidos.cancelar(g.compras, cancelado_por_autorizar, "Ya no se ocupa")
    for pedido in (rechazado, cancelado_por_autorizar):
        pedido.refresh_from_db()
    assert (rechazado.estado, rechazado.emitido_en) == (RECHAZADO, None)
    assert (cancelado_por_autorizar.estado, cancelado_por_autorizar.emitido_en) == (
        CANCELADO,
        None,
    )
    assert proveedores.permite(ALFA, CEMENTOS) is False
    assert proveedores.pares_permitidos() == [control]

    pedidos.autorizar(g.direccion, por_autorizar)  # y se emite
    assert proveedores.permite(ALFA, CEMENTOS) is True
    assert proveedores.pares_permitidos() == [control, (ALFA, CEMENTOS)]

    pedidos.cancelar(g.compras, por_autorizar, "Se canceló ya emitido, sin recepciones")
    por_autorizar.refresh_from_db()
    assert por_autorizar.estado == CANCELADO and por_autorizar.emitido_en is not None
    assert proveedores.permite(ALFA, CEMENTOS) is True
    assert proveedores.pares_permitidos() == [control, (ALFA, CEMENTOS)]


@pytest.mark.parametrize(
    ("estado", "emitido_en", "permite"),
    [
        (POR_AUTORIZAR, None, False),
        (EMITIDO, EL_1_DE_DIC, True),
        (CERRADO, EL_1_DE_DIC, True),
        (CANCELADO, EL_1_DE_DIC, True),  # cancelado después de emitirse, sin recepciones
        (RECHAZADO, None, False),
        (CANCELADO, None, False),  # cancelado estando por autorizar: cuenta la fecha
        (EMITIDO, None, False),  # armado a mano sin fecha: cuenta la fecha, no el estado
    ],
)
def test_cuenta_el_pedido_con_fecha_de_emision(
    alfa, cementos, torre, aceros_con_par, estado, emitido_en, permite
):
    _validado(cementos)
    _pedido(alfa, cementos, torre, estado, emitido_en)

    assert proveedores.permite(ALFA, CEMENTOS) is permite
    con_cementos = [(ALFA, CEMENTOS)] if permite else []
    assert proveedores.pares_permitidos() == sorted([(ALFA, ACEROS), *con_cementos])


def test_cruce_de_estados_y_empresas_con_el_mismo_proveedor(
    alfa, beta, cementos, torre, aceros_con_par
):
    _validado(cementos)
    _pedido(alfa, cementos, torre, RECHAZADO, None)
    _pedido(beta, cementos, torre, CANCELADO, EL_2_DE_DIC)

    assert proveedores.permite(BETA, CEMENTOS) is True
    assert proveedores.permite(ALFA, CEMENTOS) is False
    assert proveedores.pares_permitidos() == [(ALFA, ACEROS), (BETA, CEMENTOS)]


# La regla es por empresa y por proveedor.


def test_es_por_empresa_y_cambia_al_instante_con_el_primer_pedido(alfa, beta, cementos, torre):
    _validado(cementos)
    _pedido(alfa, cementos, torre)

    assert proveedores.permite(ALFA, CEMENTOS) is True
    assert proveedores.permite(BETA, CEMENTOS) is False

    _pedido(beta, cementos, torre)  # el primer pedido de Beta

    assert proveedores.permite(BETA, CEMENTOS) is True
    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS), (BETA, CEMENTOS)]


def test_un_par_aparece_una_sola_vez(alfa, cementos, torre, pino):
    _validado(cementos)
    _pedido(alfa, cementos, torre)
    _pedido(alfa, cementos, pino)
    _pedido(alfa, cementos, torre, CERRADO)

    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS)]


def test_dos_empresas_y_dos_proveedores_cruzados(alfa, beta, cementos, aceros, torre):
    _validado(cementos)
    _validado(aceros)
    _pedido(alfa, cementos, torre)
    _pedido(beta, aceros, torre)

    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS), (BETA, ACEROS)]
    assert proveedores.permite(ALFA, ACEROS) is False
    assert proveedores.permite(BETA, CEMENTOS) is False


def test_el_pedido_de_otro_proveedor_no_habilita_y_el_par_va_en_su_orden(
    alfa, cementos, aceros_con_par
):
    _validado(cementos)

    assert proveedores.permite(ALFA, CEMENTOS) is False
    assert proveedores.permite(ALFA, ACEROS) is True  # control
    assert proveedores.permite(ACEROS, ALFA) is False  # el proveedor primero


# La regla pide la validación, el pedido y el RFC.


def test_sin_validacion_o_sin_pedido_no_hay_par(alfa, compras, cementos, torre, aceros_con_par):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=PAPELERIA)
    _pedido(alfa, papeleria, torre)  # sin validar
    _validado(cementos)  # sin pedidos de ninguna empresa

    assert proveedores.permite(ALFA, PAPELERIA) is False
    assert proveedores.permite(ALFA, CEMENTOS) is False
    assert proveedores.pares_permitidos() == [(ALFA, ACEROS)]


def test_basta_la_validacion_sin_quien(alfa, cementos, torre):
    _validado(cementos)  # la de la migración
    _pedido(alfa, cementos, torre)

    assert proveedores.permite(ALFA, CEMENTOS) is True


def test_un_validado_con_el_rfc_vacio_no_da_par(alfa, cementos, torre, aceros_con_par):
    _validado(cementos)
    _pedido(alfa, cementos, torre)
    Proveedor.objects.filter(pk=cementos.pk).update(rfc="")  # forzado: no se debe dar

    assert proveedores.permite(ALFA, "") is False
    assert proveedores.pares_permitidos() == [(ALFA, ACEROS)]


def test_una_empresa_no_se_queda_sin_rfc_ni_forzada_en_la_base(alfa, cementos, torre):
    """`permite` no deja pasar un RFC de empresa vacío y `pares_permitidos` no lo filtra: dicen lo
    mismo porque la base no guarda una empresa sin RFC (`empresa_con_rfc`)."""
    _validado(cementos)
    _pedido(alfa, cementos, torre)

    with pytest.raises(IntegrityError, match="empresa_con_rfc"), transaction.atomic():
        Empresa.objects.filter(pk=alfa.pk).update(rfc="")

    assert proveedores.permite("", CEMENTOS) is False
    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS)]  # control: el par sigue


def test_sin_su_fecha_de_validacion_el_par_desaparece(alfa, cementos, torre, aceros_con_par):
    _validado(cementos)
    _pedido(alfa, cementos, torre)
    assert proveedores.pares_permitidos() == [(ALFA, ACEROS), (ALFA, CEMENTOS)]

    Proveedor.objects.filter(pk=cementos.pk).update(validado_en=None)

    assert proveedores.permite(ALFA, CEMENTOS) is False
    assert proveedores.pares_permitidos() == [(ALFA, ACEROS)]


def test_al_validarlo_la_regla_responde_al_instante(ana, alfa, compras, torre):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=PAPELERIA)
    _pedido(alfa, papeleria, torre)
    assert proveedores.permite(ALFA, PAPELERIA) is False

    proveedores.validar(ana, papeleria)

    assert proveedores.permite(ALFA, PAPELERIA) is True


# Los RFC normalizados.


def test_compara_los_rfc_normalizados_y_no_acepta_casi_iguales(alfa, compras, torre):
    cementos = proveedores.dar_de_alta(compras, "Cementos del Valle", rfc=" cva 010101 ab1 ")
    _validado(cementos)
    _pedido(alfa, cementos, torre)

    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS)]
    assert proveedores.permite("cal 100101 ab1", " cva010101ab1 ") is True
    assert proveedores.permite("CAL100101AB1", "CVA010101AB2") is False
    assert proveedores.permite("CAL100101AB2", "CVA010101AB1") is False
    assert proveedores.permite("", "") is False
    assert proveedores.permite("CAL100101AB1", "") is False


# Los proveedores por validar.


def test_por_validar_los_que_tienen_rfc_y_algun_pedido_emitido_sin_validar(
    ana, compras, alfa, beta, torre
):
    def proveedor(nombre, rfc="", *pedidos_):
        nuevo = proveedores.dar_de_alta(compras, nombre, rfc=rfc)
        for empresa, estado, emitido_en in pedidos_:
            _pedido(empresa, nuevo, torre, estado, emitido_en)
        return nuevo

    proveedor("Cementos del Valle", "CDV190315AB1", (alfa, EMITIDO, EL_1_DE_DIC))
    proveedor("Aceros del Norte", "ANO200610CD2", (beta, CANCELADO, EL_2_DE_DIC))
    proveedor("Ferretería Sol", "FSO170808GH4", (alfa, POR_AUTORIZAR, None))
    proveedor("Pinturas Sur", "PSU180505JK5", (alfa, RECHAZADO, None))
    proveedor("Papelería Centro", "", (alfa, EMITIDO, EL_1_DE_DIC))
    _validado(proveedor("Maderas Roble", "MRO160404LM6", (alfa, EMITIDO, EL_1_DE_DIC)), ana)
    proveedor("Ladrillera Sur", "LSU150202NP7", (alfa, CANCELADO, None))

    assert [p.nombre for p in proveedores.por_validar()] == [
        "Aceros del Norte",
        "Cementos del Valle",
    ]


def test_el_validado_por_la_migracion_no_esta_por_validar(alfa, cementos, aceros, torre):
    _pedido(alfa, cementos, torre)
    _pedido(alfa, aceros, torre)
    _validado(cementos)

    assert list(proveedores.por_validar()) == [aceros]


def test_por_validar_sale_una_vez_y_deja_de_estar_al_validarlo(
    ana, alfa, beta, cementos, aceros, torre, pino
):
    _pedido(alfa, cementos, torre)
    _pedido(alfa, cementos, pino)
    _pedido(beta, cementos, torre)
    _pedido(beta, aceros, torre, CANCELADO, EL_2_DE_DIC)

    assert list(proveedores.por_validar()) == [aceros, cementos]

    proveedores.validar(ana, cementos)

    assert list(proveedores.por_validar()) == [aceros]


# Las dos formas de preguntar.


def test_permite_y_pares_permitidos_dicen_lo_mismo(alfa, beta, cementos, aceros, compras, torre):
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=PAPELERIA)
    _validado(cementos)
    _validado(aceros)
    _pedido(alfa, cementos, torre)
    _pedido(beta, aceros, torre)
    _pedido(alfa, papeleria, torre)

    permitidos = [
        (empresa, proveedor)
        for empresa in (ALFA, BETA)
        for proveedor in (CEMENTOS, ACEROS, PAPELERIA)
        if proveedores.permite(empresa, proveedor)
    ]

    assert permitidos == [(ALFA, CEMENTOS), (BETA, ACEROS)]
    assert proveedores.pares_permitidos() == sorted(permitidos)


def test_lee_lo_que_hay_al_preguntar(alfa, cementos, torre):
    _validado(cementos)
    assert proveedores.pares_permitidos() == []

    _pedido(alfa, cementos, torre, emitido_en=timezone.now())

    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS)]
