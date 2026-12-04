"""Qué tiene algo cargado: lotes y partidas de control que ya no se pueden rehacer ni quitar.

Las requisiciones (#36) y el avance (corte 3) viven en apps que `presupuesto` no puede conocer
(capas). Por eso cada una registra, en su `AppConfig.ready`, una **fuente de usos**: una función
que recibe las cosas por las que se pregunta (de `Lote` o de `PartidaDeControl`: un QuerySet o
una lista de filas ya leídas) y devuelve los pk de las que tienen algo cargado. Por eso una fuente
solo las usa para filtrar por ellas (`partida__in=…`), que acepta las dos formas; no las encadena
(`.filter`). El nombre de la fuente («requisiciones», «avance») sale en los mensajes de rechazo.
"""

from collections.abc import Callable, Iterable

from django.db.models import Model, QuerySet

FuenteDeUsos = Callable[[QuerySet | list], Iterable[int]]


class FuentesDeUsos:
    """Las fuentes registradas para un tipo de cosa (lotes, partidas de control)."""

    def __init__(self) -> None:
        self._fuentes: dict[str, FuenteDeUsos] = {}

    def registrar(self, nombre: str, fuente: FuenteDeUsos | None) -> None:
        """Declara qué cosas tienen algo cargado, p. ej. `"requisiciones"`. `None` la quita."""
        if fuente is None:
            self._fuentes.pop(nombre, None)
        else:
            self._fuentes[nombre] = fuente

    def de(
        self, cosas: QuerySet | list, *, su_consulta: QuerySet | None = None
    ) -> dict[Model, list[str]]:
        """Las de `cosas` con algo cargado y qué tienen, en el orden de `cosas`: un QuerySet o las
        ya leídas, que cada fuente filtra por su pk (`partida__in`). `su_consulta`: la que trae
        esas mismas cosas, si ya se leyeron y son muchas (todas las partidas de un presupuesto):
        las fuentes filtran con ella, como subconsulta, y no con el pk de cada una."""
        por_cuales = cosas if su_consulta is None else su_consulta
        usadas: dict[Model, list[str]] = {}
        for nombre, fuente in sorted(self._fuentes.items()):
            con_uso = set(fuente(por_cuales))
            for cosa in cosas:
                if cosa.pk in con_uso:
                    usadas.setdefault(cosa, []).append(nombre)
        return {cosa: usadas[cosa] for cosa in cosas if cosa in usadas}
