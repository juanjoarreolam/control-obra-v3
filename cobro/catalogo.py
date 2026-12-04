"""El catálogo del contrato: sus conceptos, la liga de cada uno a posiciones y los planos de
conjunto que le tocan. Lo captura control de obra; los permisos los pregunta la pantalla
(`Accion.PREPARAR_ESTIMACIONES_AL_CLIENTE`), no este módulo.

    de(contrato) -> [ConceptoDelContrato]
    por_grupo(filas) -> [Grupo]           # por el grupo de cada concepto, con su subtotal
    EnElCatalogo(concepto, partidas=())   # un renglón del catálogo con su importe contratado
    agregar(quien, contrato, *, clave, grupo, descripcion, unidad, cantidad, precio_alzado,
            unidad_de_conteo="", convenio=None) -> ConceptoDelContrato
    cambiar(quien, concepto, *, convenio=None, **datos)  # solo los datos que cambian
    quitar(concepto)                                     # solo con el catálogo original abierto
    cerrar(quien, contrato) -> bool                      # cierra el catálogo original

    candidatas(contrato) -> [Candidata]   # las posiciones de los prototipos del contrato
    prototipos(contrato) -> [Presupuesto] # los de sus lotes vigentes
    ligadas(concepto) -> [PartidaDeControl]  # las que identifican sus posiciones ligadas
    partidas_ligadas(contrato) -> {pk del concepto: [Grupo]}  # por prototipo › nivel, «fuera»
    por_prototipo_y_nivel(filas) -> [Grupo]  # candidatas o ligadas, con sus niveles en subgrupos
    ligar(concepto, posiciones) / elegir_posiciones(concepto, posiciones) / desligar(...)
    asignar_planos(concepto, planos)

**El catálogo original** se captura libremente mientras está abierto: conceptos nuevos,
correcciones y conceptos quitados no dejan rastro. Control de obra lo cierra con una acción
explícita (el primer borrador de estimación también lo cierra) y desde entonces todo cambio a los
datos contractuales de un concepto (clave, grupo, descripción, unidad, cantidad o P.A.) y todo
concepto nuevo (un extraordinario) cita un convenio de catálogo del contrato y queda en el
historial del concepto (`CambioDeConcepto`). La unidad de conteo, las posiciones ligadas y los
planos son de la app, no del contrato: cambian sin convenio. Pero mientras el concepto tenga
unidades en una estimación emitida no cambia su unidad de conteo ni se le quitan posiciones: se
rechaza con la salida, cancelar desde la última estimación hacia atrás. Agregarle posiciones sí se
puede, porque no toca lo cobrado (ADR 0022).

**La liga** es a posiciones (`vigente.Posicion`: la partida de la rama modelo con sus réplicas)
de los prototipos cuyos lotes cubre el contrato, y con ellas a todos esos lotes; se guarda con la
partida que identifica la posición (`Posicion.clave`). Una posición se liga a lo más a un
concepto del contrato (ADR 0006): la base lo garantiza aunque dos lleguen a la vez. Un concepto
sin posiciones ligadas se estima a mano; para ligarle posiciones necesita unidad de conteo y que
el borrador abierto no le lleve volumen a mano: cuenta por unidades o a mano, no por las dos.

Toda escritura bloquea primero la fila del contrato: es el documento de la operación (ADR 0010).
"""

from dataclasses import dataclass, replace
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from almacen.cifras import cifra
from cobro import contratos, unidades
from cobro.models import (
    CambioDeConcepto,
    ConceptoDelContrato,
    Contrato,
    ConvenioModificatorio,
    EstadoDeEstimacion,
    FotoDeLaEstimacion,
    PosicionLigada,
    TipoDeConvenio,
    UnidadDeConteo,
    VolumenAMano,
)
from presupuesto import vigente
from presupuesto.agrupar import Grupo, agrupar, por_etiqueta
from presupuesto.models import PartidaDeControl, Presupuesto


class CatalogoRechazado(Exception):
    """Algo del catálogo que no se puede guardar; el texto es para el usuario."""


