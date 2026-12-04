"""Conteos del almacén de una obra: la captura de lo que de verdad hay, de algunos o de todos
los insumos, en una de dos clases (`Conteo.inicial`). El **conteo físico** vuelve cada
diferencia contra la existencia un ajuste de inventario y se autoriza completo, una sola vez;
el **inventario inicial** fija las existencias de una obra en curso y se cierra sin
autorización (abajo).

    crear(quien, obra, *, todos=False) -> Conteo     # todos: los que tienen existencia
    crear_inventario_inicial(quien, obra) -> Conteo  # todos los que tienen existencia; uno por obra
    inventario_inicial(obra) -> Conteo | None        # el que se captura o el cerrado
    abierto(obra) -> Conteo | None                   # el que se captura o espera autorización
    agregar(conteo, insumo) -> RenglonDeConteo
    quitar(renglon)
    contar(renglon, cantidad, *, unidad=None)        # None vacía el renglón
    capturar(conteo, {renglon: (cantidad, unidad)}) -> list[str]  # solo lo que cambió; errores
    terminar(quien, conteo) -> Conteo                # lo que pide su clase (abajo)
    autorizar(quien, conteo) / rechazar(quien, conteo, motivo)
    importes(conteo) -> Importes                     # por ajuste y neto, sin IVA
    sobrante_del_inventario_inicial(obra) -> {pk del insumo: Sobrante}  # .importe, .registrado
    descartar(conteo)
    enlace(conteo) -> str                            # la pantalla del conteo
    registrar_precios_previos(fuente)                # `compras` da el precio de las compras previas

Hay a lo más un conteo abierto por obra. La diferencia de cada insumo es contra la existencia en
el momento de capturar lo contado (`RenglonDeConteo.registrado`), y el ajuste lleva solo esa
diferencia: lo que se mueva mientras se autoriza no se borra. La diferencia va en unidad de Opus
y al libro va exacta, así que aplicar el ajuste deja la existencia en lo contado; una de menos
de una milmillonésima es residuo de redondeo (`unidades.es_residuo`) y no da ajuste. No se envía
ni se cierra con renglones vacíos (0 si no hay), y no se cuenta un insumo con un ajuste por
autorizar (lo contado ya lo refleja); mientras el conteo está abierto, sus insumos no reciben
ajustes sueltos. Se agrega solo el insumo que se almacena o ya tiene existencia
(`ajustes.pasa_por_el_almacen`); el que ya está en el conteo se queda. Contar, agregar, quitar,
descartar y terminar bloquean el conteo y lo vuelven a leer antes de revisar su estado: lo que
llega mientras otro lo termina o lo descarta se rechaza.

**Terminar** hace lo que pide la clase del conteo y lo devuelve; su clase y su estado dicen
qué pasó. El conteo físico arma un ajuste por diferencia y queda por autorizar, con aviso a
quienes autorizan ajustes; sin diferencias, queda cerrado sin ajustes. El inventario inicial
se cierra sin autorización y fija las existencias (abajo).

**Unidad de trabajo** (`libro.unidad_de_trabajo`): después del conteo, contar la abre con el
insumo del renglón (la regla del ajuste pendiente y lo registrado se leen ya bloqueados);
terminar y autorizar, con todos los insumos que tienen diferencia (los de sus ajustes), de
una vez y por pk, y los ajustes se aplican dentro sin volver a bloquearlos. Lo que el libro
rechaza al aplicarlos llega tal cual (`libro.MovimientoRechazado`).
Quién captura lo dice su familia en `almacen.acceso` (`del_conteo`); autorizar y rechazar se
revisan aquí (`AUTORIZAR_AJUSTES`, autor = quien lo envió).

**Inventario inicial** (#49): el conteo con el que una obra en curso fija sus existencias en una
fecha, una sola vez; las obras nuevas arrancan en cero y no lo necesitan. Se captura como un
conteo físico, pero `terminar` lo cierra sin autorización. El faltante contra lo registrado al
capturar cada insumo (`libro.existencia`: recepciones al almacén menos salidas, traspasos
enviados y devoluciones a proveedor; sin lo que llegó directo al frente ni lo que va en
tránsito) sale como consumo previo al conteo, cargado a la obra sin partida y al costo
promedio; lo que salió entre la captura y el cierre se descuenta aparte; el sobrante entra al
precio de las compras previas del insumo o, si no las tiene, a su costo de Opus. Cada
diferencia queda como un ajuste de inventario «aplicado sin autorización» y el conteo como
«cerrado»; su `resuelto_en` es la fecha del inventario inicial. Desde entonces toda salida se
registra: no hay otro inventario inicial, así que un faltante posterior ya no es consumo previo
sino un ajuste que se autoriza (conteo físico o ajuste suelto). El sobrante de un insumo con
compras previas es material de ellas: el reporte de costo se lo descuenta
(`sobrante_del_inventario_inicial`, el importe con que entró y la fecha en que se registró).

El precio de las compras previas vive en `compras`, arriba de `almacen`: `compras` registra en
su `AppConfig.ready` una fuente `fuente(obra) -> {pk del insumo: precio por unidad de Opus}`.
Sin fuente, todo sobrante entra al costo de Opus.
"""

