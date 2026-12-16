"""Publicar deja al día las estadísticas de Postgres de los renglones de versión (spec #544): sin
ellas, Postgres estima ~1 renglón para la versión nueva y la consulta de las partidas vigentes
pasa del tope de una consulta del web (`gunicorn.conf.py`) el minuto siguiente a la publicación.

Es el único archivo donde publicar corre su `ANALYZE` (el `conftest.py` raíz lo apaga en las
demás pruebas), y deja las cifras de la tabla como las encontró (`_pg_class_como_estaba`)."""

import json
import logging
from contextlib import contextmanager

import pytest
from django.db import InterfaceError, connection, connections

from obras.tests.utiles import crear_obra
from presupuesto import publicacion, versiones
from presupuesto.models import RenglonDeVersion
from presupuesto.tests.utiles import con_cimentacion_y_losas, publicar_sintetico

pytestmark = pytest.mark.django_db

_TABLA = RenglonDeVersion._meta.db_table
# La tabla y sus índices: `ANALYZE` reescribe las cifras de todos.
_SUS_CIFRAS = (
    "SELECT oid, relpages, reltuples, relallvisible FROM pg_class WHERE oid = %(tabla)s::regclass "
    "OR oid IN (SELECT indexrelid FROM pg_index WHERE indrelid = %(tabla)s::regclass) ORDER BY oid"
)


def _cifras(conexion=connection) -> list[tuple]:
    """Lo que `pg_class` dice de la tabla y de sus índices: (oid, páginas, filas, visibles)."""
    with conexion.cursor() as cursor:
        cursor.execute(_SUS_CIFRAS, {"tabla": _TABLA})
        return cursor.fetchall()


@contextmanager
def _pg_class_como_estaba():
    """Al salir, `pg_class` dice de la tabla lo que decía al entrar. `ANALYZE` escribe ahí sus
    páginas y sus filas en el lugar, fuera de la transacción: el rollback de la prueba deshace
    `pg_stats`, pero no eso, y la base de `--reuse-db` se quedaría con las cifras de una tabla a
    media prueba (como con el autovacuum de #495). Se devuelven por otra conexión, que confirma
    sola; el usuario de la base de pruebas es superusuario, en local y en el CI."""
    otra = connections.create_connection("default")
    try:
        antes = _cifras(otra)
        yield
        with otra.cursor() as cursor:
            cursor.executemany(
                "UPDATE pg_class SET relpages = %s, reltuples = %s, relallvisible = %s "
                "WHERE oid = %s",
                [(*cifras, oid) for oid, *cifras in antes],
            )
    finally:
        otra.close()


@pytest.fixture(autouse=True)
def _sin_estadisticas_al_publicar(db, monkeypatch):
    """En lugar de la del `conftest.py` raíz, que apaga el análisis: aquí publicar sí analiza. El
    aviso a control de obra, el otro `on_commit` de publicar, se apaga: aquí correría con el rol
    sin permisos de la prueba y anotaría su propia falla; lo vigila `test_aviso_al_publicar.py`."""
    monkeypatch.setattr(publicacion, "_avisar_a_control_de_obra", lambda version, quien: None)
    with _pg_class_como_estaba():
        yield


def _estimacion(version) -> int:
    """Cuántos renglones de la versión estima Postgres, sin contarlos."""
    plan = json.loads(RenglonDeVersion.objects.filter(version=version).explain(format="json"))
    return plan[0]["Plan"]["Plan Rows"]


def _reales(version) -> int:
    return RenglonDeVersion.objects.filter(version=version).count()


def _analizar() -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"ANALYZE {connection.ops.quote_name(_TABLA)}")


def _con_solo_su_version_base_analizada(obra):
    """Publica la versión base de un presupuesto en la obra y deja las estadísticas de la tabla
    como si Postgres solo conociera esa versión (el `--reuse-db` puede traer otras): las que tenía
    antes de la publicación que la prueba vigila."""
    base = publicar_sintetico(obra, con_cimentacion_y_losas(1))
    _analizar()
    return base


def test_publicar_deja_a_postgres_estimando_los_renglones_de_la_version_nueva(
    django_capture_on_commit_callbacks,
):
    obra = crear_obra()
    _con_solo_su_version_base_analizada(obra)

    with django_capture_on_commit_callbacks(execute=True):
        nueva = publicar_sintetico(obra, con_cimentacion_y_losas(4))

    assert nueva.numero == 2
    assert _reales(nueva) > 40  # Control: con renglones de sobra para distinguirla de ~1.
    assert _reales(nueva) * 0.8 <= _estimacion(nueva) <= _reales(nueva) * 1.2


