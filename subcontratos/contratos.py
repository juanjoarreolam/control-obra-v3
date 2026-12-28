"""El contrato con contratista (subcontrato o destajo): alta, alcance por posición, anticipos,
autorización y cambios al contrato (ADR 0002, 0003 y 0010). Los permisos de ver y editar los
pregunta la pantalla; autorizar los pregunta este módulo: nadie que haya creado, llenado o enviado
el contrato lo autoriza, ni quien propuso el cambio, salvo dirección (`autores`). Rechazar avisa,
con el motivo, a quien lo capturó y a quien lo envió esa vez, o a quien propuso el cambio;
autorizar no avisa.

    dar_de_alta(quien, obra, *, tipo, contratista, empresa, dias_de_credito, iva,
                retenciones=(), ya_estimado=0, anticipo_por_amortizar=0) -> ContratoConContratista
    RetencionDelAlta(nombre, porcentaje, retenido=0)  # cada una de `retenciones`
    cambiar_datos(quien, contrato, **los mismos datos)  # solo en borrador; `retenciones`, la
                                                        # lista entera
    datos_de(contrato) -> {dato: valor}               # los mismos datos, como los capturó
    cambiar_empresa_y_dias(quien, contrato, *, empresa, dias_de_credito)
                                                      # en cualquier estado, sin cambio al
                                                      # contrato; solo quien lo edita en su obra
                                                      # (antes de autorizarse, cuenta como llenarlo)
    empresa_propuesta(contratista) -> Empresa | None  # la que el alta le propone: la de su último
                                                      # contrato con empresa, en cualquier obra
    empresas_propuestas() -> {pk del contratista: pk de la empresa}
    de_la_obra(obra) -> [ContratoConContratista]

    como_se_modifica(contrato) -> ComoSeModifica      # su ModoDeModificar: DIRECTO (borrador),
                                                      # CON_UN_CAMBIO (autorizado) o NO_SE_MODIFICA
                                                      # (por autorizar), con su porqué
    modificar(quien, contrato, descripcion, *modificaciones) -> CambioAlContrato | None
                                                      # decide bajo el candado: aplica ya,
                                                      # propone el cambio o lo rechaza
    editar(quien, contrato, *modificaciones)          # en borrador: se aplican ya
    proponer_cambio(quien, contrato, descripcion, *modificaciones) -> CambioAlContrato
                                                      # autorizado: surten efecto al autorizarse
    Entra(posicion, cargos, precio=None) / Sale(cargos) / Precio(posicion, precio) /
    Iva(porcentaje) / Retencion(porcentaje, retencion) / RetencionNueva(nombre, porcentaje) /
    SinRetencion(retencion) / Anticipo(monto, fecha) / SinAnticipo(anticipo)
                                                      # Retencion: el % de una retención del
                                                      # contrato (ella o su pk)
    retencion_del_contrato(contrato, retencion) -> RetencionDelContrato | None
                                                      # ella o su pk, si es del contrato
    modificaciones_del_renglon(contrato, posicion, *, precio, cargos) -> [modificación]
                                                      # lo que lleva el renglón a ese precio y lotes

    enviar(quien, contrato)                           # borrador -> por autorizar
    autorizar(quien, contrato, *, huella_vista=None)  # solo si dice lo que se vio
    rechazar(quien, contrato, motivo)                 # rechazado vuelve a borrador
    huella(contrato, filas, base, retenciones, anticipos) -> str
                                                      # de lo que se autoriza, con clave
    autorizar_cambio(quien, cambio, *, huella_vista=None) / rechazar_cambio(quien, cambio, motivo)
    huella_del_cambio(cambio, plan) -> str            # de lo que su plan aplicaría, con clave
    exigir_lo_que_se_vio(huella_vista, la_de_hoy, que, *, revisa=, rechazo=)
                                                      # la regla de las tres huellas (también la de
                                                      # `estimaciones`): si no es la de hoy, lo
                                                      # rechaza y pide revisarlo
    autorizable(usuario, contrato_o_cambio) -> bool   # ¿está por autorizar y le toca?
    le_toca_autorizar(usuario, contrato) -> bool      # sin mirar el estado: ninguno de sus
                                                      # autores, salvo dirección
    no_autoriza_por_autor(usuario, contrato) -> bool  # por autorizar, con el permiso, y no le
                                                      # toca por ser su autor: la pantalla se lo
                                                      # dice
    autores(contrato) -> {pk}                         # quien lo creó, quien lo envió y quienes lo
                                                      # llenaron o enviaron alguna vez
    donde_es_autor(usuario) -> Q                      # lo mismo en la base, para filtrar contratos
    espera_al_saldo(contrato) -> str | None           # el aviso, si su autorización espera a que
                                                      # se cierre el saldo inicial de avance (el
                                                      # de un cambio lo dice su plan)

    alcance(contrato) -> [RenglonEnElAlcance]         # con sus partidas × lote, lo que salió
                                                      # (`quitadas_con_devengado`) y su monto
    monto(contrato, renglones=None) -> Decimal        # lo ya estimado a su fecha de alta, lo que
                                                      # sigue de su paso base a 100 % y lo
                                                      # devengado por lo que salió (ADR 0021)
    montos(contratos) -> {pk del contrato: Decimal}   # el de varios, sin una consulta por cada uno
    importe(precio, anterior, paso) -> Decimal        # el de un incremento de paso
    plan_del_cambio(cambio) -> PlanDelCambio          # lo que su autorización aplicaría hoy: de
                                                      # lo que entra, su lote de hoy, su paso, su
                                                      # precio y lo que cuenta en el monto; de lo
                                                      # que sale, lo devengado que conserva; de
                                                      # cada precio, de cuánto a cuánto pasa y
                                                      # con él el monto; o por qué hoy se
                                                      # rechazaría
    planes_de_los_cambios(cambios, alcances=None) -> {pk del cambio: PlanDelCambio}
                                                      # el de varios, con una lectura de cada
                                                      # contrato, de su alcance y del saldo
                                                      # inicial de avance por obra
    lectura_de_opus(contrato) -> LecturaDeOpus       # cómo se lee su importe de Opus: completo
                                                      # (subcontrato) o su mano de obra (destajo),
                                                      # a salario base o real
    importes_de_opus(contrato, sin_porcentaje=, lectura=None, renglones=None)
                                    -> {pk del renglón: Decimal}
    opus_de_la_posicion(contrato, opciones, sin_porcentaje=) -> OpusDeLaPosicion
                                                      # el de cada lote de la posición, para
                                                      # compararlo con el precio
    opciones(contrato, posicion) -> [Opcion]          # los lotes de la posición, si entran o no;
                                                      # de una retirada, los que el contrato tiene
    no_entran_al_alcance(obra, pares) -> {par: NoSeCaptura | None}
                                                      # `avance.reglas.por_que_no`, sin
                                                      # distinguir la de fuera de los lotes
    por_que_no_entra(motivo, nombre) -> str           # con qué el envío rechaza lo que no entra
    bloquear(contrato) -> ContratoConContratista      # el candado del contrato, para todo
                                                      # `subcontratos`

**Empresa y días de crédito** (spec #35). El contrato lleva la empresa que le paga al contratista y
sus días de crédito, un entero de 0 a 999 (cero: de contado). Los dos son obligatorios en el
alta y en los datos en borrador. Después, en cualquier estado, los cambia quien edita contratos con
contratistas en su obra (`cambiar_empresa_y_dias`, que lo pregunta aquí y no solo en la pantalla),
sin proponer un cambio al contrato; la empresa no se vacía una vez puesta. Cada estimación congela
al autorizarse los días que su contrato tiene entonces (`estimaciones.autorizar`). Los contratos de
antes de la spec quedaron sin empresa y de contado.

**Retenciones al contratista** (spec #3). El contrato guarda una lista (`RetencionDelContrato`),
cero o más, en el orden en que se dieron de alta. El alta y los datos en borrador la reciben
entera (`retenciones`): cada una con nombre (único en su contrato, sin distinguir mayúsculas), %
de 0 a 100 sobre el importe sin IVA y lo retenido a la fecha de alta, cero o más. La «Retención»
(`RETENCION`) es la que la migración les dio a los contratos que ya había.

**Cambios a las retenciones** (spec #3, ticket #13). Un cambio al contrato le cambia el % a una de
sus retenciones (`Retencion`), agrega una (`RetencionNueva`: nombre que no repite otro del
contrato ni de otra nueva del mismo cambio, sin distinguir mayúsculas, % y nada retenido) o quita
una (`SinRetencion`); de cada retención dice una sola cosa. Solo se quita la que no tiene nada
retenido a la fecha de alta, no está en ninguna estimación enviada (por autorizar o autorizada,
aunque ahí retuviera cero: lo emitido no se reescribe) ni tiene devoluciones; a las demás se les
baja el % a cero. Al quitarla se va con ella lo que el borrador le sobrescribió. El cambio dice lo
que hará con cada una (`PlanDelCambio.retenciones`) y la autorización lo revisa otra vez: la
retención pudo entrar a una estimación enviada, o su nombre ocuparse, mientras esperaba.

**Alcance por posición.** Un renglón es una posición (`vigente.Posicion.clave`: la partida de la
rama modelo, o la partida misma sin lotes) a un precio sin IVA, con las partidas × lote de esa
posición que cubre (las réplicas en los lotes elegidos; ninguno en urbanización). Un contrato
mezcla presupuestos de su obra. Qué partida entra en qué lote lo dicen las reglas de la captura
(`avance.reglas.por_que_no`): lo retirado o pendiente no entra, y una partida entra a su lote de
hoy. El monto se deriva: lo que ya traía estimado a su fecha de alta, lo que sigue de su paso base
a 100 % y lo devengado por lo que salió, con el precio con que se estima (ADR 0021). Mientras el
contrato no se autoriza aún no hay paso base y cuenta con el paso de hoy, el que le quedará al
autorizarlo.

**Una partida × lote, a lo más en un alcance vigente** (autorizado y no quitado; ADR 0003): la
base lo garantiza aunque dos se autoricen a la vez. Un borrador no la aparta, pero no se le
agrega lo que ya está en el alcance vigente de otro contrato. Al volverse vigente cada partida ×
lote guarda su **paso base**, el validado ese día (`avance.capturas.pasos`), y su fecha de
entrada; un cambio que la quita guarda la fecha y el paso validado ese día, y la deja libre para
otro contrato desde ese mismo día.

**Con el saldo inicial de avance abierto no se autoriza** un contrato ni un cambio que le mete
partidas (spec #792): su paso base sale del saldo, que aún no se conoce; con él abierto sería 0 y
la estimación de subcontrato propondría pagar lo que el contrato ya traía estimado. Se pregunta
`avance.saldo_inicial.abierto` sin tomar la obra: si el saldo se abre en el mismo instante, el
contrato queda como uno autorizado antes de abrirlo. El cambio que no mete partidas (saca lotes,
cambia precios, el IVA, la retención o los anticipos) se autoriza como siempre.

**Autorizar un contrato vale para lo que se vio** (spec #186). El formulario lleva la `huella` de lo
que se autoriza: tipo, contratista, partidas, lotes y precios, la base de avance de cada uno, IVA,
retenciones, empresa, días de crédito, anticipos y saldos a la fecha de alta. Con el contrato ya
bloqueado, y después de las demás reglas, si ya es otra no se autoriza y se pide revisarlo. Las
capturas de avance no toman este candado: por eso la base que se compara es la misma lectura que se
guarda. Reenviado idéntico sí se autoriza, y la referencia de Opus no cuenta. Rechazar no la lleva,
porque no aplica nada.

**Lo que el cambio dice es lo que hará** (spec #841). Un cambio por autorizar se pinta con lo que
su autorización aplicaría si se diera hoy (`plan_del_cambio`), y la autorización aplica eso
mismo: los dos pasan por la misma revisión (`_revisar`), que lee las filas del cambio como se
propusieron y mete cada partida a su lote de hoy, con el paso validado hoy ahí y el precio que le
toca. Si una versión la movió de lote después de proponerlo, entra al nuevo. Si hoy se
rechazaría, el plan dice por qué, con el mensaje de la autorización: primero lo que rechaza la
revisión y, si no, el saldo inicial de avance abierto cuando el cambio mete partidas. Quién puede
autorizarlo no entra: lo dice `autorizable`, por persona.

**Autorizar un cambio vale para lo que se vio** (spec #186). El formulario lleva la
`huella_del_cambio`: lo que su plan aplicaría, con el precio y el avance de hoy, y si cambia el IVA,
de cuánto a cuánto pasa lo que falta por pagar del anticipo; o la razón por la que hoy se
rechazaría. Al autorizar sale del mismo plan que se aplica, con el contrato ya bloqueado y después
de las demás reglas: si ya es otra, porque otro cambio, una captura o un pago lo movió, no se
autoriza y se pide revisarlo. Rechazar no la lleva.

**Quién es su autor** (ADR 0002). Quien lo creó, quien lo envió y quien lo llenó en cualquier
momento: ni un rechazo ni un reenvío lo borran (`intervinieron`). Llenar es cambiar sus datos o
su alcance, precios, retenciones o anticipos en borrador (`cambiar_datos`, `editar`), o su
empresa y sus días de crédito antes de autorizarse; enviarlo también cuenta. Guardar lo mismo que
ya tenía no es llenarlo. Ninguno de ellos lo autoriza ni lo rechaza, salvo dirección en su obra.
Se anota con el contrato ya bloqueado.

Toda operación sobre un contrato toma primero su candado (`bloquear`), el único (ADR 0010).
"""