# Los datos que dicen el contrato y su convenio: con el catálogo cerrado, cambiarlos cita uno.
_CONTRACTUALES = {
    "clave": "Clave del cliente",
    "grupo": "Grupo",
    "descripcion": "Descripción",
    "unidad": "Unidad",
    "cantidad": "Cantidad contractual",
    "precio_alzado": "Precio alzado",
}
_DATOS = (*_CONTRACTUALES, "unidad_de_conteo")
EXTRAORDINARIO = "Extraordinario"
_SIN_QUITAR_POSICIONES = "no se le quitan posiciones"


def de(contrato: Contrato) -> list[ConceptoDelContrato]:
    """Los conceptos del contrato en el orden en que se capturaron, con sus planos y con
    cuántas posiciones tiene ligadas cada uno (`concepto.ligadas`)."""
    conceptos = list(
        ConceptoDelContrato.objects.filter(contrato=contrato)
        .select_related("convenio")
        .prefetch_related("planos")
    )
    ligadas: dict[int, int] = {}
    for concepto_id in PosicionLigada.objects.filter(contrato=contrato).values_list(
        "concepto", flat=True
    ):
        ligadas[concepto_id] = ligadas.get(concepto_id, 0) + 1
    for concepto in conceptos:
        concepto.ligadas = ligadas.get(concepto.pk, 0)
    return conceptos


@dataclass(frozen=True)
class EnElCatalogo:
    """Un concepto en la pantalla del catálogo. Lo que la pantalla agregue por concepto (sus
    partidas ligadas, por ejemplo) va como un campo más, cargado en la vista."""

    concepto: ConceptoDelContrato
    # Sus partidas ligadas por prototipo › nivel (`partidas_ligadas`); vacío: se estima a mano.
    partidas: list[Grupo] | tuple = ()

    @property
    def importe(self) -> Decimal:
        """El contratado: cantidad contractual por P.A."""
        return contratos.centavos(self.concepto.cantidad * self.concepto.precio_alzado)


def por_grupo(filas) -> list[Grupo]:
    """Los renglones agrupados por el grupo de su concepto (`fila.concepto.grupo`), con el
    subtotal de sus `fila.importe`: los del catálogo (`EnElCatalogo`) o los de una estimación
    (`estimaciones.EnLaEstimacion`, ver `Contenido.grupos`). Los grupos son texto libre con
    numeración («4.2 Obra civil»): salen en el orden en que se capturaron (el de primera
    aparición), ni alfabético ni natural, y los conceptos de un grupo que no son consecutivos se
    juntan bajo él en su orden de captura. No consulta la base."""
    return agrupar(
        filas,
        lambda fila: fila.concepto.grupo,
        subtotal=lambda suyas: sum((fila.importe for fila in suyas), Decimal(0)),
    )


@transaction.atomic
def agregar(
    quien, contrato: Contrato, *, convenio: ConvenioModificatorio | None = None, **datos
) -> ConceptoDelContrato:
    """Con el catálogo original abierto, un concepto más; cerrado, un extraordinario que cita
    su convenio."""
    contrato = contratos.bloquear(contrato)
    validados = _validar(**datos)
    if not contrato.catalogo_abierto:
        _exigir_convenio(contrato, convenio, "Un concepto nuevo es extraordinario")
    else:
        convenio = None
    _clave_libre(contrato, validados["clave"])
    try:
        with transaction.atomic():
            nuevo = ConceptoDelContrato.objects.create(
                contrato=contrato, convenio=convenio, **validados
            )
    except IntegrityError:
        raise _clave_ocupada(validados["clave"]) from None
    if convenio is not None:
        CambioDeConcepto.objects.create(
            concepto=nuevo, que=EXTRAORDINARIO, nuevo=str(nuevo), convenio=convenio, hecho_por=quien
        )
    return nuevo


