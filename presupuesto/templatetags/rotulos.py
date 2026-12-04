"""Los rótulos fijos de las pantallas, de un solo lugar: `{% rotulo "sin_etapa" %}`.

Cada rótulo vive en su módulo (`presupuesto.agrupar`, `presupuesto.ficha_del_lote`,
`presupuesto.partidas`, `presupuesto.tipo_de_presupuesto`); aquí solo se ofrecen a las
plantillas, para que ninguna los escriba a mano.

`{% de_toda_la_obra obra %}` va bajo el título de las pantallas de toda la obra: el rótulo «De
toda la obra: vivienda y urbanización» si la obra trae los dos tipos, nada si trae uno."""

from django import template
from django.utils.html import format_html

from presupuesto import agrupar, ficha_del_lote, partidas, tipo_de_presupuesto, vigente

register = template.Library()

ROTULOS = {
    "sin_etapa": ficha_del_lote.SIN_ETAPA,
    "sin_manzana": ficha_del_lote.SIN_MANZANA,
    "todo_el_edificio": agrupar.TODO_EL_EDIFICIO,
    "sin_area": agrupar.SIN_AREA,
    "sin_partida_de_control": partidas.SIN_PARTIDA_DE_CONTROL,
    "fuera_de_los_lotes": partidas.FUERA_DE_LOS_LOTES,
    "sin_presupuestos_con_lotes": ficha_del_lote.SIN_PRESUPUESTOS_CON_LOTES,
    "comparten": tipo_de_presupuesto.COMPARTEN,
}


@register.simple_tag
def rotulo(clave: str) -> str:
    return ROTULOS[clave]


@register.simple_tag
def de_toda_la_obra(obra) -> str:
    """El rótulo `<p data-de-toda-la-obra>` si la obra trae vivienda y urbanización entre sus
    presupuestos vigentes; con un solo tipo, nada: la pantalla se ve como antes. La regla es de
    `vigente.de_toda_la_obra`, que hace una consulta: va solo en las pantallas que lo llevan."""
    rotulo = vigente.de_toda_la_obra(obra)
    if rotulo is None:
        return ""
    return format_html('<p class="titulo__alcance" data-de-toda-la-obra>{}</p>', rotulo)
