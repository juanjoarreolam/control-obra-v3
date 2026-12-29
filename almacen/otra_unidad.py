"""«Otra unidad…» en cada captura con el selector de unidad (`almacen/_selector_de_unidad.html`,
las del almacén y las de compras): sin JavaScript, un enlace a la página de unidades del insumo
que regresa a la captura (`?siguiente=`), solo para quien da de alta unidades en alguna obra del
almacén de la del insumo (la regla única, `almacen.acceso.da_de_alta_unidades`). Con JavaScript,
el enlace abre la ventana. Es el único lugar que lo arma.

La página de unidades es de `compras`, más arriba en las capas: el almacén no nombra sus rutas.
`compras` registra al arrancar cómo se llega a ella.

    registrar_pagina_de_unidades(pagina) -> la anterior   # pagina(insumo) -> su URL
    enlaces(request, insumos) -> {pk del insumo: URL}     # vacía: no da de alta unidades
"""

from collections.abc import Callable

from django.utils.http import urlencode

from almacen.acceso import da_de_alta_unidades

PaginaDeUnidades = Callable[[object], str]

_pagina: PaginaDeUnidades | None = None


def registrar_pagina_de_unidades(pagina: PaginaDeUnidades | None) -> PaginaDeUnidades | None:
    """La llama `compras` al arrancar (y una prueba, para poner otra y restaurar la anterior, que
    devuelve)."""
    global _pagina
    anterior, _pagina = _pagina, pagina
    return anterior


def enlaces(request, insumos) -> dict[int, str]:
    """{pk del insumo: «Otra unidad…» sin JavaScript}: la página de unidades del insumo, de vuelta
    a esta captura (la URL completa de `request`). Vacía para quien no da de alta unidades del
    insumo, o si nadie registró la página."""
    if _pagina is None:
        return {insumo.pk: "" for insumo in insumos}
    regreso = urlencode({"siguiente": request.get_full_path()})
    obras = {insumo.obra_id for insumo in insumos}
    da_de_alta = {obra: da_de_alta_unidades(request.user, obra) for obra in obras}
    return {
        insumo.pk: f"{_pagina(insumo)}?{regreso}" if da_de_alta[insumo.obra_id] else ""
        for insumo in insumos
    }