@transaction.atomic
def cambiar(
    quien, concepto: ConceptoDelContrato, *, convenio: ConvenioModificatorio | None = None, **datos
) -> None:
    """Cambia los `datos` que lleguen (los que no, se quedan). Con el catálogo cerrado, si cambia
    algún dato contractual hace falta un convenio de catálogo del contrato, y cada uno queda en
    el historial del concepto con su valor anterior y el nuevo."""
    contrato = contratos.bloquear(concepto.contrato)
    concepto = ConceptoDelContrato.objects.get(pk=concepto.pk)
    desconocidos = set(datos) - set(_DATOS)
    if desconocidos:
        raise TypeError(f"Datos que no son de un concepto: {sorted(desconocidos)}")
    validados = _validar(**({campo: getattr(concepto, campo) for campo in _DATOS} | datos))
    cambian = [c for c in _DATOS if validados[c] != getattr(concepto, c)]
    contractuales = [c for c in cambian if c in _CONTRACTUALES]
    if not cambian:
        return
    if "unidad_de_conteo" in cambian:
        _sin_unidades_emitidas(concepto, "no cambia su unidad de conteo")
    if not validados["unidad_de_conteo"] and concepto.posiciones.exists():
        raise CatalogoRechazado(
            "Un concepto con posiciones ligadas cuenta por nivel, vivienda o edificio: "
            "desliga sus posiciones para estimarlo a mano."
        )
    if "clave" in cambian:
        _clave_libre(contrato, validados["clave"], sin=concepto)
    con_historial = contractuales and not contrato.catalogo_abierto
    if con_historial:
        _exigir_convenio(contrato, convenio, "Con el catálogo original cerrado, el cambio")
        CambioDeConcepto.objects.bulk_create(
            CambioDeConcepto(
                concepto=concepto,
                que=_CONTRACTUALES[campo],
                anterior=_texto(getattr(concepto, campo)),
                nuevo=_texto(validados[campo]),
                convenio=convenio,
                hecho_por=quien,
            )
            for campo in contractuales
        )
    for campo in cambian:
        setattr(concepto, campo, validados[campo])
    try:
        with transaction.atomic():
            concepto.save(update_fields=cambian)
    except IntegrityError:
        raise _clave_ocupada(validados["clave"]) from None


def _sin_unidades_emitidas(concepto: ConceptoDelContrato, que: str) -> None:
    """Lo cobrado se identifica por concepto, lote, nivel y orientación: si el concepto cambia cómo
    cuenta, la app vuelve a proponerlo (ADR 0022). Solo cuentan las emitidas: una cancelada o una
    unidad excluida no bloquean. La primera emitida dice hasta dónde hay que cancelar."""
    unidad = (
        unidades.emitidas()
        .filter(concepto=concepto)
        .select_related("estimacion")
        .order_by("estimacion__numero")
        .first()
    )
    if unidad is not None:
        raise CatalogoRechazado(
            f"«{concepto}» tiene unidades emitidas en la {unidad.estimacion}: {que}. Para "
            "cambiarlo, cancela desde la última estimación hacia atrás, hasta la "
            f"{unidad.estimacion}."
        )


@transaction.atomic
def quitar(concepto: ConceptoDelContrato) -> None:
    """Solo mientras el catálogo original está abierto: cerrado, un concepto que ya no va se
    deja en cero con su convenio."""
    contrato = contratos.bloquear(concepto.contrato)
    if not contrato.catalogo_abierto:
        raise CatalogoRechazado(
            f"El catálogo original ya está cerrado: «{concepto.clave}» no se quita; si un "
            "convenio lo cancela, cambia su cantidad a cero citándolo."
        )
    ConceptoDelContrato.objects.filter(pk=concepto.pk).delete()


@transaction.atomic
def cerrar(quien, contrato: Contrato) -> bool:
    """Cierra el catálogo original: desde ahora todo cambio cita un convenio. False si ya estaba
    cerrado (no cambia nada)."""
    contrato = contratos.bloquear(contrato)
    if not contrato.catalogo_abierto:
        return False
    if not ConceptoDelContrato.objects.filter(contrato=contrato).exists():
        raise CatalogoRechazado(
            "El catálogo original no tiene conceptos: captúralos antes de cerrarlo."
        )
    contrato.catalogo_cerrado_en = timezone.now()
    contrato.catalogo_cerrado_por = quien
    contrato.save(update_fields=["catalogo_cerrado_en", "catalogo_cerrado_por"])
    return True


# La liga a posiciones y a planos.


@dataclass(frozen=True)
class Candidata:
    """Una posición de un prototipo del contrato, con el concepto al que está ligada (None si
    está libre)."""

    posicion: vigente.Posicion
    concepto: ConceptoDelContrato | None

    @property
    def clave(self) -> int:
        return self.posicion.clave

    @property
    def nombre(self) -> str:
        return self.posicion.nombre

    @property
    def etiqueta(self) -> str:
        return self.posicion.etiqueta

    @property
    def presupuesto(self) -> Presupuesto:
        return self.posicion.presupuesto


