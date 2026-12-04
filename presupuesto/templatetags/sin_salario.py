"""Los avisos de la mano de obra sin salario base (spec #566), para las plantillas que los
pintan: la explosión de insumos (`_sin_salarios_de_la_explosion.html`), Pagado contra ganado
(`nomina/comparacion.html`), la revisión antes de publicar (`revisar.html`) y, cuando el importe
de Opus de un destajo va a salario real, el detalle del contrato y la pantalla de su renglón
(`subcontratos/_opus_a_salario_real.html`, spec #824). Los textos viven en
`presupuesto.notas`, de donde también los lee el Excel de la explosión; aquí solo se ofrecen,
para que ninguna plantilla los escriba a mano.

    {% sin_salario_de_la_version falta version %}   el aviso de la explosión de un renglón
    {% sin_salario_de_la_obra faltan %}             el de la explosión de la obra
    {% sin_salario_de_cada_presupuesto faltan %}    la causa de cada presupuesto, sin su versión
    {{ cuales|categorias_sin_salario }}             «Albañil» (MO-ALB) y «Peón» (MO-PEON)
"""

from django import template

from presupuesto import notas

register = template.Library()


@register.simple_tag
def sin_salario_de_la_version(falta, version) -> str:
    return notas.de_la_version(falta, version.numero)


@register.simple_tag
def sin_salario_de_la_obra(faltan) -> str:
    return notas.de_la_obra(faltan)


@register.simple_tag
def sin_salario_de_cada_presupuesto(faltan) -> str:
    return notas.de_cada_presupuesto(faltan)


@register.filter
def categorias_sin_salario(cuales) -> str:
    return notas.categorias(cuales)