import datetime
from collections.abc import Callable
from decimal import Decimal
from typing import NamedTuple

from django.db import IntegrityError, transaction
from django.db.models import F, Max, Sum
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

from almacen import acceso, ajustes, libro, unidades
from almacen.ajustes import AjusteRechazado
from almacen.models import (
    Ajuste,
    Conteo,
    EstadoDeAjuste,
    EstadoDeConteo,
    MotivoDeAjuste,
    RenglonDeConteo,
    TipoDeDocumento,
    UnidadDeCompra,
)
from cuentas import historial
from cuentas.acciones import Accion
from cuentas.fechas import fecha
from cuentas.permisos import puede
from obras import avisos
from presupuesto.models import Insumo

FuenteDePrecios = Callable[[object], dict[int, Decimal]]

_precios_previos: FuenteDePrecios | None = None


class ConteoRechazado(AjusteRechazado):
    """El conteo no se puede crear, capturar o resolver; el mensaje es para quien lo intentó."""


class Importes(NamedTuple):
    por_ajuste: dict[int, Decimal]  # pk del ajuste -> importe, sin signo
    neto: Decimal  # el sobrante suma y el faltante resta


class Sobrante(NamedTuple):
    """Lo que de un insumo sobró en el inventario inicial cerrado de su obra."""

    importe: Decimal  # cantidad × costo de su movimiento, sin redondear y sin IVA
    registrado: datetime.date  # la fecha local de su movimiento, con la que el cuadre lo corta


def registrar_precios_previos(fuente: FuenteDePrecios | None) -> FuenteDePrecios | None:
    """Declara de dónde sale el precio de las compras previas; devuelve la fuente anterior."""
    global _precios_previos
    anterior, _precios_previos = _precios_previos, fuente
    return anterior


def crear(quien, obra, *, todos: bool = False) -> Conteo:
    """Abre un conteo físico en la obra; con `todos`, un renglón por cada insumo con existencia."""
    return _crear(quien, obra, todos=todos, inicial=False)


def crear_inventario_inicial(quien, obra) -> Conteo:
    """Abre el inventario inicial con todos los insumos que tienen existencia registrada."""
    hecho = Conteo.objects.filter(obra=obra, inicial=True, estado=EstadoDeConteo.CERRADO).first()
    if hecho:
        raise ConteoRechazado(
            f"La obra ya tiene su inventario inicial, del {fecha(hecho.resuelto_en)}: "
            "las diferencias de ahora se corrigen con un conteo físico."
        )
    return _crear(quien, obra, todos=True, inicial=True)


def inventario_inicial(obra) -> Conteo | None:
    return Conteo.objects.filter(obra=obra, inicial=True).first()


def _crear(quien, obra, *, todos: bool, inicial: bool) -> Conteo:
    try:
        with transaction.atomic():
            conteo = Conteo.objects.create(obra=obra, creado_por=quien, inicial=inicial)
    except IntegrityError as error:
        ya = abierto(obra)
        nombre = "inventario inicial" if ya and ya.inicial else "conteo físico"
        raise ConteoRechazado(
            f"Ya hay un {nombre} abierto en la obra: termínalo o descártalo antes."
        ) from error
    if todos:
        insumos = Insumo.objects.filter(pk__in=libro.existencias(obra))
        RenglonDeConteo.objects.bulk_create(
            RenglonDeConteo(conteo=conteo, insumo=insumo, unidad=insumo.unidad)
            for insumo in insumos
        )
    return conteo


