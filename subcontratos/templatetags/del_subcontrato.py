"""Filtros de las pantallas de los contratos con contratistas: `{% load del_subcontrato %}`,
`{{ x|pesos }}`, el formateador de pesos de todas las apps (`cuentas.pesos`), y `{{ x|restado }}`,
el monto con el signo cambiado, para escribir con `pesos` lo que la carátula resta: con el menos
antes del peso y, en cero, «$0.00» (DESIGN.md, la regla del monto negativo).

`{% nota_de_lo_devuelto_de_mas %}` es la nota de un saldo devuelto de más
(`caratula.SE_LE_DEVOLVIO_DE_MAS`): aquí solo se ofrece, para que ninguna plantilla la escriba a
mano. Una plantilla de otra app carga solo esa etiqueta:
`{% load nota_de_lo_devuelto_de_mas from del_subcontrato %}`."""

from django import template

from cuentas.pesos import pesos
from subcontratos import caratula

register = template.Library()
register.filter("pesos", pesos)


@register.filter
def restado(monto):
    return -monto


@register.simple_tag
def nota_de_lo_devuelto_de_mas() -> str:
    return caratula.SE_LE_DEVOLVIO_DE_MAS
