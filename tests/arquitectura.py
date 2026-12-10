"""Reglas de dependencias entre las apps del dominio.

Las apps forman capas en un solo sentido: cada una solo depende de las anteriores en `CAPAS`.
Cuentan como dependencia:

- un `import` o `from ... import` (absoluto o relativo) de otra app;
- `apps.get_model("app", ...)` o `get_model("app.Modelo")` con el nombre literal de otra app;
- `{% extends %}` o `{% include %}` de una plantilla en el espacio de nombres de otra app;
- `{% url %}` hacia una ruta en el espacio de nombres de otra app;
- una relación de modelo (ForeignKey, OneToOneField, ManyToManyField) hacia otra app.

`config/` es la raíz que compone todo y puede depender de cualquier app.

Los paquetes de `SIN_DJANGO` (`cfdi`, y el script del SAT, `sat`) quedan debajo de todo: no
importan Django ni otro paquete del repo, salvo los que cada uno tiene permitidos (`sat`, el
lector de `cfdi`), porque corren fuera de la app.

Y `pyproject.toml` lista exactamente los paquetes propios (los directorios del primer nivel del
repo con `__init__.py`): en `known-first-party`, para que ruff ordene sus imports como del repo, y
en `testpaths` junto con `tests`, para que CI corra sus pruebas. `tests` es raíz de pruebas, no
paquete propio, y no lleva `__init__.py`.
"""

import ast
import re
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

CAPAS = [
    "cuentas",
    "obras",
    "presupuesto",
    "almacen",
    "compras",
    "avance",
    "cobro",
    "subcontratos",
    "programa",
    "nomina",
    "pagos",
    "reportes",
]

# Paquetes debajo de las apps que no conocen a Django ni a otro paquete del repo, cada uno con los
# del repo que sí puede importar: corren fuera de la app (`sat`, en otra cuenta de Windows).
SIN_DJANGO: dict[str, set[str]] = {"cfdi": set(), "sat": {"cfdi"}}

_DE_OTRA_APP = (
    re.compile(r"""{%\s*(?:extends|include)\s+["'](\w+)/"""),
    re.compile(r"""{%\s*url\s+["'](\w+):"""),
)


@dataclass(frozen=True)
class Dependencia:
    origen: str
    destino: str
    donde: str

    def __str__(self) -> str:
        return f"{self.donde}: {self.origen} depende de {self.destino}"


def prohibida(origen: str, destino: str) -> bool:
    """¿Viola el sentido único que `origen` dependa de `destino`?"""
    if origen not in CAPAS or destino not in CAPAS:
        return False
    return CAPAS.index(destino) > CAPAS.index(origen)


def violaciones_en_codigo(raiz: Path) -> list[Dependencia]:
    """Dependencias prohibidas en el código Python y las plantillas de las apps bajo `raiz`."""
    encontradas = []
    for app in CAPAS:
        carpeta = raiz / app
        if not carpeta.is_dir():
            continue
        for archivo in sorted(carpeta.rglob("*.py")):
            encontradas += _filtrar(app, _dependencias_python(raiz, archivo))
        for archivo in sorted(carpeta.rglob("templates/**/*.html")):
            encontradas += _filtrar(app, _dependencias_plantilla(raiz, archivo))
    return encontradas


def violaciones_sin_django(raiz: Path) -> list[Dependencia]:
    """Imports de Django o de otro paquete propio, salvo los permitidos, en los paquetes de
    `SIN_DJANGO` bajo `raiz`."""
    propios = _paquetes_propios(raiz)
    encontradas = []
    for paquete, permitidos in SIN_DJANGO.items():
        if not (raiz / paquete).is_dir():
            continue
        prohibidos = {"django"} | (propios - {paquete} - permitidos)
        for archivo in sorted((raiz / paquete).rglob("*.py")):
            encontradas += [
                Dependencia(paquete, destino, donde)
                for destino, donde in _dependencias_python(raiz, archivo)
                if destino in prohibidos
            ]
    return encontradas


def violaciones_en_modelos(modelos: Iterable | None = None) -> list[Dependencia]:
    """Relaciones de modelo prohibidas en `modelos`; sin ellos, en los de las apps de `CAPAS`,
    según el registro de apps de Django."""
    from django.apps import apps

    if modelos is None:
        modelos = [m for app in CAPAS for m in apps.get_app_config(app).get_models()]
    encontradas = []
    for modelo in modelos:
        app = modelo._meta.app_label
        for campo in modelo._meta.get_fields():
            if not campo.is_relation or campo.auto_created or campo.related_model is None:
                continue
            destino = campo.related_model._meta.app_label
            if prohibida(app, destino):
                donde = f"{modelo._meta.label}.{campo.name}"
                encontradas.append(Dependencia(app, destino, donde))
    return encontradas


