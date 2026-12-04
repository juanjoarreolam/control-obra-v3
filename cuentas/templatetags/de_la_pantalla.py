"""Filtros de presentación que comparten las pantallas de todas las apps."""

from datetime import timedelta

from django import template
from django.utils import timezone

from cuentas.pesos import pesos

register = template.Library()

# `{{ x|pesos }}`: un monto a centavos, con el signo menos antes del peso; sin monto, vacío o la
# raya que se pida (`{{ x|pesos:"—" }}`).
register.filter("pesos", pesos)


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
