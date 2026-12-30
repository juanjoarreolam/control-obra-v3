"""Una familia de pantallas: las que comparten regla de entrada (spec #270).

Cada app declara las suyas en su module de acceso, y la vista, el menú, los atajos, la casa de
la obra y Pendientes le preguntan a ella:

    familia.abre(usuario, obra) -> bool                    # el menú, los botones y las ligas
    familia.edita(usuario, obra) -> bool                   # los controles
    familia.exigir(usuario, obra, *, envia=False) -> bool  # las vistas: 403 si no la abre, o si
                                                           # envía sin editarla; si la abre,
                                                           # ¿la edita?
    familia.exigir_en_una(usuario, obras, *, envia=False) -> bool  # como `exigir`, con el permiso
                                                           # en una de esas obras: lo que es de
                                                           # todas (el conteo de un almacén)
    familia.obras_donde_abre(usuario) -> QuerySet[Obra]    # en qué obras: Pendientes y las
                                                           # pantallas de General
    familia.abre_en_alguna(usuario) -> bool                # las ligas de General
    familia.exigir_en_alguna(usuario, *, envia=False) -> bool  # sus vistas: como `exigir`, con
                                                               # «en alguna obra» por «en esta»

Una facultad del administrador abre «en alguna obra» aunque aún no haya ninguna.

Las reglas se arman con `Con(*acciones)` (alguno de esos permisos en la obra), `Facultad(accion)`
(una del administrador: vale en cualquier obra) y `NADIE`, y se combinan con `|` (alguna) y `&`
(todas, en la misma obra). Una familia que depende de la de otra app usa su regla
(`otra.quien_abre`), siempre hacia abajo en las capas.

Todas preguntan sin la regla de autorizar lo propio (`cuentas.permisos.tiene`): sirven para
mostrar o dejar entrar. Autorizar sigue siendo `puede(..., autor=...)`, registro por registro.
"""

from collections.abc import Callable
from functools import reduce
from operator import and_, or_

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet

from cuentas.acciones import Accion
from cuentas.permisos import filtrar, puede, tiene
from obras.models import Obra


class Regla:
    """Quién, en qué obra: `en` para una obra y `obras` para todas a la vez, siempre de acuerdo."""

    def en(self, usuario, obra) -> bool:
        raise NotImplementedError

    def obras(self, usuario) -> QuerySet[Obra]:
        raise NotImplementedError

    def en_alguna(self, usuario) -> bool:
        return self.obras(usuario).exists()

    def __or__(self, otra: "Regla") -> "Regla":
        return _Alguna(self, otra)

    def __and__(self, otra: "Regla") -> "Regla":
        return _Todas(self, otra)


class Con(Regla):
    """Alguno de estos permisos de rol en la obra."""

    def __init__(self, *acciones: Accion):
        self.acciones = acciones

    def en(self, usuario, obra) -> bool:
        return any(tiene(usuario, accion, obra) for accion in self.acciones)

    def obras(self, usuario) -> QuerySet[Obra]:
        return reduce(
            or_, (filtrar(usuario, accion, Obra.objects.all(), "pk") for accion in self.acciones)
        )

    def __repr__(self) -> str:
        return f"Con({', '.join(a.name for a in self.acciones)})"


class Facultad(Regla):
    """Una facultad del administrador: no depende de la obra, así que vale en cualquiera."""

    def __init__(self, accion: Accion):
        self.accion = accion

    def en(self, usuario, obra) -> bool:
        return puede(usuario, self.accion)

    def obras(self, usuario) -> QuerySet[Obra]:
        return Obra.objects.all() if puede(usuario, self.accion) else Obra.objects.none()

    def en_alguna(self, usuario) -> bool:
        return puede(usuario, self.accion)

    def __repr__(self) -> str:
        return f"Facultad({self.accion.name})"


class _Nadie(Regla):
    def en(self, usuario, obra) -> bool:
        return False

    def obras(self, usuario) -> QuerySet[Obra]:
        return Obra.objects.none()

    def __repr__(self) -> str:
        return "NADIE"


NADIE = _Nadie()


class _Alguna(Regla):
    def __init__(self, *reglas: Regla):
        self.reglas = reglas

    def en(self, usuario, obra) -> bool:
        return any(regla.en(usuario, obra) for regla in self.reglas)

    def obras(self, usuario) -> QuerySet[Obra]:
        return reduce(or_, (regla.obras(usuario) for regla in self.reglas))

    def en_alguna(self, usuario) -> bool:
        return any(regla.en_alguna(usuario) for regla in self.reglas)

    def __repr__(self) -> str:
        return " | ".join(map(repr, self.reglas))


class _Todas(Regla):
    def __init__(self, *reglas: Regla):
        self.reglas = reglas

    def en(self, usuario, obra) -> bool:
        return all(regla.en(usuario, obra) for regla in self.reglas)

    def obras(self, usuario) -> QuerySet[Obra]:
        return reduce(and_, (regla.obras(usuario) for regla in self.reglas))

    def __repr__(self) -> str:
        return " & ".join(f"({regla!r})" for regla in self.reglas)


class Familia:
    """Las pantallas que comparten regla de entrada: quién las abre y quién las edita."""

    def __init__(self, nombre: str, *, abre: Regla, edita: Regla = NADIE):
        self.nombre = nombre
        self.quien_abre = abre
        self.quien_edita = edita

    def abre(self, usuario, obra) -> bool:
        return self.quien_abre.en(usuario, obra)

    def edita(self, usuario, obra) -> bool:
        return self.quien_edita.en(usuario, obra)

    def exigir(self, usuario, obra, *, envia: bool = False) -> bool:
        return _exigir(self.abre(usuario, obra), lambda: self.edita(usuario, obra), envia)

    def exigir_en_una(self, usuario, obras, *, envia: bool = False) -> bool:
        return _exigir(
            any(self.abre(usuario, obra) for obra in obras),
            lambda: any(self.edita(usuario, obra) for obra in obras),
            envia,
        )

    def obras_donde_abre(self, usuario) -> QuerySet[Obra]:
        return self.quien_abre.obras(usuario)

    def abre_en_alguna(self, usuario) -> bool:
        return self.quien_abre.en_alguna(usuario)

    def exigir_en_alguna(self, usuario, *, envia: bool = False) -> bool:
        return _exigir(
            self.abre_en_alguna(usuario), lambda: self.quien_edita.en_alguna(usuario), envia
        )

    def __repr__(self) -> str:
        return f"<Familia {self.nombre}>"


def _exigir(abre: bool, edita: Callable[[], bool], envia: bool) -> bool:
    """403 si no la abre, o si envía sin editarla; si la abre, si la edita (`edita()`)."""
    if not abre:
        raise PermissionDenied
    la_edita = edita()
    if envia and not la_edita:
        raise PermissionDenied
    return la_edita
