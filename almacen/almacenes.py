"""Los almacenes y las obras que surten (ADR 0038): el único lugar que los crea, los renombra y dice
cuál es el de cada obra.

    de(obra) -> Almacen                       # el que la surte: cada obra tiene uno y solo uno
    ligas(obras) -> {obra_pk: almacen_pk}     # el de cada una, para la unidad de trabajo
    solo_de(obra) -> QuerySet[Almacen]        # el suyo si no surte a otra obra; si no, vacío
    comun(obra) -> Almacen | None             # el suyo si surte también a otra; si no, None
    obras(almacen) -> list[Obra]              # las que surte, por nombre
    obras_del_de(obra) -> QuerySet[Obra]      # las que surte el suyo, también ella
    representante(obra, clave, ultimo)        # la expresión del insumo con que ve una clave
    nace_con(obra) -> Almacen                 # el suyo, al darla de alta (lo llama `almacen.apps`)
    compartir(obras) -> {obra_pk: almacen_pk} # `ligas`, sin que cambien hasta confirmar
    asegurar(obras) -> {obra_pk: almacen_pk}  # `ligas`, y le da el suyo a la que no tenga
    renombrar_con_la_obra(obra_pk, antes)     # tras renombrar la obra (también `almacen.apps`)

Un almacén puede surtir a varias obras; la **liga** (`ObraDelAlmacen`) dice cuál es el de cada una.
Los insumos son por obra, así que la misma clave es un insumo distinto en cada obra del almacén, y
todos comparten una sola existencia (`almacen.libro`).

**El insumo que representa a una clave ante una obra** es el suyo, si lo tiene; si no, el del
último movimiento de esa existencia. Así un renglón de existencias es uno por clave y, en un
almacén de una sola obra, siempre el insumo de esa obra.

**Nacer.** Dar de alta una obra crea su almacén, con su nombre, y la liga, en la transacción de
quien la da de alta (receptor de `Obra`; `bulk_create` no manda señales, y quien lo usa llama a
`nace_con`). Si el nombre ya lo lleva otro almacén, el siguiente libre: «Torre Norte (2)». La que
se haya dado de alta sin él (la versión anterior de la app, mientras se despliega la que trajo los
almacenes) lo recibe la primera vez que mueve material (`asegurar`).

**Renombrar.** Quien no comparte almacén no nota que existe: al renombrar la obra, el almacén que
surte solo a ella y todavía se llama como ella se renombra también. Con otro nombre, o compartido,
no se toca. Corre al confirmarse el cambio de la obra, en su propia transacción y con la fila del
almacén como único candado: nadie toma un almacén con una obra ya tomada (ADR 0010).
"""

import re
from itertools import count

from django.db import IntegrityError, connection, transaction
from django.db.models import BigIntegerField, Exists, F, OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce

from almacen.models import Almacen, ObraDelAlmacen
from obras.models import Obra
from presupuesto.models import Insumo

# Django no trae FOR SHARE. Por pk, como todo candado de estas filas (ADR 0010).
_LIGAS_COMPARTIDAS = f"""
SELECT obra_id, almacen_id FROM "{ObraDelAlmacen._meta.db_table}"
WHERE obra_id = ANY(%s) ORDER BY obra_id FOR SHARE
"""


def de(obra) -> Almacen:
    return Almacen.objects.get(ligas__obra=obra)


def ligas(obras) -> dict[int, int]:
    """El almacén (pk) que surte a cada una de `obras` (pks), en una consulta y por pk de obra."""
    return dict(
        ObraDelAlmacen.objects.filter(obra__in=obras)
        .order_by("obra_id")
        .values_list("obra_id", "almacen_id")
    )


def compartir(obras) -> dict[int, int]:
    """`ligas(obras)` tomadas `FOR SHARE`: hasta el fin de la transacción ninguna de esas obras
    cambia de almacén, y no estorba a quien también las comparte. Si alguien la está cambiando,
    espera y da la nueva."""
    with connection.cursor() as cursor:
        cursor.execute(_LIGAS_COMPARTIDAS, [sorted(obras)])
        return dict(cursor.fetchall())


