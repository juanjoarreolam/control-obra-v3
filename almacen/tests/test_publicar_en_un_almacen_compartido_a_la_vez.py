"""Publicar un presupuesto mientras otro publica, conecta la obra o da de alta la clave en el mismo
almacén (spec #210, ticket #218; ADR 0010, enmienda del 2026-12-29): la publicación toma el almacén
y vuelve a comparar con él, así que una clave no queda en dos unidades. La primera operación se
detiene con el almacén tomado y la segunda la espera."""

from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import almacenes, conexiones
from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Insumo, Version
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from presupuesto.tests.utiles import archivo_sintetico, recursos_con
from tests import hilos
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


class Mundo:
    def __init__(self):
        self.ines = crear_administrador("ines")
        self.uno, self.dos = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")

    def publica(self, obra, unidad="bulto", **opciones):
        """La publicación, ya revisada sin ningún conflicto: lo que cambie después lo ve sola."""
        recursos = recursos_con("MAT-CEM", UnidadMedida=unidad)
        archivo = subir(self.ines, obra, "x.json.gz", archivo_sintetico(recursos=recursos))
        revision = revisar(archivo, con_avisos=False)
        assert revision.conflictos == []
        return lambda: publicar(self.ines, archivo, revision=revision, **opciones)

    def conecta(self):
        return conexiones.conectar(self.ines, self.dos, almacenes.de(self.uno))


@pytest.fixture
def m():
    return Mundo()


def _unidades(clave="MAT-CEM") -> dict[str, str]:
    fichas = Insumo.objects.filter(clave=clave)
    return dict(fichas.order_by("obra__nombre").values_list("obra__nombre", "unidad"))


def test_dos_etapas_que_publican_a_la_vez_no_dejan_la_clave_en_dos_unidades(m, monkeypatch):
    comparten(m.dos, con=m.uno)
    una, otra = m.publica(m.uno), m.publica(m.dos, "saco")
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    primera, segunda = hilos.la_segunda_espera(detenida, una, otra)

    primera.resultado()
    with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-CEM"):
        segunda.resultado()
    assert _unidades() == {"Cumbres Etapa 1": "bulto"}


def test_la_publicacion_que_espera_a_que_conecten_su_obra_compara_con_el_almacen_nuevo(
    m, monkeypatch
):
    m.publica(m.uno)()
    en_saco = m.publica(m.dos, "saco")
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_las_ligas")

    conexion, publicacion = hilos.la_segunda_espera(detenida, m.conecta, en_saco)

    cumbres = conexion.resultado()  # el de Etapa 2, que la publicación esperaba, ya no existe
    assert almacenes.de(m.dos) == cumbres
    with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-CEM"):
        publicacion.resultado()
    assert not Version.objects.filter(presupuesto__obra=m.dos).exists()
    # Control: en la misma unidad se publica.
    m.publica(m.dos)()
    assert _unidades() == {"Cumbres Etapa 1": "bulto", "Cumbres Etapa 2": "bulto"}


def test_la_conexion_que_espera_a_que_publiquen_ve_las_claves_nuevas(m, monkeypatch):
    m.publica(m.uno)()
    en_saco = m.publica(m.dos, "saco")
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    publicacion, conexion = hilos.la_segunda_espera(detenida, en_saco, m.conecta)

    publicacion.resultado()
    with pytest.raises(conexiones.ConexionRechazada, match="MAT-CEM está en bulto"):
        conexion.resultado()
    assert _unidades() == {"Cumbres Etapa 1": "bulto", "Cumbres Etapa 2": "saco"}


@pytest.mark.parametrize("unidad", ["bulto", "saco"])
def test_la_publicacion_que_espera_a_quien_da_de_alta_la_clave_la_toma_como_suya(
    m, monkeypatch, unidad
):
    """Una salida o un traspaso da de alta la ficha de la clave en Etapa 2 con el almacén tomado."""
    comparten(m.dos, con=m.uno)
    publica = m.publica(m.dos, unidad)
    detenida = hilos.detener(monkeypatch, almacenes, "tomar_el_de")

    def da_de_alta():
        with transaction.atomic():
            almacenes.tomar_el_de(m.dos)
            datos = {"clave": "MAT-CEM", "descripcion": "Cemento gris", "unidad": "bulto"}
            datos |= {"tipo": 1, "naturaleza": "Material", "costo": D("200")}
            Insumo.objects.create(obra=m.uno, **datos)
            return Insumo.objects.create(obra=m.dos, **datos)

    alta, publicacion = hilos.la_segunda_espera(detenida, da_de_alta, publica)

    ficha = alta.resultado()
    if unidad == "saco":
        with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-CEM"):
            publicacion.resultado()
    else:
        publicacion.resultado()
        assert Version.objects.filter(presupuesto__obra=m.dos).exists()
    assert Insumo.objects.get(obra=m.dos, clave="MAT-CEM") == ficha
    assert _unidades() == {"Cumbres Etapa 1": "bulto", "Cumbres Etapa 2": "bulto"}
