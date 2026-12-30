"""Qué almacén surte a cada obra (ADR 0039): el dueño de `Almacen` y de `ObraDelAlmacen`, la liga.

    de(obra) -> Almacen                   # el que la surte; si no tiene, se lo da
    obras(almacen) -> [Obra]              # a las que surte, por nombre
    las_de_su_almacen(obra) -> [Obra]     # ella primero y luego las demás que surte, por nombre
    comparte(obra) -> bool                # su almacén surte a más de una
    a_quien_surte(obra) -> str            # «Almacén Cumbres: surte a …»; vacío si no comparte
    dar_a(obras)                          # uno propio a cada una que no tiene; repetirlo no
                                          # hace nada
    nombre_libre(nombre) -> str           # él, o «X (2)», «X (3)»… si otro almacén ya lo tiene
    todos() -> QuerySet[Almacen]          # por nombre, cada uno con `sus_ligas`: las de sus obras
    los_demas(obra) -> QuerySet[Almacen]  # a dónde se le puede enviar un traspaso, con sus ligas
    las_que_comparten(obra) -> QuerySet[Obra]  # las que surte el almacén de la obra, con ella
    todas_las_fichas(obra) -> QuerySet[Insumo]  # las de la obra y las de esas obras, todas
    representa(obra, insumo) -> Insumo | None  # la ficha de su clave ante la obra; solo lee
    fichas(obra) -> QuerySet[Insumo]      # las de todo su almacén: una por clave, la que representa
    las_mismas(insumos) -> QuerySet[Insumo]  # las de sus claves en todas las obras del almacén
    ficha_en(obra, insumo) -> Insumo      # la de su clave en la obra; si no la tiene, su alta
    dar_de_alta_la_ficha(obra, insumo) -> Insumo  # la copia de `insumo` en la obra, o la que haya
    OtroAlmacen                           # la ficha no es de una obra del almacén
    fichas_de_las_demas(obra, claves) -> [Insumo]  # las de esas claves en las otras obras que surte
    con_historia(obras) -> {obra_pk}      # las que ya no pueden cambiar de almacén
    nuevo(nombre) -> Almacen              # con ese nombre o el siguiente libre; aún sin obras
    mover(obra, almacen)                  # le cambia la liga; borra el que se quedó sin obras
    seguir_a_su_obra(almacen, anterior, nuevo)  # el nombre del almacén sigue al de su única obra

    fijar(insumos) -> {insumo_pk: (almacen_pk, clave)}  # con sus ligas y fichas tomadas
    fijar_obras(obras) -> {obra_pk: almacen_pk}  # con las ligas de todo su almacén tomadas
    bloquear(almacenes) -> [Almacen]      # tomados por pk y releídos; el que ya no existe no sale
    tomar_el_de(obra) -> Almacen          # tomado, y sigue siendo el de la obra
    tomar_las_ligas(almacenes) -> [ObraDelAlmacen]  # en exclusiva, para cambiarlas

Conectar, separar y renombrar, con sus reglas, son de `almacen.conexiones`, y también todo lo que
de un almacén queda en el historial.

Toda obra tiene exactamente un almacén y nace con el suyo, con su nombre (`al_nacer_una_obra`, la
señal de `Obra` que conecta `AlmacenConfig`). A la que llega sin él (creada con `bulk_create`, o
por la versión anterior mientras se despliega) se lo dan `de` y `fijar` la primera vez que se
necesita.

Los insumos son de una obra; aquí se le llama **ficha** al de una obra: la descripción, la unidad y
el costo de Opus de una clave en ella. Lo que comparten las obras de un almacén es la existencia de
la clave, no la ficha. **La que representa** a una clave ante una obra es la de esa obra; si no la
tiene, la de pk menor entre las obras de su almacén. El libro usa la misma regla al leer. La obra
que saca una clave que no tiene la da de alta como en la obra que la tiene (`ficha_en`), con el
almacén tomado: así no choca con quien publica la clave en otra unidad.

**La historia de una obra** es lo que la ata a su almacén: un movimiento suyo o de una ficha suya,
un traspaso con ella o que vaya a entrar por una ficha suya, un conteo, un ajuste, haber entrado en
un inventario inicial. Con ella ya no se conecta a otro ni se separa, porque lo suyo se mezcló con
lo de las demás (`con_historia`).

**Candados** (ADR 0010, enmienda del 2026-12-29). `fijar` es el primer paso de la unidad de trabajo
del almacén (`libro.unidad_de_trabajo`): toma **compartidas** (`FOR SHARE`) la liga de la obra de
cada insumo y su ficha, así que nadie cambia de almacén a la obra ni la unidad de Opus de la ficha
mientras se opera, y dos movimientos no se esperan ahí. Lo que depende del almacén sin mover nada
suyo todavía (abrir un conteo, el destino de un traspaso) llama a `fijar_obras` antes de lo demás.
Quien cambia un `Almacen` o quién lo comparte toma primero su fila (`bloquear`, `tomar_el_de`),
siempre con `FOR NO KEY UPDATE`, y luego, si cambia ligas, todas las de esos almacenes
(`tomar_las_ligas`): con ellas en la mano nadie opera en ellos. No importa `almacen.libro`: el libro
lo importa a él.
"""

