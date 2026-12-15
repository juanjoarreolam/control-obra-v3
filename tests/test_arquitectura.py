"""Prueba de arquitectura: dependencias en un solo sentido entre las apps del dominio.

cuentas → obras → presupuesto → almacen → compras → avance → cobro → subcontratos → programa →
nomina → pagos → reportes: cada app solo depende de las anteriores.
`almacen` va antes que `compras`: la recepción (compras) registra entradas en el almacén, que no
conoce a compras (#40).

`cfdi` no importa Django ni otro paquete del repo: lo usa también el script que descarga las
facturas, fuera de la app.

Y `testpaths` y `known-first-party` de `pyproject.toml` listan justo los paquetes propios.
"""

import json
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.db import models
from django.test.utils import isolate_apps

from tests import arquitectura, proveedores_validados
from tests.arquitectura import (
    CAPAS,
    SIN_DJANGO,
    Dependencia,
    desajustes_de_paquetes,
    violaciones_en_codigo,
    violaciones_en_modelos,
    violaciones_sin_django,
)

RAIZ = Path(settings.BASE_DIR)


def test_el_codigo_respeta_el_sentido_unico():
    violaciones = violaciones_en_codigo(RAIZ)
    assert not violaciones, "\n".join(map(str, violaciones))


def test_los_modelos_respetan_el_sentido_unico():
    violaciones = violaciones_en_modelos()
    assert not violaciones, "\n".join(map(str, violaciones))


def test_sin_decir_cuales_revisa_los_modelos_de_las_apps(monkeypatch):
    # Con las capas al revés, cada liga de hoy hacia una app anterior viola el sentido único: la
    # guarda de arriba sale vacía porque revisó los modelos de las apps, no porque no revisó
    # ninguno.
    monkeypatch.setattr(arquitectura, "CAPAS", CAPAS[::-1])

    violaciones = violaciones_en_modelos()

    assert Dependencia("compras", "obras", "compras.Pedido.obra") in violaciones
    assert Dependencia("almacen", "presupuesto", "almacen.Salida.insumo") in violaciones


def test_las_capas_son_las_apps_instaladas_en_ese_orden():
    # Todas las propias (carpetas en la raíz del repo): una fuera de CAPAS quedaría sin regla.
    propias = [app.name for app in apps.get_app_configs() if Path(app.path).parent == RAIZ]
    assert propias == CAPAS


def test_pyproject_lista_exactamente_los_paquetes_propios():
    # Una app fuera de `testpaths` deja a CI verde sin correr sus pruebas; fuera de
    # `known-first-party`, ruff ordena sus imports como de terceros.
    desajustes = desajustes_de_paquetes(RAIZ)
    assert not desajustes, "\n".join(map(str, desajustes))


def test_los_paquetes_sin_django_no_importan_django_ni_otro_paquete_del_repo():
    # El lector de CFDI también lo usa el script que descarga las facturas, fuera de la app; el
    # script mismo (`sat`) corre en otra cuenta de Windows, sin Django, y solo usa el lector.
    assert {"cfdi": set(), "sat": {"cfdi"}} == SIN_DJANGO
    assert all((RAIZ / paquete / "__init__.py").is_file() for paquete in SIN_DJANGO)
    violaciones = violaciones_sin_django(RAIZ)
    assert not violaciones, "\n".join(map(str, violaciones))


# La regla misma, sobre un árbol sintético: obras no puede depender de compras.


def _carpeta(raiz: Path, nombre: str, archivos: dict[str, str]) -> None:
    """La carpeta `nombre` en `raiz` (una app, `tests`, `docs`…), con sus archivos."""
    for ruta, contenido in archivos.items():
        archivo = raiz / nombre / ruta
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(contenido, encoding="utf-8")


@pytest.mark.parametrize(
    "codigo",
    [
        "from compras.models import Pedido\n",
        "import compras.models\n",
        "from ..compras import models\n",
        "from .. import compras\n",
        "from django.apps import apps\nPedido = apps.get_model('compras', 'Pedido')\n",
        "def f():\n    from compras import servicios\n",
    ],
)
def test_falla_si_obras_importa_de_compras(tmp_path, codigo):
    _carpeta(tmp_path, "obras", {"__init__.py": "", "models.py": codigo})

    violaciones = violaciones_en_codigo(tmp_path)

    assert [(v.origen, v.destino) for v in violaciones] == [("obras", "compras")]
    assert violaciones[0].donde.startswith("obras/models.py:")


def test_falla_si_una_plantilla_de_obras_incluye_una_de_compras(tmp_path):
    _carpeta(tmp_path, "obras", {"templates/obras/lista.html": '{% include "compras/fila.html" %}'})

    violaciones = violaciones_en_codigo(tmp_path)

    assert [(v.origen, v.destino) for v in violaciones] == [("obras", "compras")]


