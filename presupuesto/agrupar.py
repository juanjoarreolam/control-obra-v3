"""Agrupar renglones de una pantalla: el helper común, el tipo de grupo único y la clave de orden
natural (spec #329). Vive en presupuesto, la capa más baja que alcanzan todas las apps.

- `agrupar(filas, clave, *, etiqueta=str, orden=None, subtotal=None) -> list[Grupo]`:
  `clave(fila)` dice el grupo de cada fila (cualquier valor que sirva de llave de dict; None
  también es una clave). Sin `orden`, los grupos salen en el orden de primera aparición; con
  `orden` (una secuencia de claves: el orden del árbol, el de los lotes, el catálogo ya ordenado),
  primero los de `orden` en ese orden y después los que no están en él, por primera aparición
  (así lo «sin manzana», con clave None, queda al final). Una clave de `orden` sin filas no sale.
  Las filas de un grupo que no son consecutivas se juntan bajo su primera aparición y conservan
  su orden de entrada. `etiqueta(clave)` da el texto de la banda. `subtotal(filas_del_grupo)`,
  si se da, calcula el monto del pie de cada grupo: pásalo solo cuando el usuario puede ver el
  monto que suma (ver costos, ver la bolsa); sin él, `Grupo.subtotal` es None y el pie no sale.
- `Grupo(clave, etiqueta, filas, subtotal=None, subgrupos=())`, con `cuenta` (cuántas filas).
  `subtotal` es el monto del pie: un `Decimal` con `agrupar`; la explosión de insumos lo arma con
  sus `presupuesto.explosion.Importes` (a salario base y a salario real), que pinta su propio pie
  (`presupuesto/_subtotal_de_la_explosion.html`).
  `subgrupos`, si el grupo se parte en otro nivel (la partida en sus lotes,
  `presupuesto.por_partida`): sus filas agrupadas otra vez; `filas` sigue trayéndolas todas.
- `orden_natural(texto)`: clave de `sorted` que compara los números como números y lo demás sin
  distinguir mayúsculas: «Manzana 2» antes que «Manzana 10».
- `por_etiqueta(filas, presupuesto, *, etiqueta=...) -> list[Grupo]`: partidas o posiciones de
  un presupuesto agrupadas por etiqueta de ubicación (nivel o área), con el rótulo de lo sin
  etiqueta decidido por ese presupuesto. La única agrupación por etiqueta de la app (las hojas de
  avance y del programa, el programa en masa, los selectores de partida, el alcance y la
  estimación de subcontrato, el catálogo de cobro). Ver su docstring.
- `sin_etiqueta(con_lotes)` (`TODO_EL_EDIFICIO`, `SIN_AREA`): el rótulo único de lo que no tiene
  etiqueta. En una plantilla, `partida.etiqueta_o_rotulo` o `posicion.etiqueta_o_rotulo` (la
  etiqueta o este rótulo; nada en la partida sin etiqueta que quedó fuera de los lotes, que se
  ubica «Fuera de los lotes» con `presupuesto/_ubicacion_de_la_partida.html`) o
  `{% rotulo "todo_el_edificio" %}` (`rotulos`) evitan escribirlo a mano.

En la plantilla, cada grupo es un `<tbody data-grupo="{{ grupo.etiqueta }}">` con la banda de
`templates/_banda_de_grupo.html` arriba y, si lleva subtotal, la misma banda con `pie=True` abajo
(ver el comentario del parcial). La lista de lotes de la obra (`presupuesto/lotes.html`) es el
ejemplo; para agrupar lotes por etapa o manzana, `ficha_del_lote.por_clasificacion`.
"""

import re
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from operator import attrgetter
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from presupuesto.explosion import Importes
    from presupuesto.models import Presupuesto

_NUMEROS = re.compile(r"(\d+)")

TODO_EL_EDIFICIO = "Todo el edificio"  # sin etiqueta, en un presupuesto con lotes
SIN_AREA = "Sin área"  # sin etiqueta, en uno sin lotes (urbanización)


@dataclass(frozen=True)
class Grupo:
    clave: Any
    etiqueta: str
    filas: list
    subtotal: "Decimal | Importes | None" = None
    subgrupos: tuple = ()

    @property
    def cuenta(self) -> int:
        return len(self.filas)


