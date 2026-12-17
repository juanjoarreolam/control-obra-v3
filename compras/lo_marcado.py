"""Lo marcado en «Ligar facturas al pedido» (ticket #136): cómo dejarían el pedido las candidatas
marcadas, todas juntas, para la suma de lo marcado y el texto del botón de ligar.

    de(pedido, marcadas, *, recibido, tuvo_recepciones) -> LoMarcado | None   # None sin marcadas

La cifra sale de cómo quedaría el pedido con las marcadas ligadas (`cuadre.como_quedaria`), así
que cuenta los egresos que empezarían a restar con el conjunto, también el que acredita a dos
marcadas y con una sola no resta. Suma el importe con IVA de cada factura, no su total (que ya
descuenta lo retenido), como lo facturado del cuadre. Las marcadas en otra moneda se ligan con las
de pesos pero no entran a la suma: el botón dice cuántas son.

Hasta un peso hacia los dos lados (`cuadre.UN_PESO`, con los bordes) la falta por facturar y lo
recibido son «igual». El botón dice «igual» o «rebasa(n) por $X» solo por la falta por facturar,
nunca por lo recibido. Contra lo recibido, la regla del encabezado (`contra_lo_recibido`): «sin
recepciones» si el pedido no tuvo ninguna, aunque lo recibido neto dé $0.00 en los dos casos.
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from compras import cuadre
from compras.models import Comprobante, Pedido
from cuentas.pesos import pesos


@dataclass(frozen=True)
class LoMarcado:
    """Cómo quedaría el pedido con las marcadas ligadas."""

    cuantas: int  # todas las marcadas, también las de otra moneda
    en_otra_moneda: tuple[tuple[str, int], ...]  # (moneda, cuántas), en el orden de las marcadas
    falta_por_facturar: Decimal  # con las marcadas; negativa si rebasa
    contra_lo_recibido: Decimal | None  # lo recibido menos lo facturado; None sin recepciones
    egresos: tuple[cuadre.EgresoQueCambia, ...]  # los que empezarían a restar

    @property
    def falta_igual(self) -> bool:
        return abs(self.falta_por_facturar) <= cuadre.UN_PESO

    @property
    def renglon_de_la_falta(self) -> str:
        if self.falta_igual:
            return "falta por facturar: igual"
        return f"falta por facturar {pesos(self.falta_por_facturar)}"

    @property
    def renglon_de_los_egresos(self) -> str:
        """«con el egreso NC-9 de -$1,160.00» (con el signo menos), o los varios que empezarían a
        restar."""
        nombrados = [f"{e.egreso.folio_mostrado} de {pesos(e.importe)}" for e in self.egresos]
        if len(nombrados) == 1:
            return f"con el egreso {nombrados[0]}"
        return f"con los egresos {_en_lista(nombrados)}"

    @property
    def renglon_de_lo_recibido(self) -> str:
        return contra_lo_recibido(self.contra_lo_recibido)

    @property
    def boton(self) -> str:
        """«Ligar 2 facturas (rebasan por $2,320.00; 1 en USD, que no se suma)»."""
        varias = self.cuantas != 1
        texto = f"Ligar {self.cuantas} {'facturas' if varias else 'factura'}"
        partes = []
        if self.falta_igual:
            partes.append("igual")
        elif self.falta_por_facturar < 0:
            rebasa = "rebasan" if varias else "rebasa"
            partes.append(f"{rebasa} por {pesos(-self.falta_por_facturar)}")
        if self.en_otra_moneda:
            otras = _en_lista([f"{n} en {moneda}" for moneda, n in self.en_otra_moneda])
            una = sum(n for _, n in self.en_otra_moneda) == 1
            partes.append(f"{otras}, que {'no se suma' if una else 'no se suman'}")
        return f"{texto} ({'; '.join(partes)})" if partes else texto


def contra_lo_recibido(diferencia: Decimal | None) -> str:
    """Lo recibido menos lo facturado, en el texto del encabezado: «sin recepciones» (None),
    «contra lo recibido: igual» hasta un peso hacia los dos lados, «contra lo recibido: falta $X»
    por encima y, por debajo, el texto del cuadre («Facturado mayor que lo recibido por $X»)."""
    if diferencia is None:
        return "sin recepciones"
    if abs(diferencia) <= cuadre.UN_PESO:
        return "contra lo recibido: igual"
    if diferencia > 0:
        return f"contra lo recibido: falta {pesos(diferencia)}"
    return f"{cuadre.TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO.label} por {pesos(-diferencia)}"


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
        contra_lo_recibido=recibido - quedaria.facturado if tuvo_recepciones else None,
        egresos=tuple(quedaria.empiezan_a_restar),
    )


def _en_lista(nombres: list[str]) -> str:
    """«A», «A y B», «A, B y C»."""
    return " y ".join(filter(None, [", ".join(nombres[:-1]), *nombres[-1:]]))