import datetime
import functools
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.urls import reverse
from django.utils import timezone

from avance import capturas, reglas, saldo_inicial
from avance.reglas import NoSeCaptura
from cobro.contratos import centavos
from compras.models import TOPE_DE_LOS_DIAS_DE_CREDITO, Empresa
from cuentas import historial
from cuentas import huella as huellas
from cuentas.acciones import Accion
from cuentas.models import Contratista
from cuentas.permisos import puede, tiene
from obras import avisos
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Lote, PartidaDeControl, Presupuesto
from subcontratos.models import (
    LARGO_DEL_NOMBRE_DE_RETENCION,
    AnticipoDelContrato,
    CambioAlContrato,
    ContratoConContratista,
    DevolucionDeRetencion,
    EstadoDeCambio,
    EstadoDeContrato,
    EstadoDeEstimacion,
    ModificacionDelCambio,
    PartidaDelAlcance,
    QueCambia,
    RenglonDelAlcance,
    RetencionDeLaEstimacion,
    RetencionDelContrato,
    TipoDeContrato,
)

if TYPE_CHECKING:  # `pagos` importa este módulo
    from subcontratos.pagos import LoQueFaltaDelAnticipo

CERO = Decimal("0.00")
CIEN = Decimal(100)

_SAL_DE_LA_HUELLA = "subcontratos.contratos"
_SAL_DE_LA_HUELLA_DEL_CAMBIO = "subcontratos.contratos.cambio"

SALDO_ABIERTO = (
    "La obra tiene abierto su saldo inicial de avance: el avance base de cada lote aún no se "
    "conoce. Se autoriza cuando control de obra lo cierre."
)
# El nombre de la retención al contratista que la migración les dio a los contratos que ya había.
RETENCION = "Retención"
FALTA_LA_EMPRESA = "Elige la empresa que le paga al contratista."


class ContratoRechazado(Exception):
    """Lo que se intentó no se puede hacer; el mensaje es para quien lo intentó."""


class _PosicionRetirada(ContratoRechazado):
    """La posición ya no está en el presupuesto vigente (`_posicion`): aun así, `opciones` ofrece
    lo que el contrato tiene de ella, para poder sacarlo."""


class _SaldoAbierto(ContratoRechazado):
    """La autorización espera a que control de obra cierre el saldo inicial de avance de la obra
    (`SALDO_ABIERTO`): el plan de un cambio lo distingue de las razones de la revisión
    (`PlanDelCambio.lo_detiene_el_saldo`) por su clase, no por su texto."""

    def __init__(self):
        super().__init__(SALDO_ABIERTO)


# Las modificaciones: lo que cambia de un contrato, en borrador (`editar`) o con un cambio
# (`proponer_cambio`).


@dataclass
class Entra:
    """Partidas de una posición que entran al alcance, cada una a su lote de hoy. `precio`
    (sin IVA, por partida × lote) es el del renglón si la posición aún no está en el contrato;
    si ya está, entran a su precio, o al de un `Precio` de la misma posición junto con ellas."""

    posicion: object  # la partida que identifica la posición o su pk (`Posicion.clave`)
    cargos: list  # partidas de la posición (o sus pk)
    precio: Decimal | None = None


@dataclass
class Sale:
    """Partidas × lote que salen del alcance: pares `(partida, lote)` o partidas (su lote de
    hoy)."""

    cargos: list


@dataclass
class Precio:
    posicion: object
    precio: Decimal


@dataclass
class Iva:
    porcentaje: Decimal


@dataclass
class Retencion:
    """El % nuevo de una retención del contrato."""

    porcentaje: Decimal
    retencion: RetencionDelContrato | int  # ella o su pk


@dataclass
class RetencionNueva:
    """Una retención al contratista que el contrato no lleva, sin nada retenido."""

    nombre: str
    porcentaje: Decimal


@dataclass
class SinRetencion:
    """Una retención del contrato que se quita (`_exigir_que_se_pueda_quitar`)."""

    retencion: RetencionDelContrato | int  # ella o su pk


@dataclass
class Anticipo:
    monto: Decimal
    fecha: datetime.date


@dataclass
class SinAnticipo:
    anticipo: object  # AnticipoDelContrato o su pk


# Alta y datos.


@dataclass(frozen=True)
class RetencionDelAlta:
    """Una retención al contratista como la reciben el alta y los datos en borrador: su nombre,
    su % sobre el importe sin IVA y lo retenido a la fecha de alta (cero en un contrato nuevo)."""

    nombre: str
    porcentaje: Decimal
    retenido: Decimal = CERO


@transaction.atomic
def dar_de_alta(quien, obra: Obra, **datos) -> ContratoConContratista:
    """Un contrato en borrador con el siguiente número de la obra (C-1, C-2…) y sus
    `retenciones`, en ese orden."""
    validados = _validar_datos(**datos)
    Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)  # para el folio (ADR 0010)
    ultimo = ContratoConContratista.objects.filter(obra=obra).aggregate(n=Max("numero"))["n"]
    nuevo = ContratoConContratista.objects.create(
        obra=obra, numero=(ultimo or 0) + 1, creado_por=quien, **validados.del_contrato
    )
    _poner_las_retenciones(nuevo, validados.retenciones)
    return nuevo


@transaction.atomic
def cambiar_datos(quien, contrato: ContratoConContratista, **datos) -> None:
    """Tipo, contratista, IVA, retenciones y saldos a la fecha de alta; solo en borrador. Con
    `retenciones`, la lista entera queda en su lugar: en borrador aún no ha retenido nada.
    Si alguno cambia, `quien` queda entre sus autores; guardar los mismos no es llenarlo."""
    contrato = _editable(contrato)
    antes = datos_de(contrato)
    validados = _validar_datos(**(antes | datos))
    for campo, valor in validados.del_contrato.items():
        setattr(contrato, campo, valor)
    contrato.save(update_fields=list(validados.del_contrato))
    if "retenciones" in datos:
        _poner_las_retenciones(contrato, validados.retenciones)
    if datos_de(contrato) != antes:
        contrato.intervinieron.add(quien)


def datos_de(contrato: ContratoConContratista) -> dict:
    """Los datos del contrato como los reciben `dar_de_alta` y `cambiar_datos`, con sus
    `retenciones` en orden."""
    return {
        "tipo": contrato.tipo,
        "contratista": contrato.contratista,
        "empresa": contrato.empresa,
        "dias_de_credito": contrato.dias_de_credito,
        "iva": contrato.iva,
        "retenciones": [
            RetencionDelAlta(r.nombre, r.porcentaje, r.retenido_al_alta)
            for r in RetencionDelContrato.objects.filter(contrato=contrato)
        ],
        "ya_estimado": contrato.ya_estimado,
        "anticipo_por_amortizar": contrato.anticipo_por_amortizar,
    }


@transaction.atomic
def cambiar_empresa_y_dias(
    quien, contrato: ContratoConContratista, *, empresa: Empresa | None, dias_de_credito: int
) -> None:
    """La empresa que le paga al contratista y los días de crédito, en cualquier estado y sin un
    cambio al contrato: los cambia quien edita contratos con contratistas en su obra. La empresa no
    se vacía una vez puesta (sin ella, el de antes de la spec sigue sin empresa). Los días nuevos
    valen para las estimaciones que se autoricen después: las autorizadas ya congelaron los suyos.
    Queda en el historial de cambios. Antes de autorizarse, cambiarlos es llenarlo: `quien` queda
    entre sus autores, salvo que guarde la misma empresa y los mismos días."""
    contrato = bloquear(contrato)
    if not _edita_los_contratos(quien, contrato.obra):
        raise ContratoRechazado(
            f"No puedes cambiar la empresa ni los días de crédito del {contrato.folio}: no editas "
            f"contratos con contratistas en {contrato.obra}."
        )
    if empresa is None and contrato.empresa_id is not None:
        raise ContratoRechazado(
            f"La empresa del {contrato.folio} no se vacía: elige la que le paga al contratista."
        )
    dias = _dias_de_credito(dias_de_credito)
    antes = (contrato.empresa, contrato.dias_de_credito)
    contrato.empresa, contrato.dias_de_credito = empresa, dias
    contrato.save(update_fields=["empresa", "dias_de_credito"])
    if contrato.estado != EstadoDeContrato.AUTORIZADO and (empresa, dias) != antes:
        contrato.intervinieron.add(quien)
    historial.registrar(
        quien,
        f"Cambió la empresa y los días de crédito del contrato {contrato} en {contrato.obra}: de "
        f"{_empresa_y_dias(*antes)} a {_empresa_y_dias(empresa, dias)}.",
        detalle={"contrato_con_contratista": contrato.pk},
    )


def _empresa_y_dias(empresa: Empresa | None, dias: int) -> str:
    return f"{empresa or 'sin empresa'}, {f'{dias} días de crédito' if dias else 'de contado'}"


def empresa_propuesta(contratista: Contratista) -> Empresa | None:
    """La que el alta le propone al contratista: la del último contrato suyo que tiene empresa,
    en cualquier obra, por su fecha de alta; sin uno así, ninguna."""
    ultimo = (
        ContratoConContratista.objects.filter(contratista=contratista, empresa__isnull=False)
        .select_related("empresa")
        .order_by("-creado_en", "-pk")
        .first()
    )
    return ultimo.empresa if ultimo else None


def empresas_propuestas() -> dict[int, int]:
    """`empresa_propuesta` de cada contratista que tiene una, como {pk del contratista: pk de la
    empresa}, en una consulta: la que el formulario del alta pone al elegir el contratista."""
    return dict(
        ContratoConContratista.objects.filter(empresa__isnull=False)
        .order_by("contratista", "-creado_en", "-pk")
        .distinct("contratista")
        .values_list("contratista", "empresa")
    )


def de_la_obra(obra) -> list[ContratoConContratista]:
    return list(
        ContratoConContratista.objects.filter(obra=obra)
        .select_related("contratista")
        .order_by("numero")
    )


@dataclass(frozen=True)
class _Datos:
    """Los datos del alta, revisados: los del contrato y sus retenciones."""

    del_contrato: dict
    retenciones: tuple[RetencionDelAlta, ...]


def _validar_datos(
    *,
    tipo: str,
    contratista: Contratista,
    empresa: Empresa | None,
    dias_de_credito: int | None,
    iva: Decimal | None,
    retenciones: Iterable[RetencionDelAlta] = (),
    ya_estimado: Decimal | None = CERO,
    anticipo_por_amortizar: Decimal | None = CERO,
) -> _Datos:
    if tipo not in TipoDeContrato.values:
        raise ContratoRechazado("El contrato es un subcontrato o un destajo.")
    if contratista is None:
        raise ContratoRechazado("Elige el contratista.")
    if empresa is None:
        raise ContratoRechazado(FALTA_LA_EMPRESA)
    for valor in (ya_estimado, anticipo_por_amortizar):
        if valor is None or valor < 0:
            raise ContratoRechazado("Los saldos a la fecha de alta son cero o más.")
    return _Datos(
        del_contrato={
            "tipo": tipo,
            "contratista": contratista,
            "empresa": empresa,
            "dias_de_credito": _dias_de_credito(dias_de_credito),
            "iva": _porcentaje(iva, "de IVA"),
            "ya_estimado": centavos(ya_estimado),
            "anticipo_por_amortizar": centavos(anticipo_por_amortizar),
        },
        retenciones=_validar_retenciones(retenciones),
    )


