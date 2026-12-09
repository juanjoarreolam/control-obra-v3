"""La ficha del lote: su manzana y su etapa, de los catálogos de la obra.

Los catálogos de manzanas y etapas son por obra y solo tienen nombre (único sin distinguir
mayúsculas); se dan de alta desde la ficha. Un lote está a lo más en una manzana y en una etapa,
y se cambian libremente, sin historial ni motivo. Un lote retirado conserva las suyas. Los
permisos los pregunta la pantalla (`Accion.EDITAR_LOTES`), no este módulo.

Para otras pantallas y apps:

- `manzanas(obra)` / `etapas(obra)`: el catálogo de la obra, por nombre en orden natural
  («Manzana 2» antes que «Manzana 10»).
- `nueva_manzana(obra, nombre)` / `nueva_etapa(obra, nombre)`: alta en el catálogo, o
  `FichaRechazada` si el nombre viene vacío o ya existe.
- `cambiar(lote, manzana=, etapa=)`: la ficha de un lote.
- `lotes_de_la_obra(obra, manzana=, etapa=)`: los lotes de todos los presupuestos de la obra,
  vigentes y retirados, con filtro por manzana y etapa (`SIN`: los que no tienen).
- `filtros(obra, datos)`: los filtros por manzana y etapa de `?manzana=&etapa=`, para
  `lotes_de_la_obra` y las pantallas que filtran igual (el avance); `valor_del_filtro(filtro)`,
  lo que vuelve al formulario; `pasa(asignada_id, filtro)`, si una manzana o etapa pasa;
  `hay_filtro(etapa, manzana)`, si hay uno puesto: con él, lo sin lotes no se lee (ADR 0024).
- `agrupar_por(datos, manzanas=, etapas=)`: el «Agrupar por» de `?agrupar=` (uno de
  `AGRUPAR_POR`, los valores del selector); sin él, o si no es uno de ellos, etapa si la obra
  tiene etapas, si no manzana si tiene manzanas, si no ninguno.
- `por_clasificacion(filas, por, manzanas=, etapas=, lote=)`: las filas de lotes agrupadas por
  su etapa o su manzana (`presupuesto.agrupar.Grupo`), en el orden del catálogo y al final las
  sin etapa o sin manzana (`SIN_ETAPA`, `SIN_MANZANA`) y las que no tienen lote, una partida que
  una versión dejó fuera de ellos (`FUERA_DE_LOS_LOTES`); None con «ninguno» (la lista
  va plana). `lote(fila)` da el lote de cada fila (por omisión, `fila.lote`). Etapa y manzana no
  se anidan: se agrupa por una.
- `FiltroDeLotes(obra, datos)`: todo lo anterior junto, para una pantalla: los catálogos, el
  filtro y el «Agrupar por» de `datos` (`request.GET`, o nada para el valor por omisión),
  `pasa(lote)`, `grupos(filas)`, `de_lo_filtrado`, cómo se dice lo filtrado en un título, y
  `contexto`, lo que pide `templates/_filtro_de_lotes.html` y ese título.
  Las pantallas lo usan en lugar de llamar una por una a las funciones de arriba.

Las pantallas pintan el filtro con `templates/_filtro_de_lotes.html` y cada grupo con
`templates/_banda_de_grupo.html`; `presupuesto/lotes.html` es el ejemplo.
"""

from dataclasses import dataclass
from urllib.parse import urlencode

from django.db import IntegrityError, transaction

from cuentas import enviados
from obras.models import Obra
from presupuesto import vigente
from presupuesto.agrupar import Grupo, agrupar, orden_natural
from presupuesto.models import Etapa, Lote, Manzana, Presupuesto

# Filtro de `lotes_de_la_obra`: los lotes sin manzana o sin etapa.
SIN = "sin"

# Lo que ofrece el «Agrupar por» de las listas de lotes (`templates/_filtro_de_lotes.html`):
# cada valor con el texto de su opción.
AGRUPAR_POR = {"etapa": "Etapa", "manzana": "Manzana", "ninguno": "Ninguno"}

# El rótulo de los lotes sin manzana o sin etapa: el grupo, la opción del filtro y la ficha.
SIN_MANZANA = "Sin manzana"
SIN_ETAPA = "Sin etapa"
# El de lo que no va en ningún lote, en un presupuesto que sí los tiene.
FUERA_DE_LOS_LOTES = "Fuera de los lotes"
# Lo que dicen las pantallas de la obra con un filtro puesto si no queda nada que listar (ADR 0024).
SIN_PRESUPUESTOS_CON_LOTES = (
    "La obra no tiene presupuestos con lotes: la etapa y la manzana filtran solo lotes."
)


