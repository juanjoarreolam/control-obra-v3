"""Filtros de las plantillas que pintan el avance, también las de otras apps (cobro, subcontratos,
reportes): `{% load del_avance %}`."""

from django import template

from avance.porciento import porciento

register = template.Library()

# `{{ captura.paso|porciento }}`: «40 %», con cualquier entero (`avance.porciento`).
register.filter("porciento", porciento)
