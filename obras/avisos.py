"""Bandeja de avisos: lo que compras, dirección, almacén o quien pidió algo deben saber.

Vive en `obras` (la capa más baja que conoce la obra) para que cualquier app de arriba avise
sin que `obras` la conozca. Para emitir uno:

    from obras import avisos

    avisos.avisar(obra, "R-12 rebasa el saldo por requisitar en 2 renglones",
                  a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
                  de=request.user, enlace=reverse(...), abre=ve_todas_las_requisiciones)
    avisos.avisar(obra, "Compras rechazó «Cemento» de R-12: …", a=[requisicion.pedida_por])

- `a_quienes_puedan`: los usuarios que pueden alguna de esas acciones en la obra **al emitirlo**
  (lo decide `cuentas.permisos`; la regla de no autorizar lo propio no aplica a enterarse). Quien
  gane el permiso después no recibe los avisos viejos.
- `a`: usuarios concretos. Se pueden combinar; nadie lo recibe dos veces.
- `de`: quien hizo lo que generó el aviso; nunca se lo manda a sí mismo.
- `asunto`: lo que se repite, p. ej. el aviso diario de obra sin programa. El nuevo reemplaza,
  en la bandeja de cada destinatario, a los de la obra con ese asunto que aún no leyó; el que
  ya nadie tiene en su bandeja se borra. Lo leído se queda. Cuando lo que se avisaba ya se
  resolvió, `retirar(obra, asunto)` quita los de ese asunto que nadie ha leído.
- `abre`: la pregunta del emisor «¿este destinatario abre la pantalla del enlace en la obra?»,
  `(usuario, obra) -> bool`, del module de acceso de su app (p. ej. `BOLSA.abre`). Los
  destinatarios no cambian: quien la abre recibe el aviso con su enlace y quien no, el mismo
  aviso sin él: la liga solo le llega a quien abre la pantalla a la que lleva (#277). Un
  `enlace` sin `abre` es un error de programación (`ValueError`), aunque no quede a quién
  avisar; sin enlace no hace falta (`exigir_la_pregunta`, para el emisor que debe fallar antes de
  cambiar algo). `obras` no pregunta a ninguna app: la pregunta llega hecha.
- **Lo que es de varias obras** (un conteo o un ajuste del almacén que las surte, un traspaso):
  `avisar_en(obras, …)`, donde `enlace` es una función de la obra. A cada quien le llega una sola
  vez y por una obra suya, con la liga de esa.
- El texto no lleva montos: lo lee gente que quizá no ve costos.
- Sin obra (`obra=None`): un aviso que no es de una obra, como los de dirección al restablecer
  una contraseña, al dar o quitar un rol en todas las obras, al dar de baja a quien tiene
  Dirección, al reactivar a quien conserva un rol que autoriza o al agregarle una autorización a
  un rol (`obras.asignaciones`). Solo a usuarios
  concretos (`a`), sin `a_quienes_puedan` ni `enlace` (`ValueError`), y sin asunto. En la
  bandeja dice «General».

Para leer: `bandeja(usuario)` (más nuevo primero), `sin_leer(usuario)`, `marcar_leido(usuario,
recibido)` y `marcar_leidos(usuario)`. Quien ya no tiene rol en la obra deja de ver sus avisos; los
que no son de una obra, mientras tenga algún rol.
"""

from collections.abc import Callable, Iterable

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from cuentas import permisos
from cuentas.acciones import Accion
from obras.models import Aviso, AvisoRecibido, Obra


@transaction.atomic
def avisar(
    obra: Obra | None,
    texto: str,
    *,
    a: Iterable = (),
    a_quienes_puedan: Iterable[Accion] = (),
    enlace: str = "",
    de=None,
    asunto: str = "",
    abre: Callable[[object, Obra], bool] | None = None,
) -> Aviso | None:
    """Pone el aviso en la bandeja de sus destinatarios. Sin destinatarios no crea nada.

    Un `enlace` sin `abre` no se emite: `ValueError` al entrar, antes de buscar a quién avisar.
    Con `abre`, quien no abre la pantalla del enlace lo recibe sin él (en un `Aviso` aparte);
    devuelve el que lleva el enlace, o el otro si nadie la abre.

    Los roles de los candidatos se leen en una consulta y `abre` los contesta de memoria: en
    una petición, la de ella; fuera, la de un ámbito que dura lo que dura el aviso.

    Sin obra, solo a `a`: con `a_quienes_puedan`, `enlace` o `asunto`, `ValueError`."""
    exigir_la_pregunta(enlace, abre)
    a_quienes_puedan = list(a_quienes_puedan)
    if obra is None and (a_quienes_puedan or enlace or asunto):
        raise ValueError(
            "Un aviso sin obra va solo a usuarios concretos (`a`), sin enlace ni asunto: no hay "
            "obra donde preguntar permisos."
        )
    with permisos.ambito():
        destinatarios = {u.pk: u for u in a}
        if a_quienes_puedan:
            for usuario in permisos.quienes_tienen(a_quienes_puedan, obra, excepto=de):
                destinatarios.setdefault(usuario.pk, usuario)
        if de is not None:
            destinatarios.pop(de.pk, None)
        if not destinatarios:
            return None
        if asunto:
            _retirar(obra, asunto, usuarios=destinatarios)
        abren = {pk for pk, usuario in destinatarios.items() if not enlace or abre(usuario, obra)}
    emitidos = []
    for liga, pks in ((enlace, abren), ("", destinatarios.keys() - abren)):
        if pks:
            aviso = Aviso.objects.create(obra=obra, texto=texto, enlace=liga, de=de, asunto=asunto)
            AvisoRecibido.objects.bulk_create(
                AvisoRecibido(aviso=aviso, usuario_id=pk) for pk in sorted(pks)
            )
            emitidos.append(aviso)
    return emitidos[0]


