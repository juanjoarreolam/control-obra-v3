"""El tipo de un presupuesto (glosario, ADR 0024): de vivienda el que tiene nivel de
lotificación y de urbanización el que no. No se captura: se deduce de los lotes (spec #525).

- `TipoDePresupuesto` (`VIVIENDA` o `URBANIZACION`): su valor («vivienda», «urbanizacion») es lo
  que viaja en un formulario, en la URL (`?tipo=vivienda`), en un selector de CSS y en una marca
  `data-`; su `label` («Vivienda», «Urbanización»), lo que se lee en la pantalla. Cambiar el
  texto visible no toca lo demás. No se guarda: no hay migración.
- `Presupuesto.tipo`, la regla, y `Presupuesto.nombre_con_tipo`, «Prototipo Edificio A ·
  Vivienda»: así se muestra un presupuesto en listas y opciones.
- `en_orden(presupuestos) -> list`: los presupuestos en el orden en que se muestran en toda la
  app, la vivienda antes que la urbanización y, dentro de cada tipo, por nombre en orden natural.
- `lugares(presupuestos) -> {pk: lugar}`: el lugar de cada uno en ese orden, para ordenar por
  presupuesto lo que no es una lista de presupuestos (los lotes de varios, los renglones de una
  estimación de subcontrato).
- `agrupados(presupuestos) -> list[Grupo]`: los presupuestos por su tipo, en ese mismo orden; solo
  los tipos que haya. `grupo.clave` es el tipo y `grupo.etiqueta`, su texto en pantalla; en un
  `<select>`, un `<optgroup label="{{ grupo.etiqueta }}">`.
  `agrupados(filas, del_presupuesto=itemgetter(0))` agrupa lo de cada presupuesto (las secciones de
  un paso de elegir partida); su encabezado de tipo, `presupuesto/_encabezado_de_tipo.html`.
  `por_tipo(filas) -> (vivienda, urbanización)`: lo de cada presupuesto (algo con `.presupuesto`)
  partido por su tipo, sin reordenarlo: Avance y Cumplimiento leen aparte cada tipo (ADR 0024).
  `en_cada_tipo(grupos)`, esos grupos con los dos tipos siempre; `el_que_falta(grupos)`, el
  tipo con el que una obra de un solo tipo pasaría a traer los dos (los dos, al publicar: spec
  #525, puntos 7 y 8).
- `vigente.lista_de_presupuestos(obra)`: los presupuestos vigentes de la obra ya en ese orden,
  agrupados y con si la obra trae los dos tipos, en una consulta: la puerta de toda lista de
  presupuestos de una obra (`tests/test_un_solo_orden_de_presupuestos.py`).
- `vigente.presupuestos(obra).traen_los_dos_tipos()`: si la obra trae de los dos entre sus
  presupuestos vigentes, en una consulta (`models.Presupuestos`). Los rótulos y agrupaciones
  por tipo solo salen con los dos: una obra de un solo tipo se ve como antes.
- `COMPARTEN`: la línea que dice qué es de toda la obra y qué se lee aparte. Las plantillas la
  piden con `{% rotulo "comparten" %}` (`presupuesto/templatetags/rotulos.py`).
- `DE_TODA_LA_OBRA`: el rótulo bajo el título de las pantallas de toda la obra (compras, almacén,
  nómina, reporte de costo), solo con los dos tipos. Las plantillas lo piden con
  `{% de_toda_la_obra obra %}` (`rotulos.py`) y, fuera de una plantilla (el Excel), se pide a
  `vigente.de_toda_la_obra(obra)`, la única copia de «si trae los dos, el rótulo».
"""

from collections.abc import Callable, Iterable
from operator import attrgetter
from typing import Any

from django.db import models

from presupuesto.agrupar import Grupo, agrupar, orden_natural


class TipoDePresupuesto(models.TextChoices):
    """El valor viaja (formulario, URL, CSS, marcas `data-`); la etiqueta se lee."""

    VIVIENDA = "vivienda", "Vivienda"
    URBANIZACION = "urbanizacion", "Urbanización"


VIVIENDA = TipoDePresupuesto.VIVIENDA
URBANIZACION = TipoDePresupuesto.URBANIZACION
TIPOS = tuple(TipoDePresupuesto)  # en este orden se muestran

COMPARTEN = (
    "Comparten almacén, bolsa, nómina y reporte de costo; el avance y el programa se leen aparte."
)
DE_TODA_LA_OBRA = "De toda la obra: vivienda y urbanización"


def _el_mismo(presupuesto):
    return presupuesto


