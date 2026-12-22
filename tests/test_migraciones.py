"""`tests.migraciones.como_antes` deja la base como la encontró: también las migraciones de otras
apps que la ida deshizo por depender de lo que la migración de `antes` quita, y las ya deshechas
cuando una se niega a revertirse a medio camino."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from tests.migraciones import como_antes

# Regresar a la 0009 de cobro deshace su 0010 y, porque depende de ella, la 0003 de programa.
ANTES = ("cobro", "0009_borrador_que_reemplaza_a_la_cancelada")
DE_OTRA_APP = ("programa", "0003_entregas")


def _aplicadas() -> set[tuple[str, str]]:
    return set(MigrationRecorder(connection).applied_migrations())


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_al_salir_vuelven_tambien_las_migraciones_de_otras_apps_que_la_ida_deshizo():
    with como_antes(ANTES):
        assert DE_OTRA_APP not in _aplicadas()  # control: la ida sí la deshizo

    assert DE_OTRA_APP in _aplicadas()
    ejecutor = MigrationExecutor(connection)
    assert ejecutor.migration_plan(ejecutor.loader.graph.leaf_nodes()) == []


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_si_una_migracion_se_niega_a_medio_camino_vuelven_las_que_ya_se_deshicieron(monkeypatch):
    deshacer = MigrationExecutor.unapply_migration

    def _se_niega_la_de_cobro(self, state, migration, fake=False):
        if migration.app_label == ANTES[0]:
            assert DE_OTRA_APP not in _aplicadas()  # control: esa ya se deshizo
            raise RuntimeError("no se revierte")
        return deshacer(self, state, migration, fake=fake)

    monkeypatch.setattr(MigrationExecutor, "unapply_migration", _se_niega_la_de_cobro)
    with pytest.raises(RuntimeError, match="no se revierte"), como_antes(ANTES):
        pytest.fail("la migración de cobro se revirtió")

    assert DE_OTRA_APP in _aplicadas()
