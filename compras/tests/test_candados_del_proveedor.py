"""Los candados del proveedor (ADR 0010, enmienda del 2026-12-15; ADR 0033, spec #110, ticket
#121), con transacciones reales: solo `compras.proveedores` bloquea al proveedor, con
`FOR NO KEY UPDATE`. Lo toman validar, quitar la validación y cambiar el RFC, antes que sus
facturas, y la subida, que toma de una vez y por pk a los proveedores de los emisores de todos sus
XML antes de guardar el primero y pregunta la regla con ellos tomados. Así ninguna deja un
comprobante de un proveedor sin validar, ni una validación quitada con una factura ligada.

La primera operación se detiene ya con sus candados tomados, dentro de su transacción, en su
renglón del historial de cambios (`historial.registrar`); la segunda corre en otro hilo con su
propia conexión y espera. Los datos son los de `compras.tests.validacion`.
"""

from decimal import Decimal as D

import pytest
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cfdi import estatus
from compras import cotizaciones, facturas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.facturas import NO_CUMPLE_LA_REGLA as REGLA
from compras.models import Comprobante, EstadoDePedido, Pedido, Proveedor, SituacionDeLaFactura
from compras.tests.utiles import arboleda
from compras.tests.validacion import (
    ACEROS,
    ALFA,
    CEMENTOS,
    con_comprobantes,
    escenario,
    factura,
)
from cuentas import historial
from cuentas.models import Cambio
from tests import hilos
from tests.elementos import mensajes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

NUEVO = "CDV200101XY2"
# El RFC de un proveedor validado solo lo cambia el administrador: la vista se lo dice a `cambiar`.
EL_ADMINISTRADOR = {"puede_cambiar_el_rfc": True}


@pytest.fixture
def g(archivos_en_memoria):
    g = escenario()
    g.c = con_comprobantes(g)
    return g


def _subir(g, *contenidos: bytes) -> list[facturas.Resultado]:
    """Ana Ruiz los sube a mano."""
    return facturas.subir(g.ana, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])


def _de(rfc: str) -> int:
    return Comprobante.objects.filter(rfc_emisor=rfc).count()


def _validado(proveedor) -> bool:
    return Proveedor.objects.get(pk=proveedor.pk).validado


# Quitar la validación contra ligar y contra una subida.


def test_quitar_mientras_se_liga_una_de_sus_facturas_espera_y_se_rechaza(monkeypatch, g):
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    liga, quita = hilos.la_segunda_espera(
        detenida,
        lambda: facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa),
        lambda: proveedores.quitar_la_validacion(g.ana, g.cementos),
    )

    liga.resultado()
    with pytest.raises(proveedores.ProveedorRechazado) as rechazo:
        quita.resultado()
    assert "1 factura ligada" in str(rechazo.value)
    assert _validado(g.cementos)
    assert _de(CEMENTOS) == 4
    g.c.a1.refresh_from_db()
    assert (g.c.a1.situacion, g.c.a1.pedido) == (SituacionDeLaFactura.LIGADA, g.c.pedido_de_alfa)


def test_quitar_mientras_se_sube_uno_suyo_espera_y_lo_saca_con_los_demas(monkeypatch, g):
    ana = Client()
    ana.force_login(g.ana)
    quitar = reverse("compras:quitar_la_validacion", args=[g.cementos.pk])

    detenida = hilos.detener(monkeypatch, historial, "registrar")
    sube, quita = hilos.la_segunda_espera(
        detenida, lambda: _subir(g, factura(5, CEMENTOS, ALFA)), lambda: ana.post(quitar)
    )

    ((subida,),) = [sube.resultado()]
    assert subida.que_paso == facturas.QuePaso.NUEVA
    respuesta = quita.resultado()
    assert mensajes(ana.get(respuesta.url).text) == [
        "Quitaste la validación a «Cementos del Valle»: salieron de la app 5 comprobantes."
    ]
    assert Cambio.objects.filter(
        descripcion="Quitó la validación al proveedor «Cementos del Valle» (RFC CDV190315AB1): "
        "salieron de la app 5 comprobantes."
    ).exists()
    assert _de(CEMENTOS) == 0
    assert not _validado(g.cementos)


def test_subir_mientras_se_quita_la_validacion_espera_y_se_rechaza_por_la_regla(monkeypatch, g):
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    quita, sube = hilos.la_segunda_espera(
        detenida,
        lambda: proveedores.quitar_la_validacion(g.ana, g.cementos),
        lambda: _subir(g, factura(5, CEMENTOS, ALFA)),
    )

    assert quita.resultado() == 4
    ((subida,),) = [sube.resultado()]
    assert (subida.que_paso, subida.motivo) == (facturas.QuePaso.RECHAZADA, REGLA)
    assert _de(CEMENTOS) == 0


