"""Lo que comparten las pruebas de dos envíos a la vez de las cuotas de mano de obra y de la nómina
semanal (spec #92, ticket #101)."""

from collections.abc import Callable

import pytest
from django.db import IntegrityError, models


def choca_el_primer_guardado(
    monkeypatch: pytest.MonkeyPatch, modelo: type[models.Model], cual: Callable
) -> list:
    """El primer `save` de `modelo` choca con «otra restricción», que no es la fila de otro
    envío; los demás guardan como siempre. Da la lista donde queda `cual(fila)` de la que chocó."""
    original = modelo.save
    chocadas = []

    def chocar_la_primera_vez(self, *args, **kwargs):
        if not chocadas:
            chocadas.append(cual(self))
            raise IntegrityError("otra restricción")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(modelo, "save", chocar_la_primera_vez)
    return chocadas
