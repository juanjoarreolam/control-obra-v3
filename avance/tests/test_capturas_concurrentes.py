"""Dos capturas del mismo paso a la vez (un doble toque en el celular): la segunda espera a la
primera, en el candado de la obra, y ya no crea nada. Abrir el saldo inicial de avance mientras
se captura espera en el mismo candado y ya no se abre. Lo que se captura se valida antes de
tomarlo: mientras una captura arma el árbol o confirma sus fotos con el almacenamiento, las
demás de la obra no la esperan (spec #792).

La primera se detiene dentro de su transacción: ya bajo el candado, en cuanto pregunta de qué
contratista son sus partidas (`alcance.contratistas`), o antes de él, en cuanto pregunta si
admiten cargos (`vigente.admite_cargos`) o confirma su primera foto (`archivos.confirmar`),
mientras la segunda corre en otro hilo con su propia conexión.
"""

import datetime

import pytest

import archivos
from avance import alcance, capturas, saldo_inicial
from avance.models import CapturaDeAvance, FotoDeAvance
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import vigente
from tests import hilos
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_dos_capturas_a_la_vez_del_mismo_paso_crean_una_sola(monkeypatch, archivos_en_memoria):
    g = arboleda()
    muros = g.muros(1)

    def tocar_75():
        return capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
        )

    detenida = hilos.detener(monkeypatch, alcance, "contratistas")
    primera = hilos.en_otro_hilo(tocar_75)
    detenida.esperar()
    segunda = hilos.en_otro_hilo(tocar_75)
    assert not segunda.termina_en(1)  # espera a la primera
    detenida.soltar()

    assert [len(primera.resultado()), len(segunda.resultado())] == [1, 0]
    assert CapturaDeAvance.objects.count() == 1


def test_la_que_aun_valida_no_detiene_a_otra_y_tampoco_repite_lo_que_esa_capturo(
    monkeypatch, archivos_en_memoria
):
    g = arboleda()
    muros = g.muros(1)

    def tocar_75():
        return capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
        )

    detenida = hilos.detener(monkeypatch, vigente, "admite_cargos")
    primera = hilos.en_otro_hilo(tocar_75)
    detenida.esperar()
    segunda = hilos.en_otro_hilo(tocar_75)
    assert segunda.termina_en(hilos.PAUSA / 2)  # la primera aún no toma el candado
    assert len(segunda.resultado()) == 1
    detenida.soltar()

    # Ya con el candado lee los pasos de hoy: la captura de la otra está ahí.
    assert primera.resultado() == []
    assert CapturaDeAvance.objects.count() == 1


def test_abrir_el_saldo_mientras_se_captura_espera_y_se_rechaza(monkeypatch, archivos_en_memoria):
    g = arboleda()
    control = crear_usuario("control-del-saldo")
    asignar(control, "control-de-obra", g.obra)

    detenida = hilos.detener(monkeypatch, alcance, "contratistas")
    captura = hilos.en_otro_hilo(
        lambda: capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
        )
    )
    detenida.esperar()
    abrir = hilos.en_otro_hilo(lambda: saldo_inicial.abrir(control, g.obra))
    assert not abrir.termina_en(1)  # espera a la captura, en el candado de la obra
    detenida.soltar()

    assert len(captura.resultado()) == 1
    with pytest.raises(saldo_inicial.SaldoRechazado, match="ya tiene capturas de avance"):
        abrir.resultado()
    assert saldo_inicial.de(g.obra) is None


# Mientras una captura confirma sus fotos con el almacenamiento, antes del candado de la obra.
# Hoy es el martes 20/10/2026; la primera es la del residente, Muros del Edificio 1 a 50 % con 2
# fotos, detenida al confirmar la primera.

YA_USADA = "Esa foto ya se usó en otra captura: toma una nueva."

# Dónde se detiene la primera: antes del candado, al confirmar su primera foto, o ya bajo él.
AL_CONFIRMAR = pytest.param(archivos, "confirmar", id="al-confirmar")
BAJO_EL_CANDADO = pytest.param(alcance, "contratistas", id="bajo-el-candado")


@pytest.fixture
def martes(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)


def _control_de_obra(obra):
    control = crear_usuario("control-que-captura")
    asignar(control, "control-de-obra", obra)
    return control


def test_mientras_una_captura_confirma_sus_fotos_otra_de_la_obra_no_la_espera(
    monkeypatch, archivos_en_memoria, martes
):
    g = arboleda()
    control = _control_de_obra(g.obra)
    chuy = el_maistro(g.obra)
    muros, cimentacion = g.muros(1), g.cimentacion(2)

    detenida = hilos.detener(monkeypatch, archivos, "confirmar")
    primera = hilos.en_otro_hilo(
        lambda: capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 50, cuantas_fotos=2, maistro=chuy
        )
    )
    detenida.esperar()
    otra = hilos.en_otro_hilo(
        lambda: capturar_con_foto(
            archivos_en_memoria, control, g.obra, [cimentacion], 25, maistro=chuy
        )
    )
    try:
        assert otra.termina_en(hilos.PAUSA / 2)  # la primera aún no toma el candado
    finally:
        detenida.soltar()
        otra.termina_en(hilos.ESPERA)  # que ninguna siga corriendo si la prueba falla

    assert [len(otra.resultado()), len(primera.resultado())] == [1, 1]
    assert capturas.pasos([muros, cimentacion]) == {
        (muros.pk, muros.lote_id): 50,
        (cimentacion.pk, cimentacion.lote_id): 25,
    }
    ((de_muros,), (de_cimentacion,)) = (
        capturas.historial(muros, muros.lote),
        capturas.historial(cimentacion, cimentacion.lote),
    )
    assert (len(de_muros.fotos.all()), len(de_cimentacion.fotos.all())) == (2, 1)