class FichaRechazada(Exception):
    """Algo de la ficha o de sus catálogos que no se puede guardar; el texto es para el usuario."""


def manzanas(obra: Obra) -> list[Manzana]:
    return _catalogo(Manzana, obra)


def etapas(obra: Obra) -> list[Etapa]:
    return _catalogo(Etapa, obra)


def nueva_manzana(obra: Obra, nombre: str) -> Manzana:
    return _nueva(Manzana, obra, nombre)


def nueva_etapa(obra: Obra, nombre: str) -> Etapa:
    return _nueva(Etapa, obra, nombre)


def cambiar(lote: Lote, *, manzana: Manzana | None, etapa: Etapa | None) -> None:
    obra_id = lote.renglon.presupuesto.obra_id
    for elegida in (manzana, etapa):
        if elegida is not None and elegida.obra_id != obra_id:
            raise FichaRechazada(f"«{elegida}» es de otra obra.")
    lote.manzana, lote.etapa = manzana, etapa
    lote.save(update_fields=["manzana", "etapa"])


@dataclass(frozen=True)
class FilaDeLote:
    lote: Lote
    presupuesto: Presupuesto
    retirado: bool


def lotes_de_la_obra(obra: Obra, *, manzana=None, etapa=None) -> list[FilaDeLote]:
    """Los lotes de la obra, presupuesto por presupuesto (`vigente.lista_de_presupuestos`, en su
    orden): de cada uno, los vigentes en el orden del árbol y después los retirados. `manzana` y
    `etapa` filtran: None, todas; `SIN`, las que no tienen; una manzana o etapa, solo esa."""
    filas = []
    for presupuesto in vigente.lista_de_presupuestos(obra).en_orden:
        filas += [FilaDeLote(lote, presupuesto, False) for lote in vigente.lotes(presupuesto)]
        filas += [
            FilaDeLote(lote, presupuesto, True) for lote in vigente.lotes_retirados(presupuesto)
        ]
    return [
        fila
        for fila in filas
        if pasa(fila.lote.manzana_id, manzana) and pasa(fila.lote.etapa_id, etapa)
    ]


def filtros(obra: Obra, datos) -> dict:
    """`{"manzana": filtro, "etapa": filtro}` de un formulario (`request.GET`): vacío o que no es
    del catálogo de la obra, None (todas); `SIN`, las que no tienen; o la de ese pk."""
    return {
        "manzana": _filtro(datos.get("manzana"), Manzana, obra),
        "etapa": _filtro(datos.get("etapa"), Etapa, obra),
    }


def valor_del_filtro(filtro) -> str:
    """El valor del filtro en el formulario: «» todas, `SIN` o el pk."""
    if filtro is None or filtro == SIN:
        return filtro or ""
    return str(filtro.pk)


def pasa(asignada_id, filtro) -> bool:
    """¿Pasa el filtro una manzana o etapa asignada (su pk, o None si no tiene)?"""
    if filtro is None:
        return True
    if filtro == SIN:
        return asignada_id is None
    return asignada_id == filtro.pk


def hay_filtro(etapa, manzana) -> bool:
    """¿Hay un filtro de etapa o de manzana puesto? Son solo de lotes (ADR 0024): con uno puesto,
    lo que no tiene lotes, como la urbanización, no se lee."""
    return etapa is not None or manzana is not None


def agrupar_por(datos, *, manzanas: list[Manzana], etapas: list[Etapa]) -> str:
    elegido = datos.get("agrupar")
    if elegido in AGRUPAR_POR:
        return elegido
    if etapas:
        return "etapa"
    return "manzana" if manzanas else "ninguno"


def por_clasificacion(
    filas, por: str, *, manzanas: list[Manzana], etapas: list[Etapa], lote=lambda f: f.lote
) -> list[Grupo] | None:
    if por not in ("etapa", "manzana"):
        return None
    catalogo, sin = (etapas, SIN_ETAPA) if por == "etapa" else (manzanas, SIN_MANZANA)
    nombres = {c.pk: c.nombre for c in catalogo}

    def clave(fila):
        suyo = lote(fila)
        return FUERA_DE_LOS_LOTES if suyo is None else getattr(suyo, f"{por}_id")

    return agrupar(
        filas,
        clave,
        etiqueta=lambda c: FUERA_DE_LOS_LOTES if c == FUERA_DE_LOS_LOTES else nombres.get(c, sin),
        orden=[*nombres, None, FUERA_DE_LOS_LOTES],
    )


