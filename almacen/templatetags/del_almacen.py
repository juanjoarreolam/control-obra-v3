"""Filtros de las pantallas del almacén: `{% load del_almacen %}{{ x|cifra }}`, y `{{ x|exacta }}`
para un factor (sin redondear)."""

from django import template

from almacen import cifras

register = template.Library()
register.filter("cifra", cifras.cifra)
register.filter("exacta", cifras.exacta)
