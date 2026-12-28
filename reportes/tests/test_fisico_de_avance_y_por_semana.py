"""El % físico es la misma cuenta en Avance y en «Por semana» (#412, enmienda del ADR 0016 y
«% físico» en `CONTEXT.md`): el importe de Opus de cada partida, sin la bolsa, por su paso, entre
ese mismo importe. En una obra solo de vivienda es la misma cifra; con urbanización, Avance las lee
aparte y «Por semana» las junta, rotulada como de la obra (#429, ADR 0024). El % de costo sigue
siendo real entre el presupuesto total: la explosión sin `(%)mo` más la bolsa al centavo.

Sin `(%)mo`, Muros 4,440 y Cimentación 13,332.4444 en cada edificio; con ella, 4,536 y 13,360.80.
`distintas` deja la Cimentación del Edificio 3 sin partida, así que:

    importe de las partidas  3 × 4,440 + 2 × 13,332.4444 = 39,984.8888
    sin partida              13,332.4444
    bolsa                    374.40288, al centavo 374.40
    explosión entera         53,691.73608
    presupuesto total        53,691.7332    con la bolsa al centavo
"""

import datetime
import re
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.urls import reverse

from avance.tests.utiles import MURO_DE_BLOCK_1, el_maistro
from compras.tests.utiles import arboleda
from nomina import previa
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    de_otro_archivo,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes import costo
from reportes.tests import test_costo as base
from reportes.tests.test_excel import _bloque, _filas, _libro
from tests.elementos import elemento, elementos, texto, texto_corrido
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy = base._hoy

PRESUPUESTO_TOTAL = D("53691.7332")
DIA_DE_LA_PREVIA = datetime.date(2026, 9, 30)
BASE_DE_LOS_PORCENTAJES = (
    "El % físico de la obra es el ganado entre el importe de las partidas de control, sin la "
    "bolsa, $39,984.89: la misma cuenta de Avance. El % de costo es el real entre el presupuesto "
    "total de la versión vigente con la bolsa de la obra al centavo, $53,691.73."
)


def _capturar(g, archivos_en_memoria, partida, paso) -> None:
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [partida], paso, maistro=el_maistro(g.obra)
    )


def _sin_la_cimentacion_del_3():
    g = arboleda()
    partidas.quitar(get_user_model().objects.get(username="control"), g.cimentacion(3))
    return g


@pytest.fixture
def distintas(archivos_en_memoria):
    """Muros al 100, 75 y 25 % y la Cimentación del 1 al 25 %: 12,213.1111 ganados."""
    g = _sin_la_cimentacion_del_3()
    _capturar(g, archivos_en_memoria, g.muros(1), 100)
    _capturar(g, archivos_en_memoria, g.muros(2), 75)
    _capturar(g, archivos_en_memoria, g.muros(3), 25)
    _capturar(g, archivos_en_memoria, g.cimentacion(1), 25)
    return g


def _de_avance(client, g) -> str:
    html = client.get(reverse("avance:obra", args=[g.obra.pk])).text
    return re.search(r">([\d.]+ %)<", elemento(html, "[data-avance-fisico]")).group(1)


def _bajo_el_titulo(client, g) -> dict[str, str]:
    """El avance físico que dice cada vista del reporte de costo bajo su título."""
    return {
        vista: texto(
            elemento(
                elemento(
                    client.get(reverse(f"reportes:{vista}", args=[g.obra.pk])).text,
                    "[data-en-un-renglon]",
                ),
                "[data-avance]",
            )
        )
        for vista in ("obra", "partidas", "semanas")
    }


def _ultima_de_por_semana(client, g) -> str:
    html = client.get(reverse("reportes:semanas", args=[g.obra.pk])).text
    return elementos(html, "[data-fila-de-semana]")[-1]


def _fisico_de_por_semana(client, g) -> str:
    return re.sub(r"<[^>]+>", "", elemento(_ultima_de_por_semana(client, g), "[data-fisico]"))