def asegurar(obras) -> dict[int, int]:
    """`ligas(obras)`, dándole antes su almacén a la que no lo tenga. Si otro se lo da a la vez, se
    queda con el del otro."""
    suyas = ligas(obras)
    if sin := set(obras) - suyas.keys():
        for obra in Obra.objects.filter(pk__in=sin).order_by("pk"):
            try:
                with transaction.atomic():
                    nace_con(obra)
            except IntegrityError:
                if not ligas([obra.pk]):
                    raise
        suyas = ligas(obras)
    return suyas


def solo_de(obra) -> QuerySet[Almacen]:
    """El almacén de la obra si surte solo a ella; ninguno si lo comparte."""
    otras = ObraDelAlmacen.objects.filter(almacen=OuterRef("pk")).exclude(obra=obra)
    return Almacen.objects.filter(~Exists(otras), ligas__obra=obra)


def comun(obra) -> Almacen | None:
    """El almacén de la obra si surte también a otra; None si surte solo a ella. Es la única
    pregunta de «¿comparte almacén?»: lo que cambia en las pantallas de quien comparte sale de aquí.
    Una consulta."""
    otras = ObraDelAlmacen.objects.filter(almacen=OuterRef("pk")).exclude(obra=obra)
    return Almacen.objects.filter(Exists(otras), ligas__obra=obra).first()


def obras(almacen) -> list[Obra]:
    """Las obras que surte el almacén, por nombre. Una consulta."""
    return list(Obra.objects.filter(pk__in=almacen.ligas.values("obra")).order_by("nombre"))


def obras_del_de(obra) -> QuerySet[Obra]:
    """Las obras que surte el almacén de la obra, también ella: para preguntar por todas en una
    consulta (`almacen.acceso.en_su_almacen`)."""
    suyo = ObraDelAlmacen.objects.filter(obra=obra).order_by().values("almacen")
    ligadas = ObraDelAlmacen.objects.filter(almacen__in=suyo).order_by()
    return Obra.objects.filter(pk__in=ligadas.values("obra"))


def representante(obra, clave: str, ultimo: str) -> Coalesce:
    """El insumo (pk) que representa a una clave ante la obra, como expresión de una consulta:
    `clave` y `ultimo` son los campos de esa consulta con la clave y con el insumo de su último
    movimiento."""
    suyo = Insumo.objects.filter(obra=obra, clave=OuterRef(clave)).order_by().values("pk")
    return Coalesce(Subquery(suyo[:1]), F(ultimo), output_field=BigIntegerField())


@transaction.atomic
def nace_con(obra) -> Almacen:
    for nombre in _nombres_para(obra.nombre):
        almacen, nuevo = Almacen.objects.get_or_create(nombre=nombre)
        if nuevo:
            ObraDelAlmacen.objects.create(obra=obra, almacen=almacen)
            return almacen


@transaction.atomic
def renombrar_con_la_obra(obra_pk: int, antes: str) -> None:
    """Le pone el nombre de hoy de la obra a su almacén, si surte solo a ella y se llama como se
    llamaba ella (`antes`, también con su « (n)»). Lee el nombre de la base y no el del cambio que
    lo avisó: con dos cambios seguidos, el que llegue al último deja el bueno."""
    suyo = (
        Almacen.objects.select_for_update(no_key=True, of=("self",))
        .filter(pk__in=ligas([obra_pk]).values())
        .first()
    )
    if suyo is None or not solo_de(obra_pk).exists():
        return
    if not re.fullmatch(re.escape(antes) + r"( \(\d+\))?", suyo.nombre):
        return
    ahora = Obra.objects.values_list("nombre", flat=True).get(pk=obra_pk)
    for nombre in _nombres_para(ahora):
        if not Almacen.objects.filter(nombre=nombre).exclude(pk=suyo.pk).exists():
            suyo.nombre = nombre
            suyo.save(update_fields=["nombre"])
            return


def _nombres_para(nombre: str):
    """El nombre de la obra y, por si ya está tomado, « (2)», « (3)»…"""
    yield nombre
    for n in count(2):
        yield f"{nombre} ({n})"