import re
from collections.abc import Callable

from django.db import IntegrityError, connection, transaction
from django.db.models import Case, Exists, OuterRef, Prefetch, Q, QuerySet, When

from almacen.models import (
    Ajuste,
    Almacen,
    Conteo,
    Movimiento,
    ObraDelAlmacen,
    ObraEnInventarioInicial,
    RenglonDeTraspaso,
    Traspaso,
)
from cuentas.listas import en_lista
from obras.models import Obra
from presupuesto.models import Insumo, que_se_compran

_INTENTOS = 10  # de repetir lo que otro cambió mientras tanto: el nombre libre, la liga de la obra


class OtroAlmacen(Exception):
    """La ficha no es de ninguna obra del almacén: su clave no se da de alta desde ella."""


def de(obra) -> Almacen:
    """El almacén que surte a la obra; si no tiene, se lo da."""
    if (almacen := _el_de(obra)) is None:
        dar_a([obra])
        almacen = _el_de(obra)
    return almacen


def obras(almacen) -> list[Obra]:
    """Las obras a las que surte el almacén, por nombre."""
    return list(Obra.objects.filter(en_su_almacen__almacen=almacen).order_by("nombre"))


def las_de_su_almacen(obra) -> list[Obra]:
    """Las obras a las que surte el almacén de `obra`: ella primero y luego las demás, por nombre.
    Es el orden en que se busca por cuál llega cada quien a lo que es de todo el almacén
    (`almacen.acceso.su_obra`). Solo ella si aún no tiene almacén."""
    suyas = las_que_comparten(obra).order_by("nombre")
    return [obra, *(otra for otra in suyas if otra != obra)]


def comparte(obra) -> bool:
    """¿El almacén de la obra surte a alguna otra?"""
    las_demas = ObraDelAlmacen.objects.filter(almacen__surte__obra=obra).exclude(obra=obra)
    return las_demas.exists()


def a_quien_surte(obra) -> str:
    """«Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2», para las pantallas de lo que es
    de todo el almacén; vacío si surte solo a esta obra."""
    if not comparte(obra):
        return ""
    almacen = de(obra)
    return f"Almacén {almacen}: surte a {en_lista([str(o) for o in obras(almacen)])}"


def todos() -> QuerySet[Almacen]:
    """Los almacenes, por nombre, cada uno con `sus_ligas` (con su obra, por nombre). A la obra que
    aún no tiene almacén se lo da: ninguna falta en el catálogo ni al elegir a dónde enviar."""
    dar_a(Obra.objects.filter(en_su_almacen=None))
    ligas = ObraDelAlmacen.objects.select_related("obra").order_by("obra__nombre")
    return Almacen.objects.prefetch_related(Prefetch("surte", ligas, to_attr="sus_ligas"))


def los_demas(obra) -> QuerySet[Almacen]:
    """De `todos`, los que no surten a `obra`: los destinos de un traspaso que sale de ella."""
    return todos().exclude(surte__obra=obra)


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


def nombre_libre(nombre: str, *, salvo: Almacen | None = None) -> str:
    """`nombre` o, si ya lo tiene un almacén (sin contar `salvo`), el primero libre de
    «nombre (2)», «nombre (3)»… Sin distinguir mayúsculas, como al renombrarlo a mano
    (`conexiones.renombrar`)."""
    otros = Almacen.objects.exclude(pk=salvo.pk) if salvo else Almacen.objects.all()
    empiezan_igual = otros.filter(nombre__istartswith=nombre).values_list("nombre", flat=True)
    ocupados = {ocupado.casefold() for ocupado in empiezan_igual}
    libre, n = nombre, 1
    while libre.casefold() in ocupados:
        n += 1
        libre = f"{nombre} ({n})"
    return libre


