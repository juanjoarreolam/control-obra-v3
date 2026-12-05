"""Filtros de las pantallas de los contratos con contratistas: `{% load del_subcontrato %}`,
`{{ x|pesos }}`, el formateador de pesos de todas las apps (`cuentas.pesos`), y `{{ x|restado }}`,
el monto con el signo cambiado, para escribir con `pesos` lo que la carátula resta: con el menos
antes del peso y, en cero, «$0.00» (DESIGN.md, la regla del monto negativo)."""

from django import template

from cuentas.pesos import pesos

register = template.Library()
register.filter("pesos", pesos)


@register.filter
def restado(monto):
    return -monto