class FiltroDeLotes:
    """El filtro por etapa y manzana (`?etapa=&manzana=`) y el «Agrupar por» (`?agrupar=`) de una
    lista de lotes de la obra, con sus catálogos. `datos`: el `request.GET` de la pantalla; sin
    él, nada filtrado y el «Agrupar por» por omisión (`agrupar_por`).

    - `etapas`, `manzanas`: los catálogos; `elegidos`: `filtros(obra, datos)`; `agrupar`: el
      «Agrupar por».
    - `pasa(lote)`: si el lote pasa el filtro de etapa y de manzana.
    - `grupos(filas, lote=)`: `por_clasificacion` según el «Agrupar por» (None con «ninguno»).
    - `filtrado`: la consulta que lleva el filtro a otra pantalla (el «Agrupar por», solo si se
      eligió).
    - `de_lo_filtrado`: cómo se dice lo filtrado en un título (vacío, sin filtro).
    - `contexto`: lo que pide `templates/_filtro_de_lotes.html`, y `de_lo_filtrado`."""

    def __init__(self, obra: Obra, datos=None):
        datos = datos if datos is not None else {}
        self.etapas = etapas(obra)
        self.manzanas = manzanas(obra)
        self.elegidos = filtros(obra, datos)
        self.agrupar = agrupar_por(datos, manzanas=self.manzanas, etapas=self.etapas)
        valores = {clave: valor_del_filtro(filtro) for clave, filtro in self.elegidos.items()}
        self._valores = dict(valores)
        if datos.get("agrupar") == self.agrupar:
            valores["agrupar"] = self.agrupar
        self.filtrado = urlencode({k: v for k, v in valores.items() if v})

    def pasa(self, lote: Lote) -> bool:
        return pasa(lote.etapa_id, self.elegidos["etapa"]) and pasa(
            lote.manzana_id, self.elegidos["manzana"]
        )

    def grupos(self, filas, *, lote=lambda fila: fila.lote) -> list[Grupo] | None:
        return por_clasificacion(
            filas, self.agrupar, manzanas=self.manzanas, etapas=self.etapas, lote=lote
        )

    @property
    def de_lo_filtrado(self) -> str:
        """«de la Etapa 1», «de la manzana M1», «de la Etapa 1, manzana M1», «de la Etapa 1, sin
        manzana», «de los lotes sin etapa» o «de los lotes sin etapa ni manzana»; sin filtro,
        vacío."""
        por = [("etapa", self.elegidos["etapa"]), ("manzana", self.elegidos["manzana"])]
        nombradas = [_con_su_palabra(que, f.nombre) for que, f in por if f not in (None, SIN)]
        sin = [que for que, f in por if f == SIN]
        sin_ellas = [f"sin {' ni '.join(sin)}"] if sin else []
        if nombradas:
            return "de la " + ", ".join([*nombradas, *sin_ellas])
        return f"de los lotes {sin_ellas[0]}" if sin_ellas else ""

    @property
    def contexto(self) -> dict:
        return {
            "de_lo_filtrado": self.de_lo_filtrado,
            "etapas": self.etapas,
            "manzanas": self.manzanas,
            "etapa": self._valores["etapa"],
            "manzana": self._valores["manzana"],
            "sin": SIN,
            "agrupar": self.agrupar,
            "opciones_de_agrupar": AGRUPAR_POR.items(),
            "filtrado": self.filtrado,
        }


def _con_su_palabra(que: str, nombre: str) -> str:
    """El nombre del catálogo, que es libre, con su palabra si no la trae: «manzana M1», pero
    «Manzana 3» y «Etapa 1»."""
    return nombre if que in nombre.lower() else f"{que} {nombre}"


def _catalogo(modelo, obra: Obra) -> list:
    return sorted(modelo.objects.filter(obra=obra), key=lambda c: orden_natural(c.nombre))


def _filtro(valor, modelo, obra: Obra):
    if valor == SIN:
        return SIN
    return _de(modelo, obra, valor) if valor else None


def _de(modelo, obra: Obra, pk):
    if (leido := enviados.entero(pk)) is None:
        return None
    return modelo.objects.filter(obra=obra, pk=leido).first()


def _nueva(modelo, obra: Obra, nombre: str):
    nombre = " ".join((nombre or "").split())
    que = modelo._meta.verbose_name
    if not nombre:
        raise FichaRechazada(f"Escribe el nombre de la {que}.")
    if len(nombre) > modelo._meta.get_field("nombre").max_length:
        raise FichaRechazada(f"El nombre de la {que} es demasiado largo.")
    try:
        with transaction.atomic():
            return modelo.objects.create(obra=obra, nombre=nombre)
    except IntegrityError:
        raise FichaRechazada(f"La {que} «{nombre}» ya existe en {obra}.") from None