def test_avance_y_la_ultima_fila_de_por_semana_dan_la_misma_cifra(client, distintas):
    client.force_login(distintas.direccion)

    # 12,213.1111 / 39,984.8888. Con la bolsa arriba y abajo, Avance decía 30.8 %
    # (12,412.20 / 40,329.60); entre la explosión entera, el reporte decía 22.7 %.
    assert _de_avance(client, distintas) == "30.5 %"
    assert _fisico_de_por_semana(client, distintas) == "30.5 %"
    # Y la misma bajo el título de las tres vistas del reporte.
    assert set(_bajo_el_titulo(client, distintas).values()) == {"Avance físico 30.5 %"}


def test_por_semana_junta_la_vivienda_y_la_urbanizacion_que_avance_lee_aparte(
    client, archivos_en_memoria
):
    """Vivienda: Muros del 1 al 100, 4,440 de 53,317.33. Urbanización: un área de 17,772.44, al
    100. Juntas: 22,212.44 de 71,089.78."""
    g = arboleda()
    _capturar(g, archivos_en_memoria, g.muros(1), 100)
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo()).presupuesto
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 10)])
    (area,) = vigente.partidas(urbanizacion)
    _capturar(g, archivos_en_memoria, area, 100)
    client.force_login(g.direccion)

    avance = client.get(reverse("avance:obra", args=[g.obra.pk])).text
    del_excel = _filas(_libro(client.get(reverse("reportes:semanas_excel", args=[g.obra.pk]))))

    de_vivienda = elemento(avance, "[data-cifra-de=vivienda]")
    assert ">8.3 %<" in elemento(de_vivienda, "[data-avance-fisico]")
    de_urbanizacion = elemento(avance, "[data-cifra-de=urbanizacion]")
    assert ">100 %<" in elemento(de_urbanizacion, "[data-avance-fisico]")
    assert _fisico_de_por_semana(client, g) == "31.2 %"
    assert D(str(_bloque(del_excel, "Semana del")[-1][7])) == D("31.2")


def test_la_columna_y_su_nota_dicen_que_el_fisico_es_de_la_obra_en_pantalla_y_en_excel(
    client, distintas
):
    client.force_login(distintas.direccion)

    html = client.get(reverse("reportes:semanas", args=[distintas.obra.pk])).text
    del_excel = _filas(
        _libro(client.get(reverse("reportes:semanas_excel", args=[distintas.obra.pk])))
    )

    assert ">% físico de la obra<" in elemento(html, "[data-columna-del-fisico]")
    # En el celular, la columna se lee en la etiqueta de cada fila.
    assert 'data-etiqueta="% físico de la obra"' in elementos(html, "[data-fisico]")[-1]
    assert del_excel[0][7] == "% físico de la obra"
    # De dónde sale cada porcentaje, con sus importes. Que Avance lee aparte la vivienda y la
    # urbanización ya no va aquí, donde salía también en una obra de un solo tipo: lo dice el
    # rótulo bajo el título, solo con los dos (#525).
    assert texto(elemento(html, "[data-base-de-los-porcentajes]")) == BASE_DE_LOS_PORCENTAJES
    (de_la_base,) = [n for n in _notas_del_excel(client, distintas) if "El % físico" in n]
    assert de_la_base == BASE_DE_LOS_PORCENTAJES


def test_con_todas_las_partidas_al_100_las_dos_dicen_100(client, archivos_en_memoria):
    g = _sin_la_cimentacion_del_3()
    for partida in (g.muros(1), g.muros(2), g.muros(3), g.cimentacion(1), g.cimentacion(2)):
        _capturar(g, archivos_en_memoria, partida, 100)
    client.force_login(g.direccion)

    assert _de_avance(client, g) == "100 %"
    assert _fisico_de_por_semana(client, g) == "100.0 %"
    # Control: el de costo no se volvió el físico; sin costo real, sigue en cero.
    assert ">0.0 %<" in elemento(_ultima_de_por_semana(client, g), "[data-de-costo]")


def test_a_la_mitad_de_una_decima_las_tres_redondean_hacia_arriba(client, archivos_en_memoria):
    """Cuatro lotes de igual importe con uno al 25 %: 6.25 % justo."""
    obra = crear_obra()
    control, direccion = crear_usuario("control"), crear_usuario("direccion")
    asignar(control, "control-de-obra", obra)
    asignar(direccion, "direccion", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=4)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, MURO_DE_BLOCK_1)])
    primera, *otras = vigente.partidas(presupuesto)
    assert len(otras) == 3
    g = SimpleNamespace(obra=obra, residente=control)
    _capturar(g, archivos_en_memoria, primera, 25)
    client.force_login(direccion)

    filas = _filas(_libro(client.get(reverse("reportes:semanas_excel", args=[obra.pk]))))

    assert _de_avance(client, g) == "6.3 %"
    assert _fisico_de_por_semana(client, g) == "6.3 %"
    assert D(str(_bloque(filas, "Semana del")[-1][7])) == D("6.3")