def test_si_sale_mientras_la_subida_consulta_al_sat_la_subida_termina_sin_error(monkeypatch, g):
    """La subida ya guardó y soltó sus candados; quitar la validación lo saca mientras ella
    consulta al SAT, antes de guardar el estatus."""
    consultado = hilos.detener(monkeypatch, estatus, "consultar")
    sube = hilos.en_otro_hilo(lambda: _subir(g, factura(5, CEMENTOS, ALFA)))
    consultado.esperar()

    assert proveedores.quitar_la_validacion(g.ana, g.cementos) == 5
    consultado.soltar()

    ((subida,),) = [sube.resultado()]
    assert subida.que_paso == facturas.QuePaso.NUEVA
    assert _de(CEMENTOS) == 0


# Cambiar el RFC contra una subida.


def test_cambiar_el_rfc_mientras_se_sube_uno_suyo_espera_y_lo_saca(monkeypatch, g):
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    sube, cambia = hilos.la_segunda_espera(
        detenida,
        lambda: _subir(g, factura(5, CEMENTOS, ALFA)),
        lambda: proveedores.cambiar(
            g.ana, g.cementos, g.cementos.nombre, rfc=NUEVO, confirmado=True, **EL_ADMINISTRADOR
        ),
    )

    sube.resultado()
    assert cambia.resultado() == 5
    assert _de(CEMENTOS) == 0
    assert Proveedor.objects.get(pk=g.cementos.pk).rfc == NUEVO


def test_subir_mientras_se_cambia_el_rfc_espera_y_se_rechaza_por_la_regla(monkeypatch, g):
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    cambia, sube = hilos.la_segunda_espera(
        detenida,
        lambda: proveedores.cambiar(
            g.ana, g.cementos, g.cementos.nombre, rfc=NUEVO, confirmado=True, **EL_ADMINISTRADOR
        ),
        lambda: _subir(g, factura(5, CEMENTOS, ALFA)),
    )

    assert cambia.resultado() == 4
    ((subida,),) = [sube.resultado()]
    assert (subida.que_paso, subida.motivo) == (facturas.QuePaso.RECHAZADA, REGLA)
    assert _de(CEMENTOS) == 0


# Validar contra cambiar el RFC.


@pytest.fixture
def sin_validar(g):
    """Cementos del Valle sin validar, y por eso sin comprobantes en la app."""
    proveedores.quitar_la_validacion(g.ana, g.cementos)
    g.cementos.refresh_from_db()
    return g.cementos


def test_validar_mientras_se_cambia_el_rfc_espera_y_lo_valida_con_el_nuevo(
    monkeypatch, g, sin_validar
):
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    cambia, valida = hilos.la_segunda_espera(
        detenida,
        lambda: proveedores.cambiar(g.luis, sin_validar, sin_validar.nombre, rfc=NUEVO),
        lambda: proveedores.validar(g.ana, sin_validar),
    )

    assert cambia.resultado() is None
    assert valida.resultado() is True
    cementos = Proveedor.objects.get(pk=sin_validar.pk)
    assert (cementos.rfc, cementos.validado) == (NUEVO, True)
    assert Cambio.objects.filter(
        descripcion=f"Validó al proveedor «Cementos del Valle» (RFC {NUEVO})."
    ).exists()
    assert _de(CEMENTOS) == 0


def test_cambiar_el_rfc_mientras_se_valida_espera_y_le_quita_la_validacion(
    monkeypatch, g, sin_validar
):
    """El administrador: cambiar el RFC de un validado le quita la validación."""
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    valida, cambia = hilos.la_segunda_espera(
        detenida,
        lambda: proveedores.validar(g.ana, sin_validar),
        lambda: proveedores.cambiar(
            g.ana, sin_validar, sin_validar.nombre, rfc=NUEVO, confirmado=True, **EL_ADMINISTRADOR
        ),
    )

    assert valida.resultado() is True
    assert cambia.resultado() == 0
    cementos = Proveedor.objects.get(pk=sin_validar.pk)
    assert (cementos.rfc, cementos.validado) == (NUEVO, False)
    assert _de(CEMENTOS) == 0


def test_compras_cambia_el_rfc_mientras_se_valida_espera_y_se_rechaza(monkeypatch, g, sin_validar):
    """Compras lo empezó a cambiar sin validar: espera a que lo validen, ya lo lee validado y, como
    el RFC de un validado solo lo cambia el administrador, se rechaza sin tocarlo."""
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    valida, cambia = hilos.la_segunda_espera(
        detenida,
        lambda: proveedores.validar(g.ana, sin_validar),
        lambda: proveedores.cambiar(
            g.luis, sin_validar, sin_validar.nombre, rfc=NUEVO, confirmado=True
        ),
    )

    assert valida.resultado() is True
    with pytest.raises(proveedores.ProveedorRechazado) as rechazo:
        cambia.resultado()
    assert str(rechazo.value) == proveedores.SOLO_EL_ADMINISTRADOR
    cementos = Proveedor.objects.get(pk=sin_validar.pk)
    assert (cementos.rfc, cementos.validado) == (CEMENTOS, True)


