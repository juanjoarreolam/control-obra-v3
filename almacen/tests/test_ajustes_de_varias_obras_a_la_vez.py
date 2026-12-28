"""El conteo y los ajustes de un almacén que surte a varias obras, con dos personas a la vez, cada
una desde la suya: sigue habiendo un conteo abierto, un renglón por clave y un ajuste por autorizar
por clave. Abrir un conteo contra conectar una obra, en `test_conectar_a_la_vez.py`."""

from decimal import Decimal as D

import pytest

from almacen import ajustes, almacenes, avisos_del_almacen, conteos, libro
from almacen.models import Ajuste, Conteo
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def ana():
    return crear_usuario("ana")


@pytest.fixture
def tomas():
    return crear_usuario("tomas")


@pytest.fixture
def cementos(ana, tomas):
    """El cemento de Etapa 1 y el de Etapa 2, con 120 bulto en su almacén común."""
    etapa_1, etapa_2 = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    compartir(etapa_1, etapa_2)
    asignar(ana, "almacenista", etapa_1)
    asignar(tomas, "almacenista", etapa_2)
    suyo, otro = (_insumo(obra, unidad="bulto") for obra in (etapa_1, etapa_2))
    libro.registrar_entrada(
        suyo, Cantidad(D("120")), costo_unitario=D("205"), origen=etapa_1, quien=ana
    )
    return suyo, otro


def test_dos_aperturas_a_la_vez_desde_dos_obras_dejan_un_solo_conteo(
    cementos, ana, tomas, monkeypatch
):
    suyo, otro = cementos
    # Ya lo creó y le va a poner sus renglones, sin confirmar.
    al_abrir = hilos.detener(monkeypatch, libro, "existencias")

    primera, segunda = hilos.la_segunda_espera(
        al_abrir,
        lambda: conteos.crear(ana, suyo.obra, todos=True),
        lambda: conteos.crear(tomas, otro.obra, todos=True),
    )

    conteo = primera.resultado()
    with pytest.raises(conteos.ConteoRechazado) as rechazo:
        segunda.resultado()
    assert str(rechazo.value) == (
        "Ya hay un conteo físico abierto en el almacén: termínalo o descártalo antes."
    )
    assert Conteo.objects.get() == conteo
    assert conteo.renglones.get().insumo == suyo


def test_dos_solicitudes_de_la_misma_clave_a_la_vez_desde_dos_obras_dejan_un_ajuste(
    cementos, ana, tomas, monkeypatch
):
    suyo, otro = cementos
    al_avisar = hilos.detener(monkeypatch, avisos_del_almacen, "avisar")

    def pide(quien, insumo, cantidad):
        return lambda: ajustes.solicitar(quien, insumo, D(cantidad), en_mas=False, motivo="merma")

    primera, segunda = hilos.la_segunda_espera(
        al_avisar, pide(ana, suyo, "2"), pide(tomas, otro, "3")
    )

    ajuste = primera.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        segunda.resultado()
    assert Ajuste.objects.get() == ajuste


def test_contar_espera_al_ajuste_de_la_misma_clave_pedido_desde_la_otra_obra(
    cementos, ana, tomas, monkeypatch
):
    suyo, otro = cementos
    conteo = conteos.crear(ana, suyo.obra)
    al_avisar = hilos.detener(monkeypatch, avisos_del_almacen, "avisar")

    def agrega_y_cuenta():
        conteos.contar(ana, conteos.agregar(ana, conteo, suyo), D("118"))

    pide, cuenta = hilos.la_segunda_espera(
        al_avisar,
        lambda: ajustes.solicitar(tomas, otro, D("3"), en_mas=False, motivo="merma"),
        agrega_y_cuenta,
    )

    pide.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        cuenta.resultado()
    assert conteo.renglones.get().contado is None


def test_agregar_la_misma_clave_a_la_vez_desde_dos_obras_deja_un_renglon(
    cementos, ana, tomas, monkeypatch
):
    suyo, otro = cementos
    conteo = conteos.crear(ana, suyo.obra)
    al_agregar = hilos.detener(monkeypatch, almacenes, "ligas")  # con el conteo ya tomado

    primera, segunda = hilos.la_segunda_espera(
        al_agregar,
        lambda: conteos.agregar(tomas, conteo, otro),
        lambda: conteos.agregar(ana, conteo, suyo),
    )

    assert primera.resultado() == segunda.resultado() == conteo.renglones.get()
    assert conteo.renglones.get().insumo == otro
