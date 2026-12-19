"""Las fotos de una captura de avance se confirman con el almacenamiento antes del candado de la
obra (spec #792): con la obra bloqueada no se llama a la red. Los rechazos salen con el mismo
texto y en el mismo orden que cuando se confirmaban bajo él.

Hoy es el martes 20/10/2026. En la obra sintética (`compras.tests.utiles.arboleda`) cada
«Entrega de Edificio n» es un lote con «Muros» y «Cimentación», todas en 0."""

import datetime
import re

import pytest
from django.urls import reverse

import archivos
from avance import capturas, saldo_inicial
from avance.models import CapturaDeAvance, FotoDeAvance
from avance.tests.rejilla import en_porcentaje
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from tests.consultas import alrededor_del_candado, anotar_consultas
from tests.elementos import elemento, texto
from tests.fotos_de_avance import foto_de_avance

pytestmark = pytest.mark.django_db

HOY = datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC)  # martes, 9 h en México

SIN_ALMACENAMIENTO = (
    "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."
)
YA_USADA = "Esa foto ya se usó en otra captura: toma una nueva."
DOS_VECES = "Esa foto va dos veces: quita una."
VENCIDA = "La foto se subió hace más de un día: vuelve a tomarla."


@pytest.fixture(autouse=True)
def _martes(time_machine):
    time_machine.move_to(HOY, tick=False)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def chuy(g):
    return el_maistro(g.obra)


@pytest.fixture
def vieja(g, time_machine, archivos_en_memoria):
    """La ficha de una foto subida hace un día y un minuto."""
    time_machine.move_to(HOY - datetime.timedelta(days=1, minutes=1), tick=False)
    ficha = foto_de_avance(archivos_en_memoria, g.obra)
    time_machine.move_to(HOY, tick=False)
    return ficha


def _capturar(g, partida, paso, fotos, **opciones):
    return capturas.capturar(g.residente, g.obra, [partida], paso, fotos=fotos, **opciones)


def _rechazo(g, partida, paso, fotos, **opciones) -> str:
    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        _capturar(g, partida, paso, fotos, **opciones)
    return str(rechazo.value)


def _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch) -> list[str]:
    """Las claves por las que se le pregunta al almacenamiento desde ahora, en su orden: cada
    una es una consulta por la red (un HEAD), responda o no."""
    consultadas = []
    existe = archivos_en_memoria.existe

    def contada(clave):
        consultadas.append(clave)
        return existe(clave)

    monkeypatch.setattr(archivos_en_memoria, "existe", contada)
    return consultadas


def _mandar(client, g, pantalla: str, partida, datos: dict):
    """El POST de la captura de la `partida` desde la hoja de su lote o desde su pantalla."""
    client.force_login(g.residente)
    if pantalla == "hoja":
        url = reverse("avance:lote", args=[g.presupuesto.pk, partida.lote_id])
        demas = {campo: valor for campo, valor in datos.items() if campo != "paso"}
        return client.post(url, en_porcentaje([partida], datos["paso"], **demas))
    return client.post(reverse("avance:partida", args=[partida.pk]), datos)


# Con la obra bloqueada no se consulta el almacenamiento.


def test_las_fotos_se_confirman_antes_del_candado_y_su_reuso_se_revisa_despues(
    g, chuy, archivos_en_memoria, monkeypatch
):
    fichas = [foto_de_avance(archivos_en_memoria, g.obra) for _ in range(3)]
    confirmar = archivos.confirmar
    esperadas = [confirmar(ficha, capturas.prefijo_de_fotos(g.obra)) for ficha in fichas]
    confirmaciones = []  # cuántas consultas iban anotadas al llamar a cada una

    with anotar_consultas() as consultas:

        def anotada(*args, **kwargs):
            confirmaciones.append(len(consultas))
            return confirmar(*args, **kwargs)

        monkeypatch.setattr(archivos, "confirmar", anotada)
        (captura,) = _capturar(g, g.muros(1), 50, fichas, maistro=chuy)

    antes, despues = alrededor_del_candado(consultas)
    assert len(confirmaciones) == 3
    assert all(anotadas <= len(antes) for anotadas in confirmaciones)

    def de_reuso(lista):
        tabla = FotoDeAvance._meta.db_table
        return [c for c in lista if c.sql.startswith("SELECT") and f'"{tabla}"."clave"' in c.sql]

    assert len(de_reuso(despues)) == 3
    assert de_reuso(antes) == []
    # Control: la captura guarda las 3 claves.
    assert sorted(f.clave for f in captura.fotos.all()) == sorted(esperadas)