def test_abrir_el_saldo_mientras_una_captura_confirma_sus_fotos_no_la_espera_y_la_rechaza(
    monkeypatch, archivos_en_memoria, martes
):
    g = arboleda()
    control = _control_de_obra(g.obra)
    chuy = el_maistro(g.obra)

    detenida = hilos.detener(monkeypatch, archivos, "confirmar")
    captura = hilos.en_otro_hilo(
        lambda: capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [g.muros(1)],
            50,
            cuantas_fotos=2,
            maistro=chuy,
        )
    )
    detenida.esperar()
    abrir = hilos.en_otro_hilo(lambda: saldo_inicial.abrir(control, g.obra))
    try:
        assert abrir.termina_en(hilos.PAUSA / 2)  # la captura aún no toma el candado
    finally:
        detenida.soltar()
        abrir.termina_en(hilos.ESPERA)  # que ninguna siga corriendo si la prueba falla

    abrir.resultado()
    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        captura.resultado()
    assert str(rechazo.value) == (
        "Control de obra está capturando el saldo inicial de avance de la obra: nadie captura "
        "avance hasta que lo cierre."
    )
    assert saldo_inicial.abierto(g.obra)
    assert not CapturaDeAvance.objects.exists()


def _desenlace(hilo):
    """Cuántas capturas creó la operación del hilo, o el texto con que se rechazó."""
    try:
        return len(hilo.resultado())
    except capturas.CapturaRechazada as rechazo:
        return str(rechazo)


@pytest.mark.parametrize(("modulo", "nombre"), [AL_CONFIRMAR, BAJO_EL_CANDADO])
def test_dos_capturas_a_la_vez_con_la_misma_foto_guardan_una_y_rechazan_la_otra(
    monkeypatch, archivos_en_memoria, martes, modulo, nombre
):
    g = arboleda()
    chuy = el_maistro(g.obra)
    ficha = foto_de_avance(archivos_en_memoria, g.obra)
    muros_1, muros_2 = g.muros(1), g.muros(2)

    def capturar(muros):
        return lambda: capturas.capturar(
            g.residente, g.obra, [muros], 50, fotos=[ficha], maistro=chuy
        )

    detenida = hilos.detener(monkeypatch, modulo, nombre)
    primera = hilos.en_otro_hilo(capturar(muros_1))
    detenida.esperar()
    segunda = hilos.en_otro_hilo(capturar(muros_2))
    segunda.termina_en(1)  # la deja llegar a donde llegue: al final o al candado
    detenida.soltar()

    assert sorted([_desenlace(primera), _desenlace(segunda)], key=str) == [1, YA_USADA]
    assert CapturaDeAvance.objects.count() == 1
    assert FotoDeAvance.objects.count() == 1


@pytest.mark.parametrize(("modulo", "nombre"), [AL_CONFIRMAR, BAJO_EL_CANDADO])
def test_dos_capturas_a_la_vez_con_fotos_distintas_se_guardan_las_dos(
    monkeypatch, archivos_en_memoria, martes, modulo, nombre
):
    g = arboleda()
    chuy = el_maistro(g.obra)
    muros_1, muros_2 = g.muros(1), g.muros(2)

    def capturar(muros):
        return lambda: capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=chuy
        )

    detenida = hilos.detener(monkeypatch, modulo, nombre)
    primera = hilos.en_otro_hilo(capturar(muros_1))
    detenida.esperar()
    segunda = hilos.en_otro_hilo(capturar(muros_2))
    segunda.termina_en(1)
    detenida.soltar()

    assert [_desenlace(primera), _desenlace(segunda)] == [1, 1]
    assert CapturaDeAvance.objects.count() == 2
    assert FotoDeAvance.objects.count() == 2


@pytest.mark.parametrize(("modulo", "nombre"), [AL_CONFIRMAR, BAJO_EL_CANDADO])
def test_el_mismo_paso_dos_veces_a_la_vez_con_fotos_distintas_crea_una_sola_captura(
    monkeypatch, archivos_en_memoria, martes, modulo, nombre
):
    g = arboleda()
    chuy = el_maistro(g.obra)
    muros = g.muros(1)

    def tocar_50():
        return capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=chuy
        )

    detenida = hilos.detener(monkeypatch, modulo, nombre)
    primera = hilos.en_otro_hilo(tocar_50)
    detenida.esperar()
    segunda = hilos.en_otro_hilo(tocar_50)
    segunda.termina_en(1)
    detenida.soltar()

    assert sorted([_desenlace(primera), _desenlace(segunda)]) == [0, 1]
    assert CapturaDeAvance.objects.count() == 1
    assert FotoDeAvance.objects.count() == 1
