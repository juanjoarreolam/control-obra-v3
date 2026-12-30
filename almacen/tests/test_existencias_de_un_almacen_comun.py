"""Existencias en un almacén que surte a varias obras (spec #210, ticket #213): desde cualquiera de
ellas sale lo mismo, con de qué almacén se trata, el permiso de la obra desde la que se entra y la
unidad en que cada pantalla lo ve. Lo que entra y sale por compras, en
`compras/tests/test_recibir_y_devolver_en_un_almacen_comun.py`.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a Los Fresnos.
El cemento (MAT-CEM) va en bulto; el tabique (MAT-TAB) solo está en Etapa 1."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes, conexiones, libro, unidades
from almacen.models import TipoDeDocumento
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico
from tests.almacen_compartido import comparten
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

SURTE_A_LAS_DOS = "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"


class Mundo:
    """Las tres obras, y Carla (compras) y Tomás (almacenista) asignados en todas."""

    def __init__(self, client):
        self._client = client
        # Etapa 2 primero: el orden en que se nombran es el del nombre, no el del alta.
        self.dos = obra_con_almacen("Cumbres Etapa 2")
        self.uno = obra_con_almacen("Cumbres Etapa 1")
        self.fresnos = obra_con_almacen("Los Fresnos")
        comparten(self.dos.obra, con=self.uno.obra)
        conexiones.renombrar(crear_administrador("ines"), almacenes.de(self.uno.obra), "Cumbres")
        self.carla, self.tomas = crear_usuario("carla"), crear_usuario("tomas")
        for g in (self.uno, self.dos, self.fresnos):
            asignar(self.carla, "compras", g.obra)
            asignar(self.tomas, "almacenista", g.obra)

    def abre(self, quien, g, **pedido):
        self._client.force_login(quien)
        return self._client.get(reverse("almacen:existencias", args=[g.obra.pk]), pedido)


@pytest.fixture
def m(client):
    mundo = Mundo(client)
    mundo.uno.entra("MAT-CEM", "100", costo="200")
    mundo.dos.entra("MAT-CEM", "20", costo="230")
    mundo.fresnos.entra("MAT-CEM", "15", costo="190")
    return mundo


def _renglon(respuesta, clave: str) -> list[str]:
    """Las celdas del renglón de `clave`, sin la descripción ni «Ver en»: la clave, la existencia
    y, si ve costos, el costo promedio y el importe."""
    assert respuesta.status_code == 200
    (renglon,) = [celdas for celdas in _renglones(respuesta) if celdas[0] == clave]
    return renglon


def _renglones(respuesta) -> list[list[str]]:
    filas = elementos(respuesta.text, "[data-existencia]")
    celdas = [re.findall(r"<td\b.*?</td>", fila, re.S)[1:-1] for fila in filas]
    return [[texto(celda) for celda in suyas] for suyas in celdas]


def _claves(respuesta) -> list[str]:
    return sorted(celdas[0] for celdas in _renglones(respuesta))


def _de_que_almacen(respuesta) -> str:
    return texto(elemento(respuesta.text, "[data-de-que-almacen]"))


# --- De qué almacén se trata -------------------------------------------------------------------


def test_dice_que_almacen_es_y_a_que_obras_surte_solo_si_comparte(m):
    for g in (m.uno, m.dos):
        assert _de_que_almacen(m.abre(m.tomas, g)) == SURTE_A_LAS_DOS

    pagina = m.abre(m.tomas, m.fresnos)
    assert _de_que_almacen(pagina) == "Almacén de Los Fresnos"
    assert "surte a" not in pagina.text


def test_no_dice_que_es_de_toda_la_obra_lo_que_es_de_varias(m):
    for g in (m.uno, m.fresnos):  # las dos, con vivienda y urbanización
        publicar_sintetico(g.obra, de_otro_archivo("Urbanización"), nivel_de_lotificacion=None)

    comun, propio = m.abre(m.tomas, m.uno).text, m.abre(m.tomas, m.fresnos).text

    assert "data-de-toda-la-obra" not in comun
    assert "vivienda y urbanización" in elemento(propio, "[data-de-toda-la-obra]")


# --- Lo mismo desde las dos --------------------------------------------------------------------


def test_las_dos_obras_leen_la_misma_existencia_y_la_de_otro_almacen_no_suma(m):
    for g in (m.uno, m.dos):
        leido = _renglon(m.abre(m.carla, g), "MAT-CEM")
        assert leido == ["MAT-CEM", "120 bulto", "$205.00 / bulto", "$24,600.00"]

    leido = _renglon(m.abre(m.carla, m.fresnos), "MAT-CEM")
    assert leido == ["MAT-CEM", "15 bulto", "$190.00 / bulto", "$2,850.00"]


def test_lo_que_solo_esta_en_el_presupuesto_de_una_sale_en_la_otra(m):
    tabique = _insumo(m.uno.obra, "MAT-TAB", "pza", "Tabique rojo")
    libro.registrar_entrada(
        tabique, Cantidad(D("500")), costo_unitario=D("7"), origen=m.uno.obra, quien=m.tomas
    )

    for g in (m.uno, m.dos):
        pagina = m.abre(m.carla, g)
        assert _claves(pagina) == ["MAT-CEM", "MAT-TAB"]
        assert _renglon(pagina, "MAT-TAB")[1:] == ["500 pza", "$7.00 / pza", "$3,500.00"]
    assert _claves(m.abre(m.carla, m.fresnos)) == ["MAT-CEM"]
    # Buscar también lo halla desde la que no lo tiene.
    assert _claves(m.abre(m.carla, m.dos, q="rojo tabique")) == ["MAT-TAB"]


# --- El permiso de la obra desde la que se entra -------------------------------------------------


def test_quien_ve_el_almacen_en_una_sola_obra_solo_abre_la_de_esa(m):
    rosa = crear_usuario("rosa")
    asignar(rosa, "almacenista", m.uno.obra)

    assert _renglon(m.abre(rosa, m.uno), "MAT-CEM") == ["MAT-CEM", "120 bulto"]
    assert m.abre(rosa, m.dos).status_code == 403


def test_los_costos_se_ven_segun_la_obra_desde_la_que_se_entra(m):
    rosa = crear_usuario("rosa")
    asignar(rosa, "compras", m.uno.obra)
    asignar(rosa, "almacenista", m.dos.obra)

    con_costos, sin_costos = m.abre(rosa, m.uno), m.abre(rosa, m.dos)

    assert _renglon(con_costos, "MAT-CEM")[1:3] == ["120 bulto", "$205.00 / bulto"]
    assert _renglon(sin_costos, "MAT-CEM") == ["MAT-CEM", "120 bulto"]
    assert muestra_monto(con_costos, D("24600"))
    for monto in ("205", "24600"):
        assert not muestra_monto(sin_costos, D(monto))


# --- «Ver en» ------------------------------------------------------------------------------------


def test_elegir_la_unidad_desde_una_obra_no_cambia_la_de_la_otra(m):
    del_uno, del_dos = m.uno.insumo("MAT-CEM"), m.dos.insumo("MAT-CEM")
    tonelada = unidades.definir(m.tomas, del_uno, "ton", D("20"))
    kilo = unidades.definir(m.tomas, del_uno, "kilo", D("0.02"))
    # Etapa 1 lo movió por última vez en kilo: ahí arranca su pantalla, y no la de Etapa 2.
    unidades.anotar(del_uno, TipoDeDocumento.RECEPCION, kilo)

    def lee(g, **pedido):
        return _renglon(m.abre(m.tomas, g, **pedido), "MAT-CEM")[1]

    assert (lee(m.uno), lee(m.dos)) == ("120 bulto · 6,000 kilo", "120 bulto")

    assert lee(m.dos, **{f"u-{del_dos.pk}": tonelada.pk}) == "120 bulto · 6 ton"

    assert (lee(m.uno), lee(m.dos)) == ("120 bulto · 6,000 kilo", "120 bulto")
