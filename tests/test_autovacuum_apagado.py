"""Autovacuum no pasa por la base de pruebas (#495): si pasa mientras una prueba tiene filas sin
confirmar, deja la tabla con páginas y 0 filas, y el planificador arma ciclos anidados sin índice
que tardan minutos. El `django_db_setup` del `conftest.py` raíz lo apaga tabla por tabla; esta
guarda vigila que ninguna se quede fuera, también una que llegue con una migración nueva.

Por lo mismo, publicar un presupuesto no corre su `ANALYZE` en las pruebas (spec #544): lo apaga
la fixture `_sin_estadisticas_al_publicar` del mismo `conftest.py`."""

import pytest
from django.db import connection

from obras.tests.utiles import crear_obra
from presupuesto.tests.utiles import publicar_sintetico

pytestmark = pytest.mark.django_db


def _paginas_y_filas(tabla: str) -> tuple[int, float]:
    """Lo que `ANALYZE` escribe de la tabla en `pg_class`, fuera de la transacción."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT relpages, reltuples FROM pg_class WHERE relname = %s", [tabla])
        return cursor.fetchone()


def test_publicar_no_analiza_los_renglones_de_version_en_las_pruebas(
    django_capture_on_commit_callbacks,
):
    antes = _paginas_y_filas("presupuesto_renglondeversion")

    with django_capture_on_commit_callbacks(execute=True) as llamadas:
        publicar_sintetico(crear_obra())

    assert llamadas  # Control: publicar sí dejó algo para después del commit.
    assert _paginas_y_filas("presupuesto_renglondeversion") == antes


def _tablas_y_autovacuum() -> dict[str, bool]:
    """{tabla de usuario: si autovacuum la puede tocar}, leído de `pg_stat_user_tables` y de las
    opciones de cada tabla en `pg_class`."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT s.relname, c.reloptions FROM pg_stat_user_tables s "
            "JOIN pg_class c ON c.oid = s.relid WHERE c.relkind = 'r'"
        )
        return {
            tabla: "autovacuum_enabled=false" not in (opciones or [])
            for tabla, opciones in cursor.fetchall()
        }


def test_ninguna_tabla_de_la_base_de_pruebas_tiene_autovacuum_encendido():
    tablas = _tablas_y_autovacuum()

    assert {"presupuesto_lote", "presupuesto_renglondeversion", "cuentas_rol"} <= set(tablas)
    assert [tabla for tabla, encendido in tablas.items() if encendido] == []


def test_una_tabla_a_la_que_se_le_quita_la_opcion_se_ve_encendida():
    # El ALTER va dentro de la transacción de la prueba: se deshace al terminar.
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE presupuesto_lote RESET (autovacuum_enabled)")

    tablas = _tablas_y_autovacuum()

    assert [tabla for tabla, encendido in tablas.items() if encendido] == ["presupuesto_lote"]