# Los rechazos salen con el mismo texto y en el mismo orden que cuando se confirmaban bajo el
# candado.


def test_con_una_foto_vieja_sin_maistro_pide_el_maistro(g, vieja):
    assert _rechazo(g, g.muros(1), 50, [vieja]) == "Elige el maistro mayor que hizo el trabajo."


def test_con_una_foto_vieja_y_el_saldo_abierto_rechaza_por_el_saldo(g, chuy, vieja):
    control = crear_usuario("control-del-saldo")
    asignar(control, "control-de-obra", g.obra)
    saldo_inicial.abrir(control, g.obra)

    assert _rechazo(g, g.muros(1), 50, [vieja], maistro=chuy) == (
        "Control de obra está capturando el saldo inicial de avance de la obra: nadie captura "
        "avance hasta que lo cierre."
    )


def test_con_una_foto_vieja_bajar_sin_motivo_pide_el_motivo(g, chuy, vieja, archivos_en_memoria):
    muros = g.muros(1)
    _capturar(g, muros, 50, [foto_de_avance(archivos_en_memoria, g.obra)], maistro=chuy)

    rechazo = _rechazo(g, muros, 25, [vieja], maistro=chuy)

    assert rechazo == f"Para bajar «{muros}» de 50 a 25 % escribe el motivo."


def test_con_una_foto_vieja_el_mismo_paso_no_crea_nada_ni_rechaza(
    g, chuy, vieja, archivos_en_memoria
):
    muros = g.muros(1)
    _capturar(g, muros, 50, [foto_de_avance(archivos_en_memoria, g.obra)], maistro=chuy)

    assert _capturar(g, muros, 50, [vieja], maistro=chuy) == []
    assert CapturaDeAvance.objects.count() == 1


def test_con_el_maistro_y_subiendo_la_foto_vieja_se_rechaza(g, chuy, vieja):
    assert _rechazo(g, g.muros(1), 50, [vieja], maistro=chuy) == VENCIDA
    assert not CapturaDeAvance.objects.exists()
    assert not FotoDeAvance.objects.exists()


def test_la_segunda_foto_sin_terminar_de_subirse_se_rechaza(g, chuy, archivos_en_memoria):
    subida = archivos.subida(capturas.prefijo_de_fotos(g.obra), "image/jpeg", 100)  # sin el PUT
    fichas = [foto_de_avance(archivos_en_memoria, g.obra), subida.ficha]

    assert _rechazo(g, g.muros(1), 50, fichas, maistro=chuy) == (
        "La foto no terminó de subirse: vuelve a intentarlo."
    )
    assert not CapturaDeAvance.objects.exists()


def test_la_misma_ficha_dos_veces_se_rechaza(g, chuy, archivos_en_memoria):
    ficha = foto_de_avance(archivos_en_memoria, g.obra)

    assert _rechazo(g, g.muros(1), 50, [ficha, ficha], maistro=chuy) == DOS_VECES


def test_con_el_almacenamiento_caido_se_consulta_una_vez_y_no_se_captura(
    g, chuy, archivos_en_memoria, monkeypatch
):
    fichas = [foto_de_avance(archivos_en_memoria, g.obra) for _ in range(3)]
    consultadas = _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch)
    archivos_en_memoria.caido = True

    assert _rechazo(g, g.muros(1), 50, fichas, maistro=chuy) == SIN_ALMACENAMIENTO
    assert len(consultadas) == 1
    assert not CapturaDeAvance.objects.exists()


# La petición entera, no solo la captura: tras el rechazo del almacenamiento, la pantalla no le
# vuelve a preguntar por las fotos para pintarlas (con él colgado, cada consulta son unos 30 s).