def agrupados(
    presupuestos: Iterable,
    *,
    del_presupuesto: Callable[[Any], Any] = _el_mismo,
    ya_en_orden: bool = False,
) -> list[Grupo]:
    """Los presupuestos (algo con `.tipo` y `.nombre`) agrupados por tipo: vivienda y después
    urbanización, cada grupo en el orden natural de los nombres; un tipo sin presupuestos no
    sale, así que hay más de un grupo solo si vienen de los dos tipos.

    Con `del_presupuesto`, las filas son lo de cada presupuesto y `del_presupuesto(fila)` lo da:
    las secciones de un paso de elegir partida, `(presupuesto, posiciones, grupos)` con
    `del_presupuesto=itemgetter(0)` (`vigente.posiciones_por_etiqueta`). La plantilla pinta el
    encabezado de cada tipo con `presupuesto/_encabezado_de_tipo.html`, que sale solo con los
    dos. Para partir lo de cada presupuesto (algo con `.presupuesto`) en dos listas sin
    reordenarlo, `por_tipo`. Con `ya_en_orden`, lo que llega ya salió de `en_orden` y no se
    vuelve a ordenar (la lectura, `vigente.lista_de_presupuestos`)."""
    filas = presupuestos
    if not ya_en_orden:
        filas = en_orden(presupuestos, del_presupuesto=del_presupuesto)
    return agrupar(
        filas,
        lambda fila: del_presupuesto(fila).tipo,
        etiqueta=lambda tipo: tipo.label,
        orden=TIPOS,
    )


def en_orden(presupuestos: Iterable, *, del_presupuesto: Callable[[Any], Any] = _el_mismo) -> list:
    """Los presupuestos en el orden en que se muestran, el único de la app: la vivienda antes que
    la urbanización y, dentro de cada tipo, por nombre en orden natural («Prototipo 2» antes que
    «Prototipo 10»). La regla vive aquí; `agrupados`, lo mismo en grupos. Toda lista de los
    presupuestos de una obra se pide a `vigente.lista_de_presupuestos(obra)`, que ya los trae así
    (`tests/test_un_solo_orden_de_presupuestos.py`); aquí llega quien ordena otra cosa: los
    presupuestos de unos lotes o de unos renglones, que no son todos los de la obra.
    Con `del_presupuesto`, como en `agrupados`: las filas son lo de cada presupuesto."""

    def lugar(fila) -> tuple:
        suyo = del_presupuesto(fila)
        return TIPOS.index(suyo.tipo), orden_natural(suyo.nombre)

    return sorted(presupuestos, key=lugar)


def lugares(presupuestos: Iterable) -> dict[int, int]:
    """{pk del presupuesto: su lugar en el orden común (`en_orden`) entre esos presupuestos}, para
    ordenar por presupuesto lo que no es una lista de presupuestos: los lotes de varios
    (`vigente.lugares_de_los_lotes`), los renglones de una estimación de subcontrato. Pueden
    llegar repetidos y de varias obras; dos del mismo tipo y nombre (de obras distintas) quedan
    por su pk, lleguen como lleguen."""
    distintos = {presupuesto.pk: presupuesto for presupuesto in presupuestos}
    por_pk = sorted(distintos.values(), key=attrgetter("pk"))
    return {presupuesto.pk: lugar for lugar, presupuesto in enumerate(en_orden(por_pk))}


def por_tipo(filas: Iterable) -> tuple[list, list]:
    """Lo de cada presupuesto (cualquier cosa con su `.presupuesto`), partido en lo de vivienda y
    lo de urbanización según `presupuesto.tipo`, cada uno en el orden en que venía: se leen aparte
    (ADR 0024)."""
    vivienda, urbanizacion = [], []
    for fila in filas:
        (vivienda if fila.presupuesto.tipo == VIVIENDA else urbanizacion).append(fila)
    return vivienda, urbanizacion


def en_cada_tipo(grupos: Iterable[Grupo]) -> list[Grupo]:
    """Los grupos de `agrupados` (los de la lectura, `lista.agrupados`) con los dos tipos aunque
    alguno no traiga presupuestos (su grupo sin filas): lo que la obra ya tiene, al publicar, dice
    «ninguno» en el tipo que falta. No ordena ni agrupa otra vez."""
    por_su_tipo = {grupo.clave: grupo for grupo in grupos}
    return [por_su_tipo.get(tipo, Grupo(tipo, tipo.label, [])) for tipo in TIPOS]


def el_que_falta(grupos: Iterable[Grupo]) -> TipoDePresupuesto | None:
    """El tipo con el que la obra pasaría a traer los dos: el otro, si sus grupos (`agrupados`)
    son de un solo tipo; None si no hay ninguno o ya son de los dos."""
    tipos = {grupo.clave for grupo in grupos}
    if len(tipos) != 1:
        return None
    (falta,) = set(TIPOS) - tipos
    return falta