def con_historia(obras) -> set[int]:
    """De esas obras, las que ya no pueden cambiar de almacén (su pk). Es historia de una obra:

    - un movimiento suyo o de una ficha suya, aunque no sea de ninguna obra (un ajuste, un
      traspaso): si se fuera, esa existencia podría quedarse sin ficha que la represente;
    - un traspaso que envió o le enviaron, en cualquier estado, o uno que vaya a entrar por una
      ficha suya: al recibirlo entra al almacén que tenga entonces la obra de esa ficha;
    - un conteo abierto desde ella, también rechazado, y un ajuste de una ficha suya;
    - haber entrado en un inventario inicial de su almacén, aunque no le tocara nada: ya fijó lo
      suyo ahí y no entra en otro.

    El presupuesto, las requisiciones, los pedidos sin recibir y las compras previas no lo son. Vale
    lo que dure la transacción si las ligas de su almacén ya están tomadas."""
    la_obra = OuterRef("pk")
    con_algo = (
        Exists(Movimiento.objects.filter(obra=la_obra))
        | Exists(Movimiento.objects.filter(insumo__obra=la_obra))
        | Exists(Traspaso.objects.filter(origen=la_obra))
        | Exists(Traspaso.objects.filter(destino=la_obra))
        | Exists(RenglonDeTraspaso.objects.filter(insumo_destino__obra=la_obra))
        | Exists(Conteo.objects.filter(obra=la_obra))
        | Exists(Ajuste.objects.filter(insumo__obra=la_obra))
        | Exists(ObraEnInventarioInicial.objects.filter(obra=la_obra))
    )
    pks = [obra.pk for obra in obras]
    return set(Obra.objects.filter(con_algo, pk__in=pks).order_by().values_list("pk", flat=True))


def nuevo(nombre: str) -> Almacen:
    """Un almacén con ese nombre o, si otro ya lo tiene, el siguiente libre. Aún no surte a nadie:
    quien lo pide le pone su obra en la misma transacción (`mover`)."""
    return _con_nombre_libre(nombre, lambda libre: Almacen.objects.create(nombre=libre))


def mover(obra, almacen: Almacen) -> None:
    """Pasa la obra a ese almacén y, si el que tenía se quedó sin obras, lo borra con sus
    existencias, que no tienen movimientos: una obra con historia no se mueve, y eso lo pregunta
    antes quien llama. Pide los dos almacenes y sus ligas ya tomados (`bloquear`,
    `tomar_las_ligas`)."""
    liga = ObraDelAlmacen.objects.select_related("almacen").get(obra=obra)
    anterior = liga.almacen
    liga.almacen = almacen
    liga.save(update_fields=["almacen"])
    if not anterior.surte.exists():
        anterior.existencias.all().delete()
        anterior.delete()


def seguir_a_su_obra(almacen: Almacen, anterior: str, nuevo: str) -> None:
    """La obra que se llamaba `anterior` ahora se llama `nuevo`: su almacén toma el nombre nuevo (o
    el siguiente libre) si la surte solo a ella y todavía se llama como ella, con o sin
    su número. El que comparte, o al que ya le pusieron otro nombre, conserva el suyo. Pide el
    almacén ya tomado (`tomar_el_de`). Su renglón en el historial lo deja
    `conexiones.al_renombrar_la_obra`."""
    como_ella = re.fullmatch(rf"{re.escape(anterior)}( \(\d+\))?", almacen.nombre)
    if not como_ella or almacen.surte.count() != 1:
        return

    def lo_toma(libre: str) -> None:
        almacen.nombre = libre
        almacen.save(update_fields=["nombre"])

    _con_nombre_libre(nuevo, lo_toma, salvo=almacen)


def las_que_comparten(obra) -> QuerySet[Obra]:
    """Las obras a las que surte el almacén de la obra, también ella. Solo lee: ninguna si aún no
    tiene almacén."""
    return Obra.objects.filter(en_su_almacen__almacen__surte__obra=obra)


def todas_las_fichas(obra) -> QuerySet[Insumo]:
    """Las fichas de la obra y las de las demás obras de su almacén: de una clave, las que haya. Una
    por clave, la que la representa, es `fichas`."""
    return Insumo.objects.filter(Q(obra=obra) | Q(obra__in=las_que_comparten(obra)))


def representa(obra, insumo) -> Insumo | None:
    """La ficha de la clave de `insumo` ante la obra: la suya o, si no la tiene, la de pk menor
    entre las obras de su almacén. None si ninguna la tiene. No da de alta nada."""
    if insumo.obra_id == obra.pk:
        return insumo
    de_la_clave = todas_las_fichas(obra).filter(clave=insumo.clave)
    return de_la_clave.order_by(*la_que_representa(obra)).first()


