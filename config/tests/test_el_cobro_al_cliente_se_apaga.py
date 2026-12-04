"""El interruptor «Cobro al cliente» (`settings.COBRO_AL_CLIENTE`, #487).

Apagado, a quien tiene todos los permisos no le salen las ligas de los contratos con el cliente,
del programa de entregas ni de los firmantes, y cada ruta de `cobro` y del programa de entregas
responde 404. Encendido (como corre la suite), las mismas rutas abren. Apagar y volver a encender
no borra nada: el contrato, su estimación emitida y la fecha de entrega se ven igual que antes.
Sin la variable, apagado: `render.yaml` no la define.

Los datos: un contrato con un anticipo, una estimación emitida con su plano y su foto, y otra en
borrador con una deducción y una foto; un lote con su fecha de entrega comprometida.
"""

import datetime
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.urls import URLPattern, reverse

import archivos
from cobro import borradores, contratos
from cobro import urls as urls_de_cobro
from cobro.models import FotoDeLaEstimacion, TipoDeRenglon
from cobro.tests.imagenes import foto
from cobro.tests.utiles import a_mano, contrato, emitir
from cuentas.acciones import ACCIONES_DE_ROL
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from programa import entregas, views_entregas
from programa import urls as urls_del_programa
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

ENTREGA = datetime.date(2027, 3, 26)
_CSRF = re.compile(r'name="csrfmiddlewaretoken" value="[^"]+"')


@dataclass
class Cobro:
    obra: object
    lote: object
    contrato: object
    anticipo: object
    concepto: object
    emitida: object
    borrador: object
    foto: object
    renglon: object
    con_todo: object

    def pk(self, patron: URLPattern) -> int:
        """El registro de la ruta, por el primer tramo de su ruta («contrato/…»). Las de la
        estimación van al borrador, salvo cancelar, que es de una emitida."""
        if patron.name == "cancelar":
            return self.emitida.pk
        return {
            "obra": self.obra.pk,
            "contrato": self.contrato.pk,
            "anticipo": self.anticipo.pk,
            "plano": self.contrato.planos.get().pk,
            "concepto": self.concepto.pk,
            "estimacion": self.borrador.pk,
            "foto-de-estimacion": self.foto.pk,
            "renglon-de-caratula": self.renglon.pk,
        }[str(patron.pattern).split("/")[0]]