def abierto(obra) -> Conteo | None:
    return Conteo.objects.filter(
        obra=obra, estado__in=[EstadoDeConteo.CAPTURANDO, EstadoDeConteo.POR_AUTORIZAR]
    ).first()


@transaction.atomic
def agregar(conteo: Conteo, insumo) -> RenglonDeConteo:
    """Agrega un insumo de la obra que pasa por el almacén (`ajustes.pasa_por_el_almacen`) al
    conteo. Si ya estaba, devuelve su renglón, aunque el insumo haya dejado de pasar."""
    _bloquear_capturando(conteo)
    if insumo.obra_id != conteo.obra_id:
        raise ConteoRechazado("El insumo no es de la obra del conteo.")
    ya_estaba = RenglonDeConteo.objects.filter(conteo=conteo, insumo=insumo).first()
    if ya_estaba is not None:
        return ya_estaba
    ajustes.exigir_que_pase_por_el_almacen(insumo, ConteoRechazado)
    return RenglonDeConteo.objects.create(conteo=conteo, insumo=insumo, unidad=insumo.unidad)


@transaction.atomic
def quitar(renglon: RenglonDeConteo) -> None:
    _bloquear_capturando(renglon.conteo)
    renglon.delete()


@transaction.atomic
def contar(renglon: RenglonDeConteo, cantidad: Decimal | None, *, unidad=None) -> None:
    """Captura lo contado (en `unidad`, o en la de Opus) y fija como registrado la existencia de
    ese momento. `None` vacía el renglón. `unidad` es una de las que le aplican al insumo o, por
    su pk, aquella en que el renglón ya está contado, aunque haya dejado de aplicar: esa conserva
    el nombre y el factor guardados en él (ADR 0019)."""
    _bloquear_capturando(renglon.conteo)
    if cantidad is not None and cantidad < 0:
        raise ConteoRechazado("Lo contado no puede ser negativo (0 si no hay).")
    try:
        en_su_unidad = unidades.al_reabrir(
            unidad, renglon.insumo, renglon if renglon.contado is not None else None
        )
    except unidades.NoLeAplica as error:
        raise ConteoRechazado(
            f"«{unidad.nombre}» no es una unidad de {renglon.insumo.descripcion}."
        ) from error
    renglon.unidad_de_compra = unidad
    renglon.unidad = en_su_unidad.nombre_en(renglon.insumo)
    renglon.factor = en_su_unidad.factor
    renglon.contado = cantidad
    if cantidad is None:
        renglon.contado_en_opus = renglon.registrado = renglon.contado_en = None
        renglon.save()
        return
    with libro.unidad_de_trabajo([renglon.insumo]) as trabajo:
        # Lo contado ya refleja un ajuste pendiente: autorizarlo después lo contaría dos veces.
        ajustes.exigir_sin_pendientes(trabajo, [renglon.insumo])
        renglon.contado_en_opus = unidades.Cantidad(cantidad, en_su_unidad).en_opus
        renglon.registrado = trabajo.existencia(renglon.insumo)
        renglon.contado_en = timezone.now()
        renglon.save()
        unidades.anotar(renglon.insumo, TipoDeDocumento.CONTEO, unidad)


def capturar(
    conteo: Conteo, capturado: dict[RenglonDeConteo, tuple[Decimal | None, UnidadDeCompra | None]]
) -> list[str]:
    """Captura varios renglones del conteo: `{renglon: (cantidad, unidad)}`, con la cantidad ya
    en `Decimal` (`None` vacía el renglón) y la unidad de compra (`None`, la de Opus). Salta los
    que no cambiaron de cantidad ni de unidad, para no mover lo registrado. Lo rechazado no
    detiene a los demás: vuelve como mensaje, con el nombre del insumo al frente. Si un
    renglón no es del conteo, no se guarda ninguno."""
    for renglon in capturado:
        if renglon.conteo_id != conteo.pk:
            raise ConteoRechazado(f"{renglon.insumo.descripcion} no es de este conteo.")
    errores = []
    for renglon, (cantidad, unidad) in capturado.items():
        if (
            cantidad == renglon.contado
            and (unidad.pk if unidad else None) == renglon.unidad_de_compra_id
        ):
            continue
        try:
            contar(renglon, cantidad, unidad=unidad)
        except AjusteRechazado as error:
            mensaje = str(error)
            if renglon.insumo.descripcion not in mensaje:
                mensaje = f"{renglon.insumo.descripcion}: {mensaje}"
            errores.append(mensaje)
    return errores


