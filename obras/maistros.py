"""El catálogo de maistros mayores de la constructora (ADR 0015).

    de_la_obra(obra) -> QuerySet[Maistro]   # los activos en la obra, por nombre: los que se eligen
    del_formulario(obra, valor) -> Maistro | None  # el del pk que manda un selector de la obra
    todos() -> QuerySet[Maistro]            # activos primero, por nombre, con sus obras
    dar_de_alta(quien, nombre, categoria=, obras=) -> Maistro
    cambiar(maistro, nombre=, categoria=, activo=, obras=, entre=)  # `entre`: las obras que
                                             # quien cambia puede tocar; las demás se quedan

Un maistro está en varias obras a la vez, sin historial, y no tiene usuario en la app. La baja
es lógica (`activo` falso): ya no se elige en ninguna obra, pero lo capturado con él se queda;
quitarlo de una obra lo quita solo de esa. `MaistroRechazado` dice por qué no se guardó. Quién
mantiene el catálogo lo decide la pantalla de maistros (`nomina`, con `nomina.maistros`); si un
maistro sirve para una captura, `avance.capturas`.
"""

from django.db import transaction

from cuentas import enviados
from obras.models import Maistro, Obra


class MaistroRechazado(Exception):
    """No se guarda el maistro; el mensaje es para quien lo intentó."""


def de_la_obra(obra: Obra):
    return Maistro.objects.filter(activo=True, obras=obra).order_by("nombre", "pk")


def del_formulario(obra: Obra, valor) -> Maistro | None:
    """El maistro del pk que manda un selector (texto), entre los de la obra, también de baja; None
    si viene vacío, no existe o es de otra obra, sin distinguirlos. Si sirve (no está de baja) lo
    dice quien lo usa."""
    return enviados.elegido(Maistro.objects.filter(obras=obra), valor)


def todos():
    return Maistro.objects.order_by("-activo", "nombre", "pk").prefetch_related("obras")


@transaction.atomic
def dar_de_alta(quien, nombre: str, *, categoria: str = "", obras=()) -> Maistro:
    maistro = Maistro.objects.create(
        nombre=_nombre(nombre), categoria=(categoria or "").strip(), creado_por=quien
    )
    maistro.obras.set(obras)
    return maistro


@transaction.atomic
def cambiar(maistro: Maistro, *, nombre: str, categoria: str = "", activo: bool, obras, entre):
    """Guarda nombre, categoría y si está activo, y deja al maistro en `obras` de entre las de
    `entre`; en las obras fuera de `entre` sigue como estaba."""
    maistro.nombre = _nombre(nombre)
    maistro.categoria = (categoria or "").strip()
    maistro.activo = activo
    maistro.save(update_fields=["nombre", "categoria", "activo"])
    entre = {obra.pk for obra in entre}
    elegidas = {obra.pk for obra in obras} & entre
    actuales = set(maistro.obras.values_list("pk", flat=True))
    maistro.obras.set((actuales - entre) | elegidas)


def _nombre(nombre: str) -> str:
    nombre = " ".join((nombre or "").split())
    if not nombre:
        raise MaistroRechazado("Escribe el nombre del maistro.")
    return nombre
