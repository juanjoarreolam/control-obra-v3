"""El texto que el navegador manda en el presupuesto (`cuentas.enviados.texto`): los nombres, las
etiquetas y las orientaciones se guardan sin el carácter nulo."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, vigente, viviendas
from presupuesto.models import PartidaDeControl, Renglon
from presupuesto.tests.test_pantallas_de_partidas_de_varios_conceptos import (
    _contraligas,
    _control_de,
    _pk,
)
from presupuesto.tests.utiles import (
    NIVELES_DE_CUATRO,
    cimentacion,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def control(arboleda, client):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", arboleda)
    client.force_login(usuario)
    return usuario


@pytest.fixture
def presupuesto(arboleda, control):
    return prototipo_de_cuatro_niveles(arboleda, control, edificios=2)


def test_la_manzana_y_la_etapa_nuevas_de_un_lote(client, arboleda, presupuesto):
    ficha = reverse("presupuesto:lote", args=[vigente.lotes(presupuesto)[0].pk])

    client.post(ficha, {"nueva_manzana": "Manzana\0 3"})
    client.post(ficha, {"nueva_etapa": "Et\0apa 1"})

    assert [m.nombre for m in ficha_del_lote.manzanas(arboleda)] == ["Manzana 3"]
    assert [e.nombre for e in ficha_del_lote.etapas(arboleda)] == ["Etapa 1"]


def _orientaciones(lote) -> list[str]:
    return [v.orientacion for nivel in viviendas.del_lote(lote).niveles for v in nivel.viviendas]


def test_las_orientaciones_del_prototipo_y_la_de_una_vivienda_de_un_lote(client, presupuesto):
    uno, dos = vigente.lotes(presupuesto)

    client.post(
        reverse("presupuesto:viviendas", args=[presupuesto.pk]),
        {f"en-{nivel}": "Nor\0te, Sur" for nivel in NIVELES_DE_CUATRO},
    )
    client.post(
        reverse("presupuesto:lote", args=[uno.pk]),
        {"agregar_vivienda": "N1", "orientacion": "Orien\0te"},
    )

    assert sorted(set(_orientaciones(uno))) == ["Norte", "Oriente", "Sur"]
    assert sorted(set(_orientaciones(dos))) == ["Norte", "Sur"]


def test_el_nivel_y_la_orientacion_de_una_vivienda_y_la_que_se_le_cambia(client, presupuesto):
    uno, dos = vigente.lotes(presupuesto)
    client.post(
        reverse("presupuesto:viviendas", args=[presupuesto.pk]),
        {f"en-{nivel}": "Norte, Sur" for nivel in NIVELES_DE_CUATRO},
    )
    ficha = reverse("presupuesto:lote", args=[uno.pk])

    client.post(ficha, {"agregar_vivienda": "N\x001", "orientacion": "Oriente"})
    del_pb = viviendas.del_lote(uno).niveles[0].viviendas[0]
    client.post(ficha, {"orientar_vivienda": del_pb.pk, "orientacion": "Po\0niente"})

    de_cada_nivel = {
        nivel.etiqueta: [v.orientacion for v in nivel.viviendas]
        for nivel in viviendas.del_lote(uno).niveles
    }
    assert sorted(de_cada_nivel["PB"]) == ["Poniente", "Sur"]
    assert sorted(de_cada_nivel["N1"]) == ["Norte", "Oriente", "Sur"]
    assert sorted(set(_orientaciones(dos))) == ["Norte", "Sur"]


def test_la_orientacion_de_un_lote_sin_niveles(client, arboleda, control):
    de_una = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    uno, *_ = vigente.lotes(de_una)

    client.post(reverse("presupuesto:lote", args=[uno.pk]), {"orientacion_del_lote": "Orien\0te"})

    uno.refresh_from_db()
    assert uno.orientacion == "Oriente"


def test_la_etiqueta_con_que_se_elige_un_renglon(client, arboleda, control):
    de_una = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    muros = Renglon.objects.get(presupuesto=de_una, opus_id=22)

    client.post(
        reverse("presupuesto:partidas", args=[de_una.pk]),
        {"renglon": [muros.pk], f"etiqueta-renglon-{muros.pk}": "N\x002"},
    )

    elegida = PartidaDeControl.objects.get(renglon=muros)
    assert elegida.etiqueta == "N2"


def test_el_nombre_corto_y_la_etiqueta_de_una_partida(client, presupuesto):
    partida = PartidaDeControl.objects.filter(presupuesto=presupuesto, modelo=None).first()

    client.post(
        reverse("presupuesto:partidas", args=[presupuesto.pk]),
        {
            f"nombre-partida-{partida.pk}": "Mu\0ro bajo",
            f"etiqueta-partida-{partida.pk}": "N\x003",
        },
    )

    partida.refresh_from_db()
    assert (partida.nombre_corto, partida.etiqueta) == ("Muro bajo", "N3")


def test_el_nombre_corto_y_la_etiqueta_con_que_se_juntan_conceptos(client):
    de_cimentacion = prototipo_de_cimentacion_y_losas(crear_obra("Cumbres"), edificios=1)
    client.force_login(_control_de(de_cimentacion))
    agrupador = _pk(de_cimentacion, cimentacion(1))

    client.post(
        reverse("presupuesto:partidas", args=[de_cimentacion.pk]),
        {
            "renglon": _contraligas(de_cimentacion),
            "juntar": agrupador,
            f"nombre-juntar-{agrupador}": "Contra\0ligas",
            f"etiqueta-juntar-{agrupador}": "P\0B",
        },
    )

    juntada = PartidaDeControl.objects.get(agrupador_id=agrupador)
    assert (juntada.nombre_corto, juntada.etiqueta) == ("Contraligas", "PB")