def _validar_retenciones(retenciones: Iterable[RetencionDelAlta]) -> tuple[RetencionDelAlta, ...]:
    """Cada una con nombre (`_nombre_de_la_retencion`: no repite el de otra), % de 0 a 100 y lo
    retenido a la fecha de alta, cero o más."""
    validadas = []
    for una in retenciones:
        nombre = _nombre_de_la_retencion(una.nombre, [v.nombre for v in validadas])
        if una.retenido is None or una.retenido < 0:
            raise ContratoRechazado("Los saldos a la fecha de alta son cero o más.")
        porcentaje = _porcentaje(una.porcentaje, f"de «{nombre}»")
        validadas.append(RetencionDelAlta(nombre, porcentaje, centavos(una.retenido)))
    return tuple(validadas)


def _nombre_de_la_retencion(nombre: str, otros: Iterable[str]) -> str:
    """El nombre de una retención sin espacios a los lados: no vacío, de hasta
    `LARGO_DEL_NOMBRE_DE_RETENCION` caracteres y sin repetir ninguno de `otros` sin distinguir
    mayúsculas (`lower`, como la restricción de la base). Lo revisan el alta, los datos en
    borrador y la retención nueva de un cambio."""
    nombre = (nombre or "").strip()
    if not nombre:
        raise ContratoRechazado("Escribe el nombre de cada retención.")
    if len(nombre) > LARGO_DEL_NOMBRE_DE_RETENCION:
        raise ContratoRechazado(
            f"El nombre de una retención es de hasta {LARGO_DEL_NOMBRE_DE_RETENCION} caracteres."
        )
    if nombre.lower() in {otro.lower() for otro in otros}:
        raise ContratoRechazado(
            f"El contrato ya lleva una retención «{nombre}»: dos no se llaman igual, ni con otras "
            "mayúsculas."
        )
    return nombre


def _poner_las_retenciones(
    contrato: ContratoConContratista, retenciones: tuple[RetencionDelAlta, ...]
) -> None:
    """Las retenciones del contrato en borrador, en el orden de `retenciones`: las que tenía se
    van, porque en borrador aún no ha retenido nada."""
    RetencionDelContrato.objects.filter(contrato=contrato).delete()
    RetencionDelContrato.objects.bulk_create(
        RetencionDelContrato(
            contrato=contrato, nombre=r.nombre, porcentaje=r.porcentaje, retenido_al_alta=r.retenido
        )
        for r in retenciones
    )


def _dias_de_credito(dias) -> int:
    """Un entero de 0 a `TOPE_DE_LOS_DIAS_DE_CREDITO` (cero: de contado); `7.5` o
    `Decimal("7.5")` no lo son."""
    entero = isinstance(dias, int | Decimal) and not isinstance(dias, bool) and dias == int(dias)
    if not entero or not 0 <= dias <= TOPE_DE_LOS_DIAS_DE_CREDITO:
        raise ContratoRechazado(
            f"Los días de crédito son un entero de 0 a {TOPE_DE_LOS_DIAS_DE_CREDITO} "
            "(0: de contado)."
        )
    return int(dias)


def _porcentaje(valor, de_que: str) -> Decimal:
    if valor is None or not CERO <= Decimal(valor) <= CIEN:
        raise ContratoRechazado(f"El % {de_que} va de 0 a 100.")
    return Decimal(valor).quantize(Decimal("0.01"))


# Editar en borrador y proponer cambios.


class ModoDeModificar(Enum):
    """Cómo se modifica un contrato según su estado."""

    DIRECTO = "directo"  # borrador
    CON_UN_CAMBIO = "con un cambio"  # autorizado
    NO_SE_MODIFICA = "no se modifica"  # por autorizar


@dataclass(frozen=True)
class ComoSeModifica:
    """Cómo se modifica un contrato hoy: directo (borrador), con un cambio (autorizado) o no se
    modifica (por autorizar), con su porqué."""

    modo: ModoDeModificar
    porque: str = ""


def como_se_modifica(contrato: ContratoConContratista) -> ComoSeModifica:
    """La regla de `modificar`, para que la pantalla la pregunte antes de validar; `modificar`
    la vuelve a decidir bajo el candado."""
    if contrato.estado == EstadoDeContrato.BORRADOR:
        return ComoSeModifica(ModoDeModificar.DIRECTO)
    if contrato.estado == EstadoDeContrato.AUTORIZADO:
        return ComoSeModifica(ModoDeModificar.CON_UN_CAMBIO)
    return ComoSeModifica(
        ModoDeModificar.NO_SE_MODIFICA,
        f"El {contrato.folio} está por autorizar: no se edita mientras dirección lo revisa.",
    )


@transaction.atomic
def modificar(
    quien, contrato: ContratoConContratista, descripcion: str, *modificaciones
) -> CambioAlContrato | None:
    """Toma el candado y modifica según el estado: en borrador aplica ya (`editar`) y devuelve
    None; autorizado propone el cambio (`proponer_cambio`) y lo devuelve; por autorizar, lo
    rechaza con su porqué."""
    contrato = bloquear(contrato)
    como = como_se_modifica(contrato)
    if como.modo == ModoDeModificar.DIRECTO:
        editar(quien, contrato, *modificaciones)
        return None
    if como.modo == ModoDeModificar.CON_UN_CAMBIO:
        return proponer_cambio(quien, contrato, descripcion, *modificaciones)
    raise ContratoRechazado(como.porque)


@transaction.atomic
def editar(quien, contrato: ContratoConContratista, *modificaciones) -> None:
    """Aplica las modificaciones a un contrato en borrador. Todo o nada. Con alguna, `quien`
    queda entre sus autores."""
    contrato = _editable(contrato)
    if modificaciones:
        contrato.intervinieron.add(quien)
    _aplicar(contrato, _planear(contrato, modificaciones), hoy=None)


@transaction.atomic
def proponer_cambio(
    quien, contrato: ContratoConContratista, descripcion: str, *modificaciones
) -> CambioAlContrato:
    """Un cambio al contrato autorizado, por autorizar: no cambia nada hasta que dirección lo
    autorice. Se revisa ya (todo o nada) y otra vez al autorizarlo."""
    contrato = bloquear(contrato)
    if contrato.estado != EstadoDeContrato.AUTORIZADO:
        raise ContratoRechazado(
            f"El {contrato.folio} no está autorizado: mientras esté en borrador se edita directo."
        )
    descripcion = (descripcion or "").strip()
    if not descripcion:
        raise ContratoRechazado("Describe el cambio: lo verá dirección al autorizarlo.")
    plan = _planear(contrato, modificaciones)
    if plan.vacio:
        raise ContratoRechazado("El cambio no modifica nada del contrato.")
    ultimo = CambioAlContrato.objects.filter(contrato=contrato).aggregate(n=Max("numero"))["n"]
    cambio = CambioAlContrato.objects.create(
        contrato=contrato, numero=(ultimo or 0) + 1, descripcion=descripcion, propuesto_por=quien
    )
    ModificacionDelCambio.objects.bulk_create(plan.como_filas(cambio))
    return cambio


def modificaciones_del_renglon(
    contrato: ContratoConContratista, posicion, *, precio: Decimal | None, cargos
) -> list:
    """Lo que lleva el renglón de la posición a ese precio y a cubrir esos cargos (pares
    `(partida, lote)` o partidas, a su lote de hoy): las que faltan entran, las que sobran salen
    y, si la posición ya estaba, el precio cambia si es otro."""
    clave = vigente.pk_de(posicion)
    renglon = RenglonDelAlcance.objects.filter(contrato=contrato, posicion=clave).first()
    actuales = {
        (fila.partida_id, fila.lote_id)
        for fila in _en_el_alcance(contrato).filter(renglon__posicion=clave)
    }
    pedidos = _pares_de_pk(cargos)
    modificaciones = []
    if renglon is not None and precio is not None and centavos(precio) != renglon.precio:
        modificaciones.append(Precio(clave, precio))
    if salen := sorted(actuales - pedidos, key=_orden_de_par):
        modificaciones.append(Sale(salen))
    if entran := sorted(pedidos - actuales, key=_orden_de_par):
        modificaciones.append(Entra(clave, [partida for partida, _ in entran], precio))
    return modificaciones


# Enviar, autorizar y rechazar el contrato.


@transaction.atomic
def enviar(quien, contrato: ContratoConContratista) -> None:
    """El borrador pasa a por autorizar. Necesita alcance, y que nada de él esté ya en el
    alcance vigente de otro contrato ni haya dejado de entrar."""
    contrato = _editable(contrato)
    filas = list(_en_el_alcance(contrato).select_related(*_PARA_NOMBRAR))
    if not filas:
        raise ContratoRechazado("Agrega al menos una partida al alcance antes de enviarlo.")
    _exigir_que_entren(contrato, filas)
    contrato.estado = EstadoDeContrato.POR_AUTORIZAR
    contrato.enviado_por = quien
    contrato.enviado_en = timezone.now()
    contrato.save(update_fields=["estado", "enviado_por", "enviado_en"])
    contrato.intervinieron.add(quien)  # un reenvío de otro no lo borra


@transaction.atomic
def autorizar(quien, contrato: ContratoConContratista, *, huella_vista: str | None = None) -> None:
    """Dirección lo autoriza: cada partida × lote de su alcance se vuelve vigente con su paso
    base (el validado hoy) y la fecha de hoy. Con el saldo inicial de avance de la obra abierto,
    no (`SALDO_ABIERTO`). Queda en el historial de cambios. `huella_vista` es la `huella` que traía
    la pantalla (vacía si no la traía): si no es la de ahora, no se autoriza. None es una llamada
    sin pantalla y no compara."""
    contrato = bloquear(contrato)
    _exigir_que_autorice(quien, contrato)
    if saldo_inicial.abierto(contrato.obra_id):
        raise _SaldoAbierto()
    filas = list(_en_el_alcance(contrato).select_related(*_PARA_NOMBRAR))
    _exigir_que_entren(contrato, filas)
    hoy = timezone.localdate()
    base = capturas.pasos([(f.partida, f.lote_id) for f in filas], al=hoy)
    exigir_lo_que_se_vio(
        huella_vista,
        lambda: huella(contrato, filas, base, contrato.retenciones.all(), contrato.anticipos.all()),
        f"El {contrato.folio}",
    )
    for fila in filas:
        fila.vigente, fila.entro_el = True, hoy
        fila.paso_base = base[(fila.partida_id, fila.lote_id)]
    _hacer_vigentes(contrato, filas)
    contrato.estado = EstadoDeContrato.AUTORIZADO
    contrato.autorizado_por = quien
    contrato.autorizado_en = timezone.now()
    contrato.save(update_fields=["estado", "autorizado_por", "autorizado_en"])
    historial.registrar(
        quien,
        f"Autorizó el contrato {contrato} ({contrato.get_tipo_display().lower()}) en "
        f"{contrato.obra}.",
        detalle={"contrato_con_contratista": contrato.pk, "obra": contrato.obra_id},
    )


def huella(
    contrato: ContratoConContratista,
    filas: Iterable[PartidaDelAlcance],
    base: dict[tuple[int, int | None], int],
    retenciones: Iterable[RetencionDelContrato],
    anticipos: Iterable[AnticipoDelContrato],
) -> str:
    """La huella con clave de lo que se autoriza de un contrato: sus datos, las `filas` de su
    alcance con su precio y su `base` ({(partida, lote): paso}), sus `retenciones` y sus
    `anticipos`. Las tres listas van por sus datos y no por su pk ni en su orden, que cambian al
    guardar el borrador. Se calcula con los saldos a la fecha de alta puestos (antes de
    `pantallas.quitar_saldos`)."""
    del_alcance = [
        (f.partida_id, f.lote_id or 0, f.renglon.precio, base[(f.partida_id, f.lote_id)])
        for f in filas
    ]
    return huellas.de(
        _SAL_DE_LA_HUELLA,
        (
            contrato.pk,
            (contrato.tipo, contrato.contratista_id),
            sorted(del_alcance),
            contrato.iva,
            sorted((r.nombre, r.porcentaje, r.retenido_al_alta) for r in retenciones),
            (contrato.empresa_id, contrato.dias_de_credito),
            sorted((a.fecha, a.monto) for a in anticipos),
            (contrato.ya_estimado, contrato.anticipo_por_amortizar),
        ),
    )


