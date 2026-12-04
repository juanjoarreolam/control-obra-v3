"""Un lote con unidades en una estimación emitida no sale de su contrato (#415, ADR 0022): lo
cobrado se queda en el contrato que lo cobró. Tras cancelar sí sale, y el borrador deja de proponer
sus unidades. Los 4 niveles van a $1,000, para que un doble cobro se note en el importe. Todo con
datos inventados."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import borradores, contratos, emision
from cobro.tests.utiles import capturar, contrato, emitir, en_la_estimacion, ligado
from tests.elementos import elemento, elementos, mensajes

pytestmark = pytest.mark.django_db

SALIDA = "cancela desde la última estimación hacia atrás"


def _de(elegido):
    return [fila.lote for fila in contratos.lotes(elegido)]


@pytest.fixture
def muro(del_valle, control, muros):
    """«4.2.1 Muros» cuenta por nivel, ligado a los cuatro, a $1,000 cada uno."""
    return ligado(del_valle, control, "nivel", muros.values())


@pytest.fixture
def edificio_2_cobrado(obra, control, del_valle, lotes, muros, muro, archivos_en_memoria):
    """Los 4 niveles del Edificio 2 en la E-1, emitida: $4,000."""
    capturar(archivos_en_memoria, obra, control, lotes[1], muros.values())
    return emitir(borradores.crear(control, del_valle))


def test_el_lote_con_unidades_emitidas_no_sale_y_el_mensaje_dice_la_salida(
    del_valle, lotes, edificio_2_cobrado
):
    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.quitar_lote(del_valle, lotes[1])

    assert f"«{lotes[1].nombre}»" in str(rechazo.value)
    assert SALIDA in str(rechazo.value)
    # El mismo contrato, otro lote sin unidades emitidas: sale igual que hoy.
    contratos.quitar_lote(del_valle, lotes[0])
    assert _de(del_valle) == [lotes[1], lotes[2]]


def test_en_la_pantalla_lo_rechaza_con_el_mensaje_y_otro_lote_sale(
    client, control, del_valle, lotes, edificio_2_cobrado
):
    client.force_login(control)
    url = reverse("cobro:quitar_lote", args=[del_valle.pk])

    rechazo = client.post(url, {"lote": lotes[1].pk}, follow=True)
    aceptado = client.post(url, {"lote": lotes[0].pk}, follow=True)

    (mensaje,) = mensajes(rechazo.text)
    assert f"«{lotes[1].nombre}»" in mensaje
    assert SALIDA in mensaje
    assert mensajes(aceptado.text) == [f"«{lotes[0].nombre}» ya no está en el contrato."]
    assert _de(del_valle) == [lotes[1], lotes[2]]


def test_con_la_salida_rechazada_otro_contrato_no_lo_toma_y_si_toma_uno_libre(
    client, obra, control, del_valle, lotes, muros, edificio_2_cobrado, archivos_en_memoria
):
    contratos.quitar_lote(del_valle, lotes[2])
    with pytest.raises(contratos.ContratoRechazado, match=SALIDA):
        contratos.quitar_lote(del_valle, lotes[1])
    otro = contrato(obra, "INF-0002", quien=control)
    client.force_login(control)
    url = reverse("cobro:lotes", args=[otro.pk])

    por_agregar = elemento(client.get(url).text, "[data-por-agregar]")
    respuesta = client.post(url, {"lote": [lotes[1].pk]})

    assert lotes[1].nombre not in por_agregar
    assert lotes[2].nombre in por_agregar
    assert f"ya está en el contrato {del_valle.numero}" in elemento(respuesta.text, "#contenido")
    assert _de(otro) == []
    # El libre sí entra, y el otro contrato cobra solo lo suyo: un doble cobro serían $4,000 más.
    client.post(url, {"lote": [lotes[2].pk]})
    assert _de(otro) == [lotes[2]]
    suyo = ligado(otro, control, "nivel", muros.values())
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"]])
    assert en_la_estimacion(borradores.crear(control, otro), suyo).importe == D("1000.00")


# Solo cuentan las emitidas: una cancelada o una unidad excluida no bloquean.


def test_el_rechazo_sigue_mientras_quede_una_emitida_y_se_va_al_cancelar_la_primera(
    obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]])
    primera = emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N1"]])
    segunda = emitir(borradores.crear(control, del_valle))

    emision.cancelar(control, segunda, "Revisar el N1")
    with pytest.raises(contratos.ContratoRechazado, match=SALIDA):
        contratos.quitar_lote(del_valle, lotes[1])

    emision.cancelar(control, primera, "Revisar la PB", borrar_borrador=True)
    contratos.quitar_lote(del_valle, lotes[1])

    assert _de(del_valle) == [lotes[0], lotes[2]]


def test_una_unidad_excluida_no_bloquea_ni_en_el_borrador_ni_en_la_emitida(
    obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    """Excluida no se cobró. El Edificio 1, en la misma emitida, lleva su unidad: ese no sale."""
    pb = muros["Muro PB"]
    for lote in lotes:
        capturar(archivos_en_memoria, obra, control, lote, [pb])
    borrador = borradores.crear(control, del_valle)
    borradores.elegir_unidades(
        borrador, muro, excluidas=[(lotes[1], "PB", ""), (lotes[2], "PB", "")]
    )

    contratos.quitar_lote(del_valle, lotes[2])
    emitir(borrador)
    contratos.quitar_lote(del_valle, lotes[1])

    assert _de(del_valle) == [lotes[0]]
    with pytest.raises(contratos.ContratoRechazado, match=SALIDA):
        contratos.quitar_lote(del_valle, lotes[0])


# Tras cancelar: el lote sale y el borrador deja de proponer sus unidades.


def _fila_del_concepto(client, borrador, concepto):
    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    return elemento(html, f"[data-concepto={concepto.pk}]")


def test_tras_salir_el_borrador_no_propone_ni_avisa_sus_unidades_y_guardar_unidades_no_rechaza(
    client, obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    """Sus 4 niveles al 100 % salían en la fila con 4 avisos falsos de que bajaron, y «Guardar
    unidades» los rechazaba: «Esa unidad no es de un lote del contrato.» El Edificio 1 sigue en el
    contrato y una unidad suya sí bajó: esa entra, con su aviso."""
    pb = muros["Muro PB"]
    capturar(archivos_en_memoria, obra, control, lotes[0], [pb])
    capturar(archivos_en_memoria, obra, control, lotes[1], muros.values())
    nuevo = emision.cancelar(control, emitir(borradores.crear(control, del_valle)), "Revisar")
    capturar(archivos_en_memoria, obra, control, lotes[0], [pb], 75)
    client.force_login(control)
    assert lotes[1].nombre in _fila_del_concepto(client, nuevo, muro)

    contratos.quitar_lote(del_valle, lotes[1])

    fila = _fila_del_concepto(client, nuevo, muro)
    assert lotes[1].nombre not in fila
    (aviso,) = elementos(fila, "[data-precargada-sin-terminar]")
    assert f"{lotes[0].nombre} · PB" in aviso
    mostradas = re.findall(r'name="mostrada" value="([^"]*)"', fila)
    assert mostradas == [f"{lotes[0].pk}|PB|"]

    guardar = client.post(
        reverse("cobro:unidades_del_borrador", args=[nuevo.pk, muro.pk]),
        {"mostrada": mostradas},
        follow=True,
    )

    assert mensajes(guardar.text) == ["Unidades de 4.2.1 guardadas."]
    assert [u.lote for u in en_la_estimacion(nuevo, muro).excluidas] == [lotes[0]]


def test_tras_salir_y_entrar_en_otro_contrato_lo_cobra_una_sola_vez(
    obra, control, del_valle, lotes, muros, muro, archivos_en_memoria
):
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[1], muros.values())
    nuevo = emision.cancelar(control, emitir(borradores.crear(control, del_valle)), "Revisar")
    assert en_la_estimacion(nuevo, muro).importe == D("5000.00")

    contratos.quitar_lote(del_valle, lotes[1])
    otro = contrato(obra, "INF-0002", quien=control)
    contratos.agregar_lotes(otro, [lotes[1]])
    suyo = ligado(otro, control, "nivel", muros.values())

    assert en_la_estimacion(nuevo, muro).importe == D("1000.00")
    assert en_la_estimacion(borradores.crear(control, otro), suyo).importe == D("4000.00")
