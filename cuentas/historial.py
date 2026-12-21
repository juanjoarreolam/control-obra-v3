"""Historial de cambios: quién dio, quitó o cambió usuarios, roles y permisos, quién autorizó o
validó qué, y quién corrigió un dato ya usado (los parámetros de la obra, el proveedor, la compra
previa, una cotización), con lo que decía antes; y cuándo. Es permanente: solo se agrega.

    registrar(quien, descripcion, *, usuario=None, detalle=None) -> Cambio
    registrar_cambio(quien, que, antes, despues, *, detalle=None) -> Cambio | None
                                  # lo que decía antes y lo que dice después; None si no cambió
    Dato(nombre, valor, es_monto=False, pk=None)
    en_el_detalle(datos) -> dict  # los valores de varios datos, como los guarda el detalle
    montos(datos) -> dict         # los montos de esos datos, como los marca el detalle
    cifras_del_cambio(cambio) -> [str]  # «umbral de autorización: $50,000.00 → $80,000.00»

Los montos van en el detalle y no en la frase: el administrador lee el historial sin ver costos
(CONTEXT.md, «Administrador»). El detalle marca cada monto que cambió en «montos», con su nombre y
si era un número (`en_pesos`): ahí todo queda como texto, y sin la marca un precio no se
distingue de un texto libre que diga «500». De esa marca salen las cifras del renglón
(`cifras_del_cambio`), que la pantalla del historial enseña debajo de la frase solo a quien ve
costos en la obra del renglón (`cuentas.views.historial`): un número en pesos con todos sus
decimales (`cuentas.pesos.pesos_con_sus_decimales`), un texto tal cual y lo que falta, «vacío».
Un renglón sin «montos» (los de antes de la marca, los que no cambiaron un monto) no tiene
cifras."""

import datetime
import re
from dataclasses import dataclass
from decimal import Decimal

from cuentas.acciones import agrupar_permisos
from cuentas.fechas import fecha
from cuentas.models import Cambio
from cuentas.pesos import pesos_con_sus_decimales


def registrar(quien, descripcion: str, *, usuario=None, detalle: dict | None = None) -> Cambio:
    """Agrega un renglón al historial. `usuario` es el afectado, si lo hay."""
    return Cambio.objects.create(
        quien=quien, usuario=usuario, descripcion=descripcion, detalle=detalle or {}
    )


@dataclass(frozen=True)
class Dato:
    """Un dato de lo que se corrige, en un momento. `nombre`: como lo dice la frase. `es_monto`:
    la frase solo lo nombra. `pk`: el de lo que nombra, si dos pueden llamarse igual."""

    nombre: str
    valor: str | int | Decimal | datetime.date | None
    es_monto: bool = False
    pk: int | None = None


def registrar_cambio(
    quien,
    que: str,
    antes: dict[str, Dato],
    despues: dict[str, Dato],
    *,
    detalle: dict | None = None,
) -> Cambio | None:
    """Agrega el renglón de `que` («Cambió la obra «Arboleda»») con lo que cambió entre `antes` y
    `despues`, cada uno con sus datos por clave: la frase dice «nombre A → B» y, de un monto, solo
    su nombre; el detalle guarda los dos valores de cada uno. Un dato que falta en uno de los dos
    cuenta como vacío. Si nada cambió no agrega nada y da None."""
    claves = [c for c in {**antes, **despues} if antes.get(c) != despues.get(c)]
    if not claves:
        return None
    partes = []
    de_antes, de_despues = {}, {}
    for clave in claves:
        uno, otro = antes.get(clave), despues.get(clave)
        dato = uno or otro
        valores = (uno.valor if uno else None, otro.valor if otro else None)
        de_antes[clave], de_despues[clave] = map(_guardado, valores)
        partes.append(dato.nombre if dato.es_monto else _de_a(dato.nombre, *map(_leido, valores)))
    con_cifras = montos({c: antes.get(c) or despues[c] for c in claves}, antes, despues)
    return registrar(
        quien,
        f"{que}: {'; '.join(partes)}.",
        detalle={
            **(detalle or {}),
            "antes": de_antes,
            "despues": de_despues,
            **({"montos": con_cifras} if con_cifras else {}),
        },
    )


def en_el_detalle(datos: dict[str, Dato]) -> dict:
    """Los valores de `datos` por su clave, como los guarda el detalle de `registrar_cambio`: para
    el renglón de lo que se quita, que no tiene un después."""
    return {clave: _guardado(dato.valor) for clave, dato in datos.items()}


def montos(datos: dict[str, Dato], *otros: dict[str, Dato]) -> dict:
    """Los montos de `datos` por su clave, como los marca el detalle: su nombre y si es un número
    (`en_pesos`), en `datos` o en la misma clave de `otros` (el antes y el después de un
    cambio). Para el renglón de lo que se quita, junto a su «antes»."""
    return {
        clave: {
            "nombre": dato.nombre,
            "en_pesos": any(
                _es_numero(de.get(clave).valor) for de in (datos, *otros) if de.get(clave)
            ),
        }
        for clave, dato in datos.items()
        if dato.es_monto
    }


