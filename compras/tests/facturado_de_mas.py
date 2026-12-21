"""Los datos de los casos de lo facturado de más (`compras.facturado_de_mas`): los de lo por pagar
(`compras.tests.lo_por_pagar`), con pedidos de cualquier total. Umbral de $50,000.00 salvo que se
diga.
"""

from decimal import Decimal as D

import archivos
from compras import facturado_de_mas, pedidos, por_pagar, recepciones, requisiciones
from compras.models import Comprobante, EstadoDePedido, Pedido
from compras.tests.lo_por_pagar import _FOTO, Arboleda


class Caso(Arboleda):
    """`Arboleda` con pedidos de cualquier total: `bultos` de cemento a `precio`."""

    def de(self, bultos: str, precio: str, *, quien=None) -> Pedido:
        """El pedido de `bultos` a `precio`, emitido (dirección lo autoriza si rebasa el umbral)."""
        quien = quien or self.g.compras
        cemento = self.g.insumo("MAT-CEM")
        requisicion = requisiciones.crear(self.g.residente, self.obra)
        requisiciones.agregar(requisicion, [self.g.muros(1)], cemento, D(bultos), motivo="Prueba")
        requisiciones.enviar(self.g.residente, requisicion)
        pedido = pedidos.crear(
            quien,
            self.obra,
            self.cima,
            self.robledo,
            [pedidos.Renglon(requisicion.renglones.get(), D(bultos), D(precio))],
            motivo_de_autorizacion="Colado del lunes",
        )
        if pedido.estado == EstadoDePedido.POR_AUTORIZAR:
            pedidos.autorizar(self.g.direccion, pedido)
        return Pedido.objects.get(pk=pedido.pk)

    def de_11600(self, **opciones) -> Pedido:
        return self.de("50", "200", **opciones)

    def sin_ligar(self, folio: int, con_iva: str, **opciones) -> Comprobante:
        """La factura subida, por ligar."""
        return self.factura(None, folio, con_iva, **opciones)

    def recibir(self, pedido: Pedido, bultos: str):
        (renglon,) = pedido.renglones.all()
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(_FOTO))
        self.archivos.subir(subida.url, _FOTO, subida.cabeceras)
        return recepciones.recibir(
            self.almacenista, pedido, {renglon: D(bultos)}, ficha_de_la_foto=subida.ficha
        )


def umbral(a, monto: str) -> None:
    a.obra.umbral_de_autorizacion = D(monto)
    a.obra.save()


def espera(pedido) -> tuple[D, D]:
    """Lo que se puede pagar ya y lo que espera autorización."""
    lectura = por_pagar.de(pedido)
    return lectura.pagable, lectura.en_espera


def huella(pedido) -> str:
    """La huella de lo que de `pedido` espera hoy: la que lleva su formulario."""
    return facturado_de_mas.huella(facturado_de_mas.por_autorizar(pedido))


def autorizar(quien, pedido) -> None:
    facturado_de_mas.autorizar(quien, pedido, huella(pedido))


def dic(dia: int) -> str:
    return f"2026-12-{dia:02d}T12:00:00"
