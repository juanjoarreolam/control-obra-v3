"""Conectar, separar y renombrar mientras otro opera en el almacén (spec #210, ticket #212; ADR
0010, enmienda del 2026-12-29): o la operación entra primero y ata a la obra, o lee el almacén que
quedó. La primera se detiene con sus candados tomados y la segunda la espera."""

import re
from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import ajustes, almacenes, conexiones, conteos, libro, traspasos
from almacen.models import Ajuste, Almacen, Conteo
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas import historial, lo_mostrado
from obras import parametros
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests import hilos
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


class Mundo:
    def __init__(self):
        self.ines, self.tomas = crear_administrador("ines"), crear_usuario("tomas")
        self.uno, self.dos, self.fresnos = (
            crear_obra(n) for n in ("Cumbres Etapa 1", "Cumbres Etapa 2", "Los Fresnos")
        )
        self.a1, self.a2, self.a3 = map(almacenes.de, (self.uno, self.dos, self.fresnos))
        self.cemento, self.cemento_2 = (_insumo(o, "MAT-CEM") for o in (self.uno, self.dos))

    def conecta(self, obra, almacen):
        return lambda: conexiones.conectar(self.ines, obra, almacen)

    def entra(self, insumo, cantidad):
        return lambda: libro.registrar_entrada(
            insumo,
            Cantidad(D(cantidad)),
            costo_unitario=D("200"),
            origen=insumo.obra,
            quien=self.tomas,
        )


@pytest.fixture
def m():
    return Mundo()


def _surten() -> dict[str, list[str]]:
    return {a.nombre: [o.nombre for o in almacenes.obras(a)] for a in Almacen.objects.all()}


SEPARADAS = {n: [n] for n in ("Cumbres Etapa 1", "Cumbres Etapa 2", "Los Fresnos")}
JUNTAS = {
    "Cumbres Etapa 1": ["Cumbres Etapa 1", "Cumbres Etapa 2"],
    "Los Fresnos": ["Los Fresnos"],
}


# --- Conectar contra una entrada, un conteo, un traspaso y un ajuste ----------------------------


def test_la_entrada_que_espera_a_que_conecten_su_obra_queda_en_el_almacen_nuevo(m, monkeypatch):
    m.entra(m.cemento, "100")()
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    conexion, entrada = hilos.la_segunda_espera(
        detenida, m.conecta(m.dos, m.a1), m.entra(m.cemento_2, "20")
    )

    conexion.resultado()
    entrada.resultado()
    assert _surten() == JUNTAS
    assert libro.existencia(m.cemento) == 120


def test_la_entrada_que_va_primero_ata_a_su_obra_y_no_se_conecta(m, monkeypatch):
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    entrada, conexion = hilos.la_segunda_espera(
        detenida, m.entra(m.cemento_2, "20"), m.conecta(m.dos, m.a1)
    )

    entrada.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="ya tiene movimientos de almacén"):
        conexion.resultado()
    assert _surten() == SEPARADAS
    assert (libro.existencia(m.cemento), libro.existencia(m.cemento_2)) == (0, 20)


@pytest.mark.parametrize("abre", [conteos.crear, conteos.crear_inventario_inicial])
def test_el_conteo_que_se_abre_primero_detiene_la_conexion(m, monkeypatch, abre):
    detenida = hilos.detener(monkeypatch, almacenes, "fijar_obras")

    conteo, conexion = hilos.la_segunda_espera(
        detenida, lambda: abre(m.tomas, m.uno), m.conecta(m.dos, m.a1)
    )

    conteo.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="tiene un conteo abierto"):
        conexion.resultado()
    assert _surten() == SEPARADAS


@pytest.mark.parametrize("abre", [conteos.crear, conteos.crear_inventario_inicial])
def test_el_conteo_que_espera_a_la_conexion_se_abre_en_el_almacen_de_las_dos(m, monkeypatch, abre):
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    conexion, conteo = hilos.la_segunda_espera(
        detenida, m.conecta(m.dos, m.a1), lambda: abre(m.tomas, m.dos)
    )

    conexion.resultado()
    conteo.resultado()
    assert _surten() == JUNTAS
    assert Conteo.objects.get().obra == m.dos


def test_el_traspaso_que_sale_primero_ata_a_su_destino_aunque_no_tenga_la_clave(m, monkeypatch):
    tabique = _insumo(m.fresnos, "MAT-TAB", "pza")
    m.entra(tabique, "50")()
    detenida = hilos.detener(monkeypatch, almacenes, "fijar_obras")

    def envia():
        return traspasos.enviar(m.tomas, m.fresnos, m.dos, [traspasos.PorEnviar(tabique, D("10"))])

    envio, conexion = hilos.la_segunda_espera(detenida, envia, m.conecta(m.dos, m.a1))

    envio.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="traspasos, conteos o ajustes"):
        conexion.resultado()
    assert _surten() == SEPARADAS


