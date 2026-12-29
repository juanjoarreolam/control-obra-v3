"""Cada conteo que ya existía queda en el almacén que surte a su obra, con lo contado como estaba, y
la base lo deshace (migraciones 0025 y 0026 de `almacen`, spec #210)."""

import datetime
from decimal import Decimal as D

import pytest

from almacen import almacenes, conteos
from almacen.models import Almacen, Conteo
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_salidas import obra_con_almacen
from obras.models import Obra
from obras.tests.utiles import crear_obra
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0024_movimiento_con_existencia_obligatoria")
A_MEDIAS = ("almacen", "0025_almacen_del_conteo")


@pytest.fixture
def arce():
    """Torre Arce, con 10 bulto: un conteo cerrado sin diferencias y otro por autorizar, con 9
    contados."""
    arce = obra_con_almacen("Torre Arce")
    arce.entra("MAT-CEM", "10")
    for contado in ("10", "9"):
        conteo = conteos.crear(arce.almacenista, arce.obra, todos=True)
        conteos.contar(arce.almacenista, conteo.renglones.get(), D(contado))
        conteos.terminar(arce.almacenista, conteo)
    return arce


def _escritos():
    return list(
        Conteo.objects.order_by("pk").values_list(
            "pk", "obra", "estado", "enviado_por", "renglones__contado", "ajustes__cantidad"
        )
    )


def test_cada_conteo_queda_en_el_almacen_de_su_obra(arce):
    # Uno en captura de una obra que comparte almacén: el de las dos, y no el de Torre Arce.
    una, otra = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    compartir(una, otra)
    comun = conteos.crear(arce.almacenista, otra)
    antes = _escritos()

    with como_antes(ANTES) as entonces:
        assert not hasattr(entonces.get_model("almacen", "Conteo"), "almacen")

    assert _escritos() == antes
    assert set(Conteo.objects.values_list("obra", "almacen")) == {
        (arce.obra.pk, almacenes.de(arce.obra).pk),
        (otra.pk, almacenes.de(una).pk),
    }
    assert conteos.abierto(una) == comun


def test_el_que_abrio_la_version_anterior_durante_el_despliegue_tambien_queda(arce):
    fresnos = crear_obra("Los Fresnos")

    with como_antes(A_MEDIAS) as entonces:
        viejo = entonces.get_model("almacen", "Conteo").objects.create(
            obra_id=fresnos.pk, creado_por_id=arce.almacenista.pk
        )
        assert viejo.almacen_id is None

    assert Conteo.objects.get(pk=viejo.pk).almacen == almacenes.de(fresnos)


@pytest.mark.parametrize("desde", [ANTES, A_MEDIAS])
def test_el_de_una_obra_que_la_version_anterior_dio_de_alta_sin_almacen_estrena_el_suyo(
    arce, desde
):
    """La 0024 ya corrió, así que nadie más le da almacén a esa obra. Su nombre lo lleva otro."""
    crear_obra("Los Fresnos")

    with como_antes(desde) as entonces:
        Almacen.objects.filter(nombre="Los Fresnos").update(nombre="Torre Norte")
        # Sin la señal con que hoy nacen con su almacén.
        Obra.objects.bulk_create(
            [
                Obra(
                    nombre=nombre,
                    fecha_de_corte=datetime.date(2026, 10, 1),
                    umbral_de_autorizacion=D("50000"),
                )
                for nombre in ("Torre Norte", "Torre Sur")
            ]
        )
        norte = Obra.objects.get(nombre="Torre Norte")
        viejo = entonces.get_model("almacen", "Conteo").objects.create(
            obra_id=norte.pk, creado_por_id=arce.almacenista.pk
        )

    suyo = Conteo.objects.get(pk=viejo.pk).almacen
    assert suyo == almacenes.de(norte)
    assert suyo.nombre == "Torre Norte (2)"
    assert almacenes.de(Obra.objects.get(nombre="Torre Sur")).nombre == "Torre Sur"
    assert almacenes.de(arce.obra).nombre == "Torre Arce"