def agrupar(
    filas: Iterable,
    clave: Callable[[Any], Hashable],
    *,
    etiqueta: Callable[[Any], str] = str,
    orden: Sequence[Hashable] | None = None,
    subtotal: Callable[[list], Decimal] | None = None,
) -> list[Grupo]:
    por_clave: dict[Hashable, list] = {}
    for fila in filas:
        por_clave.setdefault(clave(fila), []).append(fila)
    claves = list(por_clave)
    if orden is not None:
        dadas = [c for c in dict.fromkeys(orden) if c in por_clave]
        claves = dadas + [c for c in claves if c not in dadas]
    return [
        Grupo(
            c,
            etiqueta(c),
            por_clave[c],
            subtotal(por_clave[c]) if subtotal is not None else None,
        )
        for c in claves
    ]


def orden_natural(texto: str) -> tuple:
    """Los bloques de letras y de números del texto; los números, como números."""
    bloques = _NUMEROS.split(texto.casefold())
    return tuple(int(b) if i % 2 else b for i, b in enumerate(bloques))


def sin_etiqueta(con_lotes: bool) -> str:
    """El rótulo de lo que no tiene etiqueta de ubicación: «Todo el edificio» en un presupuesto
    con lotes, «Sin área» en uno sin lotes. El único: las plantillas lo piden con
    `etiqueta_o_rotulo` o con `{% rotulo %}` (`presupuesto/templatetags/rotulos.py`)."""
    return TODO_EL_EDIFICIO if con_lotes else SIN_AREA


def por_etiqueta(
    filas: Iterable,
    presupuesto: "Presupuesto",
    *,
    etiqueta: Callable[[Any], str] = attrgetter("etiqueta"),
) -> list[Grupo]:
    """Las filas agrupadas por su etiqueta de ubicación (spec #329).

    - `filas`: partidas de control (`PartidaDeControl`), posiciones (`vigente.Posicion`, cuya
      etiqueta es la de la partida que manda) o cualquier fila de la que `etiqueta(fila)` dé la
      etiqueta («» si no tiene). Que lleguen en el orden del árbol (`vigente.partidas`,
      `vigente.posiciones`): los grupos salen en el de primera aparición, que así es el de las
      etiquetas del presupuesto vigente (`vigente.etiquetas`).
    - `presupuesto`: el de las filas, todas suyas (cada pantalla agrupa un presupuesto a la vez).
      Elige el rótulo de lo sin etiqueta: tiene lotes el presupuesto con nivel de lotificación
      (`CONTEXT.md`). Nadie le dice a la agrupación si tiene lotes: ni la hoja por su lote ni la
      primera fila por sus partidas (`posicion.con_lotes` es falso en la posición cuya única
      partida quedó fuera de los lotes: #550, #609 y el catálogo de cobro cayeron ahí).
    - Lo que no tiene etiqueta es un grupo más, siempre al final, con el rótulo único
      (`sin_etiqueta`), también en las hojas de avance y del programa, aunque en el árbol del
      lote salga primero (la cimentación, de todo el edificio, antes que PB). En un presupuesto
      con lotes, también la partida sin etiqueta que quedó fuera de los lotes va bajo «Todo el
      edificio»: el grupo es por etiqueta, no por ubicación (su `etiqueta_o_rotulo` es «»).

    Cada `Grupo` lleva `clave` = la etiqueta («» para lo sin etiqueta), `etiqueta` = el texto de
    la banda (la etiqueta o el rótulo), `filas` en su orden de entrada y `cuenta`. En una tabla,
    cada grupo es un `<tbody data-grupo>` con `templates/_banda_de_grupo.html`; en una lista
    plegable, un `<details data-grupo>` por grupo (`programa/en_masa.html`)."""
    grupos = sin_clave_al_final(agrupar(filas, lambda fila: etiqueta(fila) or ""))
    if grupos and not grupos[-1].clave:
        con_lotes = presupuesto.nivel_de_lotificacion is not None
        grupos[-1] = replace(grupos[-1], etiqueta=sin_etiqueta(con_lotes))
    return grupos


def sin_clave_al_final(grupos: list[Grupo]) -> list[Grupo]:
    """Los grupos en su orden, con los de clave vacía (None, «»: lo sin etiqueta, lo fuera de
    los lotes) al final."""
    return [g for g in grupos if g.clave] + [g for g in grupos if not g.clave]
