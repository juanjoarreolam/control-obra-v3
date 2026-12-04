"""Las listas desplegables arrancan en español (#403): «Elige una opción» sin ponerle la etiqueta a
mano a cada campo, y el convenio opcional de un concepto del contrato dice «Ninguno».

La etiqueta de Django la cambia `cuentas` al arrancar (`CuentasConfig.ready`). Un campo de
formulario la copia al construirse, cuando se importa su módulo: por eso ningún módulo de
formularios se importa mientras cargan las apps, y aquí se vigila en otro proceso, que arranca
Django desde cero."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings

from almacen.forms import FormularioDeEnvio
from cobro.forms import FormularioDeConcepto
from cobro.forms import FormularioDeContrato as FormularioDelContratoConElCliente
from obras.forms import FormularioDeAsignacion
from subcontratos.forms import FormularioDeContrato as FormularioDelSubcontrato
from tests.arquitectura import CAPAS

RAIZ = Path(settings.BASE_DIR)


@pytest.mark.parametrize(
    ("formulario", "campo", "etiqueta"),
    [
        (FormularioDelContratoConElCliente, "empresa", "Elige una opción"),
        (FormularioDelSubcontrato, "contratista", "Elige una opción"),
        (FormularioDeEnvio, "destino", "Elige una opción"),
        (FormularioDeAsignacion, "rol", "Elige una opción"),
        # Vacío es «sin convenio»: lleva su propia etiqueta.
        (FormularioDeConcepto, "convenio", "Ninguno"),
    ],
    ids=["empresa-del-contrato", "contratista", "destino-del-traspaso", "rol", "convenio"],
)
def test_la_lista_arranca_en_su_etiqueta_en_espanol(formulario, campo, etiqueta):
    assert formulario.base_fields[campo].empty_label == etiqueta


# En el otro proceso: arranca Django y lista los módulos de las apps que quedaron importados.
ARRANCAR = """
import json, sys
import django

django.setup()
print(json.dumps(sorted(sys.modules)))
"""


def _es_de_formularios(modulo: str) -> bool:
    """`<app>.forms` o `<app>.forms_<algo>`, o algo debajo de ellos."""
    partes = modulo.split(".")
    return (
        len(partes) >= 2
        and partes[0] in CAPAS
        and (partes[1] == "forms" or partes[1].startswith("forms_"))
    )


def test_ningun_modulo_de_formularios_se_importa_mientras_cargan_las_apps():
    corrida = subprocess.run(
        [sys.executable, "-c", ARRANCAR],
        cwd=RAIZ,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings"},
    )
    assert corrida.returncode == 0, corrida.stderr
    importados = json.loads(corrida.stdout)

    # Control: cargó las apps del dominio, con sus modelos y su `ready()`.
    assert {"cuentas.models", "cobro.models", "nomina.models", "obras.asignaciones"} <= set(
        importados
    )
    assert [m for m in importados if _es_de_formularios(m)] == []
