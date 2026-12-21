"""Bolsa de la obra: monto para herramienta menor, equipo de seguridad y lo no presupuestado.

    de(obra) -> Bolsa(total, comprometido, disponible, rebasada, herramientas, redondeo)
    REDONDEO                             # la nota de `Bolsa.redondeo`: por qué los importes por
                                         # insumo que pinta su pantalla, cada uno al centavo, no
                                         # suman el total
    no_suman(mostrados, total) -> bool   # si esos montos, al centavo como se pintan, no suman el
                                         # total: cada pantalla le da los que ella pinta
    total_de(explotados) -> Decimal       # el total, de la explosión que ya se leyó, sin leer
                                         # lo comprometido (el reporte de costo por semana)
    pedir(quien, obra, descripcion, unidad, cantidad, nota="", bolsa=OBRA)
                                         -> ArticuloDeLaBolsa («B-n»), de la bolsa de la obra o
                                            de la de indirectos (`BolsaDelArticulo`)
    por_pedir(obra)                      -> los artículos de las dos bolsas que compras tiene por
                                            cotizar y pedir
    articulos(obra, bolsa=OBRA)          -> todos los de esa bolsa, con quién los pidió
    cancelar(quien, articulo, motivo)    # quien lo pidió, mientras esté por pedir
    rechazar(quien, articulo, motivo)    # compras; avisa a quien lo pidió
    avisar_si_rebasa(quien, obra, por=…) # tras comprometer más
    COMPROMETIDO["pedidos"] = fuente     # fuente(obra) -> Decimal (`comprometido.de_la_bolsa`)
    OTRAS_LIGAS["…"] = fuente            # fuente(usuario, obra) -> url | None: lo que otras apps
                                         # ofrecen desde la pantalla (su reporte, `reportes`)
    otras_ligas(usuario, obra) -> [(título, url)]   # las que ese usuario abre

Lo pedido de un artículo lo mueve solo `compras.comprometido`: lo aparta al crear un pedido y
lo regresa a por pedir cuando el pedido ya no lo pide. Bloquea el artículo igual que aquí: solo
su fila.

El total es la suma del importe explotado de los insumos en `(%)mo` (que aportan importe y no
cantidad) de los presupuestos vigentes de la obra, redondeada al centavo una sola vez con la
mitad hacia arriba, como el de la bolsa de indirectos: cambia solo al publicar una versión. El
disponible es ese total menos lo comprometido, también al centavo y sin «-0.00», y la bolsa está
rebasada si es negativo: se juzga a centavos, así que menos de medio centavo bajo cero no la
rebasa y un centavo de más sí. Una bolsa por obra, sin partida ni lote.

Los artículos de indirectos (spec #36) se piden, se cancelan y se rechazan aquí como los de la
bolsa de la obra, con la misma numeración y la marca de su bolsa, pero no cuentan en ella: ni en
lo comprometido, ni en su aviso de rebase. La bolsa de indirectos que cargan vive en `pagos`.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Max, QuerySet
from django.urls import reverse
from django.utils import timezone

from compras.acceso import BOLSA
from compras.models import ArticuloDeLaBolsa, BolsaDelArticulo, EstadoDeRenglon
from cuentas.acciones import Accion
from cuentas.pesos import CENTAVO
from obras import avisos
from obras.models import Obra
from presupuesto import vigente
from presupuesto.models import Insumo, Presupuesto

CERO = Decimal(0)

# Lo comprometido contra la bolsa, por fuente: `fuente(obra) -> Decimal`. `compras.comprometido`
# registra aquí, como «pedidos» (#39), el importe de los renglones de artículos de la bolsa.
COMPROMETIDO: dict[str, Callable[[object], Decimal]] = {}

# Por título de la liga: `fuente(usuario, obra) -> url`, o `None` si ese usuario no la abre.
# `compras` no conoce a las apps de arriba: `reportes` registra aquí su reporte de la bolsa.
OTRAS_LIGAS: dict[str, Callable[[object, object], str | None]] = {}


def otras_ligas(usuario, obra) -> list[tuple[str, str]]:
    ligas = ((titulo, fuente(usuario, obra)) for titulo, fuente in OTRAS_LIGAS.items())
    return [(titulo, url) for titulo, url in ligas if url]


REDONDEO = (
    "Cada importe se redondea al centavo por separado y el total se redondea una sola vez, por "
    "eso pueden diferir por unos centavos."
)


@dataclass(frozen=True)
class Herramienta:
    """Lo que un insumo en porcentaje aporta a la bolsa desde un presupuesto vigente."""

    presupuesto: Presupuesto
    insumo: Insumo
    importe: Decimal


@dataclass(frozen=True)
class Bolsa:
    obra: object
    herramientas: list[Herramienta]
    comprometido_por_fuente: dict[str, Decimal] = field(default_factory=dict)

    @property
    def total(self) -> Decimal:
        return total_de(self.herramientas)

    @property
    def comprometido(self) -> Decimal:
        return sum(self.comprometido_por_fuente.values(), CERO)

    @property
    def disponible(self) -> Decimal:
        return _al_centavo(self.total - self.comprometido)

    @property
    def rebasada(self) -> bool:
        return self.disponible < 0

    @property
    def redondeo(self) -> str | None:
        """`REDONDEO` si los importes de sus herramientas, cada uno al centavo, no suman el total,
        que se redondea una sola vez (#168); None si lo suman. Son los renglones que pinta la
        pantalla de la bolsa en «De dónde sale el total», uno por insumo de cada presupuesto: se
        juzga lo que se ve, no los presupuestos (eso es del reporte de la bolsa). Las cifras no
        cambian: se explican."""
        return REDONDEO if no_suman((h.importe for h in self.herramientas), self.total) else None


def de(obra) -> Bolsa:
    """La bolsa de la obra según sus presupuestos vigentes."""
    herramientas = []
    for presupuesto in vigente.lista_de_presupuestos(obra).en_orden:
        herramientas += [
            Herramienta(presupuesto, i.insumo, i.importe)
            for i in vigente.explosion_del_presupuesto(presupuesto)
            if i.insumo.es_porcentaje
        ]
    comprometido = {nombre: fuente(obra) for nombre, fuente in COMPROMETIDO.items()}
    return Bolsa(obra, herramientas, comprometido)


def total_de(explotados: Iterable) -> Decimal:
    """El total de la bolsa de la obra de `explotados`, la explosión de sus presupuestos vigentes
    (`vigente.explosion_del_presupuesto` de cada uno) que quien pregunta ya leyó, sin leer lo
    comprometido ni explotar otra vez: lo que va en `(%)mo`, sumado y al centavo una sola vez.
    `Bolsa.total` es este, de sus herramientas."""
    return _al_centavo(sum((i.importe for i in explotados if i.insumo.es_porcentaje), CERO))


def no_suman(mostrados: Iterable[Decimal], total: Decimal) -> bool:
    """Si `mostrados`, cada uno al centavo con la mitad hacia arriba (como los pinta una pantalla),
    no suman `total`, ya al centavo: por menos o por más. Cada pantalla le da los montos que ella
    pinta junto al total (#168)."""
    return sum((_al_centavo(m) for m in mostrados), CERO) != total


def _al_centavo(importe: Decimal) -> Decimal:
    """A centavos, con la mitad hacia arriba; lo que redondea a cero, sin signo (se le suma
    cero: «-0.00» pasa a «0.00»)."""
    return importe.quantize(CENTAVO, rounding=ROUND_HALF_UP) + CERO


class BolsaRechazada(Exception):
    """Lo que se intentó no se puede hacer; el mensaje es para quien lo intentó."""


@transaction.atomic
def pedir(
    quien,
    obra,
    descripcion: str,
    unidad: str,
    cantidad: Decimal,
    *,
    nota: str = "",
    bolsa: str = BolsaDelArticulo.OBRA,
) -> ArticuloDeLaBolsa:
    """El residente pide un artículo a `bolsa`, la de la obra o la de indirectos, con un folio
    «B-n» consecutivo por obra que comparten las dos. No ve ni se compara con el monto: rebasar
    la bolsa se sabe al pedirlo al proveedor."""
    descripcion, unidad = (descripcion or "").strip(), (unidad or "").strip()
    if bolsa not in BolsaDelArticulo.values:
        raise BolsaRechazada("Elige la bolsa: la de la obra o la de indirectos.")
    if not descripcion:
        raise BolsaRechazada("Escribe qué necesitas.")
    if not unidad:
        raise BolsaRechazada("Escribe la unidad.")
    if cantidad is None or cantidad <= 0:
        raise BolsaRechazada("La cantidad debe ser mayor que cero.")
    Obra.objects.select_for_update(of=("self",)).filter(pk=obra.pk).first()
    ultimo = ArticuloDeLaBolsa.objects.filter(obra=obra).aggregate(n=Max("numero"))["n"]
    return ArticuloDeLaBolsa.objects.create(
        obra=obra,
        numero=(ultimo or 0) + 1,
        pedido_por=quien,
        descripcion=descripcion,
        unidad=unidad,
        cantidad=cantidad,
        nota=(nota or "").strip(),
        bolsa=bolsa,
    )


def por_pedir(obra) -> QuerySet[ArticuloDeLaBolsa]:
    """Los artículos de las dos bolsas que compras tiene por cotizar y pedir, en orden de folio."""
    return ArticuloDeLaBolsa.objects.filter(obra=obra, estado=EstadoDeRenglon.POR_PEDIR)


def articulos(obra, *, bolsa: str = BolsaDelArticulo.OBRA) -> QuerySet[ArticuloDeLaBolsa]:
    """Todos los artículos de `bolsa` (por omisión, la de la obra, sin los de indirectos), en
    cualquier estado, en orden de folio."""
    return (
        ArticuloDeLaBolsa.objects.filter(obra=obra, bolsa=bolsa)
        .select_related("pedido_por")
        .order_by("numero")
    )


def avisar_si_rebasa(quien, obra, *, por: str) -> bool:
    """Si lo comprometido ya rebasa la bolsa, avisa a compras y dirección (quienes pueden emitir
    o autorizar pedidos en la obra), sin bloquear nada; `quien` lo comprometió y no recibe el
    aviso. `por` dice qué la rebasó («el pedido P-7»). Para llamarse después de comprometer más
    (#39). El aviso no lleva montos, y liga a la bolsa solo a quien la abre (#277)."""
    if not de(obra).rebasada:
        return False
    avisos.avisar(
        obra,
        f"La bolsa de la obra quedó rebasada con {por}.",
        a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
        de=quien,
        enlace=reverse("compras:bolsa", args=[obra.pk]),
        abre=BOLSA.abre,
    )
    return True


@transaction.atomic
def cancelar(quien, articulo: ArticuloDeLaBolsa, motivo: str) -> None:
    """Quien lo pidió lo cancela, con motivo, mientras no esté pedido."""
    if quien != articulo.pedido_por:
        raise BolsaRechazada("Solo quien pidió el artículo lo cancela.")
    _resolver(quien, articulo, EstadoDeRenglon.CANCELADO, motivo)


@transaction.atomic
def rechazar(quien, articulo: ArticuloDeLaBolsa, motivo: str) -> None:
    """Compras lo rechaza, con motivo, mientras no esté pedido; quien lo pidió recibe un aviso.
    Quién puede rechazar lo decide la vista (`Accion.RECHAZAR_REQUISICIONES`)."""
    _resolver(quien, articulo, EstadoDeRenglon.RECHAZADO, motivo)
    avisos.avisar(
        articulo.obra,
        f"Compras rechazó {articulo} de la {articulo.marca}: {articulo.motivo}",
        a=[articulo.pedido_por],
        de=quien,
        enlace=reverse("compras:bolsa", args=[articulo.obra_id]),
        abre=BOLSA.abre,
    )


def _resolver(quien, articulo: ArticuloDeLaBolsa, estado, motivo: str) -> None:
    motivo = (motivo or "").strip()
    if not motivo:
        raise BolsaRechazada("Escribe el motivo.")
    _bloquear(articulo)
    if articulo.estado != EstadoDeRenglon.POR_PEDIR:
        raise BolsaRechazada(f"{articulo} ya está {articulo.get_estado_display().lower()}.")
    if articulo.cantidad_pedida > 0:
        raise BolsaRechazada(f"{articulo} ya está pedido en parte.")
    articulo.estado = estado
    articulo.motivo = motivo
    articulo.resuelto_por = quien
    articulo.resuelto_en = timezone.now()
    articulo.save(update_fields=["estado", "motivo", "resuelto_por", "resuelto_en"])


def _bloquear(articulo: ArticuloDeLaBolsa) -> None:
    """Toma el candado del artículo y relee su estado (dentro de una transacción). Solo su fila:
    sin `of`, el `ordering` del artículo arrastraría la obra (ADR 0010)."""
    ArticuloDeLaBolsa.objects.select_for_update(of=("self",)).filter(pk=articulo.pk).first()
    articulo.refresh_from_db()