def _solicita(m, insumo, obra):
    def operacion():
        return ajustes.solicitar(
            m.tomas, insumo, D("5"), en_mas=True, motivo="error_de_captura", obra=obra
        )

    return operacion


def test_el_ajuste_que_se_solicita_primero_ata_a_su_obra_y_no_se_conecta(m, monkeypatch):
    """Aún sin mover nada: solo tiene un ajuste por autorizar."""
    detenida = hilos.detener(monkeypatch, almacenes, "representa")  # ya leyó sus obras

    solicitud, conexion = hilos.la_segunda_espera(
        detenida, _solicita(m, m.cemento_2, m.dos), m.conecta(m.dos, m.a1)
    )

    ajuste = solicitud.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="traspasos, conteos o ajustes"):
        conexion.resultado()
    assert _surten() == SEPARADAS
    assert Ajuste.objects.get() == ajuste


def test_el_ajuste_que_espera_a_la_separacion_ya_no_alcanza_lo_de_la_otra_obra(m, monkeypatch):
    comparten(m.dos, con=m.uno)
    tabique = _insumo(m.uno, "MAT-TAB", "pza")
    m.entra(tabique, "50")()
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    separacion, solicitud = hilos.la_segunda_espera(
        detenida,
        lambda: conexiones.separar(m.ines, m.dos),
        _solicita(m, tabique, m.dos),
    )

    separacion.resultado()
    with pytest.raises(ajustes.AjusteRechazado, match="no es del almacén de Cumbres Etapa 2"):
        solicitud.resultado()
    assert _surten() == SEPARADAS
    assert not Ajuste.objects.exists()


# --- Dos conexiones ---------------------------------------------------------------------------


def test_dos_conexiones_cruzadas_no_dejan_a_ninguna_obra_sin_almacen(m, monkeypatch):
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    primera, segunda = hilos.la_segunda_espera(
        detenida, m.conecta(m.dos, m.a1), m.conecta(m.uno, m.a2)
    )

    primera.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="Cumbres Etapa 2 ya no existe"):
        segunda.resultado()
    assert _surten() == JUNTAS


def test_la_obra_que_otro_movio_mientras_se_esperaba_no_se_mueve_a_ciegas(m, monkeypatch):
    a4 = almacenes.de(crear_obra("Torre Arce"))
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    primera, segunda = hilos.la_segunda_espera(
        detenida, m.conecta(m.dos, m.a3), m.conecta(m.dos, a4)
    )

    primera.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="cambió de almacén mientras tanto"):
        segunda.resultado()
    assert almacenes.de(m.dos) == m.a3


# --- Renombrar el almacén ---------------------------------------------------------------------


def _le_pone(m, almacen, nombre, **cambios):
    return lambda: conexiones.renombrar(m.ines, almacen, nombre, **cambios)


def test_dos_almacenes_no_toman_el_mismo_nombre_a_la_vez(m, monkeypatch):
    detenida = hilos.detener(monkeypatch, historial, "registrar_cambio")  # ya con el nombre puesto

    primero, segundo = hilos.la_segunda_espera(
        detenida, _le_pone(m, m.a1, "Bodega norte"), _le_pone(m, m.a3, "Bodega norte")
    )

    primero.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="El almacén «Bodega norte» ya existe"):
        segundo.resultado()
    assert _surten() == {
        "Bodega norte": ["Cumbres Etapa 1"],
        "Cumbres Etapa 2": ["Cumbres Etapa 2"],
        "Los Fresnos": ["Los Fresnos"],
    }


def test_quien_renombra_ve_el_nombre_que_otro_puso_mientras_esperaba(m, monkeypatch):
    detenida = hilos.detener(monkeypatch, historial, "registrar_cambio")
    mostraba = {"nombre": "Cumbres Etapa 1"}

    primero, segundo = hilos.la_segunda_espera(
        detenida,
        _le_pone(m, m.a1, "Bodega norte", mostrado=mostraba),
        _le_pone(m, Almacen.objects.get(pk=m.a1.pk), "Bodega sur", mostrado=mostraba),
    )

    primero.resultado()
    with pytest.raises(lo_mostrado.Cambiaron) as cambiaron:
        segundo.resultado()
    assert cambiaron.value.ahora == {"nombre": "Bodega norte"}
    assert Almacen.objects.get(pk=m.a1.pk).nombre == "Bodega norte"


# --- Renombrar la obra ------------------------------------------------------------------------


def _se_llama(m, obra, nombre):
    def operacion():
        parametros.cambiar(
            m.ines,
            Obra.objects.get(pk=obra.pk),
            nombre=nombre,
            fecha_de_corte=obra.fecha_de_corte,
            umbral_de_autorizacion=obra.umbral_de_autorizacion,
        )

    return operacion


def _lo_que_opera(m, que):
    return {
        "primera-entrada": m.entra(m.cemento_2, "5"),
        "conteo": lambda: conteos.crear(m.tomas, m.dos),
    }[que]


