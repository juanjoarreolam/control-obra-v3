"""Salidas del almacén a la obra y devoluciones al almacén.

    registrar(quien, insumo, partida, cantidad, *, obra=None, recibe, unidad=None, nota="",
              fotos=(), token=None) -> Salida       # token: del registro común
    registrar_envio(quien, insumo, {partida: cantidad}, *, obra=None, recibe, unidad=None,
                    nota="", fotos=(), token=None) -> [Salida]  # una por partida, todo o nada
                                                    # obra: la que usa el material, si el insumo
                                                    # es de otra de su almacén
    formulario_de_la_salida_a_una_partida(obra_pk) -> Formulario      # los suyos en el registro
    formulario_de_la_salida_a_varios_conceptos(obra_pk) -> Formulario  # común
    de_la_obra(obra) -> QuerySet[Salida]            # la más reciente primero; `con_fotos`
    devolver(quien, salida, cantidad, *, nota="", token=None)
        -> DevolucionAlAlmacen                      # en su unidad; token: del registro común
    formulario_de_la_devolucion(salida) -> Formulario  # el suyo en el registro común
    por_devolver(salida) -> Decimal                 # lo que salió menos lo devuelto, en su unidad
    revisar(insumo, cantidad, *, unidad=None)       # el rechazo de la existencia, sin registrar
    revisar_envio(insumo, [cantidad], *, unidad=None)  # el del envío
    explotado(partida, insumo) -> Decimal | None    # su explosión en la partida, sin anidadas
    explotado_en(partidas, insumo) -> {partida_pk: Decimal | None}  # en varias, de una lectura
    propuestas(insumo, maximo=10) -> [PartidaDeControl]  # de dónde vino: la más reciente primero
    referencias(insumo, partidas) -> {partida_pk: Decimal}  # lo recibido ahí menos lo salido neto
    registrar_propuestas(nombre, fuente, *, recibido=None)  # otra app dice de dónde vino
    prefijo_de_fotos(obra) -> str                   # dónde van las fotos de sus salidas
    SalidaRechazada                                 # el mensaje es para quien la intentó
    SinAlmacenamiento                               # una SalidaRechazada: el bucket no respondió

La salida se carga a una partida de control y al lote que tiene hoy, que la salida guarda (en
urbanización, solo a la partida): si una versión nueva mueve la partida a otro lote, lo que ya
salió conserva el suyo. Dice quién recibe: un usuario, un contratista o un nombre en texto. La
cantidad va en la `unidad` de compra (o en la de Opus, sin unidad); el libro la convierte a
unidad de Opus (`almacen.unidades.Cantidad`) y la saca al costo promedio. Nunca rebasa la
existencia: lo que el libro rechaza llega tal cual (`libro.MovimientoRechazado`, con el insumo y
la causa). La que cubre la existencia salvo el residuo de convertir se la lleva toda
(`trabajo.lo_que_sale`): la salida guarda en `cantidad_en_opus` lo que el libro mueve, y con
eso se decide «fuera de explosión»: solo si lo cargado a la partida pasa de su explosión por más
de 0.00005 en la unidad de Opus (`unidades.TOPE_DEL_RESTO`), venga de donde venga; el insumo que no
está en la explosión se marca siempre (`_rebasa`). 60 PZA de 0.1666666667 M2 no rebasan 10 M2, ni 30
PZA, de una salida o directo al frente, y luego 5 M2. Quién puede lo decide la vista
(`EDITAR_ALMACEN`).

Un **envío** a varios conceptos (`registrar_envio`) es una salida por partida con la misma unidad
y el mismo «quién recibe», en una sola transacción: todo o nada. Entre todas no rebasan la
existencia, que es una sola para todas las obras del almacén: se le pregunta al libro por la suma y,
si la cubre salvo el residuo de convertir, la última partida se lleva lo que queda. Lo que una
salida lee (si la partida admite cargos, su explosión, lo cargado y el saldo) el envío lo lee una
vez para todas (`trabajo.en_fila`): sus consultas no crecen con sus partidas.

Las dos llevan el token del registro común de formularios ya enviados (`cuentas.doble_envio`,
ADR 0032), y lo apartan como lo primero, antes de confirmar las fotos: no tienen documento que
bloquear antes. Cada una tiene su formulario, la salida a una partida de la obra y la salida a
varios conceptos de la obra (`formulario_de_la_salida_a_una_partida`,
`formulario_de_la_salida_a_varios_conceptos`), que en la pantalla de la salida cuentan como el
mismo: la pantalla pregunta por los dos. La salida a una partida anota la salida, a la que lleva el
segundo envío; la de varios conceptos no anota nada, porque lleva a la lista. Un token que su
formulario ya apartó no registra otra vez (`doble_envio.YaSeEnvio`); el de otro formulario,
caducó (`doble_envio.Caduco`). Sin token registran como siempre.

Las dos corren en la unidad de trabajo del almacén (`libro.unidad_de_trabajo`) con su insumo:
dos salidas a la vez se forman en fila y la segunda decide si queda fuera de explosión viendo
ya a la primera; la devolución bloquea antes su salida (el documento), así dos devoluciones de
la misma salida no devuelven más de lo que salió.

La **devolución al almacén** es el sobrante del frente que regresa: se registra contra su
salida, entra al costo de esa salida (así no mueve el costo promedio de lo demás) y resta de su
partida y su lote. Devolver todo lo que queda de una salida regresa lo que salió menos lo ya
devuelto. Lo cargado a cada partida es `almacen.libro.cargado`. Su formulario lleva el token del
registro común de formularios ya enviados (`cuentas.doble_envio`, ADR 0032): es «la devolución
al almacén de esa salida» (`formulario_de_la_devolucion`), y la devolución lo aparta justo
después de tomar el candado de la salida. Un token que ese formulario ya apartó no devuelve otra
vez (`doble_envio.YaSeEnvio`); el de otro formulario, caducó (`doble_envio.Caduco`). Sin token
devuelve como siempre.

**Fotos** (spec #1): la salida y el envío llevan, si el almacenista quiere, de cero a cinco
fotos (`fotos`: las fichas de las subidas al bucket, `archivos`), como la captura de avance.
Más de cinco se rechaza antes de todo; la ficha que va dos veces es la misma foto y se guarda una
vez. Cada ficha se confirma con el almacenamiento antes de tomar la unidad de trabajo (con la
existencia bloqueada no se llama a la red), y solo sirve la de una subida con el prefijo de la obra
de la salida (`prefijo_de_fotos`): la de otra obra se rechaza. Las fotos nunca impiden sacar
material: la que ya lleva otra salida sirve igual. La ficha no hace de token: lo que evita
registrar dos veces el mismo formulario es su token. Las claves se guardan en la misma
transacción: si la salida o el envío se rechazan, no queda ninguna foto y las fichas sirven para
intentarlo de nuevo. En un envío, cada salida lleva las mismas fotos. Si el almacenamiento no
respondió, el rechazo es `SinAlmacenamiento`: la pantalla que vuelve a pintar el formulario no le
pregunta otra vez por las fotos.

**Lo que compró otra obra** (spec #210): un almacén puede surtir a varias obras, y cada una saca de
todo lo que hay en él. La salida es siempre de la obra que usa el material: su partida es de ella,
`Salida.insumo` es el suyo y cuenta en su consumo. Quien saca una clave que la obra no tiene la pide
con el insumo de otra obra del mismo almacén y dice `obra`: la clave se da de alta en ella
(`almacen.claves`) dentro de la transacción de la salida y antes de crearla, así que un rechazo no
la deja en la obra. Como no está en sus presupuestos, sale marcada «fuera de explosión». Un insumo
de una obra de otro almacén se rechaza, y también si alguna obra del almacén tiene la clave en otra
unidad de Opus, aunque la obra saque con el suyo: lo que hay es uno solo para todas.

**Propuestas**: si el material vino de una requisición, la salida propone su partida y su
lote. `almacen` no conoce las requisiciones (están arriba, en `compras`): compras registra
en `ComprasConfig.ready` una fuente `fuente(insumo) -> [PartidaDeControl]`.

**Referencia** de cada concepto propuesto: lo que la fuente dice que llegó al almacén para él
(`recibido(insumo) -> {partida_pk: Decimal}`, en unidad de Opus) menos lo que ya salió del insumo
a él, neto de lo que volvió de esas salidas por devolución al almacén; si da negativa, cero. Es
una guía, no un tope: el tope es la existencia.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Exists, OuterRef, QuerySet, Sum

import archivos
from almacen import almacenes, claves, libro, unidades
from almacen.cifras import exacta
from almacen.models import DevolucionAlAlmacen, FotoDeSalida, Salida, TipoDeDocumento
from cuentas import doble_envio
from cuentas.models import Contratista
from presupuesto import vigente
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.vigente import Cargo

CERO = Decimal(0)

FOTOS = 5  # cuántas lleva a lo más una salida (o un envío)

QUIEN_RECIBE = "Anota quién recibe el material."

_MAXIMO_DE_PROPUESTAS = 10

# Las clases de sus formularios en el registro común de formularios ya enviados.
_SALIDA_A_UNA_PARTIDA = "salida a una partida"
_SALIDA_A_VARIOS_CONCEPTOS = "salida a varios conceptos"
_DEVOLUCION_AL_ALMACEN = "devolución al almacén"

FuenteDePropuestas = Callable[[Insumo], Iterable[PartidaDeControl]]
_fuentes_de_propuestas: dict[str, FuenteDePropuestas] = {}
RecibidoPorConcepto = Callable[[Insumo], Mapping[int, Decimal]]
_recibido_por_fuente: dict[str, RecibidoPorConcepto] = {}


class SalidaRechazada(Exception):
    """La salida o la devolución no se pueden registrar; el mensaje es para quien lo intentó."""


class SinAlmacenamiento(SalidaRechazada):
    """El almacenamiento de fotos no respondió al confirmar una foto: no es culpa de la salida y
    vale la pena intentar de nuevo. Quien lo atrapa no vuelve a preguntarle por las fotos."""


@transaction.atomic
def registrar(
    quien,
    insumo,
    partida,
    cantidad: Decimal,
    *,
    obra=None,
    recibe,
    unidad=None,
    nota="",
    fotos=(),
    token=None,
) -> Salida:
    """Saca `cantidad` (en `unidad`, o en la de Opus si es None) del insumo y la carga a
    `partida`, de `obra`: la que usa el material (None: la del insumo). Si el insumo es de otra obra
    de su almacén, sale el suyo de la misma clave, que se da de alta si no lo tiene. `fotos`: fichas
    de subidas de la obra, a lo más `FOTOS`. Si con ella lo cargado a la partida rebasa su
    explosión (o el insumo no está en ella) se registra igual, marcada «fuera de
    explosión» (`_rebasa`).

    `token`: el de su formulario (`formulario_de_la_salida_a_una_partida`), que se aparta en el
    registro común como lo primero, antes de confirmar las fotos; si ese formulario ya lo apartó,
    lanza `doble_envio.YaSeEnvio` sin registrar nada, y si lo apartó otro, `doble_envio.Caduco`.
    Anota la salida, a la que lleva el segundo envío. Un rechazo deshace lo apartado. Sin token no
    aparta nada."""
    obra_pk = insumo.obra_id if obra is None else obra.pk
    doble_envio.apartar(token, formulario_de_la_salida_a_una_partida(obra_pk), quien)
    fichas = _hasta_el_tope(fotos)
    _validar_partidas(obra_pk, [partida])
    _validar_unidad(insumo, unidad)
    _validar_cantidad(cantidad)
    de_las_fotos = _confirmar(obra_pk, fichas)
    with _unidad_de_trabajo(insumo, obra) as trabajo:
        insumo = _el_de_la_obra(insumo, obra)
        salida = _sacar(
            trabajo.en_fila(insumo),
            quien,
            insumo,
            partida,
            unidades.Cantidad.en(cantidad, unidad),
            unidad=unidad,
            en_la_explosion=explotado(partida, insumo),
            cargado=trabajo.cargado(partida, insumo),
            nota=nota,
            quien_recibe=_quien_recibe(recibe),
        )
        _guardar_fotos([salida], de_las_fotos)
        unidades.anotar(insumo, TipoDeDocumento.SALIDA, unidad)
    doble_envio.anotar(token, salida.pk)
    return salida


@transaction.atomic
def registrar_envio(
    quien,
    insumo,
    cantidades: dict,
    *,
    obra=None,
    recibe,
    unidad=None,
    nota="",
    fotos=(),
    token=None,
) -> list[Salida]:
    """Un envío a varios conceptos en sus lotes: una salida por cada partida de `cantidades`
    ({partida: cantidad}, en `unidad`), como las de `registrar` (también `obra`) y en ese orden,
    todas con el mismo `recibe`, la misma `nota` y las mismas `fotos`. Todo o nada: si una se
    rechaza, no queda ninguna (ni sus fotos). Entre todas no rebasan la existencia, según el libro
    (`trabajo.en_fila`, con el insumo ya bloqueado, así que nadie la cambia mientras tanto): si
    la cubren salvo el residuo de convertir, la última se lleva lo que queda.

    Lo que `registrar` lee por salida (si la partida admite cargos, su explosión, lo cargado y el
    saldo) se lee una vez para todas, y la unidad se anota una vez: por partida quedan la salida y
    su movimiento. Cada una decide «fuera de explosión» con lo cargado antes del envío (las
    partidas no se repiten) y con lo que de verdad sale.

    `token`: el de su formulario (`formulario_de_la_salida_a_varios_conceptos`), que se aparta
    como en `registrar`. No anota nada: el segundo envío lleva a la lista de salidas de la obra."""
    obra_pk = insumo.obra_id if obra is None else obra.pk
    doble_envio.apartar(token, formulario_de_la_salida_a_varios_conceptos(obra_pk), quien)
    fichas = _hasta_el_tope(fotos)
    if not cantidades:
        raise SalidaRechazada("Anota cuánto sale a al menos una partida.")
    for cantidad in cantidades.values():
        _validar_cantidad(cantidad)
    _validar_unidad(insumo, unidad)
    de_las_fotos = _confirmar(obra_pk, fichas)
    with _unidad_de_trabajo(insumo, obra) as trabajo:
        insumo = _el_de_la_obra(insumo, obra)
        fila = trabajo.en_fila(insumo)
        _exigir_que_alcance(fila, insumo, cantidades.values(), unidad)
        partidas = list(cantidades)
        _validar_partidas(obra_pk, partidas)
        explosion = vigente.explosion_por_partida(partidas)
        cargado = trabajo.cargado_a(partidas, insumo)
        quien_recibe = _quien_recibe(recibe)
        registradas = [
            _sacar(
                fila,
                quien,
                insumo,
                partida,
                unidades.Cantidad.en(cantidad, unidad),
                unidad=unidad,
                en_la_explosion=_del_insumo(explosion.get(partida, []), insumo),
                cargado=cargado[partida.pk],
                nota=nota,
                quien_recibe=quien_recibe,
            )
            for partida, cantidad in cantidades.items()
        ]
        _guardar_fotos(registradas, de_las_fotos)
        unidades.anotar(insumo, TipoDeDocumento.SALIDA, unidad)
    return registradas


def _unidad_de_trabajo(insumo, obra):
    """La del insumo; si es de otra obra que la de la salida, abierta además para dar de alta la
    clave en `obra`."""
    if obra is None or obra.pk == insumo.obra_id:
        return libro.unidad_de_trabajo([insumo])
    return libro.unidad_de_trabajo([insumo], altas_en=[obra])


def _el_de_la_obra(insumo, obra) -> Insumo:
    """El insumo con que `obra` saca la clave de `insumo`, dentro de la unidad de trabajo, con la
    liga de las dos obras y su almacén ya tomados: el suyo, que se da de alta si no lo tiene. El de
    la otra se relee para copiarlo: una publicación pudo cambiarlo mientras se esperaba. La unidad
    se compara con la que vio quien capturó: en ella escribió la cantidad."""
    if obra is None or obra.pk == insumo.obra_id:
        if almacenes.comun(insumo.obra_id):
            _exigir_misma_unidad(insumo.obra_id, insumo)
        return insumo
    if len(set(almacenes.ligas([obra.pk, insumo.obra_id]).values())) != 1:
        raise SalidaRechazada(f"{insumo.descripcion} no es del almacén de {obra}.")
    suyo = claves.dar_de_alta(obra, Insumo.objects.get(pk=insumo.pk))
    _exigir_misma_unidad(obra, insumo)
    return suyo


def _exigir_misma_unidad(obra, insumo) -> None:
    """Que todas las obras del almacén de `obra` tengan la clave en la unidad de Opus de `insumo`:
    la existencia es una sola, y no hay cómo convertir lo que sale."""
    if otro := claves.en_otra_unidad(obra, insumo):
        raise SalidaRechazada(
            f"{insumo.descripcion}: la clave {insumo.clave} está en {otro.unidad} en {otro.obra} y "
            f"en {insumo.unidad} en {insumo.obra}; no se puede sacar."
        )


def _exigir_que_alcance(fila: libro.SalidasEnFila, insumo, cantidades, unidad) -> None:
    """Que la existencia cubra las `cantidades` de un envío. Le pregunta al libro por todas juntas:
    la última partida se lleva lo que queda."""
    todas = unidades.Cantidad.en(sum(cantidades, CERO), unidad)
    if (sale := fila.lo_que_sale(todas)) <= fila.existencia:
        return
    # Lo que sale cada una, sumado; o lo que saca la suma, si es más: lo que rebasa aunque su
    # conversión redondeada dé la existencia (`unidades.lo_que_sale`).
    sumadas = sum((unidades.Cantidad.en(cantidad, unidad).en_opus for cantidad in cantidades), CERO)
    raise SalidaRechazada(
        f"Entre todas las partidas salen {exacta(max(sale, sumadas))} {insumo.unidad} y hay "
        f"{exacta(fila.existencia)} {insumo.unidad} en el almacén: no se registró ninguna."
    )


def revisar(insumo, cantidad: Decimal, *, unidad=None) -> None:
    """El rechazo que daría `registrar` si la existencia no cubre `cantidad` (en `unidad`), sin
    registrar nada: para decirlo junto con lo que le falte al formulario, y no en un segundo
    rechazo. No sustituye al de `registrar`, que revisa con lo que haya entonces."""
    with libro.unidad_de_trabajo([insumo]) as trabajo:
        trabajo.en_fila(insumo).revisar(unidades.Cantidad.en(cantidad, unidad))


def revisar_envio(insumo, cantidades: list[Decimal], *, unidad=None) -> None:
    """`revisar` de un envío: el rechazo que daría `registrar_envio` con esas `cantidades`."""
    with libro.unidad_de_trabajo([insumo]) as trabajo:
        _exigir_que_alcance(trabajo.en_fila(insumo), insumo, cantidades, unidad)


def _sacar(
    fila: libro.SalidasEnFila,
    quien,
    insumo,
    partida,
    en_su_unidad: unidades.Cantidad,
    *,
    unidad,
    en_la_explosion: Decimal | None,
    cargado: Decimal,
    nota,
    quien_recibe: dict,
) -> Salida:
    """Una salida a `partida` y su movimiento en `fila`, con la cantidad capturada
    (`en_su_unidad`, en `unidad`): guarda lo que mueve el libro (`fila.lo_que_sale`) y, con
    eso, si queda «fuera de explosión» frente a `en_la_explosion` y lo `cargado` antes (en
    unidad de Opus, `_rebasa`). Lo que rechace el libro llega tal cual."""
    sale = fila.lo_que_sale(en_su_unidad)  # lo que mueve el libro
    salida = Salida.objects.create(
        insumo=insumo,
        partida=partida,
        lote_id=partida.lote_id,
        unidad_de_compra=unidad,
        unidad=en_su_unidad.unidad.nombre_en(insumo),
        factor=en_su_unidad.unidad.factor,
        cantidad=en_su_unidad.cantidad,
        cantidad_en_opus=sale,
        fuera_de_explosion=_rebasa(en_la_explosion, cargado, sale),
        nota=(nota or "").strip(),
        registrada_por=quien,
        **quien_recibe,
    )
    fila.salida(en_su_unidad, partida=partida, lote=partida.lote, origen=salida, quien=quien)
    return salida


@transaction.atomic
def devolver(
    quien, salida: Salida, cantidad: Decimal, *, nota="", token=None
) -> DevolucionAlAlmacen:
    """Regresa al almacén `cantidad` (en la unidad de la salida) del sobrante del frente: vuelve
    a la existencia al costo de la salida y resta de su partida (y su lote). No se devuelve más
    de lo que salió menos lo ya devuelto. Se convierte por acumulados (lo devuelto hasta hoy
    más esta parte, menos lo devuelto), y devolver todo lo que queda regresa lo que salió (en la
    de Opus) menos lo ya devuelto: devolver toda la salida, de una vez o en partes, deja en cero
    lo cargado, aunque la salida se haya llevado la existencia salvo el residuo de convertir.

    `token`: el de su formulario (`formulario_de_la_devolucion`), que se aparta en el registro
    común justo después del candado de la salida; si ese formulario ya lo apartó, lanza
    `doble_envio.YaSeEnvio` sin devolver nada, y si lo apartó otro, `doble_envio.Caduco`. Un
    rechazo deshace lo apartado. No anota nada: el segundo envío lleva a la salida. Sin token no
    aparta nada."""
    Salida.objects.select_for_update(of=("self",)).filter(pk=salida.pk).exists()
    doble_envio.apartar(token, formulario_de_la_devolucion(salida), quien)
    if cantidad is None or cantidad <= 0:
        raise SalidaRechazada("La cantidad que regresa debe ser mayor que cero.")
    with libro.unidad_de_trabajo([salida.insumo]) as trabajo:
        devuelto = _devuelto(salida)  # con la salida bloqueada: lo ya devuelto no cambia
        queda = salida.cantidad - devuelto.cantidad
        if cantidad > queda:
            raise SalidaRechazada(
                f"No se devuelve más de lo que salió. Quedan {exacta(queda)} {salida.unidad} "
                "por devolver."
            )
        if cantidad == queda:  # todo lo que queda: lo que salió menos lo ya devuelto
            regresa = unidades.Cantidad(salida.cantidad_en_opus - devuelto.en_opus)
        else:
            regresa = unidades.Cantidad(
                cantidad,
                unidades.Unidad(salida.unidad, salida.factor),
                despues_de=devuelto.cantidad,
            )
        devolucion = DevolucionAlAlmacen.objects.create(
            salida=salida,
            cantidad=cantidad,
            cantidad_en_opus=regresa.en_opus,
            nota=(nota or "").strip(),
            registrada_por=quien,
        )
        (movimiento,) = libro.del_origen(salida)
        trabajo.entrada(
            salida.insumo,
            regresa,
            costo_unitario=movimiento.costo_unitario,
            partida=salida.partida,
            lote=salida.lote,
            origen=devolucion,
            quien=quien,
        )
        unidades.anotar(
            salida.insumo, TipoDeDocumento.DEVOLUCION_AL_ALMACEN, salida.unidad_de_compra
        )
    return devolucion


def formulario_de_la_devolucion(salida: Salida) -> doble_envio.Formulario:
    """El formulario de la devolución al almacén de `salida`, en el registro común."""
    return doble_envio.Formulario(_DEVOLUCION_AL_ALMACEN, salida.pk)


def formulario_de_la_salida_a_una_partida(obra_pk: int) -> doble_envio.Formulario:
    """El formulario de la salida a una partida de la obra `obra_pk`, en el registro común."""
    return doble_envio.Formulario(_SALIDA_A_UNA_PARTIDA, obra_pk)


def formulario_de_la_salida_a_varios_conceptos(obra_pk: int) -> doble_envio.Formulario:
    """El formulario de la salida a varios conceptos de la obra `obra_pk`, en el registro
    común."""
    return doble_envio.Formulario(_SALIDA_A_VARIOS_CONCEPTOS, obra_pk)


def por_devolver(salida: Salida) -> Decimal:
    """Lo que salió menos lo ya devuelto, en la unidad de la salida."""
    return salida.cantidad - _devuelto(salida).cantidad


@dataclass(frozen=True)
class _Devuelto:
    cantidad: Decimal  # en la unidad de la salida
    en_opus: Decimal


def _devuelto(salida: Salida) -> _Devuelto:
    """Lo ya devuelto de la salida, en su unidad y en la de Opus. Una consulta."""
    totales = salida.devoluciones.aggregate(
        cantidad=Sum("cantidad"), en_opus=Sum("cantidad_en_opus")
    )
    return _Devuelto(totales["cantidad"] or CERO, totales["en_opus"] or CERO)


def registrar_propuestas(
    nombre: str, fuente: FuenteDePropuestas | None, *, recibido: RecibidoPorConcepto | None = None
) -> None:
    """Declara de dónde vino un insumo, p. ej. `"requisiciones"`: `fuente(insumo)` da las
    partidas de control a proponer, la más reciente primero, y `recibido(insumo)`, lo que llegó
    al almacén para cada una ({partida_pk: Decimal}, en unidad de Opus), para su referencia.
    `None` la quita."""
    _recibido_por_fuente.pop(nombre, None)
    if fuente is None:
        _fuentes_de_propuestas.pop(nombre, None)
        return
    _fuentes_de_propuestas[nombre] = fuente
    if recibido is not None:
        _recibido_por_fuente[nombre] = recibido


def referencias(insumo, partidas) -> dict[int, Decimal]:
    """{partida_pk: referencia} de cada una de `partidas`: lo recibido al almacén para ella según
    las fuentes menos lo que ya salió del insumo a ella y no volvió por devolución al almacén, en
    unidad de Opus; cero si da negativa. No es un tope."""
    pks = [p.pk for p in partidas]
    recibido = dict.fromkeys(pks, CERO)
    for _, de_la_fuente in sorted(_recibido_por_fuente.items()):
        for pk, cantidad in de_la_fuente(insumo).items():
            if pk in recibido:
                recibido[pk] += cantidad
    salido = dict(
        Salida.objects.filter(insumo=insumo, partida__in=pks)
        .values("partida")
        .annotate(total=Sum("cantidad_en_opus"))
        .order_by()
        .values_list("partida", "total")
    )
    devuelto = dict(
        DevolucionAlAlmacen.objects.filter(salida__insumo=insumo, salida__partida__in=pks)
        .values("salida__partida")
        .annotate(total=Sum("cantidad_en_opus"))
        .order_by()
        .values_list("salida__partida", "total")
    )
    return {
        pk: max(recibido[pk] - (salido.get(pk, CERO) - devuelto.get(pk, CERO)), CERO) for pk in pks
    }


def propuestas(insumo, maximo: int | None = _MAXIMO_DE_PROPUESTAS) -> list[PartidaDeControl]:
    """Las partidas de control a proponer para sacar el insumo (sin repetir y solo las que
    admiten cargos), en el orden de las fuentes: a lo más `maximo`, o todas con None."""
    vistas: dict[int, PartidaDeControl] = {}
    for _, fuente in sorted(_fuentes_de_propuestas.items()):
        for partida in fuente(insumo):
            vistas.setdefault(partida.pk, partida)
    cargos = vigente.admite_cargos(insumo.obra_id, vistas.values())
    admiten = [p for p in vistas.values() if cargos[p] is Cargo.ADMITE]
    return admiten if maximo is None else admiten[:maximo]


def _rebasa(en_la_explosion: Decimal | None, cargado: Decimal, sale: Decimal) -> bool:
    """¿Lo que `sale`, sobre lo `cargado`, queda «fuera de explosión»? Si pasa de lo que trae la
    explosión por más de `unidades.TOPE_DEL_RESTO`, todo en unidad de Opus: hasta ahí es resto de
    convertir, sin importar en qué unidad ni cómo se cargó. Un insumo que no está en ella (None),
    siempre."""
    if en_la_explosion is None:
        return True
    return cargado + sale - en_la_explosion > unidades.TOPE_DEL_RESTO


def explotado(partida, insumo) -> Decimal | None:
    """Cuánto del insumo trae la explosión de la partida (unidad de Opus), o None si no está en
    ella. Solo lo que es de la partida: lo de una partida anidada cuenta en la de adentro, igual
    que en el saldo por requisitar. Lo que compara «fuera de explosión» y lo que muestra la
    captura de la salida."""
    return explotado_en([partida], insumo)[partida.pk]


def explotado_en(partidas, insumo) -> dict[int, Decimal | None]:
    """`explotado` de cada una de `partidas`, {partida_pk: Decimal | None}, en una lectura."""
    explosion = vigente.explosion_por_partida(partidas)
    return {p.pk: _del_insumo(explosion.get(p, []), insumo) for p in partidas}


def _del_insumo(explosion, insumo) -> Decimal | None:
    """Cuánto del insumo trae `explosion` (la de una partida), o None si no está en ella."""
    return next((e.cantidad for e in explosion if e.insumo.pk == insumo.pk), None)


def _validar_partidas(obra_pk: int, partidas) -> None:
    """Que cada partida admita cargos en la obra de la salida; rechaza con la primera que no, en
    su orden. Una lectura para todas."""
    cargos = vigente.admite_cargos(obra_pk, partidas)
    for partida in partidas:
        if cargos[partida] is Cargo.DE_OTRA_OBRA:
            raise SalidaRechazada(f"«{partida}» es de otra obra.")
        if cargos[partida] is not Cargo.ADMITE:
            raise SalidaRechazada(
                f"«{partida}» ya no está en el presupuesto vigente: no admite cargos nuevos."
            )


def _validar_unidad(insumo, unidad) -> None:
    if unidad is not None and not unidades.aplica(unidad, insumo):
        raise SalidaRechazada(f"«{unidad.nombre}» no es una unidad de {insumo.descripcion}.")


def _validar_cantidad(cantidad: Decimal | None) -> None:
    if cantidad is None or cantidad <= 0:
        raise SalidaRechazada("La cantidad que sale debe ser mayor que cero.")


def _quien_recibe(recibe) -> dict:
    if isinstance(recibe, Contratista):
        return {"recibe_contratista": recibe}
    if isinstance(recibe, get_user_model()):
        return {"recibe_usuario": recibe}
    nombre = (recibe or "").strip() if isinstance(recibe, str) or recibe is None else ""
    if not nombre:
        raise SalidaRechazada(QUIEN_RECIBE)
    return {"recibe_nombre": nombre[:120]}


def prefijo_de_fotos(obra) -> str:
    """Dónde van en el bucket las fotos de las salidas de la obra: la ficha de una subida con este
    prefijo no sirve en otra obra."""
    return _prefijo(obra.pk)


def _prefijo(obra_pk: int) -> str:
    return f"fotos/salidas/obra-{obra_pk}/"


def _hasta_el_tope(fotos) -> list[str]:
    """Las fichas distintas que traen algo, en su orden, si no son más de `FOTOS`: la que va dos
    veces es la misma foto y cuenta una vez."""
    fichas = list(dict.fromkeys(ficha for ficha in fotos if ficha))
    if len(fichas) > FOTOS:
        raise SalidaRechazada(f"Una salida lleva a lo más {FOTOS} fotos.")
    return fichas


def _confirmar(obra_pk: int, fichas: list[str]) -> list[str]:
    """La clave de cada ficha, en orden, si es de una subida para la obra que llegó al bucket:
    una consulta al almacenamiento por ficha, antes de tomar la unidad de trabajo. Para en la
    primera que no sirve, con su rechazo, y las que siguen no se consultan. Cada subida firma una
    sola ficha (`archivos.subida`): fichas distintas son claves distintas."""
    claves = []
    for ficha in fichas:
        try:
            claves.append(archivos.confirmar(ficha, _prefijo(obra_pk)))
        except archivos.AlmacenamientoNoDisponible as rechazo:
            raise SinAlmacenamiento(str(rechazo)) from None
        except archivos.ArchivoRechazado as rechazo:
            raise SalidaRechazada(str(rechazo)) from None
    return claves


def _guardar_fotos(registradas: list[Salida], claves: list[str]) -> None:
    """Las mismas fotos en cada salida registrada; sin fotos, no consulta nada."""
    if claves:
        FotoDeSalida.objects.bulk_create(
            FotoDeSalida(salida=salida, clave=clave) for salida in registradas for clave in claves
        )


def de_la_obra(obra) -> QuerySet[Salida]:
    """Las salidas de la obra, cada una con `con_fotos`: si lleva fotos."""
    con_fotos = Exists(FotoDeSalida.objects.filter(salida=OuterRef("pk")))
    return Salida.objects.filter(insumo__obra=obra).annotate(con_fotos=con_fotos)
