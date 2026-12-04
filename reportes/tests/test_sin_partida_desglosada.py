"""Lo que no cubre ninguna partida de control, desglosado (spec #329, historia 35): en el reporte
de costo de la obra, el renglón «Sin partida de control» por lote › agrupador con sus conceptos
(clave, descripción, unidad) y su importe; en el reporte por partida, el aviso de renglones sin
partida por lote. Los dos ligan a «Por revisar», en las partidas de control, a quien los abre.
Las cifras del reporte no cambian.

En el prototipo de muros (`prototipo_de_muros`), con la malla de «MURO N1» en la rama modelo (y
sus réplicas) y la cimbra de «MURO N2» del Edificio 3 como partidas, sin partida quedan: en los
Edificios 1 y 2, la cimbra (97,000) y el concreto (215,000) del N1 y los tres del N2 (48,500,
66,500 y 107,500): 534,500 cada uno; en el Edificio 3, el N1 igual y la malla y el concreto del
N2 (174,000): 486,000. En total, 1,555,000."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    EN_EL_ORDEN_COMUN,
    MALLA,
    concepto_del_muro,
    de_los_cuatro_presupuestos,
    muro,
    prototipo_de_muros,
    renglon_de_opus,
)
from reportes import costo
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 20)


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)


@pytest.fixture
def muros():
    presupuesto = prototipo_de_muros(crear_obra())
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, concepto_del_muro(1, 1, MALLA))]
    )
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, concepto_del_muro(3, 2, CIMBRA))]
    )
    return presupuesto


@pytest.fixture
def direccion(muros):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", muros.obra)
    return usuario


@pytest.fixture
def solo_reportes(muros):
    """Ve el reporte de costo (reportes y costos) pero no los presupuestos."""
    usuario = crear_usuario("solo-reportes")
    con_rol(crear_administrador(), usuario, muros.obra, Accion.VER_REPORTES, Accion.VER_COSTOS)
    return usuario


def _de_la_obra(client, obra) -> str:
    return client.get(reverse("reportes:obra", args=[obra.pk])).text


def _por_partida(client, obra, **parametros) -> str:
    return client.get(reverse("reportes:partidas", args=[obra.pk]), parametros).text


def _pk(presupuesto, opus_id) -> int:
    return renglon_de_opus(presupuesto, opus_id).pk


def _pendientes(presupuesto) -> str:
    return f"{reverse('presupuesto:partidas', args=[presupuesto.pk])}#pendientes"


A_POR_REVISAR = "Ver lo que hay por revisar en las partidas de control"
# Lo que decía antes de que la sección de Partidas de control se llamara «Por revisar» (#812).
A_LOS_PENDIENTES = "Ver los pendientes de las partidas de control"


def test_sin_partida_de_control_se_desglosa_por_lote_y_agrupador_con_sus_conceptos(
    client, muros, direccion
):
    edificio_1, edificio_2, edificio_3 = vigente.lotes(muros)
    client.force_login(direccion)

    desglose = elemento(_de_la_obra(client, muros.obra), "[data-desglose-sin-partida]")

    del_presupuesto = elemento(desglose, f"[data-presupuesto-sin-partida={muros.pk}]")
    assert f"<strong>{muros.nombre} · Vivienda</strong>" in del_presupuesto
    lotes = elementos(desglose, "[data-lote-sin-partida]")
    assert [re.search(r'data-lote-sin-partida="(\d+)"', lote).group(1) for lote in lotes] == [
        str(edificio_1.pk),
        str(edificio_2.pk),
        str(edificio_3.pk),
    ]
    del_1, del_3 = lotes[0], lotes[2]
    assert "Entrega de Edificio 1" in elemento(del_1, "[data-resumen-del-lote]")
    assert "5 conceptos" in elemento(del_1, "[data-resumen-del-lote]")
    assert muestra_monto(elemento(del_1, "[data-importe-del-lote]"), D("534500"))
    assert muestra_monto(elemento(del_3, "[data-importe-del-lote]"), D("486000"))
    n1, n2 = elementos(del_3, "[data-agrupador-sin-partida]")
    assert "MURO N1" in elemento(n1, "[data-banda]")
    assert "MURO N2" in elemento(n2, "[data-banda]")
    assert muestra_monto(elemento(n2, "[data-subtotal-de-grupo]"), D("174000"))
    filas = elementos(n2, "[data-concepto-sin-partida]")
    assert [re.search(r'data-concepto-sin-partida="(\d+)"', f).group(1) for f in filas] == [
        str(_pk(muros, concepto_del_muro(3, 2, cual))) for cual in (MALLA, CONCRETO)
    ]
    concreto = filas[1]
    assert "C-CONC" in elemento(concreto, "[data-etiqueta=Clave]")
    assert "Concreto en muro" in elemento(concreto, "[data-etiqueta=Concepto]")
    assert "m3" in elemento(concreto, "[data-etiqueta=Unidad]")
    assert muestra_monto(elemento(concreto, "[data-etiqueta=Importe]"), D("107500"))
    # La cimbra del N2 es partida en el Edificio 3, no en el 1.
    assert str(_pk(muros, concepto_del_muro(3, 2, CIMBRA))) not in del_3
    assert str(_pk(muros, concepto_del_muro(1, 2, CIMBRA))) in del_1


def test_el_desglose_suma_el_renglon_y_las_cifras_del_reporte_no_cambian(client, muros, direccion):
    reporte = costo.de_la_obra(muros.obra, HOY, con_bolsa=True)
    client.force_login(direccion)

    html = _de_la_obra(client, muros.obra)

    # Las cifras de siempre: lo sin partida y el total, que lo incluye.
    assert reporte.sin_partida.presupuesto == D("1555000")
    assert reporte.total.presupuesto == D("2002500")  # 445,000 + 222,500 por edificio, tres
    tabla = elemento(html, "[data-por-tipo]")
    sin_partida = elemento(tabla, "[data-renglon-sin-partida]")
    assert muestra_monto(sin_partida, D("1555000"))
    assert muestra_monto(elemento(tabla, "[data-total]"), D("2002500"))
    desglose = elemento(html, "[data-desglose-sin-partida]")
    assert muestra_monto(elemento(desglose, "[data-importe-sin-partida]"), D("1555000"))


def test_el_importe_de_cada_concepto_no_lleva_la_bolsa(client):
    g = arboleda(con_partidas=False)
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, 21)])  # solo Muros
    client.force_login(g.direccion)

    html = _de_la_obra(client, g.obra)

    # La cimentación de cada edificio: 13,332.4444 sin su `(%)mo` (28.80096), que es bolsa.
    desglose = elemento(html, "[data-desglose-sin-partida]")
    lotes = elementos(desglose, "[data-lote-sin-partida]")
    assert len(lotes) == 3
    assert all(muestra_monto(lote, D("13332.44")) for lote in lotes)
    assert not muestra_monto(desglose, D("13361.25"))
    assert muestra_monto(elemento(desglose, "[data-importe-sin-partida]"), D("39997.33"))
    assert muestra_monto(elemento(html, "[data-renglon-sin-partida]"), D("39997.33"))


def test_cada_agrupador_lleva_a_su_fila_en_la_rama_y_el_lote_a_los_pendientes(
    client, muros, direccion
):
    edificio_3 = vigente.lotes(muros)[2]
    n2_del_3 = _pk(muros, muro(3, 2))
    client.force_login(direccion)

    html = _de_la_obra(client, muros.obra)
    desglose = elemento(html, "[data-desglose-sin-partida]")

    rama = reverse("presupuesto:partidas", args=[muros.pk])
    banda = elemento(desglose, f"[data-agrupador-sin-partida={n2_del_3}]")
    enlace = f"{rama}?lote={edificio_3.pk}#rama-agrupador-{n2_del_3}"
    assert f'href="{enlace}"' in elemento(banda, "[data-enlace]")
    liga = elemento(desglose, "[data-a-los-pendientes]")
    assert f'href="{_pendientes(muros)}"' in liga
    assert texto(liga) == A_POR_REVISAR
    assert A_LOS_PENDIENTES not in html


def test_sin_ver_los_presupuestos_el_desglose_no_liga(client, muros, solo_reportes):
    client.force_login(solo_reportes)

    html = _de_la_obra(client, muros.obra)

    desglose = elemento(html, "[data-desglose-sin-partida]")
    assert "Concreto en muro" in desglose  # Sí ve el desglose.
    assert reverse("presupuesto:partidas", args=[muros.pk]) not in html
    assert "data-enlace" not in desglose


def test_el_aviso_del_reporte_por_partida_lista_por_lote_y_lleva_a_los_pendientes(
    client, muros, direccion
):
    edificio_1, edificio_2, edificio_3 = vigente.lotes(muros)
    client.force_login(direccion)

    html = _por_partida(client, muros.obra)
    aviso = elemento(html, "[data-aviso-sin-partida]")

    assert "14 renglones del presupuesto vigente sin partida de control" in aviso
    lotes = elementos(aviso, "[data-lote-sin-partida]")
    assert [re.search(r'data-lote-sin-partida="(\d+)"', lote).group(1) for lote in lotes] == [
        str(edificio_1.pk),
        str(edificio_2.pk),
        str(edificio_3.pk),
    ]
    assert "Entrega de Edificio 3" in lotes[2] and "4 conceptos" in lotes[2]
    assert "5 conceptos" in lotes[0]
    liga = elemento(aviso, "[data-a-los-pendientes]")
    assert f'href="{_pendientes(muros)}"' in liga
    assert texto(liga) == A_POR_REVISAR
    assert A_LOS_PENDIENTES not in html


def test_el_aviso_por_partida_de_un_lote_solo_lista_ese_lote(client, muros, direccion):
    edificio_3 = vigente.lotes(muros)[2]
    client.force_login(direccion)

    aviso = elemento(
        _por_partida(client, muros.obra, lote=edificio_3.pk), "[data-aviso-sin-partida]"
    )

    assert "4 renglones del presupuesto vigente" in aviso
    (lote,) = elementos(aviso, "[data-lote-sin-partida]")
    assert f'data-lote-sin-partida="{edificio_3.pk}"' in lote


def test_sin_ver_los_presupuestos_el_aviso_no_liga(client, muros, solo_reportes):
    client.force_login(solo_reportes)

    html = _por_partida(client, muros.obra)

    aviso = elemento(html, "[data-aviso-sin-partida]")
    assert "Entrega de Edificio 3" in elementos(aviso, "[data-lote-sin-partida]")[2]  # Sí lista.
    assert reverse("presupuesto:partidas", args=[muros.pk]) not in html


def test_el_desglose_lista_los_presupuestos_en_el_orden_comun(client):
    """Spec #572: recién publicados y sin partidas de control, los cuatro presupuestos tienen
    todos sus conceptos sin partida; el desglose los lista con la vivienda primero y en orden
    natural, no en alfabético ni en el de alta."""
    obra = crear_obra()
    publicados = de_los_cuatro_presupuestos(obra)
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", obra)
    client.force_login(direccion)

    html = _de_la_obra(client, obra)

    desglose = elemento(html, "[data-desglose-sin-partida]")
    pks = re.findall(r'data-presupuesto-sin-partida="(\d+)"', desglose)
    nombres = EN_EL_ORDEN_COMUN
    assert pks == [str(publicados[nombre].pk) for nombre in nombres]
    # Control: el renglón sigue siendo la suma de los cuatro.
    desglosado = costo.de_la_obra(obra, HOY, con_bolsa=True).sin_partida_desglosada
    importes = {d.presupuesto.nombre: d.importe for d in desglosado}
    assert sorted(importes) == sorted(nombres)
    assert all(importe > 0 for importe in importes.values())
    suma = sum(importes.values(), D(0))
    assert muestra_monto(elemento(html, "[data-renglon-sin-partida]"), suma)
