"""Qué almacén surte a cada obra (ADR 0039): el dueño de `Almacen` y de `ObraDelAlmacen`, la liga.

    de(obra) -> Almacen                   # el que la surte; si no tiene, se lo da
    obras(almacen) -> [Obra]              # a las que surte, por nombre
    comparte(obra) -> bool                # su almacén surte a más de una
    dar_a(obras)                          # uno propio a cada una que no tiene; repetirlo no
                                          # hace nada
    nombre_libre(nombre) -> str           # él, o «X (2)», «X (3)»… si otro almacén ya lo tiene
    representa(obra, insumo) -> Insumo | None  # la ficha de su clave ante la obra; solo lee
    fijar(insumos) -> {insumo_pk: (almacen_pk, clave)}  # con sus ligas y fichas tomadas

Toda obra tiene exactamente un almacén y nace con el suyo, con su nombre (`al_nacer_una_obra`, la
señal de `Obra` que conecta `AlmacenConfig`). A la que llega sin él (creada con `bulk_create`, o
por la versión anterior mientras se despliega) se lo dan `de` y `fijar` la primera vez que se
necesita.

Los insumos son de una obra; aquí se le llama **ficha** al de una obra: la descripción, la unidad y
el costo de Opus de una clave en ella. Lo que comparten las obras de un almacén es la existencia de
la clave, no la ficha. **La que representa** a una clave ante una obra es la de esa obra; si no la
tiene, la de pk menor entre las obras de su almacén. El libro usa la misma regla al leer.

**Candados** (ADR 0010, enmienda del 2026-12-29). `fijar` es el primer paso de la unidad de trabajo
del almacén (`libro.unidad_de_trabajo`): toma **compartidas** (`FOR SHARE`) la liga de la obra de
cada insumo y su ficha, así que nadie cambia de almacén a la obra ni la unidad de Opus de la ficha
mientras se opera, y dos movimientos no se esperan ahí. No importa `almacen.libro`: el libro lo
importa a él.
"""

from django.db import IntegrityError, connection, transaction
from django.db.models import Case, Q, When

from almacen.models import Almacen, ObraDelAlmacen
from obras.models import Obra
from presupuesto.models import Insumo

_INTENTOS = 10  # de dar un almacén, si otro va tomando el nombre libre


def de(obra) -> Almacen:
    """El almacén que surte a la obra; si no tiene, se lo da."""
    if (almacen := _el_de(obra)) is None:
        dar_a([obra])
        almacen = _el_de(obra)
    return almacen


def obras(almacen) -> list[Obra]:
    """Las obras a las que surte el almacén, por nombre."""
    return list(Obra.objects.filter(en_su_almacen__almacen=almacen).order_by("nombre"))


def comparte(obra) -> bool:
    """¿El almacén de la obra surte a alguna otra?"""
    las_demas = ObraDelAlmacen.objects.filter(almacen__surte__obra=obra).exclude(obra=obra)
    return las_demas.exists()


def dar_a(obras) -> None:
    """Le da un almacén propio, con su nombre, a cada obra que no tiene. Si el nombre ya lo tiene
    otro almacén, el siguiente libre (`nombre_libre`). Si dos lo intentan a la vez, queda uno, y
    nunca un almacén que no surte a nadie."""
    for obra in obras:
        for intento in range(1, _INTENTOS + 1):
            if ObraDelAlmacen.objects.filter(obra=obra).exists():
                break
            try:
                with transaction.atomic():
                    almacen = Almacen.objects.create(nombre=nombre_libre(obra.nombre))
                    ObraDelAlmacen.objects.create(obra=obra, almacen=almacen)
                break
            except IntegrityError:  # otro tomó el nombre, o le dio el suyo a la obra
                if intento == _INTENTOS:
                    raise


def nombre_libre(nombre: str) -> str:
    """`nombre` o, si ya lo tiene un almacén, el primero libre de «nombre (2)», «nombre (3)»…"""
    ocupados = set(
        Almacen.objects.filter(nombre__startswith=nombre).values_list("nombre", flat=True)
    )
    libre, n = nombre, 1
    while libre in ocupados:
        n += 1
        libre = f"{nombre} ({n})"
    return libre


def representa(obra, insumo) -> Insumo | None:
    """La ficha de la clave de `insumo` ante la obra: la suya o, si no la tiene, la de pk menor
    entre las obras de su almacén. None si ninguna la tiene. No da de alta nada."""
    las_del_almacen = Obra.objects.filter(en_su_almacen__almacen__surte__obra=obra)
    fichas = Insumo.objects.filter(Q(obra=obra) | Q(obra__in=las_del_almacen), clave=insumo.clave)
    return fichas.order_by(*la_que_representa(obra)).first()


def la_que_representa(obra) -> tuple:
    """El orden en que las fichas de una clave la representan ante la obra: la suya y luego por
    pk. Para `order_by`; lo comparten `representa` y las lecturas del libro."""
    return Case(When(obra=obra, then=0), default=1), "pk"


def fijar(insumos) -> dict[int, tuple[int, str]]:
    """El almacén y la clave de cada insumo (None se ignora), con la liga de su obra y su ficha
    tomadas en `FOR SHARE` hasta el fin de la transacción, por obra y por pk. Quien cambia la liga
    o la ficha espera; quien espera a que la cambien lee la que quedó. Django no sabe pedir
    `FOR SHARE`: por eso es SQL, y por eso revisa que haya una transacción, sin la que el candado
    se soltaría al terminar la consulta sin dar error."""
    if not connection.in_atomic_block:
        raise RuntimeError("almacenes.fijar toma candados: va dentro de una transacción.")
    pks = {insumo.pk for insumo in insumos if insumo is not None}
    if not pks:
        return {}
    fijados = _fijar(pks)
    if faltan := pks - fijados.keys():  # su obra aún no tiene almacén
        dar_a(Obra.objects.filter(insumos__in=faltan).distinct().order_by("pk"))
        fijados = _fijar(pks)
    if faltan := pks - fijados.keys():
        raise RuntimeError(f"Los insumos {sorted(faltan)} no existen o su obra no tiene almacén.")
    return fijados


def al_nacer_una_obra(sender, instance, created, raw, **_) -> None:
    """La señal (`post_save` de `Obra`): la obra nueva nace con su almacén. `raw` es una carga de
    datos, que trae los suyos."""
    if created and not raw:
        dar_a([instance])


def _el_de(obra) -> Almacen | None:
    return Almacen.objects.filter(surte__obra=obra).first()


def _fijar(pks) -> dict[int, tuple[int, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT i.id, s.almacen_id, i.clave
            FROM presupuesto_insumo i
            JOIN almacen_obradelalmacen s ON s.obra_id = i.obra_id
            WHERE i.id = ANY(%s)
            ORDER BY s.obra_id, i.id
            FOR SHARE OF s, i
            """,
            [sorted(pks)],
        )
        return {pk: (almacen, clave) for pk, almacen, clave in cursor.fetchall()}