@dataclass(frozen=True)
class ListaDePaquetes:
    """Una lista de `pyproject.toml`: su nombre, su sección y las raíces que pide además de los
    paquetes propios."""

    nombre: str
    seccion: tuple[str, ...]
    raices: frozenset[str] = frozenset()

    def __str__(self) -> str:
        return f"{self.nombre} de [{'.'.join(self.seccion)}]"


TESTPATHS = ListaDePaquetes("testpaths", ("tool", "pytest", "ini_options"), frozenset({"tests"}))
KNOWN_FIRST_PARTY = ListaDePaquetes("known-first-party", ("tool", "ruff", "lint", "isort"))


@dataclass(frozen=True)
class Desajuste:
    sentido: Literal["falta", "sobra"]
    paquete: str
    lista: ListaDePaquetes

    def __str__(self) -> str:
        texto = f"pyproject.toml: {self.sentido} {self.paquete} en {self.lista}"
        if self.sentido == "sobra":
            texto += ": no es un paquete del repo"
        return texto


def desajustes_de_paquetes(raiz: Path) -> list[Desajuste]:
    """Lo que falta o sobra en las listas de paquetes del `pyproject.toml` de `raiz`."""
    config = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))
    propios = _paquetes_propios(raiz)
    desajustes = []
    for lista in (TESTPATHS, KNOWN_FIRST_PARTY):
        tabla = config
        for clave in lista.seccion:
            tabla = tabla.get(clave, {})
        esperadas, tiene = propios | lista.raices, set(tabla.get(lista.nombre, []))
        desajustes += [Desajuste("falta", paquete, lista) for paquete in sorted(esperadas - tiene)]
        desajustes += [Desajuste("sobra", paquete, lista) for paquete in sorted(tiene - esperadas)]
    return desajustes


def _paquetes_propios(raiz: Path) -> set[str]:
    """Los directorios del primer nivel de `raiz` con `__init__.py`."""
    return {carpeta.name for carpeta in raiz.iterdir() if (carpeta / "__init__.py").is_file()}


def _filtrar(app: str, dependencias: Iterator[tuple[str, str]]) -> list[Dependencia]:
    return [
        Dependencia(app, destino, donde)
        for destino, donde in dependencias
        if prohibida(app, destino)
    ]


def _dependencias_python(raiz: Path, archivo: Path) -> Iterator[tuple[str, str]]:
    relativo = archivo.relative_to(raiz)
    paquete = relativo.parts[:-1]
    arbol = ast.parse(archivo.read_text(encoding="utf-8"), filename=str(archivo))
    for nodo in ast.walk(arbol):
        donde = f"{relativo.as_posix()}:{getattr(nodo, 'lineno', 0)}"
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                yield alias.name.split(".")[0], donde
        elif isinstance(nodo, ast.ImportFrom):
            if nodo.level == 0:
                yield (nodo.module or "").split(".")[0], donde
                continue
            base = list(paquete[: len(paquete) - (nodo.level - 1)])
            if nodo.module:
                yield (base + nodo.module.split("."))[0], donde
            elif base:
                yield base[0], donde
            else:
                for alias in nodo.names:
                    yield alias.name, donde
        elif isinstance(nodo, ast.Call) and _es_get_model(nodo):
            primero = nodo.args[0]
            if isinstance(primero, ast.Constant) and isinstance(primero.value, str):
                yield primero.value.split(".")[0], donde


def _es_get_model(nodo: ast.Call) -> bool:
    funcion = nodo.func
    nombre = funcion.attr if isinstance(funcion, ast.Attribute) else getattr(funcion, "id", "")
    return nombre == "get_model" and bool(nodo.args)


def _dependencias_plantilla(raiz: Path, archivo: Path) -> Iterator[tuple[str, str]]:
    relativo = archivo.relative_to(raiz).as_posix()
    for numero, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), start=1):
        for patron in _DE_OTRA_APP:
            for coincidencia in patron.finditer(linea):
                yield coincidencia.group(1), f"{relativo}:{numero}"
