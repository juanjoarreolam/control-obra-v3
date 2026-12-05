from decimal import ROUND_HALF_UP, Decimal

from django import template

from almacen import cifras
from compras import cuadre

register = template.Library()
register.filter("cifra", cifras.cifra)  # el mismo de las pantallas del almacén


@register.filter
def campo_de(formulario, celda):
    """El campo de una celda en el paso de cantidades de «Agregar por insumo»
    (`FormularioDeCeldas.campo`): `{% with campo=formulario|campo_de:celda %}`."""
    return formulario.campo(celda)


@register.filter
def motivo_de(formulario, insumo):
    """El campo del motivo de un insumo en ese mismo paso (`FormularioDeCeldas.motivo`)."""
    return formulario.motivo(insumo)


@register.filter
def unidad_de(formulario, insumo):
    """La unidad en que se captura un insumo en el mismo paso (`FormularioDeCeldas.unidad_de`):
    `{% with u=formulario|unidad_de:d.insumo %}`."""
    return formulario.unidad_de(insumo)


@register.filter
def en_su_unidad(en_opus, unidad_del_insumo):
    """Una cantidad del insumo en unidad de Opus en cada unidad de su selector
    (`UnidadDelInsumo.en_cada_una`): `{% with f=celda.ya|en_su_unidad:u %}`."""
    return unidad_del_insumo.en_cada_una(en_opus)


@register.filter
def falta_en_su_unidad(de, unidad_del_insumo):
    """Lo que falta en lo que suma celdas (el lote, la partida, el agrupador, el insumo) en cada
    unidad de su selector (`UnidadDelInsumo.falta`): `{% with f=l|falta_en_su_unidad:u %}`."""
    return unidad_del_insumo.falta(de)


@register.filter
def sugerencia_en_su_unidad(celda, unidad_del_insumo):
    """La sugerencia de la celda en cada unidad de su selector (`UnidadDelInsumo.sugerencia`)."""
    return unidad_del_insumo.sugerencia(celda)


@register.filter
def del_insumo(por_insumo, insumo):
    """Lo de un insumo en un diccionario por su pk, o None:
    `{% with o=de_la_obra|del_insumo:d.insumo %}`."""
    return por_insumo.get(insumo.pk)


@register.filter
def rebasa_por(exceso) -> str:
    """Cuánto rebasa un renglón el saldo por requisitar, para leerse: desde 0.0001, con `cifra`;
    menos, con todos sus decimales (`exacta`), como el aviso de agregar: «0.00004», nunca «0»."""
    if exceso is None or exceso == "":
        return ""
    if Decimal(exceso) < Decimal("0.0001"):
        return cifras.exacta(exceso)
    return cifras.cifra(exceso)


@register.filter
def negativo(valor) -> Decimal:
    return -Decimal(valor)


@register.filter
def en_pesos(moneda: str) -> bool:
    """¿Es en pesos (`cuadre.PESOS`) un monto de un CFDI en `moneda`?"""
    return moneda == cuadre.PESOS


@register.filter
def porcentaje(fraccion) -> str:
    """Cuánto más caro (o más barato) que la referencia, con su signo, a un decimal y sin el «.0»:
    0.05 → «+5 %», 0.025 → «+2.5 %», -0.045 → «-4.5 %». Lo que no llega a la décima va con su
    primera cifra, nunca «+0 %»: 0.00005 → «+0.005 %» (como `rebasa_por`). Es el de la señal de la
    autorización del pedido y el de las cotizaciones contra Opus."""
    if fraccion is None or fraccion == "":
        return ""
    valor = Decimal(fraccion) * 100
    if valor and abs(valor) < Decimal("0.05"):
        valor = valor.quantize(Decimal(1).scaleb(valor.adjusted()), ROUND_HALF_UP)
    else:
        valor = valor.quantize(Decimal("0.1"), ROUND_HALF_UP)
        if valor == valor.to_integral_value():
            valor = valor.quantize(Decimal(1))
    return f"{valor:+f} %"