def candidatas(contrato: Contrato) -> list[Candidata]:
    """Las posiciones de los prototipos cuyos lotes vigentes cubre el contrato, prototipo por
    prototipo y en el orden del árbol, cada una con el concepto del contrato que la tiene."""
    de_quien = {
        liga.partida_id: liga.concepto
        for liga in PosicionLigada.objects.filter(contrato=contrato).select_related("concepto")
    }
    return [
        Candidata(posicion, de_quien.get(posicion.clave))
        for presupuesto in prototipos(contrato)
        for posicion in vigente.posiciones(presupuesto)
    ]


def prototipos(contrato: Contrato) -> list[Presupuesto]:
    """Los presupuestos de los lotes vigentes del contrato, en el orden de la obra."""
    return list(
        dict.fromkeys(fila.presupuesto for fila in contratos.lotes(contrato) if not fila.retirado)
    )


def ligadas(concepto: ConceptoDelContrato) -> list[PartidaDeControl]:
    """Las partidas que identifican las posiciones ligadas al concepto, en el orden en que se
    ligaron (también las de una posición que ya no está en los prototipos del contrato)."""
    return [
        liga.partida
        for liga in PosicionLigada.objects.filter(concepto=concepto)
        .select_related(*vigente.para_nombrar(partida="partida"))
        .order_by("pk")
    ]


@dataclass(frozen=True)
class Ligada:
    """Una partida de control ligada a un concepto del contrato, como la nombra la pantalla.
    `fuera`: su posición ya no está en los prototipos del contrato (quitaron sus lotes o se
    retiró del presupuesto)."""

    partida: PartidaDeControl
    fuera: bool = False

    @property
    def nombre(self) -> str:
        """«Agrupador › concepto», o el del agrupador (ADR 0018)."""
        return self.partida.nombre

    @property
    def etiqueta(self) -> str:
        return self.partida.etiqueta

    @property
    def presupuesto(self) -> Presupuesto:
        return self.partida.presupuesto


def partidas_ligadas(contrato: Contrato) -> dict[int, list[Grupo]]:
    """Las partidas ligadas a cada concepto del contrato (por su pk; los que se estiman a mano no
    salen), agrupadas por prototipo y, dentro, por nivel (`Grupo.subgrupos`, `por_etiqueta`: lo
    sin nivel al final, con el rótulo único). Las de los prototipos del contrato van en el orden
    del árbol; las que ya salieron de ellos (`Ligada.fuera`), después, en el orden en que se
    ligaron. Para las pantallas del catálogo y de unidades terminadas: `de`, la que usan el
    borrador, la vista previa, el PDF y la emisión, no las carga. Las consultas no crecen con los
    conceptos ni con las partidas (las de `candidatas` y una más para las de fuera)."""
    del_contrato = candidatas(contrato)
    por_concepto: dict[int, list[Ligada]] = {}
    for candidata in del_contrato:
        if candidata.concepto is not None:
            por_concepto.setdefault(candidata.concepto.pk, []).append(
                Ligada(candidata.posicion.manda)
            )
    fuera = (
        PosicionLigada.objects.filter(contrato=contrato)
        .exclude(partida__in=[c.clave for c in del_contrato])
        .select_related(*vigente.para_nombrar(partida="partida"))
        .order_by("pk")
    )
    for liga in fuera:
        por_concepto.setdefault(liga.concepto_id, []).append(Ligada(liga.partida, fuera=True))
    return {pk: por_prototipo_y_nivel(suyas) for pk, suyas in por_concepto.items()}


def por_prototipo_y_nivel(filas) -> list[Grupo]:
    """Posiciones (`Candidata`) o partidas ligadas (`Ligada`) por prototipo (`fila.presupuesto`,
    su nombre en la banda), en el orden en que llegan, y dentro de cada uno por nivel
    (`Grupo.subgrupos`, con `por_etiqueta`: lo sin nivel al final con el rótulo único). No
    consulta la base."""
    return [
        replace(
            prototipo,
            subgrupos=tuple(por_etiqueta(prototipo.filas, prototipo.clave)),
        )
        for prototipo in agrupar(filas, lambda fila: fila.presupuesto, etiqueta=lambda p: p.nombre)
    ]


