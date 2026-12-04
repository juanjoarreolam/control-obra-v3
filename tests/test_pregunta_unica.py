"""Nada fuera del módulo de permisos lee roles ni facultades para decidir qué se permite.

Las vistas, plantillas y servicios preguntan a `cuentas.permisos` (`puede`, `exigir`,
`filtrar`). Si una app nueva necesita otra pregunta, se agrega una acción a
`cuentas.acciones`; no se leen `Rol.permisos`, la clave de un rol ni `es_administrador`, ni se
compara el nombre de un rol.
"""

import re
from pathlib import Path

from tests.arquitectura import CAPAS

RAIZ = Path(__file__).resolve().parent.parent
APPS = ["config", *CAPAS, "templates"]

# Lo que delata que alguien decide permisos por su cuenta. También el rol leído directo
# (`a.rol.clave == "direccion"`, `filter(rol__nombre=...)`, `Rol.objects.get(clave=...)`); mostrar
# el nombre del rol u ordenar por `rol__nombre` no decide nada.
PROHIBIDO = re.compile(
    r"(?<!cuentas)\.permisos\b|rol__permisos|rol__clave|clave_del_rol|\bDIRECCION\b|es_administrador"
    r"|\.has_perm\(|\.is_superuser\b|\bis_staff\b"
    r"|\.rol\.clave\b|\.rol\.nombre\s*(?:==|!=|\bin\b)|rol__nombre\w*\s*="
    r"|Rol\.objects\.\w+\([^)]*\b(?:clave|nombre)\w*\s*="
)

# Donde sí se vale: el módulo de permisos, su fuente de asignaciones y la administración de
# usuarios y roles (que los edita, no decide con ellos).
PERMITIDOS = {
    "cuentas/permisos.py",
    "cuentas/acciones.py",
    "cuentas/models.py",
    "cuentas/roles.py",
    "cuentas/usuarios.py",
    "cuentas/forms.py",
    "cuentas/admin.py",
    "obras/asignaciones.py",
    "cuentas/templates/cuentas/usuarios.html",
    "cuentas/templates/cuentas/roles.html",
}


def _archivos():
    for app in APPS:
        for archivo in sorted((RAIZ / app).rglob("*")):
            relativo = archivo.relative_to(RAIZ).as_posix()
            if archivo.suffix not in {".py", ".html"} or relativo in PERMITIDOS:
                continue
            if "/migrations/" in relativo or "/tests/" in relativo:
                continue
            yield relativo, archivo


def test_nadie_fuera_del_modulo_de_permisos_lee_roles():
    encontrados = [
        f"{relativo}:{numero}: {linea.strip()}"
        for relativo, archivo in _archivos()
        for numero, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), 1)
        if PROHIBIDO.search(linea)
    ]

    assert not encontrados, "Pregunta a cuentas.permisos en lugar de leer roles:\n" + "\n".join(
        encontrados
    )


def test_la_guarda_ve_el_rol_leido_directo():
    leen = [
        'if any(a.rol.clave == "direccion" for a in usuario.asignaciones.all()):',
        '{% if asignacion.rol.clave == "almacenista" %}',
        "{% if asignacion.rol.nombre == 'Almacenista' %}",
        'direccion = Rol.objects.get(clave="direccion")',
        'usuario.asignaciones.filter(rol__nombre="Dirección").exists()',
    ]
    no_leen = [
        'Asignacion.objects.order_by("obra__nombre", "rol__nombre")',
        "Insumo.objects.filter(obra=obra, clave=recurso.clave)",
        "{{ asignacion.rol.nombre }} · {{ insumo.clave }}",
    ]

    assert [linea for linea in leen if not PROHIBIDO.search(linea)] == []
    assert [linea for linea in no_leen if PROHIBIDO.search(linea)] == []