@pytest.mark.parametrize("que", ["primera-entrada", "conteo"])
def test_lo_que_llega_mientras_cambia_el_nombre_de_la_obra_termina(m, monkeypatch, que):
    detenida = hilos.detener(
        monkeypatch, historial, "registrar_cambio"
    )  # ya con el almacén y la obra

    cambio, opera = hilos.la_segunda_espera(
        detenida, _se_llama(m, m.dos, "Cumbres Poniente"), _lo_que_opera(m, que)
    )

    cambio.resultado()
    opera.resultado()
    assert _surten()["Cumbres Poniente"] == ["Cumbres Poniente"]


@pytest.mark.parametrize("que", ["primera-entrada", "conteo"])
def test_cambiar_el_nombre_de_la_obra_no_espera_a_lo_que_ya_opera(m, monkeypatch, que):
    detenida = (
        hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
        if que == "primera-entrada"
        else hilos.detener(monkeypatch, almacenes, "fijar_obras")
    )
    opera = hilos.en_otro_hilo(_lo_que_opera(m, que))
    detenida.esperar()
    try:
        cambio = hilos.en_otro_hilo(_se_llama(m, m.dos, "Cumbres Poniente"))
        assert cambio.termina_en(hilos.PAUSA / 2)
    finally:
        detenida.soltar()

    cambio.resultado()
    opera.resultado()
    assert _surten()["Cumbres Poniente"] == ["Cumbres Poniente"]


# --- Las costuras que usan los demás ----------------------------------------------------------


def _lo_toma(obra):
    def operacion():
        with transaction.atomic():
            return almacenes.tomar_el_de(obra)

    return operacion


def test_quien_espera_el_almacen_que_desaparece_toma_el_que_surte_hoy_a_la_obra(m):
    with transaction.atomic():
        m.conecta(m.dos, m.a1)()  # borra el de Etapa 2
        toma = hilos.en_otro_hilo(_lo_toma(m.dos))
        hilos.esperan_un_candado(1)

    assert toma.resultado() == m.a1


def test_quien_espera_un_almacen_que_ya_no_es_el_de_la_obra_lo_suelta(m, monkeypatch):
    comparten(m.dos, con=m.uno)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")
    with transaction.atomic():
        m.conecta(m.dos, m.a3)()  # el de las dos sigue: surte a Etapa 1
        toma = hilos.en_otro_hilo(_lo_toma(m.dos))
        hilos.esperan_un_candado(1)
    detenida.esperar()

    def bloquea(almacen):
        def operacion():
            with transaction.atomic():
                almacenes.bloquear([almacen])

        return operacion

    try:
        assert hilos.en_otro_hilo(bloquea(m.a1)).termina_en(hilos.PAUSA / 2)
        el_de_hoy = hilos.en_otro_hilo(bloquea(m.a3))  # control: ese sí está tomado
        hilos.esperan_un_candado(1)
    finally:
        detenida.soltar()
    assert toma.resultado() == m.a3
    el_de_hoy.resultado()


def test_fijar_obras_toma_las_de_todo_el_almacen_y_lee_la_que_entro_mientras_esperaba(m):
    def fija():
        with transaction.atomic():
            return almacenes.fijar_obras([m.uno])

    assert fija() == {m.uno.pk: m.a1.pk}  # control
    with transaction.atomic():
        m.conecta(m.dos, m.a1)()
        espera = hilos.en_otro_hilo(fija)
        hilos.esperan_un_candado(1)

    assert espera.resultado() == {m.uno.pk: m.a1.pk, m.dos.pk: m.a1.pk}


def test_con_fijar_obras_nadie_entra_ni_sale_y_dos_no_se_esperan(m):
    comparten(m.dos, con=m.uno)
    with transaction.atomic():
        almacenes.fijar_obras([m.uno])

        def tambien_fija():
            with transaction.atomic():
                almacenes.fijar_obras([m.dos])

        assert hilos.en_otro_hilo(tambien_fija).termina_en(hilos.PAUSA / 2)
        sale = hilos.en_otro_hilo(lambda: conexiones.separar(m.ines, m.dos))
        hilos.esperan_un_candado(1)
        assert not sale.termina_en(0)

    sale.resultado()
    assert _surten() == SEPARADAS


def test_fijar_obras_y_tomar_el_de_piden_una_transaccion(m):
    with pytest.raises(RuntimeError, match="transacción"):
        almacenes.fijar_obras([m.uno])
    with pytest.raises(transaction.TransactionManagementError):
        almacenes.tomar_el_de(m.uno)


def test_dos_separaciones_a_la_vez_de_la_misma_obra_dejan_un_solo_almacen(m, monkeypatch):
    comparten(m.dos, con=m.uno)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    def separa():
        return conexiones.separar(m.ines, m.dos, de=m.a1)

    primera, segunda = hilos.la_segunda_espera(detenida, separa, separa)

    primera.resultado()
    dice = re.escape("El almacén Cumbres Etapa 1 ya no surte a Cumbres Etapa 2.")
    with pytest.raises(conexiones.ConexionRechazada, match=dice):
        segunda.resultado()
    assert _surten() == SEPARADAS