@transaction.atomic
def ligar(concepto: ConceptoDelContrato, posiciones) -> None:
    """Liga al concepto esas posiciones (sus claves, `Posicion.clave`, o las partidas que las
    identifican); las que ya eran suyas se quedan. Todo o nada: `CatalogoRechazado` si alguna no
    es de los prototipos del contrato o ya está ligada a otro concepto de él (dice a cuál)."""
    contrato, concepto = _para_ligar(concepto)
    _ligar(contrato, concepto, posiciones, {c.clave: c for c in candidatas(contrato)})


@transaction.atomic
def elegir_posiciones(concepto: ConceptoDelContrato, posiciones) -> None:
    """Las posiciones ligadas al concepto, de entre las de los prototipos del contrato, pasan a
    ser esas: liga las nuevas y desliga las que faltan (todo o nada, como `ligar`). Con unidades
    emitidas no le falta ninguna: agregarle sí se puede (ADR 0022). Una ligada que ya no está en
    esos prototipos no se toca: se desliga con `desligar`."""
    contrato, concepto = _para_ligar(concepto)
    por_clave = {c.clave: c for c in candidatas(contrato)}
    elegidas = {vigente.pk_de(p) for p in posiciones}
    suyas = {clave for clave, c in por_clave.items() if c.concepto and c.concepto.pk == concepto.pk}
    if suyas - elegidas:
        _sin_unidades_emitidas(concepto, _SIN_QUITAR_POSICIONES)
    _ligar(contrato, concepto, elegidas, por_clave)
    PosicionLigada.objects.filter(concepto=concepto, partida__in=suyas - elegidas).delete()
    _sin_fotos_de_avance_si_quedo_a_mano(concepto)


def _para_ligar(concepto: ConceptoDelContrato) -> tuple[Contrato, ConceptoDelContrato]:
    contrato = contratos.bloquear(concepto.contrato)
    concepto = ConceptoDelContrato.objects.get(pk=concepto.pk)
    if not concepto.unidad_de_conteo:
        raise CatalogoRechazado(
            f"Elige la unidad de conteo de «{concepto}» (nivel, vivienda o edificio) antes de "
            "ligarle posiciones."
        )
    return contrato, concepto


def _ligar(contrato: Contrato, concepto: ConceptoDelContrato, posiciones, por_clave) -> None:
    nuevas = []
    for clave in dict.fromkeys(vigente.pk_de(p) for p in posiciones):
        candidata = por_clave.get(clave)
        if candidata is None:
            raise CatalogoRechazado(
                "Esa posición no es de los prototipos de los lotes del contrato."
            )
        if candidata.concepto is None:
            nuevas.append(candidata)
        elif candidata.concepto.pk != concepto.pk:
            raise CatalogoRechazado(
                f"«{candidata.nombre}» ya está ligada a «{candidata.concepto}»: una posición se "
                "liga a lo más a un concepto del contrato."
            )
    if nuevas:
        _sin_volumen_a_mano(concepto)
    PosicionLigada.objects.bulk_create(
        PosicionLigada(contrato=contrato, concepto=concepto, partida_id=c.clave) for c in nuevas
    )


def _sin_volumen_a_mano(concepto: ConceptoDelContrato) -> None:
    """Es la regla de `borradores.a_mano` vista al revés: un concepto cuenta por unidades o a mano,
    no por las dos (ADR 0006). Solo pregunta al ligar una nueva: guardar menos posiciones es la
    salida de quien ya quedó con las dos cosas."""
    volumen = (
        VolumenAMano.objects.filter(
            concepto=concepto, estimacion__estado=EstadoDeEstimacion.BORRADOR
        )
        .select_related("estimacion")
        .first()
    )
    if volumen is not None:
        raise CatalogoRechazado(
            f"«{concepto}» tiene volumen a mano en el borrador de la {volumen.estimacion}: cuenta "
            "por unidades o a mano, no por las dos. Vacía primero su volumen a mano y luego liga "
            "sus posiciones."
        )


@transaction.atomic
def desligar(concepto: ConceptoDelContrato, posicion) -> None:
    """Quita la liga del concepto a esa posición (su clave o la partida que la identifica), si no
    tiene unidades emitidas (ADR 0022)."""
    contratos.bloquear(concepto.contrato)
    _sin_unidades_emitidas(concepto, _SIN_QUITAR_POSICIONES)
    PosicionLigada.objects.filter(concepto=concepto, partida=vigente.pk_de(posicion)).delete()
    _sin_fotos_de_avance_si_quedo_a_mano(concepto)


