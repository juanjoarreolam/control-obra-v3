"""Los textos de la mano de obra con más de un salario base para la misma clave (spec #725), para
la revisión antes de publicar (`revisar.html`). Viven en `presupuesto.notas`, de donde también los
lee el importador; aquí solo se ofrecen, para que la plantilla no los escriba a mano.

    {% varios_salarios_encabezado %}         el encabezado de la sección
    {% varios_salarios_aviso cuantas %}      «Este archivo trae 1 categoría de mano de obra…»
    {% varios_salarios_no_impide %}          su párrafo
    {{ categoria|nombre_de_categoria }}      «Peón» (MO-PEON), como la nombra el de sin salario
    {{ categoria|salarios_base }}            «$218.45 y $240.00»

`categoria`: una de `revision.varios_salarios_base` (`presupuesto.opus.archivo.VariosSalariosBase`).
    {{ cifra|pesos_de_opus }}                «$218.45», «$218.455»
"""

from django import template

from presupuesto import notas

register = template.Library()


@register.simple_tag
def varios_salarios_encabezado() -> str:
    return notas.VARIOS_SALARIOS_BASE


@register.simple_tag
def varios_salarios_aviso(cuantas) -> str:
    return notas.varios_salarios_base(cuantas)


@register.simple_tag
def varios_salarios_no_impide() -> str:
    return notas.VARIOS_SALARIOS_NO_IMPIDE


@register.filter
def nombre_de_categoria(categoria) -> str:
    return notas.categorias([categoria])


@register.filter
def salarios_base(categoria) -> str:
    return notas.salarios_base(categoria)


@register.filter
def pesos_de_opus(cifra) -> str:
    return notas.pesos(cifra)
