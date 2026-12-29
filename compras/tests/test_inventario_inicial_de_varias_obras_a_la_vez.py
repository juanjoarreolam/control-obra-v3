"""Abrir y autorizar el inventario inicial de un almacén que surte a varias obras (#216) a la vez
que otros abren el suyo, conectan una obra o capturan compras previas, con el arnés de hilos: nunca
hay dos hechos para las mismas obras, y las partes salen de una sola lectura de las compras.

Quien lo abre se detiene con el almacén ya apartado; quien conecta, al dejar su renglón en el
historial; quien autoriza, con las existencias ya tomadas."""

from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import almacenes, conteos, libro
from almacen.models import Conteo, EstadoDeConteo
from almacen.tests.inventario_inicial import direccion_de
from compras.tests.cumbres import (
    CEMENTO,
    conectar,
    cumbres,
    enviar,
    etapa,
    hacer,
    movido,
    partes,
)
from cuentas import historial
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def al_apartar(monkeypatch):
    return hilos.detener(monkeypatch, almacenes, "apartar")


def _abre(e):
    return lambda: conteos.crear_inventario_inicial(e.almacenista, e.obra)


def test_dos_que_lo_abren_a_la_vez_desde_dos_obras_abren_uno(al_apartar):
    una, otra = cumbres()

    primero, segundo = hilos.la_segunda_espera(al_apartar, _abre(una), _abre(otra))

    conteo = primero.resultado()
    with pytest.raises(conteos.ConteoRechazado, match="Ya hay un inventario inicial abierto"):
        segundo.resultado()
    assert list(Conteo.objects.all()) == [conteo]
    assert conteos.entrantes(conteo) == [una.obra, otra.obra]


def test_quien_espera_a_que_otro_lo_haga_ya_lo_encuentra_hecho(al_apartar):
    """El primero lo abre y lo cierra sin diferencias en lo que el segundo espera: con lo que se
    veía al empezar, el segundo abriría otro para las mismas obras."""
    una, otra = cumbres()
    una.compro(300, 190)

    def lo_hace():
        with transaction.atomic():
            return hacer(una, {CEMENTO: "0"})

    primero, segundo = hilos.la_segunda_espera(al_apartar, lo_hace, _abre(otra))

    assert primero.resultado().estado == EstadoDeConteo.CERRADO
    with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
        segundo.resultado()
    assert Conteo.objects.count() == 1


def test_el_que_espera_a_conectar_una_obra_la_cuenta_entre_las_suyas(monkeypatch):
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    ines, almacen = crear_administrador("ines"), almacenes.de(una.obra)
    al_conectar = hilos.detener(monkeypatch, historial, "registrar")

    conecta, abre = hilos.la_segunda_espera(
        al_conectar, lambda: almacenes.conectar(ines, otra.obra, almacen), _abre(una)
    )

    assert conecta.resultado() is True
    assert conteos.entrantes(abre.resultado()) == [una.obra, otra.obra]


def test_no_se_conecta_una_obra_a_un_almacen_que_lo_esta_abriendo(al_apartar):
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    ines, almacen = crear_administrador("ines"), almacenes.de(una.obra)

    abre, conecta = hilos.la_segunda_espera(
        al_apartar, _abre(una), lambda: almacenes.conectar(ines, otra.obra, almacen)
    )

    assert conteos.entrantes(abre.resultado()) == [una.obra]
    with pytest.raises(almacenes.AlmacenRechazado, match="inventario inicial en captura"):
        conecta.resultado()


def test_la_compra_previa_que_se_captura_al_abrir_otro_no_lo_detiene(al_apartar):
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    una.compro(300, 190)
    hacer(una, {CEMENTO: "20"})
    conectar(una, otra)

    abre = hilos.en_otro_hilo(_abre(otra))
    al_apartar.esperar()
    otra.compro(50, 210)  # no espera al almacén
    al_apartar.soltar()

    # Se confirmó antes de que se revisara: ya hay por quién hacerlo.
    assert conteos.entrantes(abre.resultado()) == [otra.obra]


@pytest.fixture
def enviado():
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    return una, otra, enviar(una, {CEMENTO: "40"})


def test_el_costo_y_las_partes_salen_de_la_misma_lectura_de_las_compras(monkeypatch, enviado):
    una, otra, conteo = enviado
    quien = direccion_de(una.obra)
    al_tomar = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    autoriza = hilos.en_otro_hilo(lambda: conteos.autorizar(quien, conteo))
    al_tomar.esperar()
    otra.compro(100, 510)  # habría dado $259.00 y 24 y 16
    al_tomar.soltar()

    autoriza.resultado()
    assert movido(conteo).costo_unitario == D(195)
    assert partes(conteo) == {una.obra.nombre: D(30), otra.obra.nombre: D(10)}


def test_dos_que_lo_autorizan_a_la_vez_lo_reparten_una_vez(monkeypatch, enviado):
    una, otra, conteo = enviado
    quien = direccion_de(una.obra)
    al_tomar = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
    otra_pantalla = Conteo.objects.get(pk=conteo.pk)

    primero, segundo = hilos.la_segunda_espera(
        al_tomar,
        lambda: conteos.autorizar(quien, conteo),
        lambda: conteos.autorizar(quien, otra_pantalla),
    )

    primero.resultado()
    with pytest.raises(conteos.ConteoRechazado, match="no está por autorizar"):
        segundo.resultado()
    assert partes(conteo) == {una.obra.nombre: D(30), otra.obra.nombre: D(10)}
    assert libro.existencia(una.insumo(CEMENTO)) == 40