def terminar(quien, conteo: Conteo) -> Conteo:
    """Lo que pide la clase del conteo: el físico se envía a autorizar (o, sin diferencias, se
    cierra sin ajustes); el inventario inicial se cierra y fija las existencias."""
    if conteo.inicial:
        return _cerrar_inventario_inicial(quien, conteo)
    return _enviar(quien, conteo)


@transaction.atomic
def _enviar(quien, conteo: Conteo) -> Conteo:
    """Arma un ajuste de inventario por cada diferencia y deja el conteo por autorizar (con
    aviso a quienes autorizan ajustes). Sin diferencias, se cierra sin autorización."""
    _bloquear(conteo)
    renglones = _con_diferencia(conteo)
    with libro.unidad_de_trabajo([r.insumo for r in renglones]) as trabajo:
        diferencias = _armar_ajustes(trabajo, quien, conteo, renglones)
    if not diferencias:
        _cerrar(quien, conteo)
        return conteo
    conteo.estado = EstadoDeConteo.POR_AUTORIZAR
    conteo.enviado_por = quien
    conteo.enviado_en = timezone.now()
    conteo.save(update_fields=["estado", "enviado_por", "enviado_en"])
    avisos.avisar(
        conteo.obra,
        f"{quien} envió un {conteo} con {_n_diferencias(len(diferencias))} por autorizar.",
        a_quienes_puedan=[Accion.AUTORIZAR_AJUSTES],
        de=quien,
        enlace=enlace(conteo),
        abre=acceso.del_conteo(conteo).abre,
    )
    return conteo


@transaction.atomic
def autorizar(quien, conteo: Conteo) -> None:
    """Aplica todos los ajustes del conteo juntos: si uno no se puede (la existencia bajó y ya
    no alcanza), no se aplica ninguno. Queda en el historial y avisa a quien lo envió."""
    _exigir_por_autorizar(quien, conteo)
    lista = list(_ajustes(conteo))
    with libro.unidad_de_trabajo([ajuste.insumo for ajuste in lista]):
        for ajuste in lista:
            ajustes.aplicar(quien, ajuste)
            ajustes.resolver(quien, ajuste, EstadoDeAjuste.AUTORIZADO)
    _resolver(quien, conteo, EstadoDeConteo.AUTORIZADO)
    _registrar_con_importe(quien, conteo, f"Autorizó el {conteo} de {conteo.obra}")
    avisos.avisar(
        conteo.obra,
        f"{quien} autorizó el {conteo}.",
        a=[conteo.enviado_por],
        de=quien,
        enlace=enlace(conteo),
        abre=acceso.del_conteo(conteo).abre,
    )


