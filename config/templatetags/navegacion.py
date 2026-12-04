"""`{% navegacion %}`: arma la navegación de `base.html` al pintarla, con la obra de la vista.

`config` no es una app instalada: la biblioteca se da de alta en `TEMPLATES` (`libraries`)."""

from django import template

from config.navegacion import contexto as contexto_de_la_navegacion

register = template.Library()


@register.simple_tag(takes_context=True)
def navegacion(context) -> str:
    """Deja `nav_obra`, `nav_grupos` y los demás en el nivel de arriba del contexto, para que el
    menú, la navegación inferior y los bloques de la pantalla los lean donde sea."""
    request = context.get("request")
    if request is not None:
        context.dicts[0].update(contexto_de_la_navegacion(request, context.get("obra")))
    return ""
