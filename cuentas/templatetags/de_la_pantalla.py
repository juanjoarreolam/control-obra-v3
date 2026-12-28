"""Filtros y etiquetas de presentación que comparten las pantallas de todas las apps."""

from datetime import timedelta

from django import template
from django.utils import timezone

from cuentas.enviados import PRIMER_DIA, ULTIMO_DIA
from cuentas.pesos import pesos, precio

register = template.Library()

# `{{ x|pesos }}`: un monto a centavos, con el signo menos antes del peso; sin monto, vacío o la
# raya que se pida (`{{ x|pesos:"—" }}`).
register.filter("pesos", pesos)

# `{{ x|precio }}`: un precio unitario, con dos decimales o hasta cuatro si los tiene, como en el
# PDF del pedido.
register.filter("precio", precio)


# `min="{% primer_dia %}" max="{% ultimo_dia %}"`: el rango de toda fecha (`cuentas.enviados`) en la
# entrada que una plantilla escribe a mano; la de un formulario lo trae de `cuentas.campos`.
@register.simple_tag
def primer_dia() -> str:
    return PRIMER_DIA.isoformat()


@register.simple_tag
def ultimo_dia() -> str:
    return ULTIMO_DIA.isoformat()


@register.filter
def de_pasos(paso: str) -> dict:
    """«2 de 4» → {"actual": 2, "total": 4}, para la regla de pasos de una captura."""
    actual, _, total = str(paso).partition(" de ")
    return {"actual": int(actual), "total": int(total)}


@register.filter
def es_reciente(cuando) -> bool:
    """¿Se firmó hace un momento? Esa firma se pinta con el trazo de tinta que se completa."""
    if not cuando:
        return False
    return timezone.now() - cuando < timedelta(minutes=2)