@pytest.mark.parametrize(
    "liga",
    [
        "{% url 'compras:bolsa' obra.pk %}",
        '{% url "compras:bolsa" obra.pk %}',
        "{%url 'compras:bolsa' obra.pk%}",
    ],
)
def test_falla_si_una_plantilla_de_obras_liga_a_una_ruta_de_compras(tmp_path, liga):
    _carpeta(tmp_path, "obras", {"templates/obras/lista.html": f'<p></p>\n<a href="{liga}">'})

    violaciones = violaciones_en_codigo(tmp_path)

    assert [(v.origen, v.destino, v.donde) for v in violaciones] == [
        ("obras", "compras", "obras/templates/obras/lista.html:2")
    ]


def test_permite_depender_de_las_capas_anteriores(tmp_path):
    _carpeta(
        tmp_path,
        "compras",
        {
            "__init__.py": "",
            "models.py": "from obras.models import Obra\nfrom cuentas.models import Usuario\n",
            "views.py": "from .models import Pedido\nfrom django.db import models\n",
            "templates/compras/pedido.html": (
                '{% extends "base.html" %}{% include "obras/fila.html" %}'
                # A una ruta de una capa anterior, de la misma app o sin espacio de nombres.
                "{% url 'obras:obra' obra.pk %}{% url 'compras:bolsa' obra.pk %}{% url 'inicio' %}"
            ),
        },
    )

    assert violaciones_en_codigo(tmp_path) == []


@pytest.mark.parametrize("app", ["cuentas", "obras"])
def test_las_pruebas_de_cualquier_app_importan_los_ayudantes_de_la_raiz_de_las_pruebas(
    tmp_path, app
):
    # El verificador deja que la prueba de cualquier app, aun la más baja, importe un ayudante de
    # la raíz de las pruebas (`tests/`); el mismo ayudante en `compras.tests` violaría el sentido
    # único. Por eso ahí vive el que arma un proveedor validado con un pedido emitido (ticket
    # #113): el real, no solo el del árbol de esta prueba.
    assert Path(proveedores_validados.__file__).resolve().parent == RAIZ / "tests"
    assert callable(proveedores_validados.proveedor_validado)
    comun = "from tests.proveedores_validados import proveedor_validado\n"
    de_compras = "from compras.tests.utiles import proveedor_validado\n"
    _carpeta(tmp_path, "compras", {"__init__.py": "", "tests/utiles.py": ""})
    _carpeta(tmp_path, "tests", {"proveedores_validados.py": "from compras import proveedores\n"})
    _carpeta(tmp_path, app, {"__init__.py": "", "tests/test_comun.py": comun})

    assert violaciones_en_codigo(tmp_path) == []

    _carpeta(tmp_path, app, {"tests/test_de_compras.py": de_compras})

    assert [(v.origen, v.destino, v.donde) for v in violaciones_en_codigo(tmp_path)] == [
        (app, "compras", f"{app}/tests/test_de_compras.py:1")
    ]


@isolate_apps("cuentas", "obras")
def test_falla_si_un_modelo_de_cuentas_liga_a_uno_de_otra_app():
    # Como el registro común de formularios ya enviados (`cuentas.doble_envio`), que guarda el
    # formulario como datos sueltos: ligar a la obra lo pondría rojo; a quien lo mandó, no.
    class Persona(models.Model):
        class Meta:
            app_label = "cuentas"

        def __str__(self) -> str:
            return str(self.pk)

    class Obra(models.Model):
        class Meta:
            app_label = "obras"

        def __str__(self) -> str:
            return str(self.pk)

    class Enviado(models.Model):
        persona = models.ForeignKey(Persona, on_delete=models.PROTECT)
        obra = models.ForeignKey(Obra, on_delete=models.PROTECT)

        class Meta:
            app_label = "cuentas"

        def __str__(self) -> str:
            return str(self.pk)

    violaciones = violaciones_en_modelos([Persona, Obra, Enviado])

    assert [(v.origen, v.destino, v.donde) for v in violaciones] == [
        ("cuentas", "obras", "cuentas.Enviado.obra")
    ]


# La regla de los paquetes sin Django, sobre un árbol sintético: cfdi no conoce a Django ni a las
# apps.


@pytest.mark.parametrize(
    ("codigo", "destino"),
    [
        ("import django\n", "django"),
        ("from django.conf import settings\n", "django"),
        ("from compras.models import Pedido\n", "compras"),
        ("import archivos\n", "archivos"),
    ],
)
def test_falla_si_un_paquete_sin_django_importa_django_u_otro_paquete_del_repo(
    tmp_path, codigo, destino
):
    _carpeta(tmp_path, "compras", {"__init__.py": ""})
    _carpeta(tmp_path, "archivos", {"__init__.py": ""})
    _carpeta(tmp_path, "cfdi", {"__init__.py": "", "tests/test_lector.py": codigo})

    violaciones = violaciones_sin_django(tmp_path)

    assert [(v.origen, v.destino, v.donde) for v in violaciones] == [
        ("cfdi", destino, "cfdi/tests/test_lector.py:1")
    ]


