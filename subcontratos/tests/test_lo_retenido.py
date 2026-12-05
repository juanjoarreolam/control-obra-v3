"""Lo retenido por obra (spec #3, ticket #14): por contrato con contratista y por retención, lo
retenido, lo devuelto y lo por devolver, con el total por contratista y el de la obra; cuentan lo
de la fecha de alta y las estimaciones autorizadas, no las por autorizar ni el borrador. Por la
consulta (`retenido.de_la_obra`) y por su pantalla, que exige ver costos.

Datos del ticket: el contratista A (Block y Acabados del Norte) con el C-1, un subcontrato con IVA
de 16 %: «Fondo de garantía» de 5 % con $3,000.00 a la fecha de alta y «Vicios ocultos» de 2 %;
su Estimación 1, autorizada, retiene $617.28 de Fondo y $246.91 de Vicios, y su Estimación 2,
autorizada, solo devuelve $1,000.00 de Fondo. El contratista B (Herrería Hermanos Soto) con el
C-2, un destajo sin IVA con «Fondo de garantía» de 5 %: su Estimación 1, autorizada, retiene
$400.00; la 2, por autorizar, $300.00; o, en su lugar, el borrador lleva $500.00."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from subcontratos import caratula, estimaciones, retenido
from subcontratos.contratos import RetencionDelAlta
from subcontratos.models import DevolucionDeRetencion, EstadoDeEstimacion
from subcontratos.tests.utiles import (
    BLOCK,
    HERRERIA,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    en_lotes,
    estimacion_autorizada,
    solo_con,
)
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

FONDO, VICIOS = "Fondo de garantía", "Vicios ocultos"


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _dia(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


@pytest.fixture
def capturar(obra, residente, muros, archivos_en_memoria):
    """La `posicion` del `edificio` al `paso`, con foto."""

    def a(posicion: str, edificio: int, paso: int):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros[posicion], edificio),
            paso,
            maistro=el_maistro(obra),
        )

    return a


@pytest.fixture
def con_autorizadas(obra, control, direccion, muros, capturar, time_machine):
    """El C-1 y el C-2 de los datos, con sus estimaciones autorizadas: el C-1 con las dos y el C-2
    con la 1. El C-2 trae «Muro PB» a $8,000.00, «Muro N1» a $6,000.00 y «Muro N2» a $10,000.00
    en el Edificio 2; su Estimación 1 es la de «Muro PB»."""
    _hoy(time_machine, 6)
    retenciones = [RetencionDelAlta(FONDO, D("5"), D("3000")), RetencionDelAlta(VICIOS, D("2"))]
    c1 = contrato(obra, control, BLOCK, retenciones=retenciones)
    autorizado(con_alcance(c1, muros["Muro PB"], D("12345.67"), 1), control, direccion)
    c2 = contrato(
        obra,
        control,
        HERRERIA,
        tipo="destajo",
        iva=D("0"),
        retenciones=[RetencionDelAlta(FONDO, D("5"))],
    )
    for posicion, precio in (("Muro PB", "8000"), ("Muro N1", "6000"), ("Muro N2", "10000")):
        con_alcance(c2, muros[posicion], D(precio), 2)
    autorizado(c2, control, direccion)
    capturar("Muro PB", 1, 100)
    capturar("Muro PB", 2, 100)
    estimacion_autorizada(c1, control, direccion)
    estimaciones.cambiar_periodo(c2, inicio=_dia(6), fin=_dia(6))
    estimacion_autorizada(c2, control, direccion)

    _hoy(time_machine, 8)
    estimaciones.agregar_devolucion(c1, c1.retenciones.get(nombre=FONDO), monto=D("1000"))
    estimacion_autorizada(c1, control, direccion)
    return c1, c2


@pytest.fixture
def los_datos(con_autorizadas, control, capturar):
    """Los datos del ticket: además, la Estimación 2 del C-2, por autorizar, retiene $300.00 de
    «Muro N1»."""
    _, c2 = con_autorizadas
    capturar("Muro N1", 2, 100)
    estimaciones.cambiar_periodo(c2, inicio=_dia(7), fin=_dia(8))
    estimaciones.enviar(control, c2)
    return con_autorizadas


def _filas(lo_retenido) -> list[tuple[str, str, str, D, D, D]]:
    return [
        (
            del_contratista.contratista.nombre,
            del_contrato.contrato.folio,
            renglon.saldo.retencion.nombre,
            renglon.saldo.retenido,
            renglon.saldo.devuelto,
            renglon.por_devolver,
        )
        for del_contratista in lo_retenido.contratistas
        for del_contrato in del_contratista.contratos
        for renglon in del_contrato.renglones
    ]


def _totales(lo_retenido) -> dict[str, D]:
    return {
        del_contratista.contratista.nombre: del_contratista.total.por_devolver
        for del_contratista in lo_retenido.contratistas
    }


# La consulta.


def test_cada_fila_da_lo_retenido_lo_devuelto_y_lo_por_devolver(obra, los_datos):
    assert _filas(retenido.de_la_obra(obra)) == [
        (BLOCK, "C-1", FONDO, D("3617.28"), D("1000.00"), D("2617.28")),
        (BLOCK, "C-1", VICIOS, D("246.91"), D("0.00"), D("246.91")),
        (HERRERIA, "C-2", FONDO, D("400.00"), D("0.00"), D("400.00")),
    ]


def test_da_el_total_por_contratista_y_el_de_la_obra(obra, los_datos):
    lo_retenido = retenido.de_la_obra(obra)

    assert _totales(lo_retenido) == {BLOCK: D("2864.19"), HERRERIA: D("400.00")}
    (de_a, _) = lo_retenido.contratistas
    assert (de_a.total.retenido, de_a.total.devuelto) == (D("3864.19"), D("1000.00"))
    total = lo_retenido.total
    assert (total.retenido, total.devuelto, total.por_devolver) == (
        D("4264.19"),
        D("1000.00"),
        D("3264.19"),
    )


def test_lo_por_autorizar_no_suma(obra, los_datos):
    _, c2 = los_datos
    por_autorizar = c2.estimaciones.get(estado=EstadoDeEstimacion.POR_AUTORIZAR)
    # Control: la por autorizar sí retiene sus $300.00.
    assert estimaciones.de(por_autorizar).caratula.actual.retenido == D("300.00")

    (fondo_de_b,) = [f for f in _filas(retenido.de_la_obra(obra)) if f[0] == HERRERIA]

    assert fondo_de_b[3:] == (D("400.00"), D("0.00"), D("400.00"))


def test_el_borrador_no_suma(obra, con_autorizadas, capturar):
    _, c2 = con_autorizadas
    fondo = c2.retenciones.get(nombre=FONDO)
    capturar("Muro N2", 2, 100)
    estimaciones.sobrescribir_retencion(c2, fondo, monto=D("500"), motivo="Lo pactado")
    estimaciones.agregar_devolucion(c2, fondo, monto=D("100"))
    # Control: el borrador sí retiene sus $500.00 y devuelve $100.00.
    borrador = estimaciones.borrador(c2).caratula.actual
    assert (borrador.retenido, borrador.devuelto) == (D("500.00"), D("100.00"))

    lo_retenido = retenido.de_la_obra(obra)

    assert _filas(lo_retenido)[-1] == (HERRERIA, "C-2", FONDO, D("400.00"), D("0.00"), D("400.00"))
    assert lo_retenido.total.por_devolver == D("3264.19")


@pytest.fixture
def c1_de_otra_obra(otra_obra, direccion):
    """El C-1 de otra obra, de Block y Acabados del Norte, autorizado: «Fondo de garantía» de 5 %
    con $999.00 retenidos a la fecha de alta."""
    de_valle, control, muros = otra_obra
    ajeno = contrato(
        de_valle, control, BLOCK, retenciones=[RetencionDelAlta(FONDO, D("5"), D("999"))]
    )
    con_alcance(ajeno, muros["Muro PB"], D("1000"), 1)
    return autorizado(ajeno, control, direccion)


def test_no_entran_contratos_de_otra_obra(obra, los_datos, c1_de_otra_obra):
    filas = _filas(retenido.de_la_obra(obra))

    assert [f[1:3] for f in filas] == [("C-1", FONDO), ("C-1", VICIOS), ("C-2", FONDO)]
    assert D("999.00") not in [f[3] for f in filas]
    # Control: en su obra sí está.
    assert _filas(retenido.de_la_obra(c1_de_otra_obra.obra)) == [
        (BLOCK, "C-1", FONDO, D("999.00"), D("0.00"), D("999.00"))
    ]


def test_lo_de_cada_contrato_es_lo_que_da_la_caratula_de_su_ultima_autorizada(obra, los_datos):
    c1, _ = los_datos
    ultima = c1.estimaciones.filter(estado=EstadoDeEstimacion.AUTORIZADA).order_by("numero").last()
    de_la_caratula = caratula.de(ultima).por_retencion

    (del_c1,) = retenido.de_la_obra(obra).contratistas[0].contratos

    assert del_c1.saldos == de_la_caratula


def test_un_contrato_sin_autorizar_no_entra(obra, control, los_datos):
    contrato(obra, control, BLOCK, retenciones=[RetencionDelAlta(FONDO, D("5"), D("777"))])

    filas = _filas(retenido.de_la_obra(obra))

    assert [f[1] for f in filas] == ["C-1", "C-1", "C-2"]  # el C-3, en borrador, no


def test_un_contrato_autorizado_sin_retenciones_no_entra_ni_su_contratista(
    obra, control, direccion, muros, los_datos
):
    sin_retenciones = contrato(obra, control, "Pintores del Centro", retenciones=[])
    autorizado(con_alcance(sin_retenciones, muros["Muro N3"], D("1000"), 3), control, direccion)

    lo_retenido = retenido.de_la_obra(obra)

    assert [c.contratista.nombre for c in lo_retenido.contratistas] == [BLOCK, HERRERIA]
    assert [f[1] for f in _filas(lo_retenido)] == ["C-1", "C-1", "C-2"]


def test_los_contratistas_van_por_nombre_y_sus_contratos_por_numero(
    obra, control, direccion, muros, los_datos
):
    # El C-3 es de un contratista que va antes por nombre; el C-4, otro del primero.
    c3 = contrato(
        obra, control, "Acabados Ruiz", retenciones=[RetencionDelAlta(FONDO, D("5"), D("777"))]
    )
    autorizado(con_alcance(c3, muros["Muro N3"], D("1000"), 1), control, direccion)
    c4 = contrato(obra, control, BLOCK, retenciones=[RetencionDelAlta(VICIOS, D("2"), D("55"))])
    autorizado(con_alcance(c4, muros["Muro N3"], D("1000"), 3), control, direccion)

    filas = _filas(retenido.de_la_obra(obra))

    assert [f[:3] for f in filas] == [
        ("Acabados Ruiz", "C-3", FONDO),
        (BLOCK, "C-1", FONDO),
        (BLOCK, "C-1", VICIOS),
        (BLOCK, "C-4", VICIOS),
        (HERRERIA, "C-2", FONDO),
    ]


PINTORES = "Pintores del Centro"


@pytest.fixture
def devuelto_de_mas(obra, control, direccion, muros, capturar, los_datos):
    """Además de los datos, el C-3 de Pintores del Centro, autorizado, con «Fondo de garantía» de
    0 % y nada retenido a la fecha de alta, y su Estimación 1, autorizada, con una devolución de
    $2,000.00 de Fondo: retenido $0.00 y devuelto $2,000.00. Así deja la migración `0012` a un
    contrato que liberó retención y al que no se le capturó lo retenido a la fecha de alta; la app
    no deja devolver más de lo retenido, por eso la devolución se pone directo en la base."""
    c3 = contrato(obra, control, PINTORES, retenciones=[RetencionDelAlta(FONDO, D("0"))])
    autorizado(con_alcance(c3, muros["Muro N3"], D("1000"), 3), control, direccion)
    capturar("Muro N3", 3, 100)
    autorizada = estimacion_autorizada(c3, control, direccion)
    DevolucionDeRetencion.objects.create(
        estimacion=autorizada, retencion=c3.retenciones.get(), monto=D("2000")
    )
    return c3


def test_lo_devuelto_de_mas_no_queda_por_devolver_en_negativo_ni_resta_de_los_totales(
    obra, devuelto_de_mas
):
    lo_retenido = retenido.de_la_obra(obra)

    assert _filas(lo_retenido)[-1] == (PINTORES, "C-3", FONDO, D("0.00"), D("2000.00"), D("0"))
    assert _totales(lo_retenido) == {BLOCK: D("2864.19"), HERRERIA: D("400.00"), PINTORES: D("0")}
    total = lo_retenido.total
    assert (total.retenido, total.devuelto, total.por_devolver) == (
        D("4264.19"),
        D("3000.00"),
        D("3264.19"),
    )
    (renglon,) = lo_retenido.contratistas[-1].contratos[0].renglones
    assert renglon.falta_lo_retenido_al_alta
    # Control: el C-1, que devolvió menos de lo retenido, no.
    assert not any(r.falta_lo_retenido_al_alta for r in lo_retenido.contratistas[0].renglones)


def test_sin_contratos_con_retenciones_no_hay_filas(obra):
    lo_retenido = retenido.de_la_obra(obra)

    assert lo_retenido.contratistas == []
    assert lo_retenido.total.por_devolver == D("0.00")


# La pantalla.


def _url(obra) -> str:
    return reverse("subcontratos:retenido", args=[obra.pk])


def _pantalla(client, quien, obra) -> str:
    client.force_login(quien)
    respuesta = client.get(_url(obra))
    assert respuesta.status_code == 200
    return respuesta.text


def _celdas(renglon: str) -> tuple[str, ...]:
    return tuple(
        texto(elemento(renglon, f"[data-{que}]"))
        for que in ("retenido", "devuelto", "por-devolver")
    )


def test_la_pantalla_da_cada_fila_y_los_totales(client, direccion, obra, los_datos):
    html = _pantalla(client, direccion, obra)

    def fila(cual: str) -> tuple[str, ...]:
        return _celdas(elemento(html, f'[data-renglon="{cual}"]'))

    assert len(elementos(html, "[data-renglon]")) == 3
    assert fila(f"C-1 · {FONDO}") == ("$3,617.28", "$1,000.00", "$2,617.28")
    assert fila(f"C-1 · {VICIOS}") == ("$246.91", "$0.00", "$246.91")
    assert fila(f"C-2 · {FONDO}") == ("$400.00", "$0.00", "$400.00")

    def del_contratista(nombre: str) -> tuple[str, ...]:
        return _celdas(elemento(html, f'[data-total-del-contratista="{nombre}"]'))

    assert del_contratista(BLOCK) == ("$3,864.19", "$1,000.00", "$2,864.19")
    assert del_contratista(HERRERIA) == ("$400.00", "$0.00", "$400.00")
    assert _celdas(elemento(html, "[data-total-de-la-obra]")) == (
        "$4,264.19",
        "$1,000.00",
        "$3,264.19",
    )


def test_la_pantalla_da_en_cero_lo_devuelto_de_mas_y_avisa_que_falta_lo_retenido_al_alta(
    client, direccion, obra, devuelto_de_mas
):
    html = _pantalla(client, direccion, obra)

    de_mas = elemento(html, f'[data-renglon="C-3 · {FONDO}"]')
    assert _celdas(de_mas) == ("$0.00", "$2,000.00", "$0.00")
    assert texto(elemento(de_mas, "[data-falta-lo-retenido-al-alta]")) == (
        "Se le devolvió más de lo retenido: falta capturar lo retenido a la fecha de alta."
    )
    assert _celdas(elemento(html, f'[data-total-del-contratista="{PINTORES}"]')) == (
        "$0.00",
        "$2,000.00",
        "$0.00",
    )
    assert _celdas(elemento(html, "[data-total-de-la-obra]")) == (
        "$4,264.19",
        "$3,000.00",
        "$3,264.19",
    )
    # Control: la fila que no se devolvió de más no lleva el aviso.
    assert "data-falta-lo-retenido-al-alta" not in elemento(html, f'[data-renglon="C-1 · {FONDO}"]')


def test_la_pantalla_no_da_los_contratos_de_otra_obra(
    client, direccion, obra, los_datos, c1_de_otra_obra
):
    html = _pantalla(client, direccion, obra)

    assert "$999.00" not in html
    assert "$3,617.28" in elemento(html, f'[data-renglon="C-1 · {FONDO}"]')  # control
    # Control: la de su obra sí lo da.
    de_valle = _pantalla(client, direccion, c1_de_otra_obra.obra)
    assert _celdas(elemento(de_valle, f'[data-renglon="C-1 · {FONDO}"]')) == (
        "$999.00",
        "$0.00",
        "$999.00",
    )


def test_la_pantalla_dice_que_las_deducciones_no_se_devuelven(client, direccion, obra, los_datos):
    html = _pantalla(client, direccion, obra)

    assert "descuentos que no se le devuelven" in texto(
        elemento(html, "[data-deducciones-no-se-devuelven]")
    )


def test_sin_retenciones_lo_dice(client, direccion, obra):
    html = _pantalla(client, direccion, obra)

    assert "Sin retenciones" in texto(elemento(html, "[data-sin-retenciones]"))
    assert not elementos(html, "[data-renglon]")


# Ver costos (ADR 0004).


def _menu(client, quien, obra) -> str:
    """El menú de la obra, desde la lista de sus contratos, que abre quien ve contratos."""
    client.force_login(quien)
    respuesta = client.get(reverse("subcontratos:contratos", args=[obra.pk]))
    assert respuesta.status_code == 200
    return elemento(respuesta.text, "#menu")


def test_sin_ver_costos_no_esta_en_el_menu_y_no_entra(client, obra, direccion, los_datos):
    supervisor = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")

    assert _url(obra) not in _menu(client, supervisor, obra)
    assert reverse("subcontratos:contratos", args=[obra.pk]) in _menu(client, supervisor, obra)
    assert client.get(_url(obra)).status_code == 403

    # Control: con ver costos en la misma obra, sí entra.
    solo_con(obra, direccion, supervisor, "subcontratos.ver", "costos.ver")
    assert _url(obra) in _menu(client, supervisor, obra)
    assert "$2,617.28" in elemento(
        _pantalla(client, supervisor, obra), f'[data-renglon="C-1 · {FONDO}"]'
    )


def test_con_ver_costos_en_otra_obra_no_entra(client, obra, direccion, otra_obra):
    de_valle, _, _ = otra_obra
    supervisor = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")
    asignar_rol(
        direccion,
        supervisor,
        Rol.objects.create(nombre="Costos", permisos=["costos.ver"]),
        de_valle,
    )
    client.force_login(supervisor)

    assert client.get(_url(obra)).status_code == 403
    assert _url(obra) not in _menu(client, supervisor, obra)


def test_es_de_consulta_enviar_da_403(client, direccion, obra, los_datos):
    client.force_login(direccion)

    assert client.get(_url(obra)).status_code == 200  # control
    assert client.post(_url(obra)).status_code == 403
