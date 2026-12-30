"""El envío de un traspaso a un almacén que surte a varias obras, a la vez que otra operación (spec
#210, ticket #217): la clave que da de alta en el destino no queda en otra unidad que la que publica
una de sus obras, ni en dos fichas si dos envíos la llevan. El almacén de Cumbres Etapa 1 surte
también a Cumbres Etapa 2; Los Fresnos y Sauces tienen el suyo y 50 pza de tabique (MAT-TAB), que
Cumbres no tiene."""

from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import almacenes, conexiones, libro, traspasos
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas_de_un_almacen_comun import con_tabique
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Insumo
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from tests import hilos
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


class Mundo:
    def __init__(self):
        self.ines = crear_administrador("ines")
        self.uno, self.dos, self.fresnos, self.sauces = (
            crear_obra(n) for n in ("Cumbres Etapa 1", "Cumbres Etapa 2", "Los Fresnos", "Sauces")
        )

    def tabique(self, obra):
        insumo = _insumo(obra, "MAT-TAB", "pza")
        libro.registrar_entrada(
            insumo, Cantidad(D("50")), costo_unitario=D("7"), origen=obra, quien=self.ines
        )
        return insumo

    def envia(self, insumo, a, cantidad="10"):
        """El envío de `cantidad` de `insumo`, de su obra a `a`, sin correrlo."""
        por_enviar = [traspasos.PorEnviar(insumo, D(cantidad))]
        return lambda: traspasos.enviar(self.ines, insumo.obra, a, por_enviar)

    def en_cumbres(self) -> list[tuple[str, str]]:
        fichas = Insumo.objects.filter(clave="MAT-TAB", obra__in=[self.uno, self.dos])
        return list(fichas.order_by("obra__nombre").values_list("obra__nombre", "unidad"))


@pytest.fixture
def m():
    return Mundo()


@pytest.mark.parametrize("primero", ["el-envio", "la-publicacion"])
def test_publicar_en_el_destino_la_clave_en_otra_unidad_mientras_se_envia(m, monkeypatch, primero):
    """Etapa 2 publica el tabique en MILLAR mientras llega por primera vez, por la ficha de Etapa 1:
    si el envío va antes, la publicación ve el choque; si va después, se rechaza el envío."""
    comparten(m.dos, con=m.uno)
    tabique = m.tabique(m.fresnos)
    archivo = subir(m.ines, m.dos, "x.json.gz", con_tabique("MILLAR"))
    revision = revisar(archivo, con_avisos=False)

    def publica():
        return publicar(m.ines, archivo, revision=revision, nivel_de_lotificacion=2)

    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")
    operaciones = [m.envia(tabique, m.uno), publica]
    if primero == "la-publicacion":
        operaciones.reverse()

    una, otra = hilos.la_segunda_espera(detenida, *operaciones)

    una.resultado()
    if primero == "el-envio":
        with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-TAB"):
            otra.resultado()
        assert m.en_cumbres() == [("Cumbres Etapa 1", "pza")]
    else:
        with pytest.raises(
            traspasos.TraspasoRechazado, match="en Cumbres Etapa 2 está en MILLAR y aquí en pza"
        ):
            otra.resultado()
        assert m.en_cumbres() == [("Cumbres Etapa 2", "MILLAR")]
        assert libro.existencia(tabique) == 50


def test_dos_envios_dan_de_alta_la_clave_en_el_destino_una_vez(m, monkeypatch):
    """Cada uno dice otra obra del mismo almacén."""
    comparten(m.dos, con=m.uno)
    de_fresnos, de_sauces = m.tabique(m.fresnos), m.tabique(m.sauces)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    una, otra = hilos.la_segunda_espera(
        detenida, m.envia(de_fresnos, m.uno), m.envia(de_sauces, m.dos)
    )

    entran = {h.resultado().renglones.get().insumo_destino for h in (una, otra)}
    assert m.en_cumbres() == [("Cumbres Etapa 1", "pza")]
    assert entran == {Insumo.objects.get(obra=m.uno, clave="MAT-TAB")}


def test_el_envio_que_espera_a_que_conecten_su_destino_lo_compara_con_las_dos_obras(m, monkeypatch):
    """Etapa 1 se conecta al almacén de Etapa 2, que tiene el tabique en MILLAR, mientras alguien le
    envía a Etapa 1: con las ligas ya tomadas ve el almacén que quedó."""
    _insumo(m.dos, "MAT-TAB", "MILLAR")
    tabique = m.tabique(m.fresnos)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    conexion, envio = hilos.la_segunda_espera(
        detenida,
        lambda: conexiones.conectar(m.ines, m.uno, almacenes.de(m.dos)),
        m.envia(tabique, m.uno),
    )

    conexion.resultado()
    with pytest.raises(traspasos.TraspasoRechazado, match="en Cumbres Etapa 2 está en MILLAR"):
        envio.resultado()
    assert m.en_cumbres() == [("Cumbres Etapa 2", "MILLAR")]
    assert libro.existencia(tabique) == 50


def test_el_envio_que_espera_a_que_conecten_su_destino_toma_el_almacen_si_da_de_alta(
    m, monkeypatch
):
    """Lo mismo sin la clave en ninguna: al soltarse las ligas toma el almacén, que ya comparte, y
    da de alta una sola ficha."""
    tabique = m.tabique(m.fresnos)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")
    tomados, tomar = [], almacenes.tomar_el_de
    monkeypatch.setattr(almacenes, "tomar_el_de", lambda obra: tomados.append(obra) or tomar(obra))

    conexion, envio = hilos.la_segunda_espera(
        detenida,
        lambda: conexiones.conectar(m.ines, m.uno, almacenes.de(m.dos)),
        m.envia(tabique, m.uno),
    )

    conexion.resultado()
    envio.resultado()
    assert tomados == [m.uno]
    assert m.en_cumbres() == [("Cumbres Etapa 1", "pza")]


def test_el_envio_compara_y_copia_la_unidad_del_origen_que_quedo(m, monkeypatch):
    """La del origen cambia a MILLAR mientras el envío espera su fila."""
    tabique = m.tabique(m.fresnos)
    _insumo(m.uno, "MAT-TAB", "pza")
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    @transaction.atomic
    def cambia():
        Insumo.objects.filter(pk=tabique.pk).update(unidad="MILLAR")
        almacenes.tomar_el_de(m.fresnos)  # aquí se detiene, con la fila escrita

    cambio, envio = hilos.la_segunda_espera(detenida, cambia, m.envia(tabique, m.uno))

    cambio.resultado()
    with pytest.raises(traspasos.TraspasoRechazado, match="está en pza y aquí en MILLAR"):
        envio.resultado()
    assert libro.existencia(tabique) == 50