def test_un_paquete_sin_django_puede_importar_de_si_mismo_y_de_terceros(tmp_path):
    _carpeta(tmp_path, "compras", {"__init__.py": ""})
    _carpeta(
        tmp_path,
        "cfdi",
        {
            "__init__.py": "",
            "lector.py": "from decimal import Decimal\nfrom defusedxml import ElementTree\n",
            "tests/test_lector.py": "import pytest\nfrom cfdi.lector import leer\n"
            "from ..lector import Decimal\n",
        },
    )

    assert violaciones_sin_django(tmp_path) == []


def test_el_script_del_sat_puede_importar_el_lector_pero_no_django_ni_las_apps(tmp_path):
    _carpeta(tmp_path, "compras", {"__init__.py": ""})
    _carpeta(tmp_path, "cfdi", {"__init__.py": "", "lector.py": ""})
    _carpeta(
        tmp_path,
        "sat",
        {
            "__init__.py": "",
            "descarga.py": "from cfdi.lector import leer\nfrom sat import en_disco\n",
            "subida.py": "from compras import facturas\n",
            "tests/test_algo.py": "from django.conf import settings\n",
        },
    )

    violaciones = violaciones_sin_django(tmp_path)

    assert sorted((v.origen, v.destino, v.donde) for v in violaciones) == [
        ("sat", "compras", "sat/subida.py:1"),
        ("sat", "django", "sat/tests/test_algo.py:1"),
    ]


# La guarda de paquetes propios, sobre un repo sintético: carpetas en la raíz y su pyproject.toml.


def _repo(
    raiz: Path, paquetes: list[str], testpaths: list[str], known_first_party: list[str]
) -> None:
    for paquete in paquetes:
        _carpeta(raiz, paquete, {"__init__.py": ""})
    _carpeta(raiz, "tests", {"test_algo.py": ""})  # raíz de pruebas, sin __init__.py
    _carpeta(raiz, "docs", {"notas.md": ""})  # carpeta que no es paquete
    (raiz / "pyproject.toml").write_text(
        f"[tool.pytest.ini_options]\ntestpaths = {json.dumps(testpaths)}\n\n"
        f"[tool.ruff.lint.isort]\nknown-first-party = {json.dumps(known_first_party)}\n",
        encoding="utf-8",
    )


def _resumen(desajustes) -> list[tuple[str, str, str]]:
    return [(d.sentido, d.paquete, d.lista.nombre) for d in desajustes]


def test_falla_si_una_app_falta_en_testpaths(tmp_path):
    _repo(
        tmp_path,
        paquetes=["config", "obras", "programa"],
        testpaths=["tests", "config", "obras"],
        known_first_party=["config", "obras", "programa"],
    )

    desajustes = desajustes_de_paquetes(tmp_path)

    assert _resumen(desajustes) == [("falta", "programa", "testpaths")]
    assert str(desajustes[0]) == (
        "pyproject.toml: falta programa en testpaths de [tool.pytest.ini_options]"
    )


def test_falla_si_una_app_falta_en_known_first_party(tmp_path):
    _repo(
        tmp_path,
        paquetes=["config", "obras", "programa"],
        testpaths=["tests", "config", "obras", "programa"],
        known_first_party=["config", "programa"],
    )

    desajustes = desajustes_de_paquetes(tmp_path)

    assert _resumen(desajustes) == [("falta", "obras", "known-first-party")]
    assert str(desajustes[0]) == (
        "pyproject.toml: falta obras en known-first-party de [tool.ruff.lint.isort]"
    )


def test_falla_si_pyproject_lista_un_paquete_que_ya_no_existe(tmp_path):
    # `bitacora` se quitó del repo; `docs` existe, pero no es paquete.
    _repo(
        tmp_path,
        paquetes=["config", "obras"],
        testpaths=["tests", "config", "obras", "bitacora"],
        known_first_party=["config", "obras", "docs"],
    )

    desajustes = desajustes_de_paquetes(tmp_path)

    assert _resumen(desajustes) == [
        ("sobra", "bitacora", "testpaths"),
        ("sobra", "docs", "known-first-party"),
    ]
    assert str(desajustes[0]) == (
        "pyproject.toml: sobra bitacora en testpaths de [tool.pytest.ini_options]: "
        "no es un paquete del repo"
    )


def test_tests_es_raiz_de_pruebas_sin_init(tmp_path):
    # `tests` va en testpaths sin `__init__.py`; `obras`, que sí es paquete, se exige.
    _repo(
        tmp_path,
        paquetes=["config", "obras"],
        testpaths=["tests", "config"],
        known_first_party=["config", "obras"],
    )

    assert _resumen(desajustes_de_paquetes(tmp_path)) == [("falta", "obras", "testpaths")]
