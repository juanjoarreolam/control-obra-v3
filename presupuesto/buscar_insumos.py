"""La búsqueda de insumo de toda captura: la salida, el ajuste, el conteo, Existencias y la
requisición.

    que_casan(insumos, buscado) -> QuerySet[Insumo]

Casa el insumo que trae todas las palabras de `buscado`, en cualquier orden y sin distinguir
mayúsculas ni acentos, cada una en su descripción o en su clave: «varilla 3/8» y «3/8 varílla»
encuentran «Varilla corrugada de 3/8"». Con nada escrito, todos.

La base compara lo mismo que se le pide: las dos partes pasan por `_SIN_ACENTOS`, y no hace falta
una extensión de Postgres. Quién se ofrece (lo que hay, lo que se compra, lo que se requisita), en
qué orden y cuántos lo decide cada pantalla.
"""

from django.db.models import CharField, F, Func, Q, QuerySet, Value
from django.db.models.functions import Lower

from presupuesto.models import Insumo

_CON_ACENTO = "áàäâãéèëêíìïîóòöôõúùüûñç"
_SIN_ACENTO = "aaaaaeeeeiiiiooooouuuunc"
_SIN_ACENTOS = str.maketrans(_CON_ACENTO + _CON_ACENTO.upper(), _SIN_ACENTO * 2)


def que_casan(insumos: QuerySet[Insumo], buscado: str) -> QuerySet[Insumo]:
    """Los de `insumos` que traen cada palabra de `buscado` en su descripción o en su clave."""
    insumos = insumos.alias(_descripcion=_llano("descripcion"), _clave=_llano("clave"))
    for palabra in buscado.translate(_SIN_ACENTOS).lower().split():
        insumos = insumos.filter(Q(_descripcion__contains=palabra) | Q(_clave__contains=palabra))
    return insumos


def _llano(campo: str) -> Lower:
    """El campo sin acentos y en minúsculas, como la palabra que se busca. Los acentos, primero:
    las mayúsculas acentuadas no dependen del idioma de la base."""
    return Lower(
        Func(
            F(campo),
            Value(_CON_ACENTO + _CON_ACENTO.upper()),
            Value(_SIN_ACENTO * 2),
            function="TRANSLATE",
            output_field=CharField(),
        )
    )
