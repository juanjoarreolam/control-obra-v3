"""Filtros de las pantallas del almacén: `{% load del_almacen %}{{ x|cifra }}`, `{{ x|exacta }}`
para un factor (sin redondear) y `{{ x|con_sus_decimales }}` para una cantidad que se vuelve a
escribir tal cual (con todos sus decimales y la coma de miles). `{{ conteo.obra_id|desde:obra }}`
va tras la liga a algo del almacén que se abrió en otra obra: `?obra=`, para que su pantalla siga en
la de esta (`almacen.acceso.desde`)."""

from django import template

from almacen import acceso, cifras

register = template.Library()
register.filter("cifra", cifras.cifra)
register.filter("exacta", cifras.exacta)
register.filter("desde", acceso.desde)
register.filter("con_sus_decimales", cifras.con_sus_decimales)
