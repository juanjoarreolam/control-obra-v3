"""El catálogo de maistros mayores de la constructora (ADR 0015).

    de_la_obra(obra) -> QuerySet[Maistro]   # los activos en la obra, por nombre: los que se eligen
    del_formulario(obra, valor) -> Maistro | None  # el del pk que manda un selector de la obra
    todos() -> QuerySet[Maistro]            # activos primero, por nombre, con sus obras
    homonimos(nombre) -> list[Maistro]      # los que ya se llaman igual, sin contar mayúsculas ni
                                             # acentos: el alta los dice, no los impide
    dar_de_alta(quien, nombre, categoria=, obras=) -> Maistro
    cambiar(quien, maistro, nombre=, categoria=, activo=, obras=, entre=)  # `entre`: las obras
                                             # que quien cambia puede tocar; las demás se quedan
    tambien_esta(obras) -> str               # el rechazo de cambiar sus datos sin permiso en
                                             # todas sus obras
    nombre_limpio(nombre) -> str             # como se guardan: el nombre con un espacio entre
    categoria_limpia(categoria) -> str       # palabras, la categoría sin espacios a los lados

Un maistro está en varias obras a la vez, sin historial, y no tiene usuario en la app. La baja
es lógica (`activo` falso): ya no se elige en ninguna obra, pero lo capturado con él se queda;
quitarlo de una obra lo quita solo de esa. Su nombre, su categoría y su baja (o su reactivación)
son los mismos en todas sus obras: los cambia solo quien puede tocar todas las obras donde está en
ese momento; quien puede tocar solo algunas, solo lo pone o lo quita en ellas. Guarda solo su
último cambio, con quién y cuándo (ADR 0015). `MaistroRechazado` dice por qué no se guardó. Quién
mantiene el catálogo, y en qué obras, lo decide la pantalla de maistros (`nomina`, con
`nomina.maistros`): este module no revisa permisos. Si un maistro sirve para una captura,
`avance.capturas`.

Candados (ADR 0010, enmienda del 2026-12-21): al maistro lo bloquea solo `cambiar`, solo su fila y
con `FOR NO KEY UPDATE`, como único candado: no frena las capturas de avance ni la nómina, que
solo lo leen. Quien lo cambia lee ya tomadas la fila y sus obras, así que quien lo renombra
mientras otro lo pone en otra obra espera y ya lo lee ahí, y dos que cambian sus obras a la vez
se forman y quedan los dos cambios.
"""

import unicodedata

from django.db import transaction
from django.utils import timezone

from cuentas import enviados
from obras.models import Maistro, Obra


class MaistroRechazado(Exception):
    """No se guarda el maistro; el mensaje es para quien lo intentó. `campo`: el dato que lo
    causó («nombre»), o None si es de todo el maistro (sus obras)."""

    def __init__(self, mensaje: str, *, campo: str | None = "nombre"):
        super().__init__(mensaje)
        self.campo = campo


def de_la_obra(obra: Obra):
    return Maistro.objects.filter(activo=True, obras=obra).order_by("nombre", "pk")


def del_formulario(obra: Obra, valor) -> Maistro | None:
    """El maistro del pk que manda un selector (texto), entre los de la obra, también de baja; None
    si viene vacío, no existe o es de otra obra, sin distinguirlos. Si sirve (no está de baja) lo
    dice quien lo usa."""
    return enviados.elegido(Maistro.objects.filter(obras=obra), valor)


def todos():
    return Maistro.objects.order_by("-activo", "nombre", "pk").prefetch_related("obras")


def homonimos(nombre: str) -> list[Maistro]:
    """Los del catálogo con ese nombre, sin contar mayúsculas, acentos ni espacios de más, en el
    orden de `todos` y con sus obras."""
    buscado = _sin_acentos(nombre)
    return [maistro for maistro in todos() if _sin_acentos(maistro.nombre) == buscado]


@transaction.atomic
def dar_de_alta(quien, nombre: str, *, categoria: str = "", obras=()) -> Maistro:
    maistro = Maistro.objects.create(
        nombre=_nombre(nombre), categoria=categoria_limpia(categoria), creado_por=quien
    )
    maistro.obras.set(obras)
    return maistro


@transaction.atomic
def cambiar(
    quien,
    maistro: Maistro,
    *,
    nombre: str | None = None,
    categoria: str | None = None,
    activo: bool | None = None,
    obras,
    entre,
) -> None:
    """Guarda nombre, categoría y si está activo (None: no se toca), y deja al maistro en `obras`
    de entre las de `entre`; en las obras fuera de `entre` sigue como estaba. Si algo cambió de
    verdad (sus datos o sus obras), `quien` y ahora quedan como su último cambio; un envío igual
    a lo que ya tiene no los mueve.

    Sus datos son de todas sus obras: si alguno cambia (ya limpio, contra lo que dice la fila
    tomada) y está en alguna obra fuera de `entre`, `MaistroRechazado` (`tambien_esta`, sin
    campo) sin guardar nada, tampoco sus obras. Uno sin ninguna obra lo cambia quien sea.

    Toma la fila del maistro (ADR 0010) y lee sus obras ya tomada: compara contra lo que dice en
    ese momento, no contra lo que leyó quien abrió la ficha."""
    tomado = Maistro.objects.select_for_update(no_key=True, of=("self",)).get(pk=maistro.pk)
    actuales = set(tomado.obras.values_list("pk", flat=True))
    datos = {
        "nombre": tomado.nombre if nombre is None else _nombre(nombre),
        "categoria": tomado.categoria if categoria is None else categoria_limpia(categoria),
        "activo": tomado.activo if activo is None else activo,
    }
    cambian = any(getattr(tomado, campo) != valor for campo, valor in datos.items())
    entre = {obra.pk for obra in entre}
    fuera = actuales - entre
    if cambian and fuera:
        raise MaistroRechazado(
            tambien_esta(Obra.objects.filter(pk__in=fuera).order_by("nombre", "pk")), campo=None
        )
    quedan = fuera | ({obra.pk for obra in obras} & entre)
    for campo, valor in datos.items():
        setattr(maistro, campo, valor)
    campos = list(datos)
    if cambian or quedan != actuales:
        maistro.cambiado_por, maistro.cambiado_en = quien, timezone.now()
        campos += ["cambiado_por", "cambiado_en"]
    maistro.save(update_fields=campos)
    maistro.obras.set(quedan)


def tambien_esta(obras) -> str:
    """El rechazo de cambiar el nombre, la categoría o la baja de un maistro que también está en
    `obras`, las que no toca quien lo intentó."""
    nombres = ", ".join(obra.nombre for obra in obras)
    return (
        f"También está en {nombres}: su nombre, su categoría y su baja los cambia quien mantiene "
        "los maistros en todas sus obras."
    )


def nombre_limpio(nombre: str | None) -> str:
    """El nombre como se guarda: sin espacios a los lados y con uno solo entre palabras. Vacío
    queda vacío (`dar_de_alta` y `cambiar` lo rechazan)."""
    return " ".join((nombre or "").split())


def categoria_limpia(categoria: str | None) -> str:
    """La categoría como se guarda: sin espacios a los lados."""
    return (categoria or "").strip()


def _sin_acentos(nombre: str) -> str:
    separado = unicodedata.normalize("NFKD", nombre_limpio(nombre))
    return "".join(c for c in separado if not unicodedata.combining(c)).casefold()


def _nombre(nombre: str) -> str:
    nombre = nombre_limpio(nombre)
    if not nombre:
        raise MaistroRechazado("Escribe el nombre del maistro.")
    return nombre
