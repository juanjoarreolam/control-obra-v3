"""Un solo mecanismo contra el doble envío: el registro común de formularios ya enviados
(`cuentas.doble_envio`, ADR 0032; spec #61, ticket #64). Dos mitades:

- **Ningún modelo fuera del registro lleva un token de formulario**: un campo UUID llamado
  `token`. El token vive en el registro, no en cada modelo. Nace con dos excepciones, el pedido y
  la devolución a proveedor, que pasan al registro en el ticket #66 (`EXCEPCIONES`). El token del
  script de descarga de facturas guarda su huella, no un campo `token`: es otra cosa.
- **La marca de enviar una vez va con el campo del registro y con el script del botón**: la
  guarda pinta las pantallas protegidas que cada app declara en sus propias pruebas
  (`<app>/tests/pantallas_protegidas.py`, `tests.enviar_una_vez`) y comprueba que traen las tres
  cosas; en las demás plantillas, la marca, su parámetro y el script no se admiten. Proteger otra
  pantalla no cambia este archivo."""

import importlib
import sys

import pytest
from django import forms
from django.apps import apps
from django.db import models
from django.test.utils import isolate_apps

from cuentas import doble_envio
from tests.arquitectura import CAPAS
from tests.enviar_una_vez import (
    CAMPO_SIN_MARCA,
    FUERA_DEL_FORM,
    MARCA_SIN_CAMPO,
    NINGUNO,
    SIN_SCRIPT,
    declaradas,
    fuera_de_las_protegidas,
    plantillas,
    revisar,
)

DUENO = "cuentas.FormularioEnviado"
# Su token pasa al registro común en el ticket #66, que deja esta lista vacía.
EXCEPCIONES = {"compras.Pedido", "compras.DevolucionAProveedor"}


def tokens_de_formulario(modelos, excepciones=frozenset(EXCEPCIONES)) -> list[str]:
    """Los campos UUID llamados `token` de `modelos`, salvo los del registro y las excepciones."""
    return sorted(
        f"{modelo._meta.label}.{campo.name}"
        for modelo in modelos
        if modelo._meta.label != DUENO and modelo._meta.label not in excepciones
        for campo in modelo._meta.get_fields()
        if isinstance(campo, models.UUIDField) and campo.name == "token"
    )


def _modelos_del_repo() -> dict[str, type[models.Model]]:
    return {
        modelo._meta.label: modelo
        for app in CAPAS
        for modelo in apps.get_app_config(app).get_models()
    }


# Ningún modelo fuera del registro lleva un token de formulario.


def test_ningun_modelo_fuera_del_registro_lleva_un_token_de_formulario():
    assert tokens_de_formulario(_modelos_del_repo().values()) == []


@isolate_apps("almacen")
def test_un_modelo_con_un_campo_uuid_llamado_token_la_pone_roja():
    class SalidaConToken(models.Model):
        token = models.UUIDField(null=True, unique=True)
        folio = models.UUIDField(null=True)  # un UUID con otro nombre no es un token

        class Meta:
            app_label = "almacen"

        def __str__(self) -> str:
            return str(self.token)

    assert tokens_de_formulario([SalidaConToken]) == ["almacen.SalidaConToken.token"]


def test_las_excepciones_el_registro_y_el_token_del_script_no_la_ponen_roja():
    del_repo = _modelos_del_repo()
    excepciones = [del_repo[label] for label in sorted(EXCEPCIONES)]
    registro, del_script = del_repo[DUENO], del_repo["compras.TokenDelScript"]

    # Control: las excepciones y el registro sí llevan su token; fuera de la lista, roja.
    assert tokens_de_formulario(excepciones, excepciones=frozenset()) == [
        "compras.DevolucionAProveedor.token",
        "compras.Pedido.token",
    ]
    assert isinstance(registro._meta.get_field("token"), models.UUIDField)
    assert tokens_de_formulario([*excepciones, registro, del_script]) == []
    # El del script guarda su huella, no un campo `token`.
    assert {campo.name for campo in del_script._meta.get_fields()} >= {"huella"}


# La marca va con el campo del registro y con el script del botón.


@pytest.mark.django_db
@pytest.mark.parametrize("pantalla", declaradas(), ids=lambda pantalla: pantalla.nombre)
def test_cada_pantalla_protegida_trae_la_marca_el_campo_y_el_script(pantalla, request):
    respuesta = pantalla.abrir(request)

    assert respuesta.status_code == 200
    pintadas = {plantilla.name for plantilla in respuesta.templates}
    assert set(pantalla.plantillas) <= pintadas, "declara plantillas que la pantalla no pinta"
    assert revisar(respuesta.content.decode()) == []