@transaction.atomic
def rechazar(quien, conteo: Conteo, motivo: str) -> None:
    """Rechaza el conteo completo, con motivo: sus ajustes no mueven existencias."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise ConteoRechazado("Escribe el motivo.")
    _exigir_por_autorizar(quien, conteo)
    for ajuste in _ajustes(conteo):
        ajustes.resolver(quien, ajuste, EstadoDeAjuste.RECHAZADO, motivo)
    _resolver(quien, conteo, EstadoDeConteo.RECHAZADO, motivo)
    historial.registrar(
        quien,
        f"Rechazó el {conteo} de {conteo.obra}: {motivo}",
        detalle={"conteo": conteo.pk, "obra": conteo.obra_id},
    )
    avisos.avisar(
        conteo.obra,
        f"{quien} rechazó el {conteo}: {motivo}",
        a=[conteo.enviado_por],
        de=quien,
        enlace=enlace(conteo),
        abre=acceso.del_conteo(conteo).abre,
    )


@transaction.atomic
def _cerrar_inventario_inicial(quien, conteo: Conteo) -> Conteo:
    """Cierra el inventario inicial **sin autorización** y fija las existencias: arma y aplica
    un ajuste por diferencia (estado «aplicado»), con el sobrante al precio de las compras
    previas o al costo de Opus, y deja constancia en el historial de cambios con el importe
    neto (sin IVA) de las diferencias."""
    _bloquear(conteo)
    renglones = _con_diferencia(conteo)
    costo_de_sobrante = _precio_de_sobrante(conteo.obra)
    # Todos los insumos de entrada y por pk, como `autorizar`: aplicarlos uno por uno en el
    # orden de los renglones (por descripción) podría cruzarse con quien los toma por pk.
    with libro.unidad_de_trabajo([r.insumo for r in renglones]) as trabajo:
        for ajuste in _armar_ajustes(trabajo, quien, conteo, renglones):
            ajustes.aplicar(quien, ajuste, costo_de_sobrante=costo_de_sobrante)
            ajustes.resolver(quien, ajuste, EstadoDeAjuste.APLICADO)
    _cerrar(quien, conteo)
    _registrar_con_importe(quien, conteo, f"Cerró el inventario inicial de {conteo.obra}")
    return conteo


def sobrante_del_inventario_inicial(obra) -> dict[int, Sobrante]:
    """Por pk del insumo, el sobrante del inventario inicial cerrado de la obra (sus ajustes en
    más): el importe con que entró al almacén, cantidad × costo de su movimiento sin redondear
    (el que suman `libro.cuadre` y `libro.consumo`, no el de `importes`, que va a centavos), y
    la fecha local de su registro. El faltante no está: es consumo previo. Sin inventario inicial
    cerrado, vacío. Una consulta; dos si hay sobrante."""
    en_mas = list(
        Ajuste.objects.filter(
            conteo__obra=obra,
            conteo__inicial=True,
            conteo__estado=EstadoDeConteo.CERRADO,
            en_mas=True,
        ).only("pk")
    )
    filas = (
        libro.de_los_origenes(en_mas)
        .order_by()
        .values("insumo")
        .annotate(
            importe=Sum(F("cantidad") * F("costo_unitario"), output_field=libro.IMPORTE),
            registrado=Max(TruncDate("registrado_en")),
        )
    )
    return {fila["insumo"]: Sobrante(fila["importe"], fila["registrado"]) for fila in filas}


def importes(conteo: Conteo) -> Importes:
    """El importe de cada ajuste del conteo (`ajustes.importes`: el de su movimiento si ya se
    aplicó; si no, a costo promedio) y el neto, sin IVA: el sobrante suma y el faltante resta."""
    lista = list(_ajustes(conteo))
    por_ajuste = ajustes.importes(lista)
    neto = sum((por_ajuste[a.pk] if a.en_mas else -por_ajuste[a.pk] for a in lista), Decimal(0))
    return Importes(por_ajuste, neto)


@transaction.atomic
def descartar(conteo: Conteo) -> None:
    """Borra un conteo que aún se captura. Uno con ajustes ya no se captura (se envió o se
    cerró): `ConteoRechazado` con mensaje, y se queda."""
    _bloquear_capturando(conteo)
    conteo.delete()


def enlace(conteo: Conteo) -> str:
    return reverse("almacen:conteo", args=[conteo.pk])


def _precio_de_sobrante(obra) -> Callable[[Insumo], Decimal]:
    """Al que entra el sobrante: el precio de las compras previas o el costo de Opus."""
    previos = _precios_previos(obra) if _precios_previos else {}
    return lambda insumo: previos.get(insumo.pk, insumo.costo)


def _con_diferencia(conteo: Conteo) -> list[RenglonDeConteo]:
    """Revisa que se pueda terminar y da los renglones con diferencia (lo contado y lo
    registrado no cambian: el conteo ya está bloqueado)."""
    _exigir_capturando(conteo)
    renglones = list(conteo.renglones.select_related("insumo"))
    if not renglones:
        raise ConteoRechazado("El conteo no tiene insumos.")
    vacios = [r.insumo.descripcion for r in renglones if r.contado is None]
    if vacios:
        raise ConteoRechazado(f"Falta contar: {', '.join(vacios)} (0 si no hay).")
    # Un residuo de redondeo (en unidad de Opus, como la existencia) no es diferencia.
    return [r for r in renglones if not unidades.es_residuo(r.diferencia)]


def _armar_ajustes(
    trabajo: libro.UnidadDeTrabajo, quien, conteo: Conteo, con_diferencia: list[RenglonDeConteo]
) -> list[Ajuste]:
    """Un ajuste por cada renglón con diferencia, dentro de la unidad que tiene sus insumos."""
    ajustes.exigir_sin_pendientes(trabajo, [r.insumo for r in con_diferencia])
    return [
        Ajuste.objects.create(
            insumo=r.insumo,
            en_mas=r.diferencia > 0,
            **_en_su_unidad(r),
            cantidad_en_opus=abs(r.diferencia),
            motivo=MotivoDeAjuste.CONTEO_FISICO,
            solicitado_por=quien,
            conteo=conteo,
        )
        for r in con_diferencia
    ]


def _en_su_unidad(renglon: RenglonDeConteo) -> dict:
    """La diferencia del renglón, sin signo, de regreso en la unidad en que se contó (al libro
    va la diferencia exacta, en unidad de Opus). Si ahí redondea a 0 (una caja de 100 ton y
    2E-9 ton de diferencia), va en la de Opus: no hay ajustes de cantidad cero."""
    diferencia = abs(renglon.diferencia)
    de_compra, unidad = renglon.unidad_de_compra, renglon.su_unidad
    if not unidad.desde_opus(diferencia):
        de_compra, unidad = None, unidades.OPUS
    return {
        "unidad_de_compra": de_compra,
        "unidad": unidad.nombre_en(renglon.insumo),
        "factor": unidad.factor,
        "cantidad": unidad.desde_opus(diferencia),
    }


def _cerrar(quien, conteo: Conteo) -> None:
    ahora = timezone.now()
    conteo.estado = EstadoDeConteo.CERRADO
    conteo.enviado_por = conteo.resuelto_por = quien
    conteo.enviado_en = conteo.resuelto_en = ahora
    conteo.save()


def _resolver(quien, conteo: Conteo, estado, motivo: str = "") -> None:
    conteo.estado = estado
    conteo.resuelto_por = quien
    conteo.resuelto_en = timezone.now()
    conteo.motivo_de_rechazo = motivo
    conteo.save(update_fields=["estado", "resuelto_por", "resuelto_en", "motivo_de_rechazo"])


def _ajustes(conteo: Conteo):
    return conteo.ajustes.select_related("insumo").order_by("pk")


def _bloquear(conteo: Conteo) -> None:
    """Bloquea el conteo hasta el fin de la transacción y lo vuelve a leer: quien lo captura,
    lo envía, lo cierra o lo descarta a la vez se forma en fila y ya ve lo que hizo el otro."""
    if not Conteo.objects.select_for_update(of=("self",)).filter(pk=conteo.pk).exists():
        raise ConteoRechazado("El conteo ya se descartó.")
    conteo.refresh_from_db()


def _bloquear_capturando(conteo: Conteo) -> None:
    _bloquear(conteo)
    _exigir_capturando(conteo)


def _exigir_capturando(conteo: Conteo) -> None:
    if conteo.estado != EstadoDeConteo.CAPTURANDO:
        estado = conteo.get_estado_display().lower()
        raise ConteoRechazado(f"El {conteo} ya no se captura: está {estado}.")


def _exigir_por_autorizar(quien, conteo: Conteo) -> None:
    _bloquear(conteo)
    if conteo.estado != EstadoDeConteo.POR_AUTORIZAR:
        raise ConteoRechazado(f"El {conteo} no está por autorizar.")
    if not puede(quien, Accion.AUTORIZAR_AJUSTES, conteo.obra_id, autor=conteo.enviado_por):
        raise ConteoRechazado(
            "No puedes autorizar este conteo: nadie autoriza lo que envió, salvo dirección."
        )


def _registrar_con_importe(quien, conteo: Conteo, que: str) -> None:
    """Deja en el historial lo que se hizo con el conteo, cuántas diferencias tuvo y su importe
    neto, sin IVA."""
    historial.registrar(
        quien,
        f"{que} ({_n_diferencias(conteo.ajustes.count())}).",
        detalle={
            "conteo": conteo.pk,
            "obra": conteo.obra_id,
            "importe": str(importes(conteo).neto),
        },
    )


def _n_diferencias(n: int) -> str:
    return "1 diferencia" if n == 1 else f"{n} diferencias"
