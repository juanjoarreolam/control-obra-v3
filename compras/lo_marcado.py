"""Lo marcado en el pedido elegido de «Pedidos por facturar» (ticket #136; en la barra desde el
ticket #155 de la spec #150): cómo dejarían el pedido las candidatas marcadas, todas juntas, para
la suma de lo marcado y el texto del botón de ligar.

    de(pedido, marcadas, *, recibido, tuvo_recepciones) -> LoMarcado | None   # None sin marcadas
    con_los_egresos(egresos) -> str   # «con el egreso NC-9 de -$1,160.00», o los varios en lista
    si_se_ligan_tambien(egreso) -> str   # «NC-9 de -$1,160.00 empezaría a restar si se liga
                                         # también FM-0202»

La cifra sale de cómo quedaría el pedido con las marcadas ligadas (`cuadre.como_quedaria`), así
que cuenta los egresos que empezarían a restar con el conjunto, también el que acredita a dos
marcadas y con una sola no resta. Suma lo que cada factura consume del pedido
(`Comprobante.consume_del_pedido`: su importe con IVA o, si es más, su total más lo retenido, que
trae sus impuestos locales), como lo facturado del cuadre: la suma, la falta por facturar y los
egresos cuadran entre sí. Las marcadas en otra moneda se ligan con las de pesos pero no entran a la
suma: el botón dice cuántas son.

Hasta un peso hacia los dos lados, con los bordes, la falta por facturar y lo recibido son
«igual»: la regla del cuadre (`cuadre.como_queda`), la misma del mensaje después de ligar. El
botón dice «igual» o «rebasa(n) por $X» solo por la falta por
facturar, nunca por lo recibido. Contra lo recibido, lo mismo que el encabezado
(`cuadre.ContraLoRecibido`, que pinta `compras/_contra_lo_recibido.html`): «sin recepciones» si el
pedido no tuvo ninguna, aunque lo recibido neto dé $0.00 en los dos casos.

Los egresos que empezarían a restar se dicen con `con_los_egresos`. La barra de «Pedidos por
facturar» pinta además cuánto suman, así, las marcadas en pesos (`suma`) y, de lo que ya leyó
`cuadre.como_quedaria`, el egreso que acredita a una marcada y a otra sin marcar: empezaría a
restar si se liga también la otra (`LoMarcado.si_se_ligan_tambien`), y la ligada que una marcada
sustituye: deja de contar (`LoMarcado.dejan_de_contar`), y la suma ya no la cuenta. También la
ligada a otro pedido, que no estaba en esta suma y deja de contar en el suyo, y la que ya no contaba
y tiene pagos en otro, que se quedan en él.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from compras import cuadre
from compras.models import Comprobante, Pedido
from cuentas.listas import en_lista
from cuentas.pesos import pesos


@dataclass(frozen=True)
class LoMarcado:
    """Cómo quedaría el pedido con las marcadas ligadas."""

    cuantas: int  # todas las marcadas, también las de otra moneda
    en_otra_moneda: tuple[tuple[str, int], ...]  # (moneda, cuántas), en el orden de las marcadas
    falta_por_facturar: Decimal  # con las marcadas; negativa si rebasa
    # Lo recibido menos lo facturado con las marcadas; None sin recepciones.
    contra_lo_recibido: cuadre.ContraLoRecibido | None
    egresos: tuple[cuadre.EgresoQueCambia, ...]  # los que empezarían a restar
    # Lo que consumen del pedido las marcadas en pesos, sumado: lo de las de otra moneda no se suma.
    suma: Decimal = Decimal(0)
    # Los que acreditan a alguna marcada y no restarían porque también acreditan otras que podrían
    # ligarse al pedido (`cuadre.ComoQuedaria.incompletos`, con `le_faltan`).
    incompletos: tuple[cuadre.EgresoQueCambia, ...] = ()
    # Las ligadas, a este pedido o a otro, que dejarían de contar porque una marcada las sustituye,
    # y las que ya no contaban y tienen pagos en otro (`cuadre.ComoQuedaria.dejan_de_contar`); lo
    # que se dice de ellas, `facturas.dejan_de_contar`.
    dejan_de_contar: tuple[cuadre.FacturaQueDejaDeContar, ...] = ()

    @property
    def queda(self) -> cuadre.Queda:
        """Cómo queda la falta por facturar (`cuadre.como_queda`): la dicen la suma y el botón."""
        return cuadre.como_queda(self.falta_por_facturar)

    @property
    def renglon_de_la_falta(self) -> str:
        if self.queda == cuadre.Queda.IGUAL:
            return "falta por facturar: igual"
        return f"falta por facturar {pesos(self.falta_por_facturar)}"

    @property
    def renglon_de_los_egresos(self) -> str:
        return con_los_egresos(self.egresos)

    @property
    def si_se_ligan_tambien(self) -> list[str]:
        """De cada uno de `incompletos`, «NC-9 de -$1,160.00 empezaría a restar si se liga también
        FM-0202» (`si_se_ligan_tambien`, la del módulo)."""
        return [si_se_ligan_tambien(e) for e in self.incompletos]

    @property
    def boton(self) -> str:
        """«Ligar 2 facturas (rebasan por $2,320.00; 1 en USD, que no se suma)»."""
        varias = self.cuantas != 1
        texto = f"Ligar {self.cuantas} {'facturas' if varias else 'factura'}"
        partes = []
        if self.queda == cuadre.Queda.IGUAL:
            partes.append("igual")
        elif self.queda == cuadre.Queda.REBASA:
            rebasa = "rebasan" if varias else "rebasa"
            partes.append(f"{rebasa} por {pesos(-self.falta_por_facturar)}")
        if self.en_otra_moneda:
            otras = en_lista([f"{n} en {moneda}" for moneda, n in self.en_otra_moneda])
            una = sum(n for _, n in self.en_otra_moneda) == 1
            partes.append(f"{otras}, que {'no se suma' if una else 'no se suman'}")
        return f"{texto} ({'; '.join(partes)})" if partes else texto


def de(
    pedido: Pedido, marcadas: list[Comprobante], *, recibido: Decimal, tuvo_recepciones: bool
) -> LoMarcado | None:
    """Cómo quedaría `pedido` con `marcadas` ligadas (None si no hay ninguna), con lo
    `recibido` neto del cuadre y si el pedido tuvo recepciones. Las consultas de
    `cuadre.como_quedaria`, sean cuantas sean las marcadas."""
    if not marcadas:
        return None
    quedaria = cuadre.como_quedaria(pedido, mas=marcadas)
    otras = Counter(f.moneda for f in marcadas if f.moneda != cuadre.PESOS)
    return LoMarcado(
        cuantas=len(marcadas),
        en_otra_moneda=tuple(otras.items()),
        falta_por_facturar=quedaria.falta_por_facturar,
        contra_lo_recibido=cuadre.ContraLoRecibido(recibido - quedaria.facturado)
        if tuvo_recepciones
        else None,
        egresos=tuple(quedaria.empiezan_a_restar),
        suma=sum((f.consume_del_pedido for f in marcadas if f.moneda == cuadre.PESOS), Decimal(0)),
        incompletos=tuple(quedaria.incompletos),
        dejan_de_contar=tuple(quedaria.dejan_de_contar),
    )


def con_los_egresos(egresos: Sequence[cuadre.EgresoQueCambia]) -> str:
    """«con el egreso NC-9 de -$1,160.00» (con el signo menos), o «con los egresos NC-9 de
    -$1,160.00 y NC-10 de -$348.00»: los que empezarían a restar."""
    nombrados = [_nombrado(e) for e in egresos]
    if len(nombrados) == 1:
        return f"con el egreso {nombrados[0]}"
    return f"con los egresos {en_lista(nombrados)}"


def si_se_ligan_tambien(egreso: cuadre.EgresoQueCambia) -> str:
    """«NC-10 de -$348.00 empezaría a restar si se ligan también FM-0202 y FM-0203»: el egreso que
    acredita a una candidata y a otras que podrían ligarse al pedido (`le_faltan`)."""
    faltan = [f.folio_mostrado for f in egreso.le_faltan]
    se_ligan = "se liga" if len(faltan) == 1 else "se ligan"
    return f"{_nombrado(egreso)} empezaría a restar si {se_ligan} también {en_lista(faltan)}"


def _nombrado(egreso: cuadre.EgresoQueCambia) -> str:
    return f"{egreso.egreso.folio_mostrado} de {pesos(egreso.importe)}"
