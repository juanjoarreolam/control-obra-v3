"""Arriba de Avance de la obra, la vivienda y la urbanización se leen en cifras aparte (#429,
ADR 0024): la combinada no dice cuánto va de ninguna.

    vivienda      cinco partidas de $111 del Edificio 1, dos al 100: 40 % de $555. No entran los
                  tres edificios del sintético, $53,317.33.
    urbanización  dos áreas de $17,772.44 como partidas, al 100: 100 % de $35,544.89. No entra la
                  tercera, $17,772.44.

Juntas darían 99.1 % (35,766.89 de 36,099.89) y su promedio, 70 %.
"""

import re

import pytest
from django.urls import reverse

from avance.tests.utiles import OTRAS_DEL_EDIFICIO_1, con_diez_partidas, el_maistro
from cuentas.acciones import Accion
from cuentas.models import Rol
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def vivienda(obra, control, archivos_en_memoria):
    contenido = con_diez_partidas(OTRAS_DEL_EDIFICIO_1[:5])
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, i) for i in range(100, 105)]
    )
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        vigente.partidas(presupuesto)[:2],
        100,
        maistro=el_maistro(obra),
    )
    return presupuesto


@pytest.fixture
def urbanizacion(obra, control, archivos_en_memoria):
    presupuesto = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (10, 20)])
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        vigente.partidas(presupuesto),
        100,
        maistro=el_maistro(obra),
    )
    return presupuesto


def _html(client, obra, **consulta) -> str:
    respuesta = client.get(reverse("avance:obra", args=[obra.pk]), consulta)
    assert respuesta.status_code == 200
    return re.sub(r"\s+", " ", respuesta.content.decode())


def _cifra(html: str, tipo: str) -> str:
    return elemento(html, f"[data-cifra-de={tipo}]")


def test_sin_filtro_arriba_van_la_cifra_de_vivienda_y_la_de_urbanizacion_y_no_la_combinada(
    client, obra, control, vivienda, urbanizacion
):
    client.force_login(control)

    html = _html(client, obra)

    de_vivienda = elemento(_cifra(html, "vivienda"), "[data-avance-fisico]")
    assert ">40 %<" in de_vivienda and "de $555.00" in de_vivienda
    assert ">Avance físico de vivienda<" in _cifra(html, "vivienda")
    de_urbanizacion = elemento(_cifra(html, "urbanizacion"), "[data-avance-fisico]")
    assert ">100 %<" in de_urbanizacion and "de $35,544.89" in de_urbanizacion
    assert ">Avance físico de urbanización<" in _cifra(html, "urbanizacion")
    # Negativa: ni otra cifra arriba, ni la combinada, ni su importe, ni su título.
    assert len(elementos(html, "[data-avance-fisico]")) == 2
    assert "99.1 %" not in html and "70 %" not in html
    assert "$36,099.89" not in html
    assert "Avance físico de la obra" not in html


def test_la_lista_de_presupuestos_sigue_con_cada_uno_y_su_porcentaje(
    client, obra, control, vivienda, urbanizacion
):
    client.force_login(control)

    lista = elemento(_html(client, obra), "[data-presupuestos]")

    assert vivienda.nombre in lista and ">40 %<" in lista and "de $555.00" in lista
    assert urbanizacion.nombre in lista and ">100 %<" in lista and "de $35,544.89" in lista


def test_la_lista_de_presupuestos_dice_el_tipo_de_cada_uno_y_los_lotes_del_de_vivienda(
    client, obra, control, vivienda, urbanizacion
):
    """El de urbanización se llama «Urbanización sintética»: el tipo va tras el nombre, no basta
    con que la palabra salga en el renglón."""
    client.force_login(control)

    lista = elemento(_html(client, obra), "[data-presupuestos]")

    de_vivienda = elemento(lista, f"[data-presupuesto={vivienda.pk}]")
    assert f"{vivienda.nombre} · Vivienda<" in de_vivienda and ">3 lotes<" in de_vivienda
    de_urbanizacion = elemento(lista, f"[data-presupuesto={urbanizacion.pk}]")
    assert "Urbanización sintética · Urbanización<" in de_urbanizacion
    assert "sin lotes" not in lista and "lote" not in de_urbanizacion


QUE_NO_ENTRA = "no entra en el %: lo que ninguna partida de"