def test_publicar_la_version_base_de_un_presupuesto_nuevo_tambien_las_actualiza(
    django_capture_on_commit_callbacks,
):
    _con_solo_su_version_base_analizada(crear_obra("Con el presupuesto de antes"))

    with django_capture_on_commit_callbacks(execute=True):
        base = publicar_sintetico(crear_obra(), con_cimentacion_y_losas(4))

    assert base.numero == 1
    assert _reales(base) > 40
    assert _reales(base) * 0.8 <= _estimacion(base) <= _reales(base) * 1.2


def _sin_la_tabla(monkeypatch) -> None:
    """Una falla de la base: la tabla no existe."""
    monkeypatch.setattr(publicacion, "_TABLA_DE_RENGLONES", "presupuesto_tabla_que_no_existe")


def _sin_conexion(monkeypatch) -> None:
    """Una falla que no es `DatabaseError`: la conexión no da cursor."""

    class SinCursor:
        def cursor(self):
            raise InterfaceError("connection already closed")

    monkeypatch.setattr(publicacion, "connection", SinCursor())


@pytest.mark.parametrize("falla", [_sin_la_tabla, _sin_conexion])
def test_si_el_analisis_falla_la_version_queda_vigente_y_se_avisa_en_la_bitacora(
    falla, django_capture_on_commit_callbacks, caplog, monkeypatch
):
    obra = crear_obra()
    base = _con_solo_su_version_base_analizada(obra)
    with django_capture_on_commit_callbacks() as llamadas:
        nueva = publicar_sintetico(obra, con_cimentacion_y_losas(4))

    # La falla llega ya guardada la publicación, como en producción: al correr el `on_commit`.
    falla(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="presupuesto.publicacion"):
        for llamada in llamadas:
            llamada()

    assert llamadas  # Control: el análisis sí se intentó.
    assert versiones.vigente_de(base.presupuesto) == nueva
    avisos = [r for r in caplog.records if r.name == "presupuesto.publicacion"]
    assert [r.levelno for r in avisos] == [logging.WARNING]
    assert "estadísticas" in avisos[0].getMessage()


def test_si_postgres_se_salta_la_tabla_por_falta_de_permiso_su_aviso_llega_a_la_bitacora(
    django_capture_on_commit_callbacks, caplog
):
    """Sin permiso sobre la tabla, `ANALYZE` no falla: Postgres responde con un WARNING y se la
    salta. El rol va dentro de la transacción de la prueba: se deshace al terminar."""
    obra = crear_obra()
    base = _con_solo_su_version_base_analizada(obra)
    with django_capture_on_commit_callbacks() as llamadas:
        nueva = publicar_sintetico(obra, con_cimentacion_y_losas(4))

    with connection.cursor() as cursor:
        cursor.execute("CREATE ROLE co_prueba_sin_permiso_de_analizar NOLOGIN")
        cursor.execute("SET LOCAL ROLE co_prueba_sin_permiso_de_analizar")
    with caplog.at_level(logging.WARNING, logger="presupuesto.publicacion"):
        for llamada in llamadas:
            llamada()
    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")

    assert llamadas
    assert versiones.vigente_de(base.presupuesto) == nueva
    # Control: de verdad se la saltó; Postgres sigue estimando ~1 renglón para la nueva.
    assert _estimacion(nueva) < _reales(nueva) * 0.2
    avisos = [r for r in caplog.records if r.name == "presupuesto.publicacion"]
    assert [r.levelno for r in avisos] == [logging.WARNING]
    assert "estadísticas" in avisos[0].getMessage()
    assert _TABLA in avisos[0].getMessage()
    assert "WARNING" in avisos[0].getMessage()  # La severidad con que lo dijo Postgres.


def test_las_cifras_de_la_tabla_quedan_como_estaban():
    antes = _cifras()

    with _pg_class_como_estaba():
        publicar_sintetico(crear_obra(), con_cimentacion_y_losas(3))
        _analizar()
        assert _cifras() != antes  # Control: el análisis sí las cambió.

    assert _cifras() == antes