def _sin_fotos_de_avance_si_quedo_a_mano(concepto: ConceptoDelContrato) -> None:
    """Sin ninguna posición cuenta a mano y el avance ya no le propone fotos: las que tenía elegidas
    en el borrador abierto se sueltan de una vez, sin esperar a emitir (con alguna posición, las que
    ya no se proponen solo dejan de contar: `estimaciones.de`). Se quita la elección, como en
    `borradores.elegir_fotos`: la foto sigue en su captura y su archivo en el bucket. Las subidas
    aparte, y las de una emitida o una cancelada, se quedan."""
    if PosicionLigada.objects.filter(concepto=concepto).exists():
        return
    FotoDeLaEstimacion.objects.filter(
        concepto=concepto,
        estimacion__estado=EstadoDeEstimacion.BORRADOR,
        de_avance__isnull=False,
    ).delete()


@transaction.atomic
def asignar_planos(concepto: ConceptoDelContrato, planos) -> None:
    """Los planos de conjunto del concepto pasan a ser esos (un plano sirve a varios)."""
    contrato = contratos.bloquear(concepto.contrato)
    planos = list(planos)
    for plano in planos:
        if plano.contrato_id != contrato.pk:
            raise CatalogoRechazado(f"El plano «{plano}» no es de este contrato.")
    concepto.planos.set(planos)


def _validar(
    *,
    clave: str,
    grupo: str,
    descripcion: str,
    unidad: str,
    cantidad: Decimal | None,
    precio_alzado: Decimal | None,
    unidad_de_conteo: str = "",
) -> dict:
    clave, grupo, unidad = (" ".join((t or "").split()) for t in (clave, grupo, unidad))
    descripcion = (descripcion or "").strip()
    if not clave:
        raise CatalogoRechazado("Escribe la clave del cliente del concepto.")
    if not grupo:
        raise CatalogoRechazado("Escribe el grupo del concepto (p. ej. «4.2 Obra civil»).")
    if not descripcion:
        raise CatalogoRechazado("Describe el concepto.")
    if not unidad:
        raise CatalogoRechazado("Escribe la unidad del concepto.")
    if cantidad is None or cantidad < 0:
        raise CatalogoRechazado("La cantidad contractual es cero o más.")
    if precio_alzado is None or precio_alzado <= 0:
        raise CatalogoRechazado("El precio alzado debe ser mayor que cero.")
    unidad_de_conteo = unidad_de_conteo or ""
    if unidad_de_conteo and unidad_de_conteo not in UnidadDeConteo.values:
        raise CatalogoRechazado("La unidad de conteo es nivel, vivienda o edificio.")
    return {
        "clave": clave,
        "grupo": grupo,
        "descripcion": descripcion,
        "unidad": unidad,
        "cantidad": Decimal(cantidad),
        "precio_alzado": contratos.centavos(precio_alzado),
        "unidad_de_conteo": unidad_de_conteo,
    }


def _exigir_convenio(contrato: Contrato, convenio, que: str) -> None:
    if convenio is None:
        raise CatalogoRechazado(f"{que} cita el convenio modificatorio que lo respalda.")
    if convenio.contrato_id != contrato.pk:
        raise CatalogoRechazado(f"El convenio {convenio.numero} no es de este contrato.")
    if TipoDeConvenio.CATALOGO not in convenio.tipos:
        raise CatalogoRechazado(
            f"El convenio {convenio.numero} no cambia el catálogo: elige uno de tipo «catálogo»."
        )


def _clave_libre(contrato: Contrato, clave: str, sin: ConceptoDelContrato | None = None) -> None:
    otros = ConceptoDelContrato.objects.filter(contrato=contrato, clave__iexact=clave)
    if sin is not None:
        otros = otros.exclude(pk=sin.pk)
    if otros.exists():
        raise _clave_ocupada(clave)


def _clave_ocupada(clave: str) -> CatalogoRechazado:
    return CatalogoRechazado(f"El concepto {clave} ya está en el catálogo del contrato.")


def _texto(valor) -> str:
    if isinstance(valor, Decimal):
        return cifra(valor)
    return str(valor)