@pytest.mark.parametrize("pantalla", ["hoja", "partida"])
def test_con_el_almacenamiento_caido_la_peticion_lo_consulta_una_vez_y_vuelve_sin_las_fotos(
    client, g, chuy, archivos_en_memoria, monkeypatch, pantalla
):
    muros = g.muros(1)
    fichas = [foto_de_avance(archivos_en_memoria, g.obra) for _ in range(3)]
    consultadas = _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch)
    archivos_en_memoria.caido = True

    respuesta = _mandar(
        client, g, pantalla, muros, {"paso": "50", "maistro": chuy.pk, "foto": fichas}
    )

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-rechazo]")) == SIN_ALMACENAMIENTO
    assert len(consultadas) == 1
    assert not CapturaDeAvance.objects.exists()
    # Las fotos no vuelven: sin el almacenamiento no se sabe cuáles sirven.
    assert 'name="foto"' not in elemento(respuesta.text, "[data-vistas]")


@pytest.mark.parametrize("pantalla", ["hoja", "partida"])
def test_control_con_el_almacenamiento_sano_el_rechazo_vuelve_con_las_fotos_subidas(
    client, g, archivos_en_memoria, monkeypatch, pantalla
):
    muros = g.muros(1)
    fichas = [foto_de_avance(archivos_en_memoria, g.obra) for _ in range(3)]

    respuesta = _mandar(client, g, pantalla, muros, {"paso": "50", "foto": fichas})  # sin maistro

    assert texto(elemento(respuesta.text, "[data-rechazo]")) == (
        "Elige el maistro mayor que hizo el trabajo."
    )
    vistas = elemento(respuesta.text, "[data-vistas]")
    assert [f'name="foto" value="{ficha}"' in vistas for ficha in fichas] == [True] * 3


@pytest.mark.parametrize("pantalla", ["hoja", "partida"])
@pytest.mark.parametrize(
    ("distintas", "veces", "vuelven"), [(1, 300, 1), (5, 1, 5), (6, 1, 5), (12, 2, 5)]
)
def test_tras_un_rechazo_se_consulta_cada_foto_una_vez_y_a_lo_mas_las_que_lleva_una_captura(
    client, g, archivos_en_memoria, monkeypatch, pantalla, distintas, veces, vuelven
):
    fichas = [foto_de_avance(archivos_en_memoria, g.obra) for _ in range(distintas)]
    consultadas = _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch)

    # Más de 100 %: se rechaza antes de que la captura pregunte por las fotos.
    respuesta = _mandar(client, g, pantalla, g.muros(1), {"paso": "101", "foto": fichas * veces})

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-rechazo]"))
    assert len(consultadas) == vuelven
    vistas = elemento(respuesta.text, "[data-vistas]")
    assert re.findall(r'name="foto" value="([^"]*)"', vistas) == fichas[:vuelven]


def test_la_primera_ya_usada_y_la_segunda_vieja_rechaza_por_la_usada(
    g, chuy, vieja, archivos_en_memoria
):
    usada = foto_de_avance(archivos_en_memoria, g.obra)
    _capturar(g, g.muros(2), 50, [usada], maistro=chuy)

    assert _rechazo(g, g.muros(1), 50, [usada, vieja], maistro=chuy) == YA_USADA
    assert CapturaDeAvance.objects.count() == 1


def test_la_misma_ficha_dos_veces_y_una_tercera_vieja_rechaza_por_la_repetida(
    g, chuy, vieja, archivos_en_memoria
):
    ficha = foto_de_avance(archivos_en_memoria, g.obra)

    assert _rechazo(g, g.muros(1), 50, [ficha, ficha, vieja], maistro=chuy) == DOS_VECES


def test_la_primera_vieja_y_la_segunda_ya_usada_rechaza_por_la_vieja(
    g, chuy, vieja, archivos_en_memoria
):
    usada = foto_de_avance(archivos_en_memoria, g.obra)
    _capturar(g, g.muros(2), 50, [usada], maistro=chuy)

    assert _rechazo(g, g.muros(1), 50, [vieja, usada], maistro=chuy) == VENCIDA