def ficha_en(obra, insumo) -> Insumo:
    """La ficha de la clave de `insumo` en la obra; si no la tiene, la da de alta como `insumo`,
    la ficha de otra obra de su almacén (`OtroAlmacen` si no lo es). Si ya la tiene no bloquea
    nada. Para darla de alta toma el almacén (`tomar_el_de`) y vuelve a leer las dos: quien publica
    la clave en otra unidad ya terminó, o espera y la compara con esta. Va antes de abrir la unidad
    de trabajo, en la misma transacción, y sin llamar a la red después."""
    if insumo.obra_id == obra.pk:
        return insumo
    if not todas_las_fichas(obra).filter(pk=insumo.pk).exists():
        raise OtroAlmacen
    de_la_obra = Insumo.objects.filter(obra=obra, clave=insumo.clave)
    if (suya := de_la_obra.first()) is not None:
        return suya
    tomar_el_de(obra)
    if (suya := de_la_obra.first()) is not None:  # otro la dio de alta mientras esperaba
        return suya
    if (de_la_otra := todas_las_fichas(obra).filter(pk=insumo.pk).first()) is None:
        raise OtroAlmacen
    return dar_de_alta_la_ficha(obra, de_la_otra)


def dar_de_alta_la_ficha(obra, insumo) -> Insumo:
    """Da de alta en la obra la clave de `insumo`, como él (descripción, unidad, tipo y costo de
    Opus), aunque no esté en sus presupuestos; si otro la dio de alta mientras tanto, es esa. Quien
    llama responde de que la unidad no choque: con el almacén tomado (`ficha_en`) o comparándola."""
    ficha, _ = Insumo.objects.get_or_create(
        obra=obra,
        clave=insumo.clave,
        defaults={
            "descripcion": insumo.descripcion,
            "unidad": insumo.unidad,
            "tipo": insumo.tipo,
            "naturaleza": insumo.naturaleza,
            "costo": insumo.costo,
        },
    )
    return ficha


def la_que_representa(obra) -> tuple:
    """El orden en que las fichas de una clave la representan ante la obra: la suya y luego por
    pk. Para `order_by`; lo comparten `representa` y las lecturas del libro."""
    return Case(When(obra=obra, then=0), default=1), "pk"


def fichas(obra) -> QuerySet[Insumo]:
    """Las fichas de todo el almacén de la obra, una por clave: la que la representa ante ella
    (`representa`), tenga o no existencia."""
    del_almacen = Insumo.objects.filter(obra__in=las_que_comparten(obra))
    una_por_clave = del_almacen.order_by("clave", *la_que_representa(obra)).distinct("clave")
    return Insumo.objects.filter(pk__in=una_por_clave.values("pk"))


def las_mismas(insumos) -> QuerySet[Insumo]:
    """«El mismo insumo» en el almacén: las fichas de las claves de `insumos`, que son de un mismo
    almacén, en todas las obras que surte; también las de ellos. Para preguntar por lo que una
    clave tiene en el almacén (un ajuste por autorizar, un renglón de un conteo abierto), lo haya
    pedido la obra que sea: `insumo__in=almacenes.las_mismas(insumos)`."""
    las_del_almacen = ObraDelAlmacen.objects.filter(
        almacen__surte__obra__in={insumo.obra_id for insumo in insumos}
    )
    return Insumo.objects.filter(
        clave__in={insumo.clave for insumo in insumos}, obra__in=las_del_almacen.values("obra")
    )


def fichas_de_las_demas(obra, claves) -> list[Insumo]:
    """Las fichas de esas claves que se almacenan en las demás obras del almacén de la obra, cada
    una con su obra y por pk. Ninguna si no comparte. La usa la publicación de un presupuesto."""
    las_demas = las_que_comparten(obra).exclude(pk=obra.pk)
    fichas = que_se_compran(Insumo.objects.filter(obra__in=las_demas, clave__in=claves))
    return list(fichas.select_related("obra").order_by("pk"))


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