@transaction.atomic
def rechazar(quien, contrato: ContratoConContratista, motivo: str) -> None:
    """Quien puede autorizarlo lo rechaza con motivo: vuelve a borrador, editable, con el motivo
    a la vista. Queda en el historial de cambios."""
    motivo = _motivo(motivo)
    contrato = bloquear(contrato)
    _exigir_que_autorice(quien, contrato)
    contrato.estado = EstadoDeContrato.BORRADOR
    contrato.rechazado_por = quien
    contrato.rechazado_en = timezone.now()
    contrato.motivo_del_rechazo = motivo
    contrato.save(update_fields=["estado", "rechazado_por", "rechazado_en", "motivo_del_rechazo"])
    historial.registrar(
        quien,
        f"Rechazó el contrato {contrato} en {contrato.obra}: {motivo}",
        detalle={"contrato_con_contratista": contrato.pk, "obra": contrato.obra_id},
    )
    avisos.avisar(
        contrato.obra,
        f"{quien} rechazó el {contrato.folio}: {motivo}",
        # A quien lo capturó y a quien lo envió esta vez (spec #805), no a todos sus autores.
        a=[contrato.creado_por, contrato.enviado_por],
        de=quien,
        enlace=_enlace(contrato),
        abre=_abre_los_contratos,
    )


@transaction.atomic
def autorizar_cambio(quien, cambio: CambioAlContrato, *, huella_vista: str | None = None) -> None:
    """Dirección autoriza el cambio y se aplica hoy: lo que entra toma su paso base, lo que sale
    queda quitado con lo validado hasta hoy. Se revisa otra vez (todo o nada), con la revisión que
    lo pinta (`_revisar`, `plan_del_cambio`); si mete partidas, no con el saldo inicial de
    avance de la obra abierto (`SALDO_ABIERTO`). Queda en el historial de cambios. `huella_vista`
    es la `huella_del_cambio` que traía la pantalla (vacía si no la traía): si no es la de ahora, no
    se autoriza. None es una llamada sin pantalla y no compara."""
    contrato = bloquear(cambio.contrato)
    cambio = CambioAlContrato.objects.get(pk=cambio.pk)
    _exigir_que_autorice(quien, cambio)
    hoy = timezone.localdate()
    plan = _revisar(contrato, cambio, hoy, saldo_inicial.abierto)
    exigir_lo_que_se_vio(
        huella_vista,
        lambda: huella_del_cambio(cambio, _lo_que_aplicaria(contrato, plan, alcance)),
        f"El cambio {cambio.numero} del {contrato.folio}",
    )
    _aplicar(contrato, plan, hoy=hoy, cambio=cambio)
    for r in plan.retenciones:  # el % que reemplazó, aunque no sea el de cuando se propuso
        if r.que == QueCambia.RETENCION:
            cambio.modificaciones.filter(que=r.que, retencion=r.retencion).update(
                porcentaje_anterior=r.anterior
            )
    _resolver(quien, cambio, EstadoDeCambio.AUTORIZADO)
    historial.registrar(
        quien,
        f"Autorizó el cambio {cambio.numero} al contrato {contrato} en {contrato.obra}: "
        f"{cambio.descripcion}",
        detalle={"cambio_al_contrato": cambio.pk, "contrato_con_contratista": contrato.pk},
    )


def huella_del_cambio(cambio: CambioAlContrato, plan: "PlanDelCambio") -> str:
    """La huella con clave de lo que la autorización del cambio aplicaría hoy (`plan`, el suyo) o de
    por qué hoy se rechazaría. Va por los datos y no por el pk de renglones, retenciones ni
    anticipos. Lo que falta por pagar del anticipo solo entra si el cambio mueve el IVA, que es
    cuando la página lo dice y la autorización lo cambia."""
    entran = [(e.partida.pk, e.lote_id or 0, e.paso, e.precio) for e in plan.entran]
    salen = [
        (s.fila.partida_id, s.fila.lote_id or 0, s.fila.paso_base, s.paso, s.precio)
        for s in plan.salen
    ]
    precios = [
        (p.renglon.posicion_id, p.anterior, p.precio, p.lotes, p.monto_antes, p.monto_despues)
        for p in plan.precios
    ]
    retenciones = [(r.que, r.nombre, r.anterior, r.porcentaje) for r in plan.retenciones]
    falta = plan.falta_del_anticipo
    return huellas.de(
        _SAL_DE_LA_HUELLA_DEL_CAMBIO,
        (
            cambio.pk,
            sorted(entran),
            sorted(salen),
            sorted(precios),
            (plan.iva_anterior, plan.iva),
            (falta.pagado, falta.hoy, falta.con_el_otro_iva) if falta else None,
            sorted(retenciones, key=lambda r: r[:2]),
            sorted((fecha, monto) for monto, fecha in plan.anticipos),
            sorted((a.fecha, a.monto) for a in plan.sin_anticipos),
            plan.rechazo,
        ),
    )


def exigir_lo_que_se_vio(
    huella_vista: str | None,
    la_de_hoy: Callable[[], str],
    que: str,
    *,
    revisa: str = "revísalo",
    rechazo: type[Exception] = ContratoRechazado,
) -> None:
    """Rechaza (`rechazo`) la autorización de `que` («El C-1») si la `huella_vista` que traía la
    pantalla, vacía si no la traía, no es `la_de_hoy`. Con None, una llamada sin pantalla, no
    compara ni calcula la de hoy. Se llama con el contrato ya bloqueado y después de las demás
    reglas."""
    if huella_vista is not None and huella_vista != la_de_hoy():
        raise rechazo(f"{que} cambió desde que abriste la pantalla: {revisa} y vuelve a autorizar.")


@transaction.atomic
def rechazar_cambio(quien, cambio: CambioAlContrato, motivo: str) -> None:
    motivo = _motivo(motivo)
    contrato = bloquear(cambio.contrato)
    cambio = CambioAlContrato.objects.get(pk=cambio.pk)
    _exigir_que_autorice(quien, cambio)
    _resolver(quien, cambio, EstadoDeCambio.RECHAZADO, motivo)
    historial.registrar(
        quien,
        f"Rechazó el cambio {cambio.numero} al contrato {contrato} en {contrato.obra}: {motivo}",
        detalle={"cambio_al_contrato": cambio.pk, "contrato_con_contratista": contrato.pk},
    )
    avisos.avisar(
        contrato.obra,
        f"{quien} rechazó el cambio {cambio.numero} al {contrato.folio}: {motivo}",
        a=[cambio.propuesto_por],
        de=quien,
        enlace=f"{_enlace(contrato)}#cambio-{cambio.pk}",
        abre=_abre_los_contratos,
    )


def autorizable(usuario, registro: ContratoConContratista | CambioAlContrato) -> bool:
    """¿Está por autorizar y le toca a `usuario` (`_le_toca`)?"""
    return registro.estado == "por_autorizar" and _le_toca(usuario, registro)


def le_toca_autorizar(usuario, contrato: ContratoConContratista) -> bool:
    """¿Le toca a `usuario` autorizar (o rechazar) este contrato? Sin mirar su estado: ninguno de
    sus autores (`autores`) lo autoriza, salvo dirección en su obra. Una sola pregunta."""
    return puede(usuario, Accion.AUTORIZAR_SUBCONTRATOS, contrato.obra_id, autor=autores(contrato))


def no_autoriza_por_autor(usuario, contrato: ContratoConContratista) -> bool:
    """¿Está por autorizar y `usuario`, que tiene el permiso de autorizarlo en su obra, no lo
    autoriza por ser uno de sus autores? A él la pantalla le dice por qué; a quien no tiene el
    permiso, no."""
    return (
        contrato.estado == EstadoDeContrato.POR_AUTORIZAR
        and tiene(usuario, Accion.AUTORIZAR_SUBCONTRATOS, contrato.obra_id)
        and not le_toca_autorizar(usuario, contrato)
    )


def autores(contrato: ContratoConContratista) -> set[int]:
    """Los pks de quienes no lo autorizan, salvo dirección: quien lo creó, quien lo envió y
    quienes lo llenaron o lo enviaron alguna vez (`intervinieron`). En la base lo dice
    `donde_es_autor`: un autor nuevo entra en las dos."""
    suyos = {contrato.creado_por_id, contrato.enviado_por_id}
    suyos.update(u.pk for u in contrato.intervinieron.all())  # lee lo ya traído con prefetch
    return suyos - {None}


def donde_es_autor(usuario) -> Q:
    """Para filtrar contratos: aquellos de los que `usuario` es autor (`autores`, en la base).
    Quienes intervinieron van en una subconsulta y no en un join, que repetiría cada contrato por
    cada persona que intervino e inflaría lo que se cuente después."""
    lo_lleno = ContratoConContratista.objects.filter(intervinieron=usuario.pk).values("pk")
    return Q(creado_por=usuario.pk) | Q(enviado_por=usuario.pk) | Q(pk__in=lo_lleno)


def _le_toca(usuario, registro: ContratoConContratista | CambioAlContrato) -> bool:
    """Sin mirar el estado: del contrato, `le_toca_autorizar`; del cambio, nadie autoriza el que
    propuso, salvo dirección."""
    if isinstance(registro, CambioAlContrato):
        obra = registro.contrato.obra_id
        return puede(usuario, Accion.AUTORIZAR_SUBCONTRATOS, obra, autor=registro.propuesto_por)
    return le_toca_autorizar(usuario, registro)


def espera_al_saldo(contrato: ContratoConContratista) -> str | None:
    """El aviso (`SALDO_ABIERTO`) si su autorización espera a que control de obra cierre el saldo
    inicial de avance de la obra; si no, None. El de un cambio que mete partidas lo dice su plan
    (`plan_del_cambio`), como la razón por la que hoy no se autorizaría."""
    return SALDO_ABIERTO if saldo_inicial.abierto(contrato.obra_id) else None


def bloquear(contrato: ContratoConContratista) -> ContratoConContratista:
    """Bloquea la fila del contrato (solo la suya: `of=("self",)`) y lo devuelve releído, con
    su obra y su contratista. Es el único candado de todo lo del contrato (ADR 0010): lo llaman
    primero el alta del alcance, sus cambios, la autorización y, después, sus estimaciones y
    pagos."""
    return (
        ContratoConContratista.objects.select_for_update(of=("self",))
        .select_related("obra", "contratista")
        .get(pk=contrato.pk)
    )


# Lo que muestran las pantallas.


@dataclass(frozen=True)
class Quitada:
    """Una partida × lote que salió del alcance, con lo devengado hasta el paso con que salió."""

    fila: PartidaDelAlcance
    devengado: Decimal


@dataclass
class RenglonEnElAlcance:
    renglon: RenglonDelAlcance
    partidas: list[PartidaDelAlcance]  # las que siguen en el alcance
    quitadas: list[PartidaDelAlcance] = field(default_factory=list)
    pasos_de_hoy: dict = field(default_factory=dict)  # los de las que aún no tienen paso base

    @property
    def nombre(self) -> str:
        return self.renglon.posicion.nombre

    @property
    def presupuesto(self):
        return self.renglon.posicion.presupuesto

    @property
    def precio(self) -> Decimal:
        return self.renglon.precio

    @property
    def quitadas_con_devengado(self) -> list[Quitada]:
        return [
            Quitada(f, importe(self.precio, f.paso_base, f.paso_al_quitar)) for f in self.quitadas
        ]

    @property
    def devengado_de_lo_que_salio(self) -> Decimal:
        return sum((q.devengado for q in self.quitadas_con_devengado), CERO)

    @property
    def monto(self) -> Decimal:
        """Lo que sigue, de su paso base a 100 %, más lo devengado por lo que salió (ADR 0021)."""
        return self.monto_a(self.precio, {})

    def monto_a(self, precio: Decimal, salen: dict[int, int]) -> Decimal:
        """El monto que tendría a ese `precio` si además salieran las partidas × lote de `salen`,
        {pk: el paso con que saldría}."""
        de_las_que_estan = (
            importe(precio, self.desde(f), salen.get(f.pk, 100)) for f in self.partidas
        )
        de_las_quitadas = (importe(precio, f.paso_base, f.paso_al_quitar) for f in self.quitadas)
        return sum(de_las_que_estan, CERO) + sum(de_las_quitadas, CERO)

    @property
    def ya_hecho(self) -> Decimal:
        """Lo que `monto` no cuenta de lo que sigue en el alcance, a su precio: lo anterior al paso
        desde el que cuenta cada partida × lote."""
        cuenta = sum((importe(self.precio, self.desde(f), 100) for f in self.partidas), CERO)
        return self.precio * len(self.partidas) - cuenta

    def desde(self, fila: PartidaDelAlcance) -> int:
        """El paso desde el que cuenta en el monto: su paso base o, mientras el contrato no se
        autoriza, el de hoy, el que le quedaría. El detalle lo dice de cada lote."""
        if fila.paso_base is None:
            return self.pasos_de_hoy[(fila.partida_id, fila.lote_id)]
        return fila.paso_base


