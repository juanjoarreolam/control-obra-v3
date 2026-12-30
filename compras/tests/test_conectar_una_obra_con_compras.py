"""Conectar una obra al almacén de otra según lo que lleva comprado (spec #210, ticket #212): lo que
aún no llega al almacén no la ata, y lo que llegó, aunque se haya devuelto entero, sí. Lo demás del
catálogo de almacenes está en `almacen/tests/test_catalogo_de_almacenes.py`."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes, conexiones, libro
from almacen.models import Almacen
from compras import devoluciones, pedidos, previas
from compras.models import CompraPrevia, EstadoDePedido, EstadoDeRequisicion, Requisicion
from compras.tests.utiles import (
    arboleda,
    constructora_robledo,
    pedido_de_cemento,
    recibido_entero,
)
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests import hilos
from tests.elementos import elemento, texto

FOTO = b"\xff\xd8\xff remision 4471"
ETAPA_1, ETAPA_2 = "Cumbres Etapa 1", "Cumbres Etapa 2"


class Cumbres:
    """Las dos etapas, con el mismo presupuesto sintético, y el pedido de 20 bulto de cemento de la
    segunda, emitido y sin recibir. Etapa 1 tiene la clave y ningún movimiento."""

    def __init__(self):
        self.ines, self.tomas = crear_administrador("ines"), crear_usuario("tomas")
        self.uno, self.dos = (
            arboleda(obra=ETAPA_1, sufijo="-1"),
            arboleda(obra=ETAPA_2, sufijo="-2"),
        )
        for g in (self.uno, self.dos):
            asignar(self.tomas, "almacenista", g.obra)
        self.pedido = pedido_de_cemento(self.dos, constructora_robledo(), "20")
        if self.pedido.estado == EstadoDePedido.POR_AUTORIZAR:
            pedidos.autorizar(self.dos.direccion, self.pedido)
        self.pedido.refresh_from_db()

    def conecta(self):
        return conexiones.conectar(self.ines, self.dos.obra, almacenes.de(self.uno.obra))

    def existencia(self, g):
        return libro.existencia(g.insumo("MAT-CEM"))


def _surten() -> dict[str, list[str]]:
    return {a.nombre: [o.nombre for o in almacenes.obras(a)] for a in Almacen.objects.all()}


@pytest.mark.django_db
def test_el_presupuesto_la_requisicion_el_pedido_sin_recibir_y_las_compras_previas_no_la_atan(
    client,
):
    m = Cumbres()
    previas.guardar(
        m.dos.compras,
        m.dos.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": 3,
            "unidad": "bulto",
            "precio": 215,
            "fecha": datetime.date(2026, 8, 14),
        },
    )
    assert m.pedido.estado == EstadoDePedido.EMITIDO
    assert Requisicion.objects.get().estado != EstadoDeRequisicion.BORRADOR
    assert CompraPrevia.objects.get().obra == m.dos.obra
    client.force_login(m.ines)

    client.post(
        reverse("almacen:conectar_obra", args=[almacenes.de(m.uno.obra).pk]),
        {"obra": m.dos.obra.pk},
    )

    assert _surten() == {ETAPA_1: [ETAPA_1, ETAPA_2]}


@pytest.mark.django_db
def test_una_recepcion_aunque_se_haya_devuelto_entera_la_ata(client, archivos_en_memoria):
    m = Cumbres()
    recepcion = recibido_entero(m.tomas, m.pedido, archivos_en_memoria, FOTO)
    recibido = recepcion.renglones.get()
    devoluciones.devolver(m.tomas, recepcion, {recibido: D("20")}, motivo="Llegó húmedo")
    assert m.existencia(m.dos) == 0
    client.force_login(m.ines)

    respuesta = client.post(
        reverse("almacen:conectar_obra", args=[almacenes.de(m.uno.obra).pk]),
        {"obra": m.dos.obra.pk},
    )

    assert f"{ETAPA_2} ya tiene movimientos de almacén: no puede cambiar de almacén." in texto(
        elemento(respuesta.text, "[data-conectar]")
    )
    assert _surten() == {ETAPA_1: [ETAPA_1], ETAPA_2: [ETAPA_2]}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("primero", ["conectar", "recibir"])
def test_conectar_mientras_entra_material_no_parte_la_existencia(
    monkeypatch, archivos_en_memoria, primero
):
    m = Cumbres()

    def recibe():
        return recibido_entero(m.tomas, m.pedido, archivos_en_memoria, FOTO)

    if primero == "conectar":
        detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")
        conexion, recepcion = hilos.la_segunda_espera(detenida, m.conecta, recibe)
        conexion.resultado()
        recepcion.resultado()
        assert _surten() == {ETAPA_1: [ETAPA_1, ETAPA_2]}
        assert m.existencia(m.uno) == m.existencia(m.dos) == 20
    else:
        detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
        recepcion, conexion = hilos.la_segunda_espera(detenida, recibe, m.conecta)
        recepcion.resultado()
        with pytest.raises(conexiones.ConexionRechazada, match="ya tiene movimientos"):
            conexion.resultado()
        assert _surten() == {ETAPA_1: [ETAPA_1], ETAPA_2: [ETAPA_2]}
        assert (m.existencia(m.uno), m.existencia(m.dos)) == (0, 20)
