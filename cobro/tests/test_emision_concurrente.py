"""Dos «emitir» a la vez de la misma estimación al cliente: el segundo espera al primero en el
candado del contrato y se rechaza; queda una sola emitida con un solo PDF.

El primero se detiene dentro de su transacción en cuanto guarda el PDF en el bucket
(`archivos.guardar`), mientras el segundo corre en otro hilo con su propia conexión.
"""

import datetime
from decimal import Decimal as D

import pytest

import archivos
from cobro import borradores, emision
from cobro.models import (
    EstadoDeEstimacion,
    EstimacionAlCliente,
    Firmante,
    FotoDeLaEstimacion,
    Papel,
    PlanoDeConjunto,
)
from cobro.tests.imagenes import foto, png
from cobro.tests.utiles import a_mano, contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_dos_emitir_a_la_vez_emiten_una_sola_vez(monkeypatch, archivos_en_memoria):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    del_valle = contrato(obra, quien=control)
    for papel in Papel:
        Firmante.objects.create(
            contrato=del_valle,
            papel=papel,
            nombre=f"Firmante {papel.label}",
            cargo="Firma",
            firma=archivos.guardar("firmas/", png(120, 40), "image/png"),
        )
    banqueta = a_mano(del_valle, control)
    banqueta.planos.add(
        PlanoDeConjunto.objects.create(
            contrato=del_valle,
            nombre="Conjunto",
            archivo=archivos.guardar("planos/", png(300, 200), "image/png"),
            subido_por=control,
            subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
        )
    )
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, banqueta, volumen=D("5"), renglones=[("Calle", D("5"))])
    FotoDeLaEstimacion.objects.create(
        estimacion=borrador,
        concepto=banqueta,
        clave=archivos.guardar("fotos/", foto(), "image/jpeg"),
    )

    detenida = hilos.detener(monkeypatch, archivos, "guardar")
    primero = hilos.en_otro_hilo(lambda: emision.emitir(control, borrador))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(lambda: emision.emitir(control, borrador))
    assert not segundo.termina_en(1)  # espera al primero, en el candado del contrato
    detenida.soltar()

    assert primero.resultado().es_emitida
    with pytest.raises(borradores.EstimacionRechazada, match="emitida"):
        segundo.resultado()
    assert EstimacionAlCliente.objects.get().estado == EstadoDeEstimacion.EMITIDA
    pdfs = [c for c in archivos_en_memoria.objetos if c.startswith("estimaciones/")]
    assert len(pdfs) == 1