def importe(precio: Decimal, anterior: int, paso: int) -> Decimal:
    """El de un incremento de paso: el precio por el incremento / 100, a centavos (lo que bajó,
    negativo)."""
    return centavos(precio * (paso - anterior) / 100)


def alcance(contrato: ContratoConContratista) -> list[RenglonEnElAlcance]:
    """Los renglones del contrato en el orden en que entraron, cada uno con sus partidas × lote
    (las quitadas aparte) en el orden de sus lotes en el árbol (`vigente.lugares_de_los_lotes`,
    aunque uno haya entrado después que otro o lo haya creado una versión posterior); las de un
    lote que ya no está en él, después, en el orden en que entraron."""
    return _alcances([contrato])[contrato.pk]


def _alcances(elegidos: list[ContratoConContratista]) -> dict[int, list[RenglonEnElAlcance]]:
    """El `alcance` de cada contrato por su pk, sin una consulta por contrato ni por
    presupuesto."""
    todas = list(
        PartidaDelAlcance.objects.filter(renglon__contrato__in=elegidos)
        .select_related(*_PARA_NOMBRAR)
        .order_by("pk")
    )
    lugares = vigente.lugares_de_los_lotes(f.lote_id for f in todas if f.lote_id is not None)
    filas = defaultdict(list)
    for fila in sorted(
        todas, key=lambda f: (f.lote_id not in lugares, lugares.get(f.lote_id, (0, 0)), f.pk)
    ):
        filas[fila.renglon_id].append(fila)
    sin_paso_base = [
        (f.partida_id, f.lote_id)
        for del_renglon in filas.values()
        for f in del_renglon
        if f.paso_base is None
    ]
    pasos_de_hoy = capturas.pasos(sin_paso_base, al=timezone.localdate())
    renglones = RenglonDelAlcance.objects.filter(contrato__in=elegidos).select_related(
        *vigente.para_nombrar(partida="posicion")
    )
    por_contrato = {c.pk: [] for c in elegidos}
    for renglon in renglones.order_by("pk"):
        por_contrato[renglon.contrato_id].append(
            RenglonEnElAlcance(
                renglon,
                [f for f in filas[renglon.pk] if f.quitada_el is None],
                [f for f in filas[renglon.pk] if f.quitada_el is not None],
                pasos_de_hoy,
            )
        )
    return por_contrato


def montos(elegidos: list[ContratoConContratista]) -> dict[int, Decimal]:
    """El `monto` de cada contrato por su pk, sin una consulta por contrato."""
    renglones = _alcances(elegidos)
    return {c.pk: monto(c, renglones[c.pk]) for c in elegidos}


def monto(
    contrato: ContratoConContratista, renglones: list[RenglonEnElAlcance] | None = None
) -> Decimal:
    """Lo que ya traía estimado a su fecha de alta, más cada partida × lote que sigue en el
    alcance: precio × (100 - paso base) / 100, más cada una que salió: precio × (paso al quitar -
    paso base) / 100, cada una a centavos (ADR 0021). Lo que salió sin avance ya no cuenta.
    `renglones`: su `alcance`, si ya se leyó."""
    if renglones is None:
        renglones = alcance(contrato)
    return contrato.ya_estimado + sum((r.monto for r in renglones), CERO)


@dataclass(frozen=True)
class CambioDeRetencion:
    """Lo que un cambio hace con una retención al contratista (`que`): le cambia el % a
    `retencion` de `anterior` a `porcentaje` (`QueCambia.RETENCION`), agrega una con `nombre` y
    `porcentaje` (`RETENCION_NUEVA`; sin `retencion` ni `anterior`) o quita `retencion`
    (`SIN_RETENCION`; con su % de hoy en `anterior`)."""

    que: QueCambia
    nombre: str
    porcentaje: Decimal | None
    anterior: Decimal | None = None
    retencion: RetencionDelContrato | None = None


@dataclass(frozen=True)
class QueEntra:
    """Una partida × lote que un cambio por autorizar mete, como la metería su autorización hoy: al
    lote de hoy de la partida (`lote`; None sin lotes), con `paso`, el validado hoy en él, que
    sería su paso base (ADR 0021), y `precio`, el que la autorización le daría
    (`_precio_con_que_entra`). `cuenta`: lo que contaría en el monto del contrato, de ese paso a
    100 %."""

    partida: PartidaDeControl
    paso: int
    precio: Decimal

    @property
    def lote(self) -> Lote | None:
        return self.partida.lote

    @property
    def lote_id(self) -> int | None:
        return self.partida.lote_id

    @property
    def cuenta(self) -> Decimal:
        return importe(self.precio, self.paso, 100)


@dataclass(frozen=True)
class QueSale:
    """Una partida × lote del alcance (`fila`) que un cambio por autorizar saca, como la sacaría
    su autorización hoy: con `paso`, el validado hoy, y `precio`, el que tendría su renglón con
    el cambio. `devengado`: lo que el monto del contrato conservaría de ella (ADR 0021)."""

    fila: PartidaDelAlcance
    paso: int
    precio: Decimal

    @property
    def devengado(self) -> Decimal:
        return importe(self.precio, self.fila.paso_base, self.paso)


@dataclass(frozen=True)
class QueCambiaDePrecio:
    """Un renglón del alcance al que un cambio por autorizar le cambia el precio, de `anterior` a
    `precio`, como lo haría su autorización hoy. `lotes`: en cuántos de los que ya tenía y
    conserva (0 si la posición no tiene lotes). `monto_antes` y `monto_despues`: el monto del
    contrato sin este precio y con él, con lo que entra y sale en el mismo cambio y los precios
    anteriores a este ya contados: el último es el que quedaría."""

    renglon: RenglonDelAlcance
    anterior: Decimal
    precio: Decimal
    lotes: int
    monto_antes: Decimal
    monto_despues: Decimal


@dataclass(frozen=True)
class PlanDelCambio:
    """Lo que la autorización de un cambio por autorizar aplicaría si se diera hoy
    (`plan_del_cambio`): lo que entra y lo que sale; los precios que cambian, en el orden en que
    los dice el cambio; el IVA nuevo (None si no cambia), con el de hoy (`iva_anterior`) y lo que
    falta por pagar del anticipo con uno y con otro (`falta_del_anticipo`; None sin anticipos que
    cuenten); lo que hace con cada retención (`retenciones`), y los anticipos que agrega, (monto,
    fecha), y los que quita. O, si hoy la revisión lo rechazaría, `rechazo`: el mensaje con que se
    rechaza al autorizarlo, y nada más; `lo_detiene_el_saldo` si ese rechazo es el del saldo inicial
    de avance abierto: entonces no se ofrece autorizarlo. Con otra razón sí, y autorizarlo contesta
    esa razón."""

    entran: list[QueEntra] = field(default_factory=list)
    salen: list[QueSale] = field(default_factory=list)
    precios: list[QueCambiaDePrecio] = field(default_factory=list)
    iva: Decimal | None = None
    iva_anterior: Decimal | None = None
    falta_del_anticipo: "LoQueFaltaDelAnticipo | None" = None
    retenciones: list[CambioDeRetencion] = field(default_factory=list)
    anticipos: list[tuple[Decimal, datetime.date]] = field(default_factory=list)
    sin_anticipos: list[AnticipoDelContrato] = field(default_factory=list)
    rechazo: str = ""
    lo_detiene_el_saldo: bool = False


def plan_del_cambio(cambio: CambioAlContrato) -> PlanDelCambio:
    """Lo que la autorización de un cambio por autorizar aplicaría si se diera hoy, de la misma
    revisión con que se autoriza (`_revisar`), o por qué hoy se rechazaría. Es una lectura: no
    aplica nada ni toma el candado del contrato, y lo lee como está hoy. Lo que el cambio dice que
    suma es lo que sumará al autorizarse."""
    return planes_de_los_cambios([cambio])[cambio.pk]


def planes_de_los_cambios(
    cambios: Iterable[CambioAlContrato],
    alcances: dict[int, list[RenglonEnElAlcance]] | None = None,
) -> dict[int, PlanDelCambio]:
    """El `plan_del_cambio` de cada uno de esos cambios por autorizar, por su pk. Cada contrato se
    lee como está hoy, una vez, como lo relee la autorización, y no como lo traiga el cambio en
    memoria. El saldo inicial de avance se lee una vez por obra, y solo si algún cambio mete
    partidas: la pantalla del contrato no lo lee una vez por cambio. El alcance, solo si alguno
    cambia un precio, y una vez por contrato; `alcances`: los que ya se leyeron, por el pk de su
    contrato."""
    cambios = list(cambios)
    hoy, abierto = timezone.localdate(), functools.cache(saldo_inicial.abierto)
    leidos = dict(alcances or {})

    def el_alcance(contrato: ContratoConContratista) -> list[RenglonEnElAlcance]:
        if contrato.pk not in leidos:
            leidos[contrato.pk] = alcance(contrato)
        return leidos[contrato.pk]

    como_estan = ContratoConContratista.objects.select_related("obra").in_bulk(
        {cambio.contrato_id for cambio in cambios}
    )
    return {
        cambio.pk: _plan_del_cambio(
            como_estan[cambio.contrato_id], cambio, hoy, abierto, el_alcance
        )
        for cambio in cambios
    }


def _plan_del_cambio(
    contrato: ContratoConContratista,
    cambio: CambioAlContrato,
    hoy: datetime.date,
    abierto: Callable[[int], bool],
    el_alcance: Callable[[ContratoConContratista], list[RenglonEnElAlcance]],
) -> PlanDelCambio:
    try:
        plan = _revisar(contrato, cambio, hoy, abierto)
    except ContratoRechazado as rechazo:
        return PlanDelCambio(
            rechazo=str(rechazo), lo_detiene_el_saldo=isinstance(rechazo, _SaldoAbierto)
        )
    return _lo_que_aplicaria(contrato, plan, el_alcance)


def _lo_que_aplicaria(
    contrato: ContratoConContratista,
    plan: "_Plan",
    el_alcance: Callable[[ContratoConContratista], list[RenglonEnElAlcance]],
) -> PlanDelCambio:
    """El plan ya revisado (`_revisar`), como lo dice la pantalla. Con él se pinta el cambio y con
    él se compara al autorizarlo (`huella_del_cambio`). `el_alcance` solo se lee si cambia un
    precio, y lo que falta del anticipo, si cambia el IVA."""
    precios = {renglon.pk: precio for renglon, precio in plan.precios}
    entran = [
        QueEntra(partida, plan.pasos[(partida.pk, lote)], precio)
        for _, partida, lote, precio in plan.entran
    ]
    return PlanDelCambio(
        entran=entran,
        salen=[
            QueSale(
                fila,
                plan.pasos[(fila.partida_id, fila.lote_id)],
                precios.get(fila.renglon_id, fila.renglon.precio),
            )
            for fila in plan.salen
        ],
        precios=_los_precios(contrato, plan, entran, el_alcance(contrato)) if precios else [],
        iva=plan.iva,
        iva_anterior=contrato.iva if plan.iva is not None else None,
        falta_del_anticipo=_lo_que_falta_del_anticipo(contrato, plan.iva),
        retenciones=plan.retenciones,
        anticipos=plan.anticipos,
        sin_anticipos=plan.sin_anticipos,
    )


