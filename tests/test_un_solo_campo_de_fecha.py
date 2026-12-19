"""Toda fecha de un formulario es un `cuentas.campos.CampoDeFecha`: va de 2000 a 2100, el rango de
`cuentas.enviados.fecha`. El `DateField` de Django acepta del año 1 al 9999, y en esos extremos no
hay día siguiente, semana anterior ni mes siguiente que calcular.

Dos redes sobre lo mismo, porque ninguna ve todo:

- los formularios de las apps ya cargados (las rutas importan las vistas, y ellas sus
  formularios): ve también el campo que un `ModelForm` saca de su modelo, que no se escribe;
- el código de producción: ve también el campo que un formulario arma al construirse, que no está
  en la clase.

Y una tercera sobre las plantillas: la entrada de fecha escrita a mano lleva el mismo rango
(`{% primer_dia %}` y `{% ultimo_dia %}`, de `de_la_pantalla`) o un máximo más temprano, y el
navegador dice que el año no es antes de enviar.

No ven una fecha que un formulario recibe como texto (`forms.CharField`) y lee después: esa es de
la guarda de los lectores (`tests/test_un_solo_lector_de_lo_enviado.py`)."""

import ast
import importlib
import re

from django import forms
from django.conf import settings

from cuentas.campos import CampoDeFecha
from obras.models import Obra
from tests.arquitectura import CAPAS
from tests.recorrido import RAIZ, archivos

_DUENO = RAIZ / "cuentas" / "campos.py"
_FUERA = {"tests", "migrations", "staticfiles"}
_DE_FECHA = (forms.DateField, forms.DateTimeField, forms.SplitDateTimeField)
_NOMBRES = {campo.__name__ for campo in _DE_FECHA}
_ENTRADA = re.compile(r"<input\b(?:\{\{.*?\}\}|\{%.*?%\}|[^>])*>", re.DOTALL)
_ES_DE_FECHA = re.compile(r"""\stype=["']?date["'\s>]""")


def en_los_formularios(formularios) -> list[str]:
    """Los campos de fecha de `formularios` que no son el común."""
    return sorted(
        f"{formulario.__module__}.{formulario.__qualname__}.{nombre}"
        for formulario in formularios
        for nombre, campo in formulario.base_fields.items()
        if isinstance(campo, _DE_FECHA) and not isinstance(campo, CampoDeFecha)
    )


def en_el_codigo(codigo: str) -> list[int]:
    """Los renglones que escriben un campo de fecha de Django: `forms.DateField`, o importado."""
    nodos = list(ast.walk(ast.parse(codigo)))
    return sorted(
        [n.lineno for n in nodos if isinstance(n, ast.Attribute) and _es_de_forms(n)]
        + [
            n.lineno
            for n in nodos
            if isinstance(n, ast.ImportFrom)
            and (n.module or "").startswith("django.forms")
            and _NOMBRES & {alias.name for alias in n.names}
        ]
    )


def _es_de_forms(nodo: ast.Attribute) -> bool:
    de = nodo.value
    return nodo.attr in _NOMBRES and isinstance(de, ast.Name) and de.id == "forms"


def entradas_de_fecha(plantilla: str) -> list[str]:
    """Las entradas de fecha que una plantilla escribe a mano."""
    return [e for e in _ENTRADA.findall(plantilla) if _ES_DE_FECHA.search(e)]


def sin_su_rango(plantilla: str) -> list[str]:
    """Las que no empiezan en el primer día o no tienen máximo."""
    return [
        entrada
        for entrada in entradas_de_fecha(plantilla)
        if ' min="{% primer_dia %}"' not in entrada or not re.search(r'\smax="\{', entrada)
    ]


def _formularios_del_repo() -> list[type]:
    importlib.import_module(settings.ROOT_URLCONF)
    de_las_apps = {*CAPAS, "config"}
    pendientes, vistos = [forms.BaseForm], set()
    while pendientes:
        clase = pendientes.pop()
        if clase not in vistos:
            vistos.add(clase)
            pendientes += clase.__subclasses__()
    return [
        clase
        for clase in vistos
        if clase.__module__.split(".")[0] in de_las_apps
        and ".tests" not in clase.__module__
        and hasattr(clase, "base_fields")
    ]