def cifras_del_cambio(cambio: Cambio) -> list[str]:
    """Las cifras de los montos del renglón, para quien ve costos en su obra: «nombre: antes →
    después» o, de lo que se quitó, «nombre: lo que tenía». En el orden en que la frase los
    nombra (`_donde_lo_nombra`); los que no nombra, al final. Ninguna si el detalle no trae
    «montos»."""
    detalle = cambio.detalle or {}
    marcados = detalle.get("montos") or {}
    antes, despues = detalle.get("antes") or {}, detalle.get("despues")
    cifras = []
    for clave, monto in sorted(
        marcados.items(), key=lambda par: _donde_lo_nombra(cambio.descripcion, par[1]["nombre"])
    ):
        valores = [antes.get(clave)] + ([despues.get(clave)] if despues is not None else [])
        escritos = [_valor_escrito(valor, monto["en_pesos"]) for valor in valores]
        cifras.append(f"{monto['nombre']}: {' → '.join(escritos)}")
    return cifras


def _donde_lo_nombra(descripcion: str, nombre: str) -> int:
    """Dónde nombra la frase al monto `nombre`: como una parte entera («…: nombre; …» o «…;
    nombre.», como las arma `registrar_cambio`), no dentro de otro nombre que lo contenga; si no
    va así, donde aparezca primero; si no lo nombra, al final."""
    parte = re.search(rf"(?<=[:;] ){re.escape(nombre)}(?=[;.])", descripcion)
    if parte is not None:
        return parte.start()
    donde = descripcion.find(nombre)
    return donde if donde >= 0 else len(descripcion)


def _es_numero(valor) -> bool:
    return isinstance(valor, int | float | Decimal) and not isinstance(valor, bool)


def _valor_escrito(valor, en_pesos: bool) -> str:
    """Un valor del detalle como sale en las cifras: el número en pesos, el texto tal cual."""
    if valor is None or valor == "":
        return "vacío"
    return pesos_con_sus_decimales(valor) if en_pesos else str(valor)


def _de_a(nombre: str, anterior: str, nuevo: str) -> str:
    return f"{nombre} {anterior} → {nuevo}"


def _leido(valor) -> str:
    """El valor como se lee en la frase."""
    if valor is None or valor == "":
        return "vacío"
    if isinstance(valor, datetime.date):
        return fecha(valor)
    return str(_guardado(valor))


def _guardado(valor):
    """El valor como va en el detalle (JSON): las fechas en ISO y los números sin ceros de más."""
    if isinstance(valor, datetime.date):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return f"{valor.normalize():f}"
    return valor


# Las listas de permisos que deja el historial de un rol (`cuentas.roles`): su clave en el
# detalle, la del atributo de la pantalla y su verbo.
_LISTAS_DE_PERMISOS = (
    ("permisos", "con", "Con"),
    ("agrego", "agrego", "Agregó"),
    ("quito", "quito", "Quitó"),
)


def es_de_un_rol(cambio: Cambio) -> bool:
    """¿Es el alta o el cambio de un rol, con sus permisos en el detalle?"""
    detalle = cambio.detalle or {}
    return "rol" in detalle and any(lista in detalle for lista, _, _ in _LISTAS_DE_PERMISOS)


def permisos_del_cambio(cambio: Cambio) -> list[tuple[str, str, list]]:
    """Los permisos del alta o el cambio de un rol en los grupos que el editor ofrece hoy:
    `[(clave, verbo, [(grupo, [acciones])]), ...]`, sin las listas vacías.

    Se leen del detalle guardado, que no cambia: lo que ya salió del catálogo, o el editor no
    ofrece hoy (los del cobro al cliente, apagado), se omite."""
    if not es_de_un_rol(cambio):
        return []
    return [
        (clave, verbo, grupos)
        for lista, clave, verbo in _LISTAS_DE_PERMISOS
        if (grupos := agrupar_permisos(cambio.detalle.get(lista) or []))
    ]


def creo_el_rol(nombre: str) -> str:
    """El principio del renglón del alta de un rol (`cuentas.roles` le agrega sus permisos)."""
    return f"Creó el rol {nombre}"


def cambio_el_rol(anterior: str) -> str:
    """El principio del renglón del cambio de un rol (`cuentas.roles` le agrega qué cambió)."""
    return f"Cambió el rol {anterior}"


def cambio_de_nombre(anterior: str, nombre: str) -> str:
    return _de_a("nombre", anterior, nombre)


def titulo_del_cambio(cambio: Cambio) -> str:
    """El renglón del alta o el cambio de un rol sin sus permisos, que van aparte en grupos: el
    mismo principio que guarda `cuentas.roles` (`creo_el_rol`, `cambio_el_rol`)."""
    detalle = cambio.detalle
    if "permisos" in detalle:
        return creo_el_rol(detalle["rol"])
    titulo = cambio_el_rol(detalle["rol"])
    if detalle.get("nombre", detalle["rol"]) != detalle["rol"]:
        titulo += f": {cambio_de_nombre(detalle['rol'], detalle['nombre'])}"
    return titulo