def _lo_que_falta_del_anticipo(
    contrato: ContratoConContratista, iva: Decimal | None
) -> "LoQueFaltaDelAnticipo | None":
    """`pagos.lo_que_falta_del_anticipo` con el `iva` nuevo; None, sin leerlo, si no cambia.
    `pagos` importa este módulo: importarlo arriba lo cargaría a medias."""
    from subcontratos import pagos

    return None if iva is None else pagos.lo_que_falta_del_anticipo(contrato, iva)


@dataclass(frozen=True)
class LecturaDeOpus:
    """Cómo se lee el importe de Opus del alcance de un contrato (`CONTEXT.md`, spec #824): en un
    subcontrato, el importe completo de cada partida × lote (con la bolsa de la obra solo para
    quien la ve); en un destajo (`de_mano_de_obra`), solo su mano de obra, como la lee el valor
    ganado de mano de obra (`vigente.mano_de_obra`), a salario base o, si a algún presupuesto
    vigente de la obra le falta (`sin_salario_base`: esos, con lo que le falta a cada uno, como
    los da `vigente.les_falta_el_salario_base`), a salario real en todos los destajos de la obra,
    como la nómina, para no mezclar las dos bases."""

    de_mano_de_obra: bool
    sin_salario_base: dict[Presupuesto, vigente.SinSalarioBase] = field(default_factory=dict)

    @property
    def a_salario_real(self) -> bool:
        return bool(self.sin_salario_base)

    @property
    def rotulo(self) -> str:
        """Cómo se rotula la cifra: «Opus» o «Opus mano de obra»."""
        return "Opus mano de obra" if self.de_mano_de_obra else "Opus"

    def de_la_mano_de_obra(self, suya: vigente.ManoDeObra) -> Decimal | None:
        """La cifra de la mano de obra de una partida en un destajo: a salario real o a salario
        base."""
        return suya.a_salario_real if self.a_salario_real else suya.a_salario_base


def lectura_de_opus(contrato: ContratoConContratista) -> LecturaDeOpus:
    if contrato.tipo != TipoDeContrato.DESTAJO:
        return LecturaDeOpus(de_mano_de_obra=False)
    faltan = vigente.sin_salario_base(contrato.obra)
    return LecturaDeOpus(True, vigente.les_falta_el_salario_base(faltan))


def importes_de_opus(
    contrato: ContratoConContratista,
    *,
    sin_porcentaje: bool,
    lectura: LecturaDeOpus | None = None,
    renglones: list[RenglonEnElAlcance] | None = None,
) -> dict:
    """El importe de Opus de las partidas × lote en el alcance de cada renglón, al 100 % y leído
    como dice `lectura` (sin ella, `lectura_de_opus`; el detalle ya la tiene para su nota);
    `sin_porcentaje`, sin la bolsa de la obra: solo informativo, para compararlo con su monto.
    Las que se retiraron del presupuesto y el lote viejo de una partida que ya es de otro van en
    cero (`_en_su_lote`). `renglones`: su `alcance`, si ya se leyó."""
    if renglones is None:
        renglones = alcance(contrato)
    por_partida = _opus_por_partida(
        lectura or lectura_de_opus(contrato),
        {r.presupuesto for r in renglones},
        {f.partida_id for r in renglones for f in r.partidas},
        sin_porcentaje=sin_porcentaje,
    )
    return {
        r.renglon.pk: sum(
            (
                por_partida.get(f.partida_id, CERO)
                for f in r.partidas
                if _en_su_lote(f.partida, f.lote_id)
            ),
            CERO,
        )
        for r in renglones
    }


@dataclass(frozen=True)
class OpusDeLaPosicion:
    """El importe de Opus de cada lote de una posición, para compararlo con el precio del
    renglón, que es por partida × lote al 100 %: `de_cada_lote`, por `Opcion.valor`, a centavos,
    de todos los lotes de la posición (marcados o no, ocupados o pendientes). No tienen importe y
    no salen los retirados ni el lote viejo de una partida que ya es de otro (`_en_su_lote`).
    `con_lotes`: la posición es de un presupuesto con lotes (`nivel_de_lotificacion`, como el
    tipo de presupuesto del glosario), aunque su partida haya quedado fuera de ellos."""

    lectura: LecturaDeOpus
    con_lotes: bool
    de_cada_lote: dict[str, Decimal]

    @property
    def desde(self) -> Decimal:
        return min(self.de_cada_lote.values())

    @property
    def hasta(self) -> Decimal:
        return max(self.de_cada_lote.values())

    @property
    def varia(self) -> bool:
        """Si los lotes no valen lo mismo: entonces cada casilla lleva su cifra."""
        return self.desde != self.hasta

    def del_lote(self, opcion: "Opcion") -> Decimal | None:
        """La cifra de la casilla del lote: la suya si los lotes no valen lo mismo; si no, o si
        no tiene importe (se retiró, o su partida ya es de otro lote), None."""
        return self.de_cada_lote.get(opcion.valor) if self.varia else None


def opus_de_la_posicion(
    contrato: ContratoConContratista, opciones: list["Opcion"], *, sin_porcentaje: bool
) -> OpusDeLaPosicion | None:
    """El `OpusDeLaPosicion` de los lotes de una posición (`opciones`, todas de un mismo
    presupuesto), leído como el detalle (`lectura_de_opus`); None si ninguno tiene importe
    (todos se retiraron o sus partidas ya son de otro lote)."""
    if not opciones:
        return None
    presupuesto = opciones[0].partida.presupuesto
    lectura = lectura_de_opus(contrato)
    por_partida = _opus_por_partida(
        lectura, {presupuesto}, {o.partida.pk for o in opciones}, sin_porcentaje=sin_porcentaje
    )
    de_cada_lote = {
        o.valor: centavos(por_partida[o.partida.pk])
        for o in opciones
        if o.partida.pk in por_partida and _en_su_lote(o.partida, o.lote_id)
    }
    if not de_cada_lote:
        return None
    con_lotes = presupuesto.nivel_de_lotificacion is not None
    return OpusDeLaPosicion(lectura, con_lotes, de_cada_lote)


def _opus_por_partida(
    lectura: LecturaDeOpus, presupuestos, pedidas: set[int], *, sin_porcentaje: bool
) -> dict[int, Decimal]:
    """La regla del importe de Opus del alcance, por pk de la partida, de las `pedidas` que
    están en su versión vigente: en un destajo, su mano de obra (sin la bolsa, la vea quien la
    vea); en un subcontrato, su importe completo en su presupuesto (uno de `presupuestos`),
    `sin_porcentaje` sin la bolsa."""
    if lectura.de_mano_de_obra:
        return {
            pk: lectura.de_la_mano_de_obra(suya)
            for pk, suya in vigente.mano_de_obra(pedidas).items()
        }
    por_partida: dict[int, Decimal] = {}
    for presupuesto in presupuestos:
        de_todas = vigente.importes(presupuesto, sin_porcentaje=sin_porcentaje).partidas
        por_partida |= {pk: i for pk, i in de_todas.items() if pk in pedidas}
    return por_partida


def _en_su_lote(partida: PartidaDeControl, lote_id: int | None) -> bool:
    """Si el par partida × lote tiene importe de Opus: el lote es el de hoy de la partida. El
    lote viejo de una partida que una versión movió a otro lote o dejó fuera de los lotes no lo
    tiene, como un lote retirado: el importe de su partida va con su lote de hoy, o con ninguno si
    quedó fuera. El alcance dice de las dos que ya son de otro lote (`no_entran_al_alcance`)."""
    return partida.lote_id == lote_id


@dataclass(frozen=True)
class Opcion:
    """Un lote de la posición (la partida misma sin lotes) y si entra al alcance del contrato."""

    partida: PartidaDeControl
    lote_id: int | None
    lote: str  # su nombre; vacío sin lotes
    en_el_contrato: bool
    ocupada_por: ContratoConContratista | None  # el contrato vigente que ya la tiene
    no_entra: str  # por qué no entra («retirada», «pendiente…»); vacío si entra

    @property
    def valor(self) -> str:
        """Cómo viaja en el formulario: «partida:lote» (sin lote, «partida:»)."""
        return f"{self.partida.pk}:{self.lote_id or ''}"


def opciones(contrato: ContratoConContratista, posicion) -> list[Opcion]:
    """Los lotes de la posición (sus partidas vigentes, en el orden del árbol) y, al final, las
    partidas × lote que el contrato tiene de ella aunque ya no estén en la posición. De una
    posición que ya no está en el presupuesto vigente, solo esas, para poder sacarlas; si el
    contrato no tiene ninguna, se rechaza como en `_posicion`."""
    clave = vigente.pk_de(posicion)
    suyas = {
        (f.partida_id, f.lote_id): f
        for f in _en_el_alcance(contrato)
        .filter(renglon__posicion=clave)
        .select_related(*_PARA_NOMBRAR)
    }
    try:
        de_la_posicion = _posicion(contrato.obra, clave).partidas
    except _PosicionRetirada:
        if not suyas:
            raise
        de_la_posicion = []
    pares = {(p.pk, p.lote_id): (p, p.lote) for p in de_la_posicion}
    for par, fila in suyas.items():
        pares.setdefault(par, (fila.partida, fila.lote))
    ocupadas = _ocupadas(contrato, [(p, lote) for p, lote in pares])
    no_entran = no_entran_al_alcance(contrato.obra, [(p, pk) for (_, pk), (p, _) in pares.items()])
    return [
        Opcion(
            partida,
            par[1],
            lote.nombre if lote is not None else "",
            par in suyas,
            ocupadas.get(par),
            motivo.value if (motivo := no_entran[(partida, par[1])]) else "",
        )
        for par, (partida, lote) in pares.items()
    ]


def no_entran_al_alcance(obra, pares) -> dict:
    """`avance.reglas.por_que_no` de cada par `(partida, pk del lote)`, como lo dice el alcance:
    la que una versión dejó fuera de los lotes no entra en su lote viejo igual que la que ya es de
    otro lote (`NoSeCaptura.EN_OTRO_LOTE`), con el mismo rótulo y el mismo rechazo."""
    return {par: _EN_EL_ALCANCE.get(m, m) for par, m in reglas.por_que_no(obra, pares).items()}


def por_que_no_entra(motivo: NoSeCaptura, nombre: str) -> str:
    """Con qué se rechaza al enviar o autorizar una partida × lote («partida · lote») que no
    entra al alcance por `motivo` (`no_entran_al_alcance`)."""
    return _NO_ENTRA[motivo].format(nombre)


# Lo de dentro.

_PARA_NOMBRAR = (*vigente.para_nombrar(partida="partida", lote="lote"), "renglon")

# El alcance pliega la que una versión dejó fuera de los lotes en la que ya es de otro lote: el
# mismo rótulo corto («en otro lote») y el mismo rechazo (`no_entran_al_alcance`).
_EN_EL_ALCANCE = {NoSeCaptura.FUERA_DE_LOS_LOTES: NoSeCaptura.EN_OTRO_LOTE}

_NO_ENTRA = {
    NoSeCaptura.DE_OTRA_OBRA: "«{}» no es de esta obra.",
    NoSeCaptura.LOTE_RETIRADO: "«{}» es de un lote retirado: no entra al alcance.",
    NoSeCaptura.PARTIDA_RETIRADA: "«{}» ya no está en el presupuesto vigente: no entra al alcance.",
    NoSeCaptura.EN_OTRO_LOTE: "«{}» ya es de otro lote: no entra al alcance en este.",
    NoSeCaptura.PENDIENTE: "«{}» está pendiente para control de obra tras la versión nueva del "
    "presupuesto: no entra al alcance hasta que la revise.",
}


