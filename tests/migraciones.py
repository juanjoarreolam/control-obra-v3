"""Las pruebas de una migración: la base como estaba antes de ella, con sus modelos de entonces
para ponerle lo que había, y migrada otra vez al salir. Vive en la raíz de las pruebas porque la
usan varias apps.

    como_antes(antes) -> apps   # context manager; `antes`, (app, migración)
"""

import contextlib

from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@contextlib.contextmanager
def como_antes(antes: tuple[str, str]):
    """La base en la migración `antes`, y sus modelos de entonces; al salir, migrada otra vez hasta
    la última de cada app, aunque la prueba falle o una migración se niegue a revertirse a medio
    camino: también las de otras apps que la ida deshizo por depender de lo que `antes` quita. Para
    las pruebas de las migraciones, que son transaccionales."""
    ejecutor = MigrationExecutor(connection)
    ultimas = ejecutor.loader.graph.leaf_nodes()
    try:
        ejecutor.migrate([antes])
        yield MigrationExecutor(connection).loader.project_state([antes]).apps
    finally:
        MigrationExecutor(connection).migrate(ultimas)
