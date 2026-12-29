"""Material entre obras en Chromium (#220, `DESIGN.md`): con nombres largos y tres obras cabe en un
celular de 375 px y en una laptop de 1280, sin recortar nada, y cada cifra dice de qué obra es."""

import datetime

import pytest
from django.urls import reverse

from compras.tests.cumbres import CEMENTO
from cuentas.acciones import Accion
from obras.models import Obra
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from reportes.tests.cumbres_en_uso import cumbres_de_siempre, usa
from tests.navegador import LAPTOP, abrir, ancho_de_la_pagina, dentro_de, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CELULAR_CHICO = 375
LARGO = "Fraccionamiento Residencial Cumbres del Mirador Poniente, Segunda Sección, Etapa"
TABLA = "[data-material-entre-obras] .tabla"


@pytest.fixture
def abierta(navegador, time_machine, archivos_en_memoria):
    """Abre el reporte de la primera, a ese ancho, como quien ve costos en las tres."""
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    etapas = cumbres_de_siempre(archivos_en_memoria, etapas=3)
    usa(etapas[2], "5.4321")
    admin, usuario = crear_administrador(), crear_usuario("quien-ve")
    for n, e in enumerate(etapas, 1):
        con_rol(admin, usuario, e.obra, Accion.VER_REPORTES, Accion.VER_COSTOS)
        Obra.objects.filter(pk=e.obra.pk).update(nombre=f"{LARGO} {n}")
        Insumo.objects.filter(obra=e.obra, clave=CEMENTO).update(
            descripcion=f"Cemento gris Portland compuesto CPC 30R en saco de 50 kg, resistente {n}"
        )
    ruta = reverse("reportes:obra", args=[etapas[0].obra.pk])
    return lambda ancho: abrir(navegador, usuario, ruta, ancho)


@pytest.mark.parametrize("ancho", [CELULAR_CHICO, LAPTOP])
def test_cabe_con_tres_obras_de_nombre_largo(abierta, ancho):
    pagina = abierta(ancho)
    tabla = pagina.locator(TABLA)

    assert ancho_de_la_pagina(pagina) <= ancho
    assert not se_desborda(tabla)
    filas = tabla.locator("[data-obra]")
    assert filas.count() == 3
    for n, fila in enumerate(filas.all(), 1):
        nombre = fila.locator("[data-de-la-obra]")
        assert nombre.inner_text() == f"{LARGO} {n}"
        del_nombre = nombre.bounding_box()
        for cual in ("entro", "uso", "tomo"):
            celda = fila.locator(f"[data-{cual}]")
            assert dentro_de(celda, tabla)
            assert not se_desborda(celda)
            # En el celular cada cifra va bajo el nombre de su obra; en la laptop, a su lado.
            su_caja = celda.bounding_box()
            if ancho == CELULAR_CHICO:
                assert su_caja["y"] >= del_nombre["y"] + del_nombre["height"]
            else:
                assert su_caja["x"] >= del_nombre["x"] + del_nombre["width"]
                assert su_caja["y"] < del_nombre["y"] + del_nombre["height"]
    assert dentro_de(pagina.locator("[data-almacen-del-cuadre]"), pagina.locator(".hoja__lado"))


def test_en_el_celular_cada_cifra_lleva_su_rotulo(abierta):
    pagina = abierta(CELULAR_CHICO)
    ultima = pagina.locator(f"{TABLA} [data-obra]").last
    rotulo = "e => getComputedStyle(e, '::before').content"

    assert [ultima.locator(f"[data-{c}]").evaluate(rotulo) for c in ("entro", "uso", "tomo")] == [
        '"Entró"',
        '"Usó"',
        '"Tomó"',
    ]
    assert "5.4321 bulto" in ultima.locator("[data-tomo]").inner_text()