@dataclass
class _Plan:
    """Las modificaciones revisadas contra el contrato, listas para aplicarse."""

    entran: list = field(default_factory=list)  # (clave de la posición, partida, lote, precio)
    salen: list[PartidaDelAlcance] = field(default_factory=list)
    precios: list = field(default_factory=list)  # (renglón, precio nuevo)
    iva: Decimal | None = None
    retenciones: list[CambioDeRetencion] = field(default_factory=list)
    anticipos: list = field(default_factory=list)  # (monto, fecha)
    sin_anticipos: list[AnticipoDelContrato] = field(default_factory=list)
    # El paso validado hoy de lo que entra y lo que sale, por (pk de la partida, pk del lote): lo
    # lee la revisión de un cambio (`_revisar`), y con él se aplica.
    pasos: dict = field(default_factory=dict)

    @property
    def vacio(self) -> bool:
        return not (
            self.entran
            or self.salen
            or self.precios
            or self.iva is not None
            or self.retenciones
            or self.anticipos
            or self.sin_anticipos
        )

    def como_filas(self, cambio: CambioAlContrato) -> list[ModificacionDelCambio]:
        def fila(que, **campos):
            return ModificacionDelCambio(cambio=cambio, que=que, **campos)

        return [
            *(
                fila(
                    QueCambia.ENTRA, posicion_id=clave, partida=partida, lote_id=lote, precio=precio
                )
                for clave, partida, lote, precio in self.entran
            ),
            *(
                fila(
                    QueCambia.SALE,
                    posicion=f.renglon.posicion,
                    partida=f.partida,
                    lote_id=f.lote_id,
                    precio=f.renglon.precio,
                )
                for f in self.salen
            ),
            *(
                fila(QueCambia.PRECIO, posicion=r.posicion, precio=precio)
                for r, precio in self.precios
            ),
            *([fila(QueCambia.IVA, porcentaje=self.iva)] if self.iva is not None else []),
            *(
                fila(
                    r.que,
                    retencion=r.retencion,
                    nombre=r.nombre,
                    porcentaje=r.porcentaje,
                    porcentaje_anterior=r.anterior,
                )
                for r in self.retenciones
            ),
            *(fila(QueCambia.ANTICIPO, monto=m, fecha=f) for m, f in self.anticipos),
            *(
                fila(QueCambia.SIN_ANTICIPO, anticipo=a, monto=a.monto, fecha=a.fecha)
                for a in self.sin_anticipos
            ),
        ]


def _planear(contrato: ContratoConContratista, modificaciones) -> _Plan:
    """Revisa las modificaciones contra el contrato y arma lo que se aplica: con el contrato ya
    bloqueado si se va a escribir (editar, proponer o autorizar un cambio); sin candado si solo se
    lee (`plan_del_cambio`). Las que no cambian nada (el mismo precio o el mismo IVA) se
    omiten."""
    plan = _Plan()
    renglones = {r.posicion_id: r for r in RenglonDelAlcance.objects.filter(contrato=contrato)}
    nuevos_precios: dict[int, Decimal] = {}
    retenciones_vistas: set[int] = set()
    for m in modificaciones:
        if isinstance(m, Precio):
            clave = vigente.pk_de(m.posicion)
            precio = _precio(m.precio)
            nuevos_precios[clave] = precio
            renglon = renglones.get(clave)
            if renglon is not None and renglon.precio != precio:
                plan.precios.append((renglon, precio))
            elif renglon is None and not any(
                isinstance(e, Entra) and vigente.pk_de(e.posicion) == clave for e in modificaciones
            ):
                raise ContratoRechazado("Esa posición no está en el alcance del contrato.")
        elif isinstance(m, Iva):
            if (porcentaje := _porcentaje(m.porcentaje, "de IVA")) != contrato.iva:
                plan.iva = porcentaje
        elif isinstance(m, Retencion | RetencionNueva | SinRetencion):
            _planear_la_retencion(contrato, plan, m, retenciones_vistas)
        elif isinstance(m, Anticipo):
            if m.monto is None or m.monto <= 0:
                raise ContratoRechazado("El anticipo debe ser mayor que cero.")
            if m.fecha is None:
                raise ContratoRechazado("Escribe la fecha del anticipo.")
            plan.anticipos.append((centavos(m.monto), m.fecha))
        elif isinstance(m, SinAnticipo):
            anticipo = AnticipoDelContrato.objects.filter(
                contrato=contrato, pk=vigente.pk_de(m.anticipo)
            ).first()
            if anticipo is None:
                raise ContratoRechazado("Ese anticipo no es de este contrato.")
            plan.sin_anticipos.append(anticipo)
    plan.salen = _que_sale(contrato, [m for m in modificaciones if isinstance(m, Sale)])
    plan.entran = _que_entra(
        contrato, [m for m in modificaciones if isinstance(m, Entra)], renglones, nuevos_precios
    )
    return plan


def _planear_la_retencion(
    contrato: ContratoConContratista,
    plan: _Plan,
    m: Retencion | RetencionNueva | SinRetencion,
    vistas: set[int],
) -> None:
    """Lo que la modificación hace con una retención al contratista, al plan; nada si el % es el
    de hoy. De cada retención del contrato, una sola modificación: `vistas` lleva las que ya
    tienen la suya (su pk). La regla de `_planear`."""
    if isinstance(m, RetencionNueva):
        nombre = _nombre_nuevo(contrato, plan, m.nombre)
        porcentaje = _porcentaje(m.porcentaje, f"de «{nombre}»")
        plan.retenciones.append(CambioDeRetencion(QueCambia.RETENCION_NUEVA, nombre, porcentaje))
        return
    suya = retencion_del_contrato(contrato, m.retencion)
    if suya is None:
        raise ContratoRechazado("Esa retención no es de este contrato.")
    if suya.pk in vistas:
        raise ContratoRechazado(
            f"El cambio modifica dos veces «{suya.nombre}»: de cada retención dice una sola cosa."
        )
    vistas.add(suya.pk)
    if isinstance(m, SinRetencion):
        _exigir_que_se_pueda_quitar(suya)
        plan.retenciones.append(
            CambioDeRetencion(QueCambia.SIN_RETENCION, suya.nombre, None, suya.porcentaje, suya)
        )
        return
    porcentaje = _porcentaje(m.porcentaje, f"de «{suya.nombre}»")
    if porcentaje != suya.porcentaje:
        plan.retenciones.append(
            CambioDeRetencion(QueCambia.RETENCION, suya.nombre, porcentaje, suya.porcentaje, suya)
        )


def retencion_del_contrato(contrato, retencion) -> RetencionDelContrato | None:
    """La retención del contrato (`RetencionDelContrato` o su pk); None si el contrato no la
    lleva. La buscan los cambios y las estimaciones."""
    return RetencionDelContrato.objects.filter(
        contrato=contrato, pk=vigente.pk_de(retencion)
    ).first()


def _nombre_nuevo(contrato, plan: _Plan, nombre: str) -> str:
    """El nombre de una retención nueva (`_nombre_de_la_retencion`): no repite el de otra del
    contrato ni el de otra nueva del mismo cambio."""
    del_contrato = RetencionDelContrato.objects.filter(contrato=contrato).values_list(
        "nombre", flat=True
    )
    nuevas = [r.nombre for r in plan.retenciones if r.que == QueCambia.RETENCION_NUEVA]
    return _nombre_de_la_retencion(nombre, [*del_contrato, *nuevas])


def _exigir_que_se_pueda_quitar(retencion: RetencionDelContrato) -> None:
    """Solo se quita una retención sin nada retenido a la fecha de alta, que no está en ninguna
    estimación enviada (por autorizar o autorizada) y sin devoluciones. La enviada ya dice lo que
    esa retención retuvo, aunque sea cero, y lo emitido no se reescribe (PRODUCT.md)."""
    en_una_enviada = RetencionDeLaEstimacion.objects.filter(retencion=retencion).exclude(
        estimacion__estado=EstadoDeEstimacion.BORRADOR
    )
    devoluciones = DevolucionDeRetencion.objects.filter(retencion=retencion)
    if retencion.retenido_al_alta or en_una_enviada.exists() or devoluciones.exists():
        raise ContratoRechazado(
            f"«{retencion.nombre}» no se quita: ya tiene algo retenido a la fecha de alta, ya "
            "salió en una estimación enviada o tiene devoluciones. Bájale el % a cero."
        )


def _que_sale(contrato, salidas: list[Sale]) -> list[PartidaDelAlcance]:
    pedidos = _pares_de_pk(c for s in salidas for c in s.cargos)
    if not pedidos:
        return []
    filas = {
        (f.partida_id, f.lote_id): f
        for f in _en_el_alcance(contrato)
        .filter(partida__in={p for p, _ in pedidos})
        .select_related(*_PARA_NOMBRAR, "renglon__posicion")
    }
    if faltan := pedidos - filas.keys():
        partida = PartidaDeControl.objects.select_related(*vigente.para_nombrar(partida="")).get(
            pk=min(faltan)[0]
        )
        raise ContratoRechazado(f"«{partida.nombre}» no está en el alcance de este contrato.")
    return [filas[par] for par in sorted(pedidos, key=_orden_de_par)]


def _que_entra(contrato, entradas: list[Entra], renglones, nuevos_precios) -> list:
    entran, vistos = [], set()
    for entrada in entradas:
        clave = vigente.pk_de(entrada.posicion)
        posicion = _posicion(contrato.obra, clave)
        por_pk = {p.pk: p for p in posicion.partidas}
        if not entrada.cargos:
            raise ContratoRechazado(f"Elige al menos un lote de «{posicion.nombre}».")
        precio = _precio_con_que_entra(clave, renglones, nuevos_precios)
        if precio is None and entrada.precio is None:
            raise ContratoRechazado(f"Escribe el precio de «{posicion.nombre}».")
        if precio is None:
            precio = _precio(entrada.precio)
        pedidas = {vigente.pk_de(cargo) for cargo in entrada.cargos}
        if pedidas - por_pk.keys():
            raise ContratoRechazado(
                f"Ese lote no es de «{posicion.nombre}» en el presupuesto vigente."
            )
        for partida in posicion.partidas:  # en el orden del árbol
            if partida.pk in pedidas and partida.pk not in vistos:
                vistos.add(partida.pk)
                entran.append((clave, partida, partida.lote_id, precio))
    if not entran:
        return []
    pares = [(partida, lote) for _, partida, lote, _ in entran]
    suyas = set(
        _en_el_alcance(contrato)
        .filter(partida__in=[p for p, _ in pares])
        .values_list("partida", "lote")
    )
    for partida, lote in pares:
        if (partida.pk, lote) in suyas:
            raise ContratoRechazado(f"«{partida}» ya está en el alcance de este contrato.")
    _exigir_que_entren(contrato, pares)
    return entran


def _precio_con_que_entra(clave, renglones, nuevos_precios) -> Decimal | None:
    """El precio con que entra la posición `clave`, si no es el que se escribió con lo que entra
    (None): el que le pone el mismo cambio, aunque el renglón se quede sin lotes y se rehaga en
    borrador; si no, el de su renglón, si ya está en el contrato. La regla de `_que_entra`."""
    if clave in nuevos_precios:
        return nuevos_precios[clave]
    if clave in renglones:
        return renglones[clave].precio
    return None


def _aplicar(
    contrato, plan: _Plan, *, hoy: datetime.date | None, cambio: CambioAlContrato | None = None
) -> None:
    """Escribe el plan. `hoy` None: el contrato está en borrador (lo que sale se borra, lo que
    entra no aparta nada); con fecha: se aplica `cambio` a un contrato autorizado, revisado ese
    día (`_revisar`), con los pasos que la revisión leyó, y cada anticipo que agrega guarda que
    lo agregó él."""
    autorizado = hoy is not None
    for fila in plan.salen:
        if autorizado:
            fila.vigente, fila.quitada_el = False, hoy
            fila.paso_al_quitar = plan.pasos[(fila.partida_id, fila.lote_id)]
            fila.save(update_fields=["vigente", "quitada_el", "paso_al_quitar"])
        else:
            fila.delete()
    if not autorizado:
        RenglonDelAlcance.objects.filter(contrato=contrato, partidas__isnull=True).delete()
    nuevas = []
    for clave, partida, lote, precio in plan.entran:
        renglon, _ = RenglonDelAlcance.objects.get_or_create(
            contrato=contrato, posicion_id=clave, defaults={"precio": precio}
        )
        nuevas.append(
            PartidaDelAlcance(
                renglon=renglon,
                partida=partida,
                lote_id=lote,
                vigente=autorizado,
                paso_base=plan.pasos[(partida.pk, lote)] if autorizado else None,
                entro_el=hoy,
            )
        )
    if autorizado:
        _hacer_vigentes(contrato, nuevas, crear=True)
    else:
        PartidaDelAlcance.objects.bulk_create(nuevas)
    for renglon, precio in plan.precios:
        RenglonDelAlcance.objects.filter(pk=renglon.pk).update(precio=precio)
    if plan.iva is not None:
        contrato.iva = plan.iva
        contrato.save(update_fields=["iva"])
    _aplicar_las_retenciones(contrato, plan.retenciones)
    AnticipoDelContrato.objects.bulk_create(
        AnticipoDelContrato(contrato=contrato, monto=m, fecha=f, cambio=cambio)
        for m, f in plan.anticipos
    )
    AnticipoDelContrato.objects.filter(pk__in=[a.pk for a in plan.sin_anticipos]).delete()