class _DePrueba(doble_envio.ConToken):
    nota = forms.CharField(required=False)


def _pagina(*, marca: bool = True, campo: bool = True, script: bool = True) -> str:
    """Un formulario de prueba con el campo del registro, como lo pinta Django, y lo que se pida."""
    form = _DePrueba()
    return (
        f'<form method="post"{" data-enviar-una-vez" if marca else ""}>'
        f'{form["token"] if campo else ""}{form["nota"]}<button type="submit">Guardar</button>'
        "</form>" + ('<script src="/static/js/enviar-una-vez.js" defer></script>' if script else "")
    )


def test_la_marca_sin_el_campo_el_campo_sin_la_marca_o_sin_el_script_la_ponen_roja():
    assert revisar(_pagina()) == []

    (sin_campo, ninguno) = revisar(_pagina(campo=False))
    assert sin_campo.startswith(MARCA_SIN_CAMPO)
    assert ninguno == NINGUNO
    (sin_marca, ninguno) = revisar(_pagina(marca=False))
    assert sin_marca.startswith(CAMPO_SIN_MARCA)
    assert ninguno == NINGUNO
    assert revisar(_pagina(script=False)) == [SIN_SCRIPT]


def test_un_token_escrito_a_mano_no_es_el_campo_del_registro():
    a_mano = _pagina().replace(" data-token-del-registro", "")

    assert revisar(a_mano)[0].startswith(MARCA_SIN_CAMPO)


def test_la_marca_va_en_el_form():
    en_el_boton = _pagina() + '<div data-enviar-una-vez><button type="submit">Otro</button></div>'

    assert revisar(en_el_boton) == [f"{FUERA_DEL_FORM}: <div data-enviar-una-vez>"]


def test_una_pantalla_que_otra_app_declara_entra_sin_cambiar_la_guarda(tmp_path, monkeypatch):
    for carpeta in ("otra_app", "otra_app/tests", "sin_pantallas", "sin_pantallas/tests"):
        (tmp_path / carpeta).mkdir()
        (tmp_path / carpeta / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "otra_app" / "tests" / "pantallas_protegidas.py").write_text(
        "from tests.enviar_una_vez import Pantalla\n\n"
        "PANTALLAS = [Pantalla('la de otra app', ('otra_app/captura.html',), print)]\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(tmp_path)
    importlib.invalidate_caches()
    try:
        juntas = declaradas(tmp_path, ["otra_app", "sin_pantallas"])
    finally:
        for nombre in [n for n in sys.modules if n.startswith("otra_app")]:
            del sys.modules[nombre]

    assert [(p.nombre, p.plantillas) for p in juntas] == [
        ("la de otra app", ("otra_app/captura.html",))
    ]


# En las demás plantillas, la marca no se admite.


def test_la_marca_no_esta_fuera_de_las_plantillas_protegidas():
    protegidas = {plantilla for pantalla in declaradas() for plantilla in pantalla.plantillas}

    assert fuera_de_las_protegidas(plantillas(), protegidas) == []


def test_la_marca_su_parametro_o_el_script_en_otra_plantilla_la_ponen_roja():
    sinteticas = {
        "compras/nuevo_pedido.html": '<form method="post" data-enviar-una-vez>',
        "almacen/salida.html": '<form method="post" data-enviar-una-vez>',
        "almacen/traspaso.html": '{% include "_formulario.html" with enviar_una_vez=True %}',
        "pagos/pagos.html": "<script src=\"{% static 'js/enviar-una-vez.js' %}\" defer></script>",
        "avance/hoja.html": '{# sin data-enviar-una-vez: fija un valor #}<form method="post">',
    }

    hallados = fuera_de_las_protegidas(sinteticas, {"compras/nuevo_pedido.html"})

    assert [h.split(":")[0] for h in hallados] == [
        "almacen/salida.html",
        "almacen/traspaso.html",
        "pagos/pagos.html",
    ]


def test_lo_que_fija_un_valor_no_trae_la_marca():
    """La captura de avance, el saldo inicial de avance, la nómina semanal y lo contado en un
    conteo físico no duplican: no se protegen."""
    todas = plantillas()
    fijan = [
        "avance/hoja.html",
        "avance/partida.html",
        "avance/saldo_lote.html",
        "nomina/semanal.html",
        "almacen/conteo.html",
    ]

    assert set(fijan) <= set(todas)  # la guarda las revisa
    assert all("<form" in todas[nombre] for nombre in fijan)
    assert fuera_de_las_protegidas({nombre: todas[nombre] for nombre in fijan}, set()) == []
