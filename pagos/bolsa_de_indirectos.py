"""La bolsa de indirectos de una obra (spec #36, ADR 0030): un % que fija dirección
(`obras.indirectos`) sobre el importe de Opus de la obra sin la bolsa de la obra, contra lo que se
le carga.

    total(obra) -> Decimal   # el % por ese importe, a centavos
    de(obra) -> Bolsa        # .total, .cargado, .disponible, .rebasada, .gastos y .articulos
    cargado_al(obra, al, recibido=None) -> Cargado   # lo cargado hasta `al`, por día:
                                                     # .gastos, .recibido y .total (el
                                                     # reporte de costo)
    avisar_si_rebasa(quien, obra, por=…) -> bool   # tras cargarle más; `por` dice con qué
    revisar_la_recepcion(quien, recepcion)        # `compras.recepciones.TRAS_RECIBIR`
    registrar_la_consulta(enlace, abre)           # la de `reportes`, al arrancar

El importe es el de los presupuestos vigentes, vivienda y urbanización juntos, porque la bolsa es
de toda la obra (ADR 0024), y el de cada concepto que muestran el visor y Avance, no la explosión
(`presupuesto.vigente.importe_de_opus`). Se redondea una sola vez, al final: el de toda la obra y
no el de cada presupuesto. Sigue a los presupuestos vigentes: cambia al publicar uno y al cambiar
el %. Con el % en cero es cero, sin leer el presupuesto.

Lo cargado es lo recibido de los artículos de indirectos (`compras`, spec #36), sin IVA, menos lo
devuelto al proveedor y al centavo como lo pedido (`compras.recepciones.valuado`: por renglón del
pedido, su cantidad neta por su precio, con la mitad hacia arriba; ADR 0016 y 0030), más los gastos
indirectos de la obra (`pagos.gastos_indirectos`), también sin IVA y ya al centavo; lo pedido no
carga. Lo disponible es el total menos lo cargado: con todo al centavo, su comparación es exacta
sin redondear aquí, así que una fracción de centavo de lo recibido no la rebasa, y un centavo de
más que viene de los renglones del pedido sí. Cada artículo de indirectos de la obra, en cualquier
estado, sale con lo pedido (el subtotal en pedidos vigentes) y lo recibido, que vale lo pedido
cuando llega completo, en cuantas entregas llegue. La bolsa está rebasada si lo disponible es
negativo, también con el % en cero. Es la de hoy, con la versión vigente; lo cargado a otra fecha
(`cargado_al`, el real del renglón «Indirectos» del reporte de costo) cuenta los gastos por su
fecha y lo recibido por el día local de su recepción (lo devuelto, por el de su devolución).

**Aviso de rebase**: cada vez que una recepción de artículos de indirectos, un gasto indirecto
nuevo, la corrección de uno hacia arriba o uno que pasa de otra obra la deja rebasada, avisa
a quienes autorizan pedidos y a quienes registran pagos en la obra (dirección y contabilidad de
serie), salvo a quien lo hizo; a diferencia del de la bolsa de la obra, no a compras. Va sin
montos, no bloquea y liga a la consulta de la bolsa (en `reportes`, que la registra aquí) solo a
quien la abre. Con el % en cero no avisa; cambiar el % o publicar otro presupuesto no la revisan."""

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum
from django.utils import timezone

from compras import bolsa as de_compras
from compras import comprometido, recepciones
from compras.models import ArticuloDeLaBolsa, BolsaDelArticulo, Recepcion
from cuentas.acciones import Accion
from cuentas.pesos import CENTAVO
from obras import avisos
from obras.models import Obra
from pagos.models import GastoIndirecto
from presupuesto import vigente

_CIEN = Decimal(100)
_CERO = Decimal("0.00")


@dataclass(frozen=True)
class _Consulta:
    enlace: Callable[[Obra], str]
    abre: Callable[[object, Obra], bool]


# La consulta de la bolsa vive en `reportes`, arriba de Pagos: la registra al arrancar
# (`registrar_la_consulta`). Sin ella, el aviso de rebase va sin liga.
_consulta: list[_Consulta] = []


@dataclass(frozen=True)
class DelArticulo:
    """Lo de un artículo de indirectos en su bolsa: lo pedido y lo recibido."""

    articulo: ArticuloDeLaBolsa
    pedido: Decimal  # el subtotal sin IVA en pedidos vigentes; cero si nada lo está
    recibido: Decimal  # sin IVA, menos lo devuelto, al centavo; cero si nada ha llegado


