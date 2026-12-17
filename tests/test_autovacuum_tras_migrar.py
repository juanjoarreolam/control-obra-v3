"""Una prueba de migración borra y vuelve a crear tablas, y las nuevas llegan sin la opción de
`_sin_autovacuum` (`conftest.py`). Con `--dist loadfile`, un archivo con pruebas de las dos
clases corre entero en un proceso, así que lo que siga ahí vería esas tablas con autovacuum
encendido (`tests/test_autovacuum_apagado.py` lo vio en el CI). El teardown de cada prueba
transaccional se la vuelve a poner.

Las dos pruebas corren en este orden: pytest-django deja las transaccionales en el orden del
archivo, y `--dist loadfile` manda el archivo entero a un proceso."""

import pytest
from django.db import connection

from tests.migraciones import como_antes

# Regresar a la 0008 de obras deshace la 0001 de pagos, que crea `pagos_gastoindirecto`.
ANTES = ("obras", "0008_residente_de_la_obra")
RECREADA = "pagos_gastoindirecto"

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _encendidas() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'r' AND n.nspname = current_schema() "
            "AND NOT coalesce(c.reloptions @> '{autovacuum_enabled=false}', false) "
            "ORDER BY c.relname"
        )
        return [tabla for (tabla,) in cursor.fetchall()]


def test_ir_y_volver_de_una_migracion_deja_tablas_con_autovacuum_encendido():
    assert _encendidas() == []  # control: llega con todas apagadas

    with como_antes(ANTES):
        pass

    assert RECREADA in _encendidas()


def test_la_prueba_que_sigue_ve_todas_las_tablas_con_autovacuum_apagado():
    assert _encendidas() == []