@pytest.mark.parametrize(
    ("real", "se_lee"),
    [
        ("99960.00", "0.0 %"),  # -0.04
        ("100040.00", "0.0 %"),
        ("100000.00", "0.0 %"),
        ("99940.00", "\N{MINUS SIGN}0.1 %"),  # -0.06
        ("99950.00", "\N{MINUS SIGN}0.1 %"),  # -0.05, la mitad
        ("100060.00", "+0.1 %"),
        ("106250.00", "+6.3 %"),
    ],
)
def test_la_desviacion_que_redondea_a_cero_va_sin_signo(real, se_lee):
    renglon = costo.RenglonDelCosto("Materiales y equipo", D("0"), D("100000.00"), D(real))

    plantilla = Template("{% load reporte %}{{ r.desviacion|desviacion }}")

    assert plantilla.render(Context({"r": renglon})) == se_lee


def test_sin_partidas_ninguna_de_las_dos_inventa_un_porcentaje(client):
    g = arboleda(con_partidas=False)
    client.force_login(g.direccion)

    html = client.get(reverse("avance:obra", args=[g.obra.pk])).text

    # Lo que falta son partidas, no importes: la del presupuesto, en su renglón, lo dice igual.
    assert "sin partidas de control" in elemento(html, "[data-avance-fisico]")
    assert "sin partidas de control" in elemento(html, "[data-presupuestos]")
    assert "sin importe" not in html
    assert _fisico_de_por_semana(client, g) == "—"
    for vista in ("obra", "partidas", "semanas"):
        del_reporte = client.get(reverse(f"reportes:{vista}", args=[g.obra.pk])).text
        renglon = elemento(del_reporte, "[data-en-un-renglon]")
        # Control: el renglón sí sale, con lo que tiene.
        assert texto_corrido(renglon) == "Real $0.00 contra ganado $0.00: $0.00"


@pytest.fixture
def con_nomina(distintas):
    """`distintas` con 3,000 de nómina previa: el único costo real."""
    previa.guardar(crear_usuario("recursos-humanos"), distintas.obra, DIA_DE_LA_PREVIA, D("3000"))
    return distintas


def test_el_de_costo_sigue_siendo_real_entre_el_presupuesto_total(client, con_nomina):
    reporte = costo.por_semana(con_nomina.obra, base.HOY, con_bolsa=True)

    ultima = reporte.filas[-1]
    assert reporte.presupuesto == PRESUPUESTO_TOTAL
    assert ultima.de_costo == D("3000") * 100 / PRESUPUESTO_TOTAL  # 5.6 %, no 7.5 % de las partidas
    # Control: en la misma fila, el físico sí va entre el importe de las partidas.
    assert ultima.fisico == D("12213.1111") * 100 / D("39984.8888")
    client.force_login(con_nomina.direccion)
    assert ">5.6 %<" in elemento(_ultima_de_por_semana(client, con_nomina), "[data-de-costo]")


def test_el_excel_lleva_los_mismos_porcentajes_que_la_pantalla(client, con_nomina):
    client.force_login(con_nomina.direccion)

    filas = _filas(_libro(client.get(reverse("reportes:semanas_excel", args=[con_nomina.obra.pk]))))

    fisico, de_costo = _bloque(filas, "Semana del")[-1][7:9]
    assert (D(str(fisico)), D(str(de_costo))) == (D("30.5"), D("5.6"))
    assert _fisico_de_por_semana(client, con_nomina) == "30.5 %"


def _notas_del_excel(client, g) -> list[str]:
    filas = _filas(_libro(client.get(reverse("reportes:semanas_excel", args=[g.obra.pk]))))
    return [fila[1] for fila in _bloque(filas, "Reporte de costo") if fila[0] == "Nota"]


