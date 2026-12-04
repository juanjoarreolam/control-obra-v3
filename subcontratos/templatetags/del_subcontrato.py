"""Filtros de las pantallas de los contratos con contratistas: `{% load del_subcontrato %}` y
`{{ x|pesos }}`, el formateador de pesos de todas las apps (`cuentas.pesos`)."""

from django import template

from cuentas.pesos import pesos

register = template.Library()
register.filter("pesos", pesos)
