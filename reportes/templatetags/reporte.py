"""Cómo se escriben los montos, la desviación y los porcentajes en el reporte de costo: a
centavos, con el signo menos tipográfico, y una raya lo que no tiene valor (el ganado de la
bolsa). Se escriben como en las notas (`reportes.notas`)."""

from django import template

from reportes import notas

register = template.Library()

register.filter("pesos", notas.pesos)
register.filter("desviacion", notas.desviacion)
register.filter("por_ciento", notas.por_ciento)
