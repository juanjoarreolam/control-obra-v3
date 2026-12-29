"""Avisos de lo que es del almacén y no de una obra: un ajuste, un conteo, el faltante de un
traspaso.

    from almacen import avisos_del_almacen

    avisos_del_almacen.avisar(obra, texto, a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES], de=quien,
                              enlace=lambda obra: ..., abre=AJUSTES.abre)

Es `obras.avisos.avisar` para un almacén que surte a varias obras. Un aviso cuelga de una obra y en
la bandeja solo lo ve quien tiene un rol en ella: avisar una vez por obra le llegaría repetido a
quien está en dos, y avisar solo en la obra en que se hizo no le llegaría a quien solo está en otra.
Aquí cada persona recibe **uno solo**, colgado de una obra del almacén donde lo ve y abre su liga.

- `obra`: en la que se abrió o se pidió. Quien puede ahí lo recibe en ella; en un almacén de una
  sola obra, todos, igual que con `obras.avisos`.
- `a_quienes_puedan`: quienes pueden alguna de esas acciones en alguna de las obras del almacén.
  `a`: usuarios concretos.
- `enlace`: la liga vista desde una obra, `(obra) -> str`: la de cada persona es la de la suya.
- `abre`: la de `obras.avisos`, `(usuario, obra) -> bool`: ¿abre esa pantalla en esa obra?

La obra de cada persona es la primera (`obra` y luego las demás por nombre) donde puede lo que se le
avisa y abre la liga; si no hay, donde la abre; si no, donde puede; si no, donde tiene un rol.
"""

from collections.abc import Callable, Iterable

from almacen import almacenes
from cuentas import permisos
from cuentas.acciones import Accion
from obras import avisos
from obras.models import Obra


def avisar(
    obra: Obra,
    texto: str,
    *,
    a: Iterable = (),
    a_quienes_puedan: Iterable[Accion] = (),
    de=None,
    enlace: Callable[[Obra], str],
    abre: Callable[[object, Obra], bool],
) -> None:
    acciones = list(a_quienes_puedan)
    # `obra`, la primera: el orden es estable.
    obras = sorted(almacenes.obras_del_de(obra).order_by("nombre"), key=lambda o: o.pk != obra.pk)
    with permisos.ambito():
        destinatarios = {usuario.pk: usuario for usuario in a}
        pueden: set[tuple[int, int]] = set()  # (usuario, obra)
        for una in obras:
            for usuario in permisos.quienes_tienen(acciones, una, excepto=de):
                destinatarios.setdefault(usuario.pk, usuario)
                pueden.add((usuario.pk, una.pk))

        def la_suya(usuario) -> Obra:
            def que_tan_buena(una: Obra) -> tuple[bool, bool, bool]:
                puede, la_abre = (usuario.pk, una.pk) in pueden, abre(usuario, una)
                return la_abre and (puede or not acciones), la_abre, puede

            mejor = max(obras, key=que_tan_buena)  # con empate, la primera
            if any(que_tan_buena(mejor)):
                return mejor
            con_rol = (o for o in obras if permisos.puede(usuario, Accion.VER_OBRA, o))
            return next(con_rol, obra)

        por_obra: dict[Obra, list] = {}
        for usuario in destinatarios.values():
            por_obra.setdefault(la_suya(usuario), []).append(usuario)
        for una, suyos in (por_obra or {obra: []}).items():  # sin nadie, `avisos` lo decide
            avisos.avisar(una, texto, a=suyos, de=de, enlace=enlace(una), abre=abre)
