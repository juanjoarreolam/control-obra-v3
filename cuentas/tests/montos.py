"""Ayudante para las pruebas por pantalla de «quien no debe ver montos no los ve».

Uso (en las pruebas de cualquier app):

    from cuentas.tests.montos import muestra_monto

    assert muestra_monto(respuesta_de_quien_si_ve, monto)      # la prueba sí sabe encontrarlo
    assert not muestra_monto(respuesta_de_quien_no_ve, monto)

Usa montos llamativos y con centavos (p. ej. Decimal("987654.32")) que no puedan aparecer por
casualidad. `MENOS` es el signo menos con que se pinta un monto negativo, no el guion.
"""

import re
from decimal import Decimal

MENOS = "\N{MINUS SIGN}"
_ESPACIOS_DUROS = chr(0xA0) + chr(0x202F)  # el de no separación y el angosto
_MILES = rf"[\s,.{_ESPACIOS_DUROS}]?"  # opcional, entre grupos de tres dígitos
_DECIMAL = r"[.,]"  # obligatorio antes de los centavos
# Las URL (fotos firmadas, enlaces, `data-subida`…) traen claves al azar o pk que a veces
# contienen los dígitos de un monto corto (p. ej. «41» de 4.10); un monto no viaja en un enlace:
# no se revisan. Es URL el valor de href, src y action, y el de cualquier atributo que empiece
# con «/» o con «http».
_URLS = re.compile(
    r"""\b(?:(?:href|src|action)=("[^"]*"|'[^']*')|[\w-]+=(["'])(?:/|https?:)[^"']*\2)"""
)
# Las etiquetas con sus atributos: lo que no se ve (la CSP no deja <script> ni <style> en línea).
_ETIQUETAS = re.compile(r"""<(?:[^>"']|"[^"]*"|'[^']*')*>""")


def muestra_monto(respuesta_o_texto, monto) -> bool:
    """¿Aparece `monto` en el HTML, con cualquier separador de miles o decimal?

    Busca el monto con y sin centavos en cero («2,378.00» y «2,378»; «4.10» y «4.1»), con o sin
    separador de miles entre cada grupo de tres dígitos y con punto o coma antes de los
    centavos, así no depende del formato con que se pinte. Tras un punto y los centavos acepta
    los ceros de relleno de un decimal pintado en crudo («123456.7800»).

    Los centavos siempre llevan su separador decimal: los dígitos sueltos de un monto chico
    («41» de 4.10) en una pk o un folio no cuentan. Sin centavos («2,378») el monto solo se
    busca en el texto que se ve, fuera de las etiquetas, y no pegado a letras ni a guiones: los
    atributos traen pk sueltas (`id="insumo-201"`, `<option value="4020">`) y el token CSRF, y
    un folio lleva la suya tras un guion («CA-4020»).
    """
    html = _URLS.sub("", getattr(respuesta_o_texto, "text", respuesta_o_texto))
    valor = Decimal(str(monto))
    con_centavos = f"{valor:.2f}"
    if re.search(_patron(con_centavos), html):
        return True
    sin_centavos = f"{valor.normalize():f}"
    if "." in sin_centavos:  # «4.1»: lleva su separador decimal como «4.10»
        return bool(re.search(_patron(sin_centavos), html))
    # Una etiqueta deja «<>» y no un espacio: «12</td><td>000» no es 12,000.
    return bool(re.search(_patron(sin_centavos), _ETIQUETAS.sub("<>", html)))


def _patron(variante: str) -> str:
    """La expresión que encuentra «1234.5» como 1234.5, 1,234.5, 1 234,5…"""
    entero, _, centavos = variante.partition(".")
    primero = len(entero) % 3 or 3
    grupos = [entero[:primero]] + [entero[i : i + 3] for i in range(primero, len(entero), 3)]
    patron = _MILES.join(grupos)
    if centavos:
        # Un decimal crudo trae punto: tras una coma, «4,100» son miles y no 4.10 con relleno.
        return r"(?<!\d)" + patron + rf"(?:{_DECIMAL}{centavos}|\.{centavos}0+)(?!\d)"
    # Sin centavos: «2,378» no es 2378 si sigue «,5» (2,378.5).
    return r"(?<![\w-])" + patron + r"(?![\w-]|[.,]\d)"
