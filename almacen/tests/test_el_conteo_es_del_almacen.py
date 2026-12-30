"""La migración que pasa cada conteo a su almacén (0024, spec #210, ticket #215)."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from almacen import almacenes, conteos
from almacen.models import Conteo, EstadoDeConteo
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import crear_obra, crear_usuario
from tests.almacen_compartido import comparten
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0023_la_existencia_de_cada_movimiento")


def test_cada_conteo_queda_en_el_almacen_de_su_obra():
    torre_arce, los_fresnos = obra_con_almacen("Torre Arce"), obra_con_almacen("Los Fresnos")
    torre_arce.entra("MAT-CEM", "10")
    abierto = conteos.crear(torre_arce.almacenista, torre_arce.obra, todos=True)
    inicial = conteos.crear_inventario_inicial(los_fresnos.almacenista, los_fresnos.obra)
    lomas, cabo = crear_obra("Lomas"), crear_usuario("cabo")

    with como_antes(ANTES) as entonces:
        de_entonces = entonces.get_model("almacen", "Conteo")
        assert not hasattr(de_entonces, "almacen")
        # La versión anterior sigue atendiendo: cuenta en una obra que aún no tiene almacén.
        entonces.get_model("almacen", "ObraDelAlmacen").objects.filter(obra_id=lomas.pk).delete()
        de_lomas = de_entonces.objects.create(obra_id=lomas.pk, creado_por_id=cabo.pk)

    assert dict(Conteo.objects.values_list("pk", "almacen")) == {
        abierto.pk: almacenes.de(torre_arce.obra).pk,
        inicial.pk: almacenes.de(los_fresnos.obra).pk,
        de_lomas.pk: almacenes.de(lomas).pk,
    }
    assert conteos.abierto(torre_arce.obra) == abierto
    assert abierto.renglones.count() == 1
    assert Conteo.objects.filter(estado=EstadoDeConteo.CAPTURANDO).count() == 3


def test_no_se_revierte_con_un_almacen_que_surte_a_varias_obras():
    uno, dos = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comparten(dos.obra, con=uno.obra)
    conteo = conteos.crear(dos.almacenista, dos.obra)
    aplicadas = set(MigrationRecorder(connection).applied_migrations())

    with pytest.raises(RuntimeError, match="surte a varias obras"):
        MigrationExecutor(connection).migrate([ANTES])

    assert set(MigrationRecorder(connection).applied_migrations()) == aplicadas
    assert conteos.abierto(uno.obra) == conteo