@dataclass(frozen=True)
class Bolsa:
    total: Decimal
    gastos: list[GastoIndirecto]  # por fecha
    articulos: list[DelArticulo]  # por folio; su `recibido` suma, con los gastos, lo cargado

    @property
    def cargado(self) -> Decimal:
        """Sin IVA."""
        recibido = sum((a.recibido for a in self.articulos), _CERO)
        return recibido + sum((g.monto for g in self.gastos), _CERO)

    @property
    def disponible(self) -> Decimal:
        return self.total - self.cargado

    @property
    def rebasada(self) -> bool:
        return self.disponible < 0


@dataclass(frozen=True)
class Cargado:
    """Lo cargado a la bolsa hasta un día, sin IVA, por día y solo los días con algo: los gastos
    por su fecha y lo recibido de los artículos por el día local de su recepción, menos lo
    devuelto el de su devolución."""

    gastos: dict[datetime.date, Decimal]
    recibido: dict[datetime.date, Decimal]

    @property
    def total(self) -> Decimal:
        return sum((*self.gastos.values(), *self.recibido.values()), _CERO)


def total(obra) -> Decimal:
    porcentaje = obra.porcentaje_de_indirectos
    if not porcentaje:
        return _CERO
    base = vigente.importe_de_opus(obra, con_bolsa=False)
    return (porcentaje * base / _CIEN).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def de(obra) -> Bolsa:
    gastos = list(
        GastoIndirecto.objects.filter(obra=obra)
        .select_related("capturado_por")
        .order_by("fecha", "pk")
    )
    return Bolsa(total(obra), gastos, _articulos(obra))


def cargado_al(obra, al: datetime.date, *, recibido: recepciones.Recibido | None = None) -> Cargado:
    """Lo cargado hasta `al` inclusive. Una consulta para los gastos y dos para lo recibido, si no
    se da `recibido`: lo de `compras.recepciones.valuado(obra, al)`, que el reporte de costo ya
    leyó para la bolsa de la obra."""
    gastos = (
        GastoIndirecto.objects.filter(obra=obra, fecha__lte=al)
        .order_by("fecha")
        .values("fecha")
        .annotate(monto=Sum("monto"))
        .values_list("fecha", "monto")
    )
    if recibido is None:
        recibido = recepciones.valuado(obra, al)
    return Cargado(dict(gastos), recibido.indirectos_por_dia)


def _articulos(obra) -> list[DelArticulo]:
    indirectos = BolsaDelArticulo.INDIRECTOS
    pedido = comprometido.de_la_bolsa_por_articulo(obra, bolsa=indirectos)
    recibido = recepciones.valuado_por_articulo(obra, timezone.localdate(), bolsa=indirectos)
    return [
        DelArticulo(articulo, pedido.get(articulo.pk, _CERO), recibido.get(articulo.pk, _CERO))
        for articulo in de_compras.articulos(obra, bolsa=indirectos)
    ]


def registrar_la_consulta(
    enlace: Callable[[Obra], str], abre: Callable[[object, Obra], bool]
) -> None:
    """La consulta de la bolsa de una obra: `enlace(obra)` es su ruta y `abre(usuario, obra)`, la
    pregunta de quién la abre. La última que se registra es la que liga el aviso."""
    _consulta[:] = [_Consulta(enlace, abre)]


def avisar_si_rebasa(quien, obra: Obra, *, por: str) -> bool:
    """Si la bolsa de indirectos de `obra` quedó rebasada y su % no es cero, avisa (sin montos ni
    bloquear nada) a quienes autorizan pedidos o registran pagos en ella, salvo a `quien`, que le
    cargó más. `por` dice con qué («el gasto indirecto «Fletes»»). Para llamarse después de
    cargarle más."""
    if not obra.porcentaje_de_indirectos or not de(obra).rebasada:
        return False
    consulta = _consulta[0] if _consulta else None
    avisos.avisar(
        obra,
        f"La bolsa de indirectos quedó rebasada con {por}.",
        a_quienes_puedan=[Accion.AUTORIZAR_PEDIDOS, Accion.REGISTRAR_PAGOS],
        de=quien,
        enlace=consulta.enlace(obra) if consulta else "",
        abre=consulta.abre if consulta else None,
    )
    return True


def revisar_la_recepcion(quien, recepcion: Recepcion) -> None:
    """Tras cada recepción (`compras.recepciones.TRAS_RECIBIR`): si trajo artículos de indirectos,
    avisa si la bolsa de indirectos de su obra quedó rebasada. Lo que llega sin ellos no la
    revisa."""
    trajo = recepcion.renglones.filter(renglon__articulo__bolsa=BolsaDelArticulo.INDIRECTOS)
    if trajo.exists():
        pedido = recepcion.pedido
        avisar_si_rebasa(quien, pedido.obra, por=f"la recepción del {pedido}")
