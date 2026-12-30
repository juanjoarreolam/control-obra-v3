"""Salidas a la vez de las obras que comparten un almacén (spec #210, ticket #214): entre las dos no
sacan más de lo que hay; la clave que una obra no tiene se da de alta una vez, y nunca en otra
unidad que la de la otra obra, aunque esta publique mientras tanto. El almacén de Cumbres Etapa 1
surte también a Cumbres Etapa 2; el tabique (MAT-TAB) solo está en Etapa 1."""

from decimal import Decimal as D

import pytest

from almacen import almacenes, libro, salidas, unidades
from almacen.tests.test_salidas import obra_con_almacen
from almacen.tests.test_salidas_de_un_almacen_comun import con_tabique
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from tests import hilos
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


class Mundo:
    def __init__(self):
        self.uno = obra_con_almacen("Cumbres Etapa 1", con_tabique())
        self.dos = obra_con_almacen("Cumbres Etapa 2")
        comparten(self.dos.obra, con=self.uno.obra)

    def saca(self, g, insumo, cantidad, edificio=1, unidad=None):
        """La salida de `cantidad` a Muros de la obra de `g`, sin correrla."""
        partida = g.muros(edificio)
        return lambda: salidas.registrar(
            g.almacenista,
            insumo,
            partida,
            D(cantidad),
            obra=g.obra,
            unidad=unidad,
            recibe="Don Chuy",
        )

    def publica_en_millar(self):
        """La publicación, ya decidida, del tabique de Etapa 1 en MILLAR, sin correrla."""
        ines = crear_administrador("ines")
        archivo = subir(ines, self.uno.obra, "x.json.gz", con_tabique("MILLAR"))
        revision = revisar(archivo, con_avisos=False)
        return lambda: publicar(
            ines, archivo, revision=revision, resoluciones={"MAT-TAB": "archivo"}
        )


@pytest.fixture
def m():
    return Mundo()


@pytest.mark.parametrize("orden", [("uno", "dos"), ("dos", "uno")], ids=["etapa-1", "etapa-2"])
def test_las_dos_obras_a_la_vez_no_sacan_mas_de_lo_que_hay(m, monkeypatch, orden):
    m.uno.entra("MAT-CEM", "10")
    una, otra = (
        m.saca(g, g.insumo("MAT-CEM"), "6") for g in (getattr(m, etapa) for etapa in orden)
    )
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(detenida, una, otra)

    assert primera.resultado().cantidad == D("6")
    with pytest.raises(libro.MovimientoRechazado, match="hay 4 bulto"):
        segunda.resultado()
    assert libro.existencia(m.dos.insumo("MAT-CEM")) == D("4")


def test_dos_primeras_salidas_a_la_vez_dan_de_alta_la_clave_una_vez(m, monkeypatch):
    tabique = m.uno.entra("MAT-TAB", "500", costo="7")
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    una, otra = hilos.la_segunda_espera(
        detenida, m.saca(m.dos, tabique, "40"), m.saca(m.dos, tabique, "30", edificio=2)
    )

    suyo = {una.resultado().insumo, otra.resultado().insumo}
    assert suyo == {m.dos.insumo("MAT-TAB")}
    assert libro.existencia(tabique) == D("430")


@pytest.mark.parametrize("primero", ["la-salida", "la-publicacion"])
def test_publicar_la_clave_en_otra_unidad_mientras_la_otra_obra_la_saca(m, monkeypatch, primero):
    """Etapa 1 publica el tabique en MILLAR, ya decidido, mientras Etapa 2 lo saca por primera vez:
    si la salida va antes, la publicación ve el choque; si va después, copia MILLAR."""
    tabique = m.uno.entra("MAT-TAB", "500", costo="7")
    publica, saca = m.publica_en_millar(), m.saca(m.dos, tabique, "40")
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")
    operaciones = (saca, publica) if primero == "la-salida" else (publica, saca)

    hechas = hilos.la_segunda_espera(detenida, *operaciones)

    if primero == "la-salida":
        hechas[0].resultado()
        with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-TAB"):
            hechas[1].resultado()
    else:
        for hecha in hechas:
            hecha.resultado()
    fichas = Insumo.objects.filter(clave="MAT-TAB").order_by("obra__nombre")
    unidad = "pza" if primero == "la-salida" else "MILLAR"
    assert list(fichas.values_list("obra__nombre", "unidad")) == [
        ("Cumbres Etapa 1", unidad),
        ("Cumbres Etapa 2", unidad),
    ]


def test_la_unidad_de_compra_que_deja_de_aplicar_mientras_se_saca_se_rechaza(m, monkeypatch):
    """Etapa 1 publica el tabique en MILLAR mientras Etapa 2 lo saca por primera vez en paquetes de
    100 pza: la ficha que copia ya está en MILLAR y el paquete no es una unidad de ella."""
    tabique = m.uno.entra("MAT-TAB", "500", costo="7")
    paquete = unidades.definir(m.uno.almacenista, tabique, "paquete", D("100"))
    publica, saca = m.publica_en_millar(), m.saca(m.dos, tabique, "2", unidad=paquete)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    publicacion, salida = hilos.la_segunda_espera(detenida, publica, saca)

    publicacion.resultado()
    with pytest.raises(salidas.SalidaRechazada, match="«paquete» no es una unidad de Tabique rojo"):
        salida.resultado()
    assert libro.existencia(tabique) == D("500")
    assert not Insumo.objects.filter(obra=m.dos.obra, clave="MAT-TAB").exists()