@pytest.fixture
def cobro(archivos_en_memoria):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    lote = vigente.lotes(prototipo_de_cuatro_niveles(obra, control, edificios=3))[0]

    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, [lote])
    anticipo = contratos.agregar_anticipo(
        elegido, numero="ANT-1", fecha=datetime.date(2026, 10, 5), monto=D("1250000")
    )
    banqueta = a_mano(elegido, control, precio=D("987654.32"))

    emitida = borradores.crear(control, elegido)
    borradores.a_mano(emitida, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    emitir(emitida)

    borrador = borradores.crear(control, elegido)
    borradores.a_mano(borrador, banqueta, volumen=D("2"), renglones=[("Calle Roble", D("2"))])
    de_la_banqueta = FotoDeLaEstimacion.objects.create(
        estimacion=borrador,
        concepto=banqueta,
        clave=archivos.guardar("fotos/", foto(), "image/jpeg"),
    )
    deduccion = borradores.agregar_renglon(
        borrador, TipoDeRenglon.DEDUCCION, texto="Limpieza de la calle", monto=D("4321.09")
    )
    entregas.comprometer(control, elegido, [lote], ENTREGA)

    con_todo = con_rol(crear_administrador(), crear_usuario("con-todo"), None, *ACCIONES_DE_ROL)
    con_todo.es_administrador = True  # los firmantes son del administrador
    con_todo.save()
    return Cobro(
        obra=obra,
        lote=lote,
        contrato=elegido,
        anticipo=anticipo,
        concepto=banqueta,
        emitida=emitida,
        borrador=borrador,
        foto=de_la_banqueta,
        renglon=deduccion,
        con_todo=con_todo,
    )


def _url(namespace: str, patron: URLPattern, cobro: Cobro) -> str:
    """La ruta con registros de verdad: encendido, ninguna responde 404 por falta de datos."""
    otros = {"obra_pk": cobro.obra.pk, "concepto_pk": cobro.concepto.pk, "lote_pk": cobro.lote.pk}
    kwargs = {
        nombre: cobro.pk(patron) if nombre == "pk" else otros[nombre]
        for nombre in patron.pattern.converters
    }
    return reverse(f"{namespace}:{patron.name}", kwargs=kwargs)


def _apagables(cobro: Cobro) -> list[str]:
    """Todas las rutas de `cobro` y las del programa de entregas (`programa.views_entregas`)."""
    del_programa = [
        p for p in urls_del_programa.urlpatterns if p.callback.__module__ == views_entregas.__name__
    ]
    return [_url("cobro", p, cobro) for p in urls_de_cobro.urlpatterns] + [
        _url("programa", p, cobro) for p in del_programa
    ]


def _ligas(cobro: Cobro) -> dict[str, str]:
    return {
        "Contratos": reverse("cobro:contratos", args=[cobro.obra.pk]),
        "Programa de entregas": reverse("programa:entregas_de_la_obra", args=[cobro.obra.pk]),
        "Firmantes": reverse("cobro:todos_los_firmantes"),
    }


def _controles(cobro: Cobro) -> dict[str, str]:
    return {
        "Programa semanal": reverse("programa:obra", args=[cobro.obra.pk]),
        "Avance": reverse("avance:obra", args=[cobro.obra.pk]),
    }


def _menu(client, cobro: Cobro) -> str:
    respuesta = client.get(reverse("obras:obra", args=[cobro.obra.pk]))
    assert respuesta.status_code == 200
    return elemento(respuesta.text, "#menu")


def test_apagado_quien_tiene_todos_los_permisos_no_ve_sus_ligas_ni_abre_sus_pantallas(
    client, settings, cobro
):
    settings.COBRO_AL_CLIENTE = False
    client.force_login(cobro.con_todo)
    menu = _menu(client, cobro)
    apagables = _apagables(cobro)

    assert [texto for texto, url in _ligas(cobro).items() if f'href="{url}"' in menu] == []
    assert len(apagables) == len(urls_de_cobro.urlpatterns) + 4
    assert {url: client.get(url).status_code for url in apagables} == dict.fromkeys(apagables, 404)
    assert {url: client.post(url).status_code for url in apagables} == dict.fromkeys(apagables, 404)
    # El control: en la misma sesión, el programa semanal y el avance salen y abren.
    for url in _controles(cobro).values():
        assert f'href="{url}"' in menu
        assert client.get(url).status_code == 200


def test_encendido_sus_ligas_salen_y_sus_pantallas_abren(client, settings, cobro):
    """El control de la de arriba: con los mismos datos, encendido, nada responde 404."""
    assert settings.COBRO_AL_CLIENTE  # la suite corre encendida (conftest.py)
    client.force_login(cobro.con_todo)
    menu = _menu(client, cobro)
    apagables = _apagables(cobro)

    assert [texto for texto, url in _ligas(cobro).items() if f'href="{url}"' not in menu] == []
    assert [url for url in apagables if client.get(url).status_code == 404] == []


def _cobro_al_cliente_de_los_settings(**entorno: str) -> str:
    """`settings.COBRO_AL_CLIENTE` como sale de `config/settings.py` en otro proceso, con el
    entorno de hoy sin la variable, más `entorno`, y sin el `.env` local: como en Render."""
    sin_la_variable = {k: v for k, v in os.environ.items() if k != "COBRO_AL_CLIENTE"}
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            "import dotenv; dotenv.load_dotenv = lambda *a, **k: False; "
            "from config import settings; print(settings.COBRO_AL_CLIENTE)",
        ],
        cwd=django_settings.BASE_DIR,
        env={**sin_la_variable, **entorno},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    return resultado.stdout.strip()


def test_produccion_queda_apagada_porque_render_no_lo_define():
    render = (Path(django_settings.BASE_DIR) / "render.yaml").read_text(encoding="utf-8")

    assert "COBRO_AL_CLIENTE" not in render
    assert _cobro_al_cliente_de_los_settings() == "False"
    # El control: definido, lo enciende.
    assert _cobro_al_cliente_de_los_settings(COBRO_AL_CLIENTE="1") == "True"


def test_apagar_y_volver_a_encender_muestra_lo_ya_capturado_igual(client, settings, cobro):
    client.force_login(cobro.con_todo)
    pantallas = {
        "el contrato": (reverse("cobro:contrato", args=[cobro.contrato.pk]), "ANT-1"),
        "la estimación emitida": (
            reverse("cobro:estimacion", args=[cobro.emitida.pk]),
            "Calle Pino",
        ),
        "la fecha de entrega": (
            reverse("programa:entregas", args=[cobro.contrato.pk]),
            "26/03/2027",
        ),
    }

    def contenidos() -> dict[str, str]:
        vistos = {}
        for que, (url, _) in pantallas.items():
            respuesta = client.get(url)
            assert respuesta.status_code == 200, que
            vistos[que] = _CSRF.sub("", elemento(respuesta.text, "#contenido"))
        return vistos

    antes = contenidos()
    settings.COBRO_AL_CLIENTE = False
    apagadas = {que: client.get(url).status_code for que, (url, _) in pantallas.items()}
    settings.COBRO_AL_CLIENTE = True

    assert apagadas == dict.fromkeys(pantallas, 404)
    assert contenidos() == antes
    # El control: lo que se compara trae lo capturado.
    assert [que for que, (_, dato) in pantallas.items() if dato not in antes[que]] == []