def _aplicar_las_retenciones(contrato, retenciones: list[CambioDeRetencion]) -> None:
    """El % nuevo, la retención nueva (sin nada retenido) o la que se quita, con lo que el
    borrador le sobrescribió: en las enviadas no está (`_exigir_que_se_pueda_quitar`)."""
    for r in retenciones:
        if r.que == QueCambia.RETENCION:
            RetencionDelContrato.objects.filter(pk=r.retencion.pk).update(porcentaje=r.porcentaje)
        elif r.que == QueCambia.RETENCION_NUEVA:
            RetencionDelContrato.objects.create(
                contrato=contrato, nombre=r.nombre, porcentaje=r.porcentaje
            )
        else:
            RetencionDeLaEstimacion.objects.filter(
                retencion=r.retencion, estimacion__estado=EstadoDeEstimacion.BORRADOR
            ).delete()
            RetencionDelContrato.objects.filter(pk=r.retencion.pk).delete()


def _hacer_vigentes(contrato, filas: list[PartidaDelAlcance], *, crear: bool = False) -> None:
    """Guarda las filas como vigentes; si otro contrato tomó alguna partida × lote a la vez (la
    base lo impide), lo nombra."""
    try:
        with transaction.atomic():
            if crear:
                PartidaDelAlcance.objects.bulk_create(filas)
            else:
                PartidaDelAlcance.objects.bulk_update(filas, ["vigente", "paso_base", "entro_el"])
    except IntegrityError:
        _exigir_que_entren(contrato, [(f.partida, f.lote_id) for f in filas])
        raise


def _exigir_que_entren(contrato, cargos) -> None:
    """Cada partida × lote entra al alcance: se captura en ese lote y no está en el alcance
    vigente de otro contrato (lo nombra)."""
    pares = [(c.partida, c.lote_id) if isinstance(c, PartidaDelAlcance) else c for c in cargos]
    por_que_no = no_entran_al_alcance(contrato.obra, pares)
    for (partida, lote), motivo in por_que_no.items():
        if motivo is not None:
            raise ContratoRechazado(por_que_no_entra(motivo, _nombre(partida, lote)))
    ocupadas = _ocupadas(contrato, pares)
    for partida, lote in pares:
        if otro := ocupadas.get((partida.pk, lote)):
            raise ContratoRechazado(
                f"«{_nombre(partida, lote)}» ya está en el alcance del contrato {otro}: una "
                "partida × lote es de un solo contrato vigente."
            )


def _ocupadas(contrato, pares) -> dict:
    """De esos pares, los que están en el alcance vigente de otro contrato, con ese contrato."""
    pedidos = {vigente.par_de_pk(par) for par in pares}
    if not pedidos:
        return {}
    filas = (
        PartidaDelAlcance.objects.filter(vigente=True, partida__in={p for p, _ in pedidos})
        .exclude(renglon__contrato=contrato)
        .select_related("renglon__contrato__contratista")
    )
    return {
        (f.partida_id, f.lote_id): f.renglon.contrato
        for f in filas
        if (f.partida_id, f.lote_id) in pedidos
    }


def _posicion(obra, clave: int) -> vigente.Posicion:
    partida = (
        PartidaDeControl.objects.select_related(*vigente.para_nombrar(partida=""))
        .filter(pk=clave)
        .first()
    )
    if partida is None or partida.presupuesto.obra_id != vigente.pk_de(obra):
        raise ContratoRechazado("Esa posición no es de un presupuesto de esta obra.")
    for posicion in vigente.posiciones(partida.presupuesto):
        if posicion.clave == clave:
            return posicion
    raise _PosicionRetirada(
        f"«{partida.nombre}» ya no está en el presupuesto vigente: no entra al alcance."
    )


def _de_las_filas(cambio: CambioAlContrato) -> list:
    """Las modificaciones guardadas del cambio, como se propusieron."""
    modificaciones, entran = [], defaultdict(list)
    precios = {}
    for fila in cambio.modificaciones.order_by("pk"):
        if fila.que == QueCambia.ENTRA:
            entran[fila.posicion_id].append(fila.partida_id)
            precios[fila.posicion_id] = fila.precio
        elif fila.que == QueCambia.SALE:
            modificaciones.append(Sale([(fila.partida_id, fila.lote_id)]))
        elif fila.que == QueCambia.PRECIO:
            modificaciones.append(Precio(fila.posicion_id, fila.precio))
        elif fila.que == QueCambia.IVA:
            modificaciones.append(Iva(fila.porcentaje))
        elif fila.que == QueCambia.RETENCION:
            if fila.retencion_id is None:
                raise ContratoRechazado(
                    f"«{fila.nombre}», cuyo % cambia el cambio, ya no está en el contrato."
                )
            modificaciones.append(Retencion(fila.porcentaje, fila.retencion_id))
        elif fila.que == QueCambia.RETENCION_NUEVA:
            modificaciones.append(RetencionNueva(fila.nombre, fila.porcentaje))
        elif fila.que == QueCambia.SIN_RETENCION:
            if fila.retencion_id is None:
                raise ContratoRechazado(f"«{fila.nombre}», que el cambio quita, ya no está.")
            modificaciones.append(SinRetencion(fila.retencion_id))
        elif fila.que == QueCambia.ANTICIPO:
            modificaciones.append(Anticipo(fila.monto, fila.fecha))
        elif fila.que == QueCambia.SIN_ANTICIPO:
            if fila.anticipo_id is None:
                raise ContratoRechazado(
                    "Un anticipo que el cambio quita ya no está en el contrato."
                )
            modificaciones.append(SinAnticipo(fila.anticipo_id))
    modificaciones += [Entra(p, cargos, precios[p]) for p, cargos in entran.items()]
    return modificaciones


def _revisar(
    contrato: ContratoConContratista,
    cambio: CambioAlContrato,
    hoy: datetime.date,
    abierto: Callable[[int], bool],
) -> _Plan:
    """La revisión de un cambio por autorizar, la misma al pintarlo (`plan_del_cambio`) que al
    autorizarlo (`autorizar_cambio`): sus filas como se propusieron (`_de_las_filas`), revisadas
    contra el contrato de hoy (`_planear`: cada partida que entra va a su lote de hoy, con el
    precio que le toca), con el paso validado `hoy` de cada partida × lote que entra o sale.
    Rechaza (`ContratoRechazado`) lo que hoy no se aplicaría: primero lo de la revisión y luego,
    si mete partidas, el saldo inicial de avance de la obra abierto (`_SaldoAbierto`), que se
    pregunta a `abierto`: `saldo_inicial.abierto`, o con memoria para varios cambios."""
    plan = _planear(contrato, _de_las_filas(cambio))
    if plan.entran and abierto(contrato.obra_id):
        raise _SaldoAbierto()
    pares = [(f.partida, f.lote_id) for f in plan.salen]
    pares += [(partida, lote) for _, partida, lote, _ in plan.entran]
    plan.pasos = capturas.pasos(pares, al=hoy) if pares else {}
    return plan


def _los_precios(
    contrato: ContratoConContratista,
    plan: _Plan,
    entran: list[QueEntra],
    renglones: list[RenglonEnElAlcance],
) -> list[QueCambiaDePrecio]:
    """Los precios que cambia el plan, cada uno con el monto del contrato (`renglones`: su
    `alcance`) antes y después de él: parte del que dejan lo que entra y lo que sale."""
    salen = {f.pk: plan.pasos[(f.partida_id, f.lote_id)] for f in plan.salen}
    va = contrato.ya_estimado + sum((e.cuenta for e in entran), CERO)
    va += sum((r.monto_a(r.precio, salen) for r in renglones), CERO)
    del_renglon = {r.renglon.pk: r for r in renglones}
    precios = []
    for renglon, precio in plan.precios:
        en_el_alcance = del_renglon[renglon.pk]
        antes, anterior = va, renglon.precio
        va += en_el_alcance.monto_a(precio, salen) - en_el_alcance.monto_a(anterior, salen)
        lotes = sum(f.lote_id is not None and f.pk not in salen for f in en_el_alcance.partidas)
        precios.append(QueCambiaDePrecio(renglon, anterior, precio, lotes, antes, va))
    return precios


def _resolver(quien, cambio: CambioAlContrato, estado, motivo: str = "") -> None:
    cambio.estado = estado
    cambio.resuelto_por = quien
    cambio.resuelto_en = timezone.now()
    cambio.motivo = motivo
    cambio.save(update_fields=["estado", "resuelto_por", "resuelto_en", "motivo"])


def _exigir_que_autorice(quien, registro: ContratoConContratista | CambioAlContrato) -> None:
    """Primero el estado y luego la persona (`_le_toca`)."""
    if isinstance(registro, CambioAlContrato):
        que, suyo = f"cambio {registro.numero}", "creó"
    else:
        que, suyo = f"contrato {registro.folio}", "creó, llenó o envió"
    if registro.estado != "por_autorizar":
        raise ContratoRechazado(f"El {que} no está por autorizar.")
    if not _le_toca(quien, registro):
        raise ContratoRechazado(
            f"No puedes autorizar el {que}: nadie autoriza lo que {suyo}, salvo dirección."
        )


def _enlace(contrato: ContratoConContratista) -> str:
    return reverse("subcontratos:contrato", args=[contrato.pk])


def _abre_los_contratos(usuario, obra) -> bool:
    """`pantallas.CONTRATOS.abre`: si el aviso del rechazo le llega con la liga. `pantallas`
    importa este módulo: importarla arriba lo cargaría a medias."""
    from subcontratos import pantallas

    return pantallas.CONTRATOS.abre(usuario, obra)


def _edita_los_contratos(usuario, obra) -> bool:
    """`pantallas.CONTRATOS.edita`: «editar contratos con contratistas» y «ver costos» en la obra.
    Se importa aquí por lo mismo que en `_abre_los_contratos`."""
    from subcontratos import pantallas

    return pantallas.CONTRATOS.edita(usuario, obra)


def _editable(contrato: ContratoConContratista) -> ContratoConContratista:
    contrato = bloquear(contrato)
    if not contrato.editable:
        if contrato.estado == EstadoDeContrato.AUTORIZADO:
            raise ContratoRechazado(
                f"El {contrato.folio} ya está autorizado: no se edita, se le propone un cambio."
            )
        raise ContratoRechazado(como_se_modifica(contrato).porque)
    return contrato


def _en_el_alcance(contrato):
    return PartidaDelAlcance.objects.filter(renglon__contrato=contrato, quitada_el__isnull=True)


def _motivo(motivo: str) -> str:
    motivo = (motivo or "").strip()
    if not motivo:
        raise ContratoRechazado("Escribe el motivo.")
    return motivo


def _precio(precio) -> Decimal:
    if precio is None or Decimal(precio) <= 0:
        raise ContratoRechazado("El precio debe ser mayor que cero.")
    return centavos(precio)


def _pares_de_pk(cargos) -> set[tuple[int, int | None]]:
    pares = set()
    for cargo in cargos:
        if isinstance(cargo, tuple):
            pares.add((vigente.pk_de(cargo[0]), vigente.pk_de(cargo[1])))
        elif isinstance(cargo, PartidaDeControl):
            pares.add((cargo.pk, cargo.lote_id))
        else:
            partida = PartidaDeControl.objects.only("lote").get(pk=cargo)
            pares.add((partida.pk, partida.lote_id))
    return pares


def _orden_de_par(par) -> tuple:
    return (par[0], par[1] or 0)


def _nombre(partida: PartidaDeControl, lote: int | None) -> str:
    """«Partida · lote» con el lote del par (casi siempre el de hoy de la partida, ya traído)."""
    if lote is None or lote == partida.lote_id:
        return partida.en(partida.lote if lote is not None else None)
    return partida.en(Lote.objects.select_related(*vigente.para_nombrar(lote="")).get(pk=lote))