def fijar_obras(obras) -> dict[int, int]:
    """El almacén (pk) de cada obra que surten los almacenes de `obras`, con sus ligas tomadas en
    `FOR SHARE` hasta el fin de la transacción, por obra: mientras tanto nadie entra a esos
    almacenes ni sale de ellos, y dos operaciones no se esperan ahí. La llama antes de lo demás
    quien depende de ellos y no lo cubre la unidad de trabajo: abrir un conteo, enviar un traspaso.

    Si el reparto cambió mientras esperaba, suelta lo tomado (deshace su punto de guardado) y
    repite: así nunca pide una liga con otra posterior en la mano. Como `fijar`, truena sin
    transacción."""
    if not connection.in_atomic_block:
        raise RuntimeError("almacenes.fijar_obras toma candados: va dentro de una transacción.")
    pks = {obra.pk for obra in obras}
    if not pks:
        return {}
    for _ in range(_INTENTOS):
        punto = transaction.savepoint_create()
        tomadas = _fijar_obras(pks)
        if pks <= tomadas.keys() and tomadas == _reparto(pks):
            transaction.savepoint_commit(punto)
            return tomadas
        transaction.savepoint_rollback(punto)
        if faltan := pks - tomadas.keys():
            dar_a(Obra.objects.filter(pk__in=faltan).order_by("pk"))
    raise RuntimeError(f"Las obras {sorted(pks)} no existen o no dejan de cambiar de almacén.")


def bloquear(almacenes) -> list[Almacen]:
    """Toma esos almacenes, por pk, hasta el fin de la transacción, y los devuelve releídos. El que
    se borró mientras esperaba no sale: quien llama lo revisa. Con `FOR NO KEY UPDATE`, también para
    renombrarlos: no detiene a quien da de alta algo con llave a ellos (ADR 0010)."""
    pks = {almacen.pk for almacen in almacenes}
    tomados = Almacen.objects.select_for_update(no_key=True, of=("self",))
    return list(tomados.filter(pk__in=pks).order_by("pk"))


def tomar_el_de(obra) -> Almacen:
    """El almacén que surte a la obra, tomado (`bloquear`) y releído. Mientras esperaba, otro pudo
    pasar la obra a un almacén distinto y borrar el que se esperaba: por eso, ya con él, vuelve a
    leer la liga y, si ya no es ese, lo suelta (deshace su punto de guardado) y repite. Así nunca
    pide un segundo almacén con el primero en la mano. Con el almacén de hoy tomado, nadie mueve la
    obra."""
    for _ in range(_INTENTOS):
        esperado = de(obra)
        punto = transaction.savepoint_create()
        tomados = bloquear([esperado])
        if tomados and _el_de(obra) == esperado:
            transaction.savepoint_commit(punto)
            return tomados[0]
        transaction.savepoint_rollback(punto)
    raise RuntimeError(f"La obra {obra.pk} no deja de cambiar de almacén.")


def tomar_las_ligas(almacenes) -> list[ObraDelAlmacen]:
    """Todas las ligas de esos almacenes, en exclusiva y por obra: espera a quien opera en ellos y,
    hasta el fin de la transacción, nadie empieza. Pide los almacenes ya tomados (`bloquear`), con
    lo que nadie más cambia cuáles son. No toma las obras."""
    ligas = ObraDelAlmacen.objects.select_for_update(no_key=True, of=("self",))
    return list(ligas.filter(almacen__in=almacenes).order_by("obra_id"))


def al_nacer_una_obra(sender, instance, created, raw, **_) -> None:
    """La señal (`post_save` de `Obra`): la obra nueva nace con su almacén. `raw` es una carga de
    datos, que trae los suyos."""
    if created and not raw:
        dar_a([instance])


def _el_de(obra) -> Almacen | None:
    return Almacen.objects.filter(surte__obra=obra).first()


def _con_nombre_libre[T](nombre: str, guarda: Callable[[str], T], *, salvo=None) -> T:
    """Lo que devuelve `guarda` con el nombre libre; si otro lo tomó mientras tanto, con el
    siguiente."""
    for intento in range(1, _INTENTOS + 1):
        try:
            with transaction.atomic():
                return guarda(nombre_libre(nombre, salvo=salvo))
        except IntegrityError:
            if intento == _INTENTOS:
                raise


def _reparto(pks) -> dict[int, int]:
    """El almacén de cada obra que surten los de esas obras, como está ahora."""
    los_suyos = ObraDelAlmacen.objects.filter(obra__in=pks).values("almacen")
    ligas = ObraDelAlmacen.objects.filter(almacen__in=los_suyos).order_by()
    return dict(ligas.values_list("obra_id", "almacen_id"))


def _fijar_obras(pks) -> dict[int, int]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT liga.obra_id, liga.almacen_id
            FROM almacen_obradelalmacen liga
            WHERE liga.almacen_id IN (
                SELECT suya.almacen_id FROM almacen_obradelalmacen suya WHERE suya.obra_id = ANY(%s)
            )
            ORDER BY liga.obra_id
            FOR SHARE OF liga
            """,
            [sorted(pks)],
        )
        return dict(cursor.fetchall())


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
