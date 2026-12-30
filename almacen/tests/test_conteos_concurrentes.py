"""Lo que se hace con un conteo mientras otro lo envía o lo cierra se forma en fila detrás y
ya lo ve enviado o cerrado: no se captura, ni se agrega o quita un renglón, ni se descarta.
Así el conteo por autorizar no queda con diferencias sin ajuste, y el inventario inicial
enviado no se borra (ni deja abrir un segundo).

Con el arnés de hilos, la primera operación se detiene dentro de su transacción (después de
avisar, ya enviado el conteo) mientras la segunda corre en otro hilo con su propia conexión, a
partir del conteo como lo vio antes.
"""

from decimal import Decimal as D

import pytest

from almacen import conteos
from almacen.models import Conteo, EstadoDeConteo, RenglonDeConteo
from almacen.tests.test_ajustes import _con_existencia
from obras import avisos
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def detener(monkeypatch):
    """`detener(modulo, nombre)`: la primera operación del arnés que llama a esa función se
    detiene, ya hecha la llamada, hasta que la prueba la suelte."""
    return lambda modulo, nombre: hilos.detener(monkeypatch, modulo, nombre)


def _mientras(detenida: hilos.Detenida, primera, segunda) -> object:
    """Corre `primera` hasta que se detiene, `segunda` mientras tanto (que espera al conteo) y
    suelta a la primera. Devuelve lo que dio `segunda` (o el error que lanzó)."""
    uno, otro = hilos.la_segunda_espera(detenida, primera, segunda)
    uno.resultado()
    try:
        return otro.resultado()
    except Exception as error:
        return error


def _contado(arboleda, almacenista):
    """Un conteo listo para enviar: el cemento con diferencia (10 y se cuentan 9) y la arena
    sin ella (6 y 6)."""
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=cemento), D("9"))
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=arena), D("6"))
    return conteo, cemento, arena


def _sin_diferencias_sin_ajuste(conteo) -> bool:
    con_ajuste = set(conteo.ajustes.values_list("insumo", flat=True))
    return all(
        r.insumo_id in con_ajuste
        for r in conteo.renglones.all()
        if r.contado is None or r.diferencia != 0
    )


def test_capturar_un_renglon_mientras_otro_envia_el_conteo_se_rechaza(
    detener, arboleda, almacenista
):
    conteo, _, arena = _contado(arboleda, almacenista)
    renglon = RenglonDeConteo.objects.select_related("conteo", "insumo").get(insumo=arena)

    resultado = _mientras(
        detener(avisos, "avisar_en"),
        lambda: conteos.terminar(almacenista, Conteo.objects.get(pk=conteo.pk)),
        lambda: conteos.contar(renglon.conteo.creado_por, renglon, D("5")),
    )

    assert isinstance(resultado, conteos.ConteoRechazado)
    assert "ya no se captura" in str(resultado)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert conteo.renglones.get(insumo=arena).contado == D("6")
    assert _sin_diferencias_sin_ajuste(conteo)


def test_agregar_un_insumo_mientras_otro_envia_el_conteo_se_rechaza(detener, arboleda, almacenista):
    conteo, _, _ = _contado(arboleda, almacenista)
    grava = _con_existencia(arboleda, almacenista, "8", clave="MAT-GRA")
    visto = Conteo.objects.get(pk=conteo.pk)

    resultado = _mientras(
        detener(avisos, "avisar_en"),
        lambda: conteos.terminar(almacenista, Conteo.objects.get(pk=conteo.pk)),
        lambda: conteos.agregar(visto.creado_por, visto, grava),
    )

    assert isinstance(resultado, conteos.ConteoRechazado)
    assert not conteo.renglones.filter(insumo=grava).exists()
    assert _sin_diferencias_sin_ajuste(conteo)


def test_quitar_un_renglon_mientras_otro_envia_el_conteo_se_rechaza(detener, arboleda, almacenista):
    conteo, cemento, _ = _contado(arboleda, almacenista)
    renglon = RenglonDeConteo.objects.select_related("conteo").get(insumo=cemento)

    resultado = _mientras(
        detener(avisos, "avisar_en"),
        lambda: conteos.terminar(almacenista, Conteo.objects.get(pk=conteo.pk)),
        lambda: conteos.quitar(renglon.conteo.creado_por, renglon),
    )

    assert isinstance(resultado, conteos.ConteoRechazado)
    assert conteo.renglones.filter(insumo=cemento).exists()
    assert conteo.ajustes.filter(insumo=cemento).exists()


def test_descartar_un_conteo_mientras_otro_lo_envia_se_rechaza(detener, arboleda, almacenista):
    conteo, cemento, _ = _contado(arboleda, almacenista)
    visto = Conteo.objects.get(pk=conteo.pk)

    resultado = _mientras(
        detener(avisos, "avisar_en"),
        lambda: conteos.terminar(almacenista, Conteo.objects.get(pk=conteo.pk)),
        lambda: conteos.descartar(visto),
    )

    assert isinstance(resultado, conteos.ConteoRechazado)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert conteo.renglones.count() == 2
    assert list(conteo.ajustes.values_list("insumo", flat=True)) == [cemento.pk]


def test_descartar_el_inventario_inicial_mientras_otro_lo_envia_se_rechaza_y_no_se_abre_otro(
    detener, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "50")
    inicial = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.contar(inicial.creado_por, inicial.renglones.get(insumo=cemento), D("40"))
    visto = Conteo.objects.get(pk=inicial.pk)

    resultado = _mientras(
        detener(avisos, "avisar_en"),
        lambda: conteos.terminar(almacenista, Conteo.objects.get(pk=inicial.pk)),
        lambda: conteos.descartar(visto),
    )

    assert isinstance(resultado, conteos.ConteoRechazado)
    assert conteos.inventario_inicial(arboleda).estado == EstadoDeConteo.POR_AUTORIZAR
    with pytest.raises(conteos.ConteoRechazado, match="inventario inicial por autorizar"):
        conteos.crear_inventario_inicial(almacenista, arboleda)