def test_por_semana_avisa_con_su_importe_lo_que_ninguna_partida_cubre(client, distintas):
    client.force_login(distintas.direccion)

    html = client.get(reverse("reportes:semanas", args=[distintas.obra.pk])).text

    aviso = elemento(html, "[data-no-entra]")
    assert "$13,332.44" in aviso  # la Cimentación del Edificio 3, sin la bolsa
    assert "no entra en el % físico: lo que ninguna partida de control cubre" in aviso
    (del_excel,) = [nota for nota in _notas_del_excel(client, distintas) if "$13,332.44" in nota]
    assert "no entra en el % físico: lo que ninguna partida de control cubre" in del_excel


def test_sin_nada_fuera_por_semana_no_avisa(client):
    g = arboleda()
    client.force_login(g.direccion)

    html = client.get(reverse("reportes:semanas", args=[g.obra.pk])).text

    assert "data-no-entra" not in html
    assert not [nota for nota in _notas_del_excel(client, g) if "no entra" in nota]
    # Control: sus notas sí salen, con la base de cada porcentaje.
    assert "$53,317.33" in elemento(html, "[data-base-de-los-porcentajes]")  # sin la bolsa
    assert "$53,691.73" in elemento(html, "[data-base-de-los-porcentajes]")  # con la bolsa


# Una partida vigente que una versión dejó fuera de los lotes (`arriba_de_los_lotes`).


def test_publicar_la_version_que_la_deja_fuera_no_baja_el_porcentaje(client, archivos_en_memoria):
    g = arboleda()
    for edificio in (1, 2, 3):
        _capturar(g, archivos_en_memoria, g.muros(edificio), 50)
        _capturar(g, archivos_en_memoria, g.cimentacion(edificio), 50)
    client.force_login(g.direccion)
    assert _fisico_de_por_semana(client, g) == "50.0 %"

    publicar_sintetico(g.obra, arriba_de_los_lotes(23))  # Cimentación del Edificio 1

    # Con ella abajo y sin su ganado arriba, el reporte caía a 37.5 %.
    assert _de_avance(client, g) == "50 %"
    assert _fisico_de_por_semana(client, g) == "50.0 %"
    assert set(_bajo_el_titulo(client, g).values()) == {"Avance físico 50.0 %"}
    # Control: la de costo sigue contra el presupuesto total, que no cambió.
    assert costo.por_semana(g.obra, base.HOY, con_bolsa=True).presupuesto == PRESUPUESTO_TOTAL


def test_vuelve_a_contar_con_su_avance_si_otra_version_la_devuelve_a_su_lote(
    client, archivos_en_memoria
):
    g = arboleda()
    _capturar(g, archivos_en_memoria, g.muros(1), 100)
    _capturar(g, archivos_en_memoria, g.cimentacion(1), 50)
    client.force_login(g.direccion)

    publicar_sintetico(g.obra, arriba_de_los_lotes(23))
    # Solo Muros del 1: 4,440 de 39,984.8888, sin los 13,332.4444 de la que quedó fuera.
    assert _de_avance(client, g) == "11.1 %"
    assert _fisico_de_por_semana(client, g) == "11.1 %"

    publicar_sintetico(g.obra)
    # Su 50 % regresa: 4,440 + 6,666.2222 de 53,317.3332.
    assert _de_avance(client, g) == "20.8 %"
    assert _fisico_de_por_semana(client, g) == "20.8 %"


def test_el_aviso_de_por_semana_incluye_las_partidas_fuera_de_los_lotes(client):
    g = _sin_la_cimentacion_del_3()
    publicar_sintetico(g.obra, arriba_de_los_lotes(21))  # Muros del Edificio 1
    client.force_login(g.direccion)

    html = client.get(reverse("reportes:semanas", args=[g.obra.pk])).text

    # Los 13,332.4444 de la Cimentación del 3, sin partida, y los 4,440 de Muros del 1.
    assert "$17,772.44" in elemento(html, "[data-no-entra]")
    assert [nota for nota in _notas_del_excel(client, g) if "$17,772.44" in nota]
    # Control: la misma cifra en el aviso de Avance.
    avance = client.get(reverse("avance:obra", args=[g.obra.pk])).text
    assert "$17,772.44" in elemento(avance, "[data-no-entra]")
