"""Ajustes de inventario a la vez que otras operaciones del mismo insumo, con el arnés de hilos:
la primera se detiene al entrar a la unidad de trabajo del almacén, con el insumo ya bloqueado,
y la otra espera. Así un insumo no termina con dos ajustes por autorizar, ni con un ajuste
suelto y lo contado en un conteo abierto, y el ajuste autorizado se valúa con el promedio que
deja el movimiento que corría a la vez.
"""

from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos, libro
from almacen.models import Ajuste
from almacen.tests.test_ajustes import _con_existencia
from almacen.unidades import Cantidad
from obras import avisos
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def primera_detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def direccion(arboleda):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", arboleda)
    return usuario


def _solicitar(quien, insumo):
    return lambda: ajustes.solicitar(quien, insumo, D("1"), en_mas=False, motivo="merma")


def test_dos_solicitudes_a_la_vez_no_dejan_dos_ajustes_por_autorizar(
    primera_detenida, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")

    uno, otro = hilos.la_segunda_espera(
        primera_detenida, _solicitar(almacenista, cemento), _solicitar(almacenista, cemento)
    )

    uno.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        otro.resultado()
    assert Ajuste.objects.filter(insumo=cemento).count() == 1


def test_el_insumo_que_se_agota_mientras_se_solicita_su_ajuste_ya_no_pasa_por_el_almacen(
    primera_detenida, arboleda, almacenista
):
    """El cemento pasó a mano de obra y solo pasa por el almacén por su existencia. Mientras sale
    toda, se solicita un ajuste en más: la solicitud se forma en fila tras la salida y lee la
    existencia que ella deja (cero), no la de antes."""
    cemento = _con_existencia(arboleda, almacenista, "10")
    Insumo.objects.filter(pk=cemento.pk).update(tipo=TipoRecurso.MANO_DE_OBRA)
    cemento.refresh_from_db()

    uno, otro = hilos.la_segunda_espera(
        primera_detenida,
        _sale(cemento, "10", arboleda, almacenista),
        lambda: ajustes.solicitar(almacenista, cemento, D("1"), en_mas=True, motivo="error"),
    )

    uno.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="no pasa por el almacén"):
        otro.resultado()
    assert not Ajuste.objects.filter(insumo=cemento).exists()
    assert libro.existencia(cemento) == D("0")


def test_no_se_cuenta_un_insumo_mientras_se_solicita_su_ajuste(monkeypatch, arboleda, almacenista):
    """La solicitud ya revisó el conteo y avisa (sin terminar, con el insumo bloqueado) cuando
    el conteo agrega el insumo y lo cuenta."""
    ya_avisa = hilos.detener(monkeypatch, avisos, "avisar_en")
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda)
    renglon = conteos.agregar(conteo.creado_por, conteo, cemento)
    conteo.renglones.all().delete()  # la solicitud no lo ve en el conteo…

    uno = hilos.en_otro_hilo(_solicitar(almacenista, cemento))
    ya_avisa.esperar()
    renglon.save(force_insert=True)  # …y el conteo lo agrega y lo cuenta mientras tanto
    try:
        otro = hilos.en_otro_hilo(
            lambda: conteos.contar(renglon.conteo.creado_por, renglon, D("8"))
        )
        hilos.esperan_un_candado(1)  # contar espera a la solicitud
        assert not otro.termina_en(0)
    finally:
        ya_avisa.soltar()  # aunque la afirmación falle, como `hilos.la_segunda_espera`

    uno.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        otro.resultado()
    renglon.refresh_from_db()
    assert renglon.contado is None


def test_el_ajuste_en_mas_se_valua_al_promedio_que_deja_la_entrada_que_corre_a_la_vez(
    primera_detenida, arboleda, almacenista, direccion
):
    """Mientras se autoriza el ajuste, entra otra compra del insumo. El ajuste se forma en fila
    tras ella y entra al promedio que esa entrada deja, no al que había antes."""
    cemento = _con_existencia(arboleda, almacenista, "10", "4000")
    ajuste = ajustes.solicitar(almacenista, cemento, D("5"), en_mas=True, motivo="error")

    uno, otro = hilos.la_segunda_espera(
        primera_detenida,
        _entra(cemento, "10", "4200", arboleda, almacenista),
        lambda: ajustes.autorizar(direccion, ajuste),
    )

    uno.resultado()
    otro.resultado()
    (entrada,) = libro.del_origen(ajuste)
    assert entrada.costo_unitario == D("4100")
    assert libro.existencia(cemento) == D("25")
    assert libro.costo_promedio(cemento) == D("4100")


def _entra(cemento, cantidad, costo, arboleda, quien):
    return lambda: libro.registrar_entrada(
        cemento, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=arboleda, quien=quien
    )


def _sale(cemento, cantidad, arboleda, quien):
    return lambda: libro.registrar_salida(
        cemento, Cantidad(D(cantidad)), origen=arboleda, quien=quien
    )


def test_el_ajuste_en_menos_sale_al_promedio_que_deja_la_entrada_que_corre_a_la_vez(
    primera_detenida, arboleda, almacenista, direccion
):
    """El cemento está a 4200 de promedio (10 a 4000, el costo de Opus, y 10 a 4400). Mientras
    se autoriza el ajuste, entran otros 10 a 4500: el ajuste se forma en fila tras la entrada y
    sale al promedio que ella deja (4300), no al de antes ni al de Opus."""
    cemento = _con_existencia(arboleda, almacenista, "10", "4000")
    _entra(cemento, "10", "4400", arboleda, almacenista)()  # en el hilo de la prueba: no se detiene
    ajuste = ajustes.solicitar(almacenista, cemento, D("3"), en_mas=False, motivo="merma")

    uno, otro = hilos.la_segunda_espera(
        primera_detenida,
        _entra(cemento, "10", "4500", arboleda, almacenista),
        lambda: ajustes.autorizar(direccion, ajuste),
    )

    uno.resultado()
    otro.resultado()
    (salida,) = libro.del_origen(ajuste)
    assert salida.costo_unitario == D("4300")
    assert libro.existencia(cemento) == D("27")


def test_el_ajuste_en_menos_que_ya_no_alcanza_tras_la_salida_se_rechaza_con_su_insumo(
    primera_detenida, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10", "4000")
    ajuste = ajustes.solicitar(almacenista, cemento, D("5"), en_mas=False, motivo="merma")

    uno, otro = hilos.la_segunda_espera(
        primera_detenida,
        _sale(cemento, "6", arboleda, almacenista),
        lambda: ajustes.autorizar(direccion, ajuste),
    )

    uno.resultado()
    with pytest.raises(libro.MovimientoRechazado, match="hay 4 ton") as rechazo:
        otro.resultado()
    assert rechazo.value.insumo == cemento
    assert libro.existencia(cemento) == D("4")