def test_cada_cifra_avisa_con_su_importe_lo_que_no_entra_en_ella(
    client, obra, control, vivienda, urbanizacion
):
    client.force_login(control)

    html = _html(client, obra)

    aviso = elemento(_cifra(html, "vivienda"), "[data-no-entra]")
    assert f"$53,317.33 del importe {QUE_NO_ENTRA}" in aviso
    aviso = elemento(_cifra(html, "urbanizacion"), "[data-no-entra]")
    assert f"$17,772.44 del importe {QUE_NO_ENTRA}" in aviso
    # Negativa: lo de las dos junto.
    assert "$71,089.78" not in html


def test_quien_no_ve_costos_lee_los_dos_avisos_y_las_dos_cifras_sin_monto(
    client, obra, vivienda, urbanizacion
):
    rol = Rol.objects.get(clave="residente")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    client.force_login(residente)

    html = _html(client, obra)

    for tipo, porcentaje in [("vivienda", "40 %"), ("urbanizacion", "100 %")]:
        cifra = _cifra(html, tipo)
        assert f">{porcentaje}<" in elemento(cifra, "[data-avance-fisico]"), tipo
        aviso = elemento(cifra, "[data-no-entra]")
        assert "Hay conceptos que no entran en el %" in aviso, tipo
        assert "$" not in cifra, tipo


def test_la_cifra_que_lo_cubre_todo_no_avisa_aunque_la_otra_si(client, obra, control, urbanizacion):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    # Muros y Cimentación, con sus réplicas: cubren los tres edificios.
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    client.force_login(control)

    html = _html(client, obra)

    assert "data-no-entra" not in _cifra(html, "vivienda")
    # Control: la de urbanización sí avisa, y la de vivienda sí salió.
    assert "$17,772.44" in elemento(_cifra(html, "urbanizacion"), "[data-no-entra]")
    assert ">0 %<" in elemento(_cifra(html, "vivienda"), "[data-avance-fisico]")


def test_una_obra_solo_de_vivienda_dice_esa_cifra_sin_la_de_urbanizacion(
    client, obra, control, vivienda
):
    client.force_login(control)

    html = _html(client, obra)

    assert ">40 %<" in elemento(_cifra(html, "vivienda"), "[data-avance-fisico]")
    assert 'data-cifra-de="urbanizacion"' not in html
    assert "Avance físico de urbanización" not in html
    assert len(elementos(html, "[data-avance-fisico]")) == 1


def test_una_obra_solo_de_urbanizacion_dice_esa_cifra_sin_la_de_vivienda(
    client, obra, control, urbanizacion
):
    client.force_login(control)

    html = _html(client, obra)

    assert ">100 %<" in elemento(_cifra(html, "urbanizacion"), "[data-avance-fisico]")
    assert 'data-cifra-de="vivienda"' not in html
    assert "Avance físico de vivienda" not in html
    assert len(elementos(html, "[data-avance-fisico]")) == 1


def test_con_un_filtro_solo_sale_la_de_vivienda_con_el_titulo_de_lo_filtrado(
    client, obra, control, vivienda, urbanizacion
):
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    edificio_1 = next(lote for lote in vigente.lotes(vivienda) if lote.nombre.endswith("1"))
    ficha_del_lote.cambiar(edificio_1, manzana=None, etapa=primera)
    client.force_login(control)

    html = _html(client, obra, etapa=primera.pk)

    cifra = _cifra(html, "vivienda")
    assert ">Avance físico de la Primera etapa<" in cifra
    assert ">40 %<" in elemento(cifra, "[data-avance-fisico]")
    assert 'data-cifra-de="urbanizacion"' not in html
    assert "Avance físico de urbanización" not in html
    assert "Avance físico de vivienda" not in html
    assert len(elementos(html, "[data-avance-fisico]")) == 1


def test_con_un_filtro_una_obra_solo_de_urbanizacion_no_dice_ninguna_cifra(
    client, obra, control, urbanizacion
):
    client.force_login(control)

    html = _html(client, obra, etapa=ficha_del_lote.SIN)

    assert "data-avance-fisico" not in html
    # Control: la pantalla explica por qué, y sin filtro la cifra sí sale.
    assert "no tiene presupuestos con lotes" in elemento(html, "[data-sin-presupuestos]")
    assert ">100 %<" in elemento(_html(client, obra), "[data-avance-fisico]")
