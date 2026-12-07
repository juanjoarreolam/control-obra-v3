"""Filtros de las pantallas del almacén: `{% load del_almacen %}{{ x|cifra }}`, `{{ x|exacta }}`
para un factor (sin redondear) y `{{ x|con_sus_decimales }}` para una cantidad que se vuelve a
escribir tal cual (con todos sus decimales y la coma de miles)."""

from django import template

from almacen import cifras

register = template.Library()
register.filter("cifra", cifras.cifra)
register.filter("exacta", cifras.exacta)
register.filter("con_sus_decimales", cifras.con_sus_decimales)
