"""La huella de lo que una pantalla mostraba al abrirla, para que autorizar valga solo para lo que
se vio (spec #186): si al enviar ya es otra, no se autoriza y se pide revisar de nuevo.

    de(sal, vista) -> str           # de una lista de datos simples, con sus listas adentro
    con_clave(sal, texto) -> str    # de un texto ya armado

Va con la clave de la app (`salted_hmac`): viaja en el formulario y no deja leer ni adivinar las
cifras. `sal` es de cada pantalla. Quien arma la vista pone el pk de lo que se autoriza, para que la
huella de uno no sirva para otro, y ordena por los datos y no por el pk de renglones que se borran y
se vuelven a crear."""

import datetime
import json
from decimal import Decimal

from django.utils.crypto import salted_hmac


def con_clave(sal: str, texto: str) -> str:
    return salted_hmac(sal, texto, algorithm="sha256").hexdigest()


def de(sal: str, vista: list | tuple) -> str:
    """La huella de `vista`: listas y tuplas (valen lo mismo) de textos, enteros, `Decimal`, fechas
    y None. Una cifra vale lo mismo con los decimales que traiga (80000 y 80000.00). Con cualquier
    otra cosa falla (`TypeError`): así no entra un objeto por descuido."""
    return con_clave(sal, json.dumps(_simple(vista)))


def _simple(dato):
    """`dato` como se escribe en JSON. La cifra y la fecha llevan su tipo: el texto «80000» no es la
    cifra 80000."""
    if dato is None:
        return None
    if isinstance(dato, str):
        return str(dato)
    if isinstance(dato, (list, tuple)):
        return [_simple(uno) for uno in dato]
    if isinstance(dato, Decimal) and dato.is_finite():
        return {"cifra": _sin_ceros_de_mas(dato)}
    if isinstance(dato, int) and not isinstance(dato, bool):
        return {"cifra": _sin_ceros_de_mas(Decimal(dato))}
    if isinstance(dato, datetime.date) and not isinstance(dato, datetime.datetime):
        return {"fecha": dato.isoformat()}
    raise TypeError(f"Una huella no lleva {type(dato).__name__}: solo datos simples.")


def _sin_ceros_de_mas(cifra: Decimal) -> str:
    if not cifra:
        return "0"
    escrita = f"{cifra:f}"
    return escrita.rstrip("0").rstrip(".") if "." in escrita else escrita
