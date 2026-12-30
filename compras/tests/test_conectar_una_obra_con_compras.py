"""Conectar una obra al almacén de otra según lo que lleva comprado (spec #210, ticket #212): lo que
aún no llega al almacén no la ata, y lo que llegó, aunque se haya devuelto entero, sí. Lo demás del
catálogo de almacenes está en `almacen/tests/test_catalogo_de_almacenes.py`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes, conexiones, libro
from almacen.models import Almacen
from compras import devoluciones
from compras.models import CompraPrevia, EstadoDePedido, EstadoDeRequisicion, Requisicion
from compras.tests.utiles import recibido_entero
from tests import hilos
from tests.cumbres_con_compras import ETAPA_1, ETAPA_2, FOTO, CumbresConCompras
from tests.elementos import elemento, texto


class Cumbres(CumbresConCompras):
    """Las dos etapas sin conectar y el pedido de 20 bulto de cemento de la segunda, emitido y sin
    recibir. Etapa 1, la del almacén «Cumbres», tiene la clave y ningún movimiento."""

    def __init__(self):
        super().__init__(conectadas=False)
        self.pedido = self.pide(self.dos, "20", "195")

    def existencia(self, g):
        return libro.existencia(g.insumo("MAT-CEM"))


def _surten() -> dict[str, list[str]]:
    return {a.nombre: [o.nombre for o in almacenes.obras(a)] for a in Almacen.objects.all()}


@pytest.mark.django_db
def test_el_presupuesto_la_requisicion_el_pedido_sin_recibir_y_las_compras_previas_no_la_atan(
    client,
):
    m = Cumbres()
    m.compro(m.dos, "MAT-CEM", 3, 215)
    assert m.pedido.estado == EstadoDePedido.EMITIDO
    assert Requisicion.objects.get().estado != EstadoDeRequisicion.BORRADOR
    assert CompraPrevia.objects.get().obra == m.dos.obra
    client.force_login(m.ines)

    client.post(
        reverse("almacen:conectar_obra", args=[almacenes.de(m.uno.obra).pk]),
        {"obra": m.dos.obra.pk},
    )

    assert _surten() == {"Cumbres": [ETAPA_1, ETAPA_2]}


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
    assert _surten() == {"Cumbres": [ETAPA_1], ETAPA_2: [ETAPA_2]}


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
        conexion, recepcion = hilos.la_segunda_espera(detenida, m.conecta_etapa_2, recibe)
        conexion.resultado()
        recepcion.resultado()
        assert _surten() == {"Cumbres": [ETAPA_1, ETAPA_2]}
        assert m.existencia(m.uno) == m.existencia(m.dos) == 20
    else:
        detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
        recepcion, conexion = hilos.la_segunda_espera(detenida, recibe, m.conecta_etapa_2)
        recepcion.resultado()
        with pytest.raises(conexiones.ConexionRechazada, match="ya tiene movimientos"):
            conexion.resultado()
        assert _surten() == {"Cumbres": [ETAPA_1], ETAPA_2: [ETAPA_2]}
        assert (m.existencia(m.uno), m.existencia(m.dos)) == (0, 20)