@transaction.atomic
def avisar_en(
    obras: Iterable[Obra],
    texto: str,
    *,
    a: Iterable = (),
    a_quienes_puedan: Iterable[Accion] = (),
    enlace: Callable[[Obra], str] | None = None,
    de=None,
    abre: Callable[[object, Obra], bool] | None = None,
) -> None:
    """`avisar` de algo que es de varias obras: nadie lo recibe dos veces, y a cada quien le llega
    por una de ellas, que es la que dice su bandeja y la de la liga (`enlace(obra)`).

    `obras` (al menos una) va en el orden de preferencia: la del documento y luego las demás. A
    quien puede alguna de `a_quienes_puedan`, le llega por la primera donde puede; a los de `a`,
    por la primera donde ven la obra. Con `abre`, antes que esas, por la primera de ellas donde abre
    la pantalla: la liga solo le sirve ahí. Quien no ve ninguna lo recibe por la primera, y como en
    `avisar` no lo verá mientras no tenga rol en ella.

    Un `enlace` sin `abre` es `ValueError`, como en `avisar`."""
    exigir_la_pregunta(enlace, abre)
    obras, a_quienes_puedan = list(obras), list(a_quienes_puedan)
    with permisos.ambito():
        quienes, suyas = {}, {}  # por su pk: la persona y las obras por las que le puede llegar
        for usuario in a:
            if de is None or usuario.pk != de.pk:
                quienes[usuario.pk] = usuario
                suyas[usuario.pk] = [
                    o for o in obras if permisos.tiene(usuario, Accion.VER_OBRA, o)
                ]
        # Quien además está en `a` ve la obra donde puede algo: ya la tenía, y repetirla no cambia
        # cuál es la primera.
        for obra in obras if a_quienes_puedan else ():
            for usuario in permisos.quienes_tienen(a_quienes_puedan, obra, excepto=de):
                quienes[usuario.pk] = usuario
                suyas.setdefault(usuario.pk, []).append(obra)
        por_obra = {obra.pk: [] for obra in obras}
        for pk, usuario in quienes.items():
            donde = suyas[pk] or obras[:1]
            abren = (o for o in donde if abre is not None and abre(usuario, o))
            por_obra[next(abren, donde[0]).pk].append(usuario)
        for obra in obras:
            if por_obra[obra.pk]:
                liga = enlace(obra) if enlace else ""
                avisar(obra, texto, a=por_obra[obra.pk], enlace=liga, de=de, abre=abre)


def exigir_la_pregunta(
    enlace: str | Callable[[Obra], str] | None, abre: Callable[[object, Obra], bool] | None
) -> None:
    """`ValueError` si hay `enlace` (la liga, o la función que la da para cada obra) y no `abre`:
    la liga de un aviso solo le llega a quien abre la pantalla a la que lleva (#277). Para el
    emisor que avisa después de cambiar algo, y debe fallar antes, también si al final no avisa a
    nadie."""
    if enlace and abre is None:
        raise ValueError(
            "Un aviso con enlace necesita la pregunta de su pantalla (`abre`): la liga solo le "
            "llega a quien la abre."
        )


@transaction.atomic
def retirar(obra: Obra, asunto: str) -> None:
    """Quita de la bandeja de todos los avisos de la obra con ese asunto que aún no leyeron (lo
    que avisaban ya se resolvió); el que ya nadie tiene se borra. Lo leído se queda."""
    _retirar(obra, asunto)


def _retirar(obra: Obra, asunto: str, usuarios=None) -> None:
    recibidos = AvisoRecibido.objects.filter(
        aviso__obra=obra, aviso__asunto=asunto, leido_en__isnull=True
    )
    if usuarios is not None:
        recibidos = recibidos.filter(usuario__in=usuarios)
    recibidos.delete()
    Aviso.objects.filter(obra=obra, asunto=asunto, recibidos__isnull=True).delete()


def bandeja(usuario) -> QuerySet[AvisoRecibido]:
    """Los avisos de `usuario` en las obras donde aún tiene algún rol, y los que no son de una obra
    mientras tenga alguno, el más nuevo primero."""
    if not getattr(usuario, "is_authenticated", False):
        return AvisoRecibido.objects.none()
    recibidos = AvisoRecibido.objects.filter(usuario=usuario).select_related("aviso__obra")
    recibidos = permisos.filtrar(
        usuario, Accion.VER_OBRA, recibidos, campo="aviso__obra", sin_obra=True
    )
    return recibidos.order_by("-aviso__creado_en", "-aviso__pk")


def sin_leer(usuario) -> int:
    return bandeja(usuario).filter(leido_en__isnull=True).count()


def marcar_leido(usuario, recibido: AvisoRecibido) -> None:
    AvisoRecibido.objects.filter(pk=recibido.pk, usuario=usuario, leido_en__isnull=True).update(
        leido_en=timezone.now()
    )


def marcar_leidos(usuario) -> None:
    AvisoRecibido.objects.filter(usuario=usuario, leido_en__isnull=True).update(
        leido_en=timezone.now()
    )


def contexto(request) -> dict:
    """Procesador de contexto: el número de avisos sin leer para la barra de `base.html`."""
    return {"avisos_sin_leer": sin_leer(request.user) if hasattr(request, "user") else 0}