def test_los_formularios_de_las_apps_usan_el_campo_de_fecha_comun():
    formularios = _formularios_del_repo()

    assert en_los_formularios(formularios) == []
    # Control: los recorre, y entre ellos hay de los escritos y de los que salen de un modelo.
    con_fecha = {
        formulario.__name__
        for formulario in formularios
        if any(isinstance(campo, CampoDeFecha) for campo in formulario.base_fields.values())
    }
    assert {"FormularioDePeriodo", "FormularioDePago", "FormularioDeObra"} <= con_fecha


def test_ningun_archivo_escribe_otro_campo_de_fecha():
    sueltos = [
        f"{archivo.relative_to(RAIZ).as_posix()}:{renglon}"
        for archivo in archivos("*.py", _FUERA)
        if archivo != _DUENO
        for renglon in en_el_codigo(archivo.read_text(encoding="utf-8"))
    ]

    assert sueltos == []
    # Control: en su dueño sí ve el de Django.
    assert en_el_codigo(_DUENO.read_text(encoding="utf-8"))


def test_un_campo_de_fecha_suelto_la_pone_roja():
    class Suelto(forms.Form):
        fecha = forms.DateField()
        momento = forms.DateTimeField()
        buena = CampoDeFecha()
        dia = forms.CharField()

    class DelModelo(forms.ModelForm):
        class Meta:
            model = Obra
            fields = ["nombre", "fecha_de_corte"]

    class DelModeloConElComun(forms.ModelForm):
        class Meta:
            model = Obra
            fields = ["nombre", "fecha_de_corte"]
            field_classes = {"fecha_de_corte": CampoDeFecha}

    assert [
        campo.rpartition(".")[2]
        for campo in en_los_formularios([Suelto, DelModelo, DelModeloConElComun])
    ] == ["fecha_de_corte", "fecha", "momento"]


def test_el_codigo_que_arma_un_campo_de_fecha_suelto_la_pone_roja():
    ejemplo = """\
from django import forms
from django.db import models
from django.forms import CharField, DateField

class Documento(models.Model):
    fecha = models.DateField()

class Formulario(forms.Form):
    def __init__(self):
        self.fields["fecha"] = forms.DateField(label="Fecha")
        self.fields["nota"] = forms.CharField()
"""
    assert en_el_codigo(ejemplo) == [3, 10]


def test_toda_entrada_de_fecha_escrita_a_mano_lleva_su_rango():
    plantillas = {
        archivo.relative_to(RAIZ).as_posix(): archivo.read_text(encoding="utf-8")
        for archivo in archivos("*.html", _FUERA)
    }

    assert {
        nombre: sin_su_rango(html) for nombre, html in plantillas.items() if sin_su_rango(html)
    } == {}
    # Control: las ve, también dos en la misma plantilla.
    cuantas = {nombre: len(entradas_de_fecha(html)) for nombre, html in plantillas.items()}
    assert cuantas["programa/templates/programa/entrega_del_lote.html"] == 2
    assert cuantas["pagos/templates/pagos/_filtros.html"] == 1


def test_una_entrada_de_fecha_sin_su_rango_la_pone_roja():
    con_los_dos = '<input type="date" name="a" min="{% primer_dia %}" max="{% ultimo_dia %}">'
    hasta_hoy = (
        '<input type="date" name="b"{% if x > 1 %} required{% endif %} '
        'min="{% primer_dia %}" max="{{ hoy|date:\'Y-m-d\' }}">'
    )
    sin_minimo = '<input name="c" type="date" max="{{ hoy|date:\'Y-m-d\' }}">'
    sin_maximo = '<input type=date name="d"\n  min="{% primer_dia %}">'
    de_texto = '<input type="text" name="fecha">'
    plantilla = "\n".join([con_los_dos, hasta_hoy, sin_minimo, sin_maximo, de_texto])

    assert entradas_de_fecha(plantilla) == [con_los_dos, hasta_hoy, sin_minimo, sin_maximo]
    assert sin_su_rango(plantilla) == [sin_minimo, sin_maximo]
