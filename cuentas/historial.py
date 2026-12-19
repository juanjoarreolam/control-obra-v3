"""Historial de cambios: quién dio, quitó o cambió usuarios, roles y permisos, quién autorizó o
validó qué, y quién corrigió un dato ya usado (los parámetros de la obra, el proveedor, la compra
previa, la cotización que ya usa un pedido), con lo que decía antes; y cuándo. Es permanente: solo
se agrega.

    registrar(quien, descripcion, *, usuario=None, detalle=None) -> Cambio
    registrar_cambio(quien, que, antes, despues, *, detalle=None) -> Cambio | None
                                  # lo que decía antes y lo que dice después; None si no cambió
    Dato(nombre, valor, es_monto=False, pk=None)
    en_el_detalle(datos) -> dict  # los valores de varios datos, como los guarda el detalle

Los montos van en el detalle y no en la frase: el administrador lee el historial sin ver costos
(CONTEXT.md, «Administrador»)."""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from cuentas.acciones import agrupar_permisos
from cuentas.fechas import fecha
from cuentas.models import Cambio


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
    return registrar(
        quien,
        f"{que}: {'; '.join(partes)}.",
        detalle={**(detalle or {}), "antes": de_antes, "despues": de_despues},
    )


def en_el_detalle(datos: dict[str, Dato]) -> dict:
    """Los valores de `datos` por su clave, como los guarda el detalle de `registrar_cambio`: para
    el renglón de lo que se quita, que no tiene un después."""
    return {clave: _guardado(dato.valor) for clave, dato in datos.items()}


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