# El candado no frena las altas con llave al proveedor.


def test_dar_de_alta_y_emitir_un_pedido_para_el_proveedor_no_espera_a_quitar_la_validacion(
    monkeypatch, g
):
    """Dar de alta y emitir un pedido (`pedidos.crear`, bajo el umbral de la obra) es una alta con
    llave al proveedor: `FOR NO KEY UPDATE` no la frena, y el servicio no toma al proveedor. Otra
    que quita la validación al mismo proveedor sí espera (control). El pedido es de 2 bultos de
    cemento de «Bosques Arboleda», la obra con presupuesto de `compras.tests.utiles`."""
    a = arboleda()
    a.obra.umbral_de_autorizacion = D("100000")
    a.obra.save()
    cemento = a.insumo("MAT-CEM")
    requisicion = requisiciones.crear(a.residente, a.obra)
    requisiciones.agregar(requisicion, [a.muros(1)], cemento, D("2"), motivo="Prueba")
    requisiciones.enviar(a.residente, requisicion)
    cotizaciones.capturar(a.compras, a.obra, g.cementos, [Precio(cemento, D("195"))])
    renglones = pedidos.propuesta(a.obra, g.cementos)

    detenida = hilos.detener(monkeypatch, historial, "registrar")
    quita = hilos.en_otro_hilo(lambda: proveedores.quitar_la_validacion(g.ana, g.cementos))
    detenida.esperar()
    try:
        alta = hilos.en_otro_hilo(
            lambda: pedidos.crear(a.compras, a.obra, g.cementos, g.alfa, renglones)
        )
        assert alta.termina_en(5), "el pedido nuevo esperó a quitar la validación"
        nuevo = alta.resultado()
        otra = hilos.en_otro_hilo(lambda: proveedores.quitar_la_validacion(g.ana, g.cementos))
        hilos.esperan_un_candado(1)
        assert not otra.termina_en(0)
    finally:
        detenida.soltar()

    assert quita.resultado() == 4
    assert otra.resultado() is None  # ya no estaba validado
    nuevo = Pedido.objects.get(pk=nuevo.pk)
    assert (nuevo.proveedor, nuevo.empresa, nuevo.estado) == (
        g.cementos,
        g.alfa,
        EstadoDePedido.EMITIDO,
    )
    assert nuevo.emitido_en is not None


# Dos subidas con los mismos proveedores en orden contrario.


def test_dos_subidas_con_los_mismos_proveedores_en_orden_contrario_terminan_las_dos(g):
    una, otra = hilos.a_la_vez(
        lambda: _subir(g, factura(5, CEMENTOS, ALFA), factura(25, ACEROS, ALFA)),
        lambda: _subir(g, factura(26, ACEROS, ALFA), factura(6, CEMENTOS, ALFA)),
    )

    assert [r.que_paso for r in una.resultado() + otra.resultado()] == [facturas.QuePaso.NUEVA] * 4
    assert (_de(CEMENTOS), _de(ACEROS)) == (6, 4)


def test_el_candado_de_la_subida_compara_los_rfc_limpios_como_la_regla(g):
    """`permite` compara los RFC limpios: el candado toma a los mismos proveedores. Sin RFC no hay
    a quién tomar."""
    with transaction.atomic(), CaptureQueriesContext(connection) as consultas:
        proveedores.bloquear_por_rfc([" cdv190315ab1 ", ""])
        proveedores.bloquear_por_rfc([""])

    (candado,) = [c["sql"] for c in consultas if "FOR NO KEY UPDATE" in c["sql"]]
    assert f"IN ('{CEMENTOS}')" in candado


def test_la_subida_toma_de_una_vez_y_por_pk_a_los_proveedores_antes_de_guardar_el_primero(g):
    tabla, de_comprobantes = Proveedor._meta.db_table, Comprobante._meta.db_table

    with CaptureQueriesContext(connection) as consultas:
        _subir(g, factura(26, ACEROS, ALFA), factura(5, CEMENTOS, ALFA))

    sql = [c["sql"] for c in consultas]
    candados = [s for s in sql if "FOR NO KEY UPDATE" in s]
    (candado,) = candados
    assert candado.startswith(f'SELECT "{tabla}".')
    assert f'"{tabla}"."rfc" IN (' in candado
    assert f"'{CEMENTOS}'" in candado
    assert f"'{ACEROS}'" in candado
    assert candado.endswith(f'ORDER BY "{tabla}"."id" ASC FOR NO KEY UPDATE OF "{tabla}"')
    primer_alta = next(
        i for i, s in enumerate(sql) if s.startswith(f'INSERT INTO "{de_comprobantes}"')
    )
    assert sql.index(candado) < primer_alta
