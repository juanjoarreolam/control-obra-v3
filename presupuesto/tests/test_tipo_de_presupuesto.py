"""El tipo de un presupuesto (spec #525, ticket #528): «Vivienda» con nivel de lotificación,
«Urbanización» sin él, a la vista en la página de cada uno.

La obra trae uno de cada tipo, y el de urbanización («Accesos y vialidades») va antes en el
alfabeto que el de vivienda («Arboleda sintético»): una regla al revés, un tipo fijo o un orden
solo por nombre dan otro resultado."""

import re
from types import SimpleNamespace

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_obra
from presupuesto import tipo_de_presupuesto, vigente
from presupuesto.models import Presupuesto
from presupuesto.tests.utiles import (
    administrador_que_publica,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    publicar_sintetico,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def vivienda(obra):
    return publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto


@pytest.fixture
def urbanizacion(obra):
    return publicar_sintetico(obra, de_otro_archivo("Accesos y vialidades")).presupuesto


@pytest.fixture
def admin(client):
    quien = administrador_que_publica()
    client.force_login(quien)
    return quien


def _pagina(client, presupuesto) -> str:
    return client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text


def _titulo(pagina: str) -> str:
    return texto(elemento(pagina, "[data-nombre-del-presupuesto]"))


def test_la_pagina_dice_el_tipo_junto_al_nombre(client, admin, vivienda, urbanizacion):
    de_vivienda = _pagina(client, vivienda)
    de_urbanizacion = _pagina(client, urbanizacion)

    assert _titulo(de_vivienda) == "Arboleda sintético · Vivienda"
    assert _titulo(de_urbanizacion) == "Accesos y vialidades · Urbanización"


def test_la_seccion_de_lotes_de_la_urbanizacion_nombra_el_tipo_y_no_dice_sin_lotes(
    client, admin, vivienda, urbanizacion
):
    de_urbanizacion = _pagina(client, urbanizacion)
    de_vivienda = _pagina(client, vivienda)

    lotes = texto(elemento(de_urbanizacion, "[data-lotes]"))
    assert "Presupuesto de urbanización: se requisita solo por partida de control." in lotes
    # Ni como se llamaba («Sin lotes: se requisita…») ni en minúscula, como dice hoy otra pantalla.
    assert "sin lotes" not in lotes.lower()
    # El control: la de vivienda sí dice sus lotes, y no que sea de urbanización.
    lotes_de_la_vivienda = texto(elemento(de_vivienda, "[data-lotes]"))
    assert "3 lotes en el nivel 2" in lotes_de_la_vivienda
    assert "urbanización" not in lotes_de_la_vivienda


def _formulario(pantalla: str) -> str:
    return elemento(pantalla, "[data-cambio-de-nivel]")


def _opcion_sin_lotes(pantalla: str) -> str:
    (opcion,) = re.findall(r'value=""[^>]*>\s*([^<]*?)\s*</label>', _formulario(pantalla))
    return opcion


def test_la_opcion_sin_lotes_de_cambiar_el_nivel_nombra_la_urbanizacion(
    client, admin, urbanizacion
):
    pantalla = client.get(reverse("presupuesto:lotificacion", args=[urbanizacion.pk])).text

    opcion = _opcion_sin_lotes(pantalla)
    assert opcion.startswith("Urbanización")
    assert "se requisita solo por partida de control" in opcion
    # «Sin lotes» ya no es el nombre de ninguna opción: ninguna etiqueta empieza con él.
    etiquetas = re.findall(r"<label[^>]*>\s*(?:<input[^>]*>)?\s*([^<]*)", _formulario(pantalla))
    assert len(etiquetas) > 1
    assert not [etiqueta for etiqueta in etiquetas if etiqueta.lower().startswith("sin lotes")]
    # El control: el nivel con lotes sí sale, con sus agrupadores.
    assert "Nivel 2 · 3 agrupadores" in elemento(pantalla, "[data-cambio-de-nivel]")


def test_al_cambiar_a_nivel_2_la_urbanizacion_pasa_a_vivienda(client, admin, urbanizacion):
    antes = _titulo(_pagina(client, urbanizacion))

    cambiada = client.post(
        reverse("presupuesto:lotificacion", args=[urbanizacion.pk]),
        {"nivel_de_lotificacion": "2"},
        follow=True,
    )

    assert antes == "Accesos y vialidades · Urbanización"
    assert _titulo(cambiada.text) == "Accesos y vialidades · Vivienda"
    assert "3 lotes en el nivel 2" in texto(elemento(cambiada.text, "[data-lotes]"))


def _presupuesto(nombre: str, nivel: int | None) -> Presupuesto:
    return Presupuesto(nombre=nombre, nivel_de_lotificacion=nivel)


def test_agrupar_pone_la_vivienda_antes_y_ordena_por_nombre_dentro_de_cada_tipo():
    accesos = _presupuesto("Accesos", None)
    prototipo_2 = _presupuesto("Prototipo 2", 2)
    prototipo_10 = _presupuesto("Prototipo 10", 3)
    banquetas = _presupuesto("Banquetas", None)

    grupos = tipo_de_presupuesto.agrupados([prototipo_10, banquetas, accesos, prototipo_2])

    assert [(g.etiqueta, [p.nombre for p in g.filas]) for g in grupos] == [
        ("Vivienda", ["Prototipo 2", "Prototipo 10"]),
        ("Urbanización", ["Accesos", "Banquetas"]),
    ]


def test_el_orden_en_que_se_muestran_es_vivienda_urbanizacion_y_nombre_natural():
    accesos = _presupuesto("Accesos", None)
    prototipo_2 = _presupuesto("Prototipo 2", 2)
    prototipo_10 = _presupuesto("Prototipo 10", 3)
    banquetas = _presupuesto("Banquetas", None)

    en_orden = tipo_de_presupuesto.en_orden([prototipo_10, banquetas, accesos, prototipo_2])
    de_un_tipo = tipo_de_presupuesto.en_orden([prototipo_10, prototipo_2])

    assert [p.nombre for p in en_orden] == ["Prototipo 2", "Prototipo 10", "Accesos", "Banquetas"]
    assert [p.nombre for p in de_un_tipo] == ["Prototipo 2", "Prototipo 10"]


def test_agrupar_un_solo_tipo_da_un_solo_grupo():
    sueltos = [_presupuesto("Banquetas", None), _presupuesto("Accesos", None)]

    grupos = tipo_de_presupuesto.agrupados(sueltos)

    assert [(g.etiqueta, [p.nombre for p in g.filas]) for g in grupos] == [
        ("Urbanización", ["Accesos", "Banquetas"])
    ]


def test_la_obra_trae_los_dos_tipos_solo_con_uno_de_cada_uno(obra, vivienda):
    solo_vivienda = vigente.presupuestos(obra).traen_los_dos_tipos()
    otra = crear_obra("Los Fresnos")
    publicar_sintetico(otra)  # solo urbanización, en otra obra: no le da los dos a la primera

    sigue_sin = vigente.presupuestos(obra).traen_los_dos_tipos()
    publicar_sintetico(obra, de_otro_archivo("Accesos y vialidades"))

    assert solo_vivienda is False
    assert sigue_sin is False
    assert vigente.presupuestos(otra).traen_los_dos_tipos() is False
    assert vigente.presupuestos(obra).traen_los_dos_tipos() is True


@pytest.mark.parametrize("nivel", [2, None], ids=["vivienda", "urbanizacion"])
def test_dos_presupuestos_del_mismo_tipo_no_son_los_dos_tipos(obra, nivel):
    publicar_sintetico(obra, nivel_de_lotificacion=nivel)
    publicar_sintetico(obra, de_otro_archivo("Otro sintético"), nivel_de_lotificacion=nivel)
    con_los_dos = crear_obra("Los Fresnos")
    publicar_sintetico(con_los_dos, nivel_de_lotificacion=2)
    publicar_sintetico(con_los_dos, de_otro_archivo("Accesos y vialidades"))

    assert vigente.presupuestos(obra).count() == 2
    assert vigente.presupuestos(obra).traen_los_dos_tipos() is False
    # Control: la misma pregunta, con dos presupuestos que sí son de tipos distintos.
    assert vigente.presupuestos(con_los_dos).traen_los_dos_tipos() is True


# ── La lista de los presupuestos de la obra como se muestran (spec #572, ticket #573) ──────────


def _nombres(presupuestos) -> list[str]:
    return [p.nombre for p in presupuestos]


def _grupos(lista) -> list[tuple[str, list[str]]]:
    return [(g.etiqueta, _nombres(g.filas)) for g in lista.agrupados]


def test_la_lista_de_la_obra_va_en_el_orden_comun_agrupada_y_con_los_dos_tipos(obra):
    # Dados de alta «Prototipo 10, Banquetas, Accesos, Prototipo 2»: ni el alta ni el alfabético
    # («Accesos, Banquetas, Prototipo 10, Prototipo 2») dan el orden común.
    de_los_cuatro_presupuestos(obra)
    otra = crear_obra("Los Fresnos")
    de_los_cuatro_presupuestos(otra, "Prototipo 2")  # de otra obra: no sale en la primera

    lista = vigente.lista_de_presupuestos(obra)

    assert _nombres(lista.en_orden) == ["Prototipo 2", "Prototipo 10", "Accesos", "Banquetas"]
    assert _grupos(lista) == [
        ("Vivienda", ["Prototipo 2", "Prototipo 10"]),
        ("Urbanización", ["Accesos", "Banquetas"]),
    ]
    assert [g.clave for g in lista.agrupados] == [
        tipo_de_presupuesto.VIVIENDA,
        tipo_de_presupuesto.URBANIZACION,
    ]
    assert lista.con_los_dos_tipos is True


def test_el_ayudante_de_los_cuatro_rechaza_los_nombres_en_otro_orden_que_el_de_alta(obra):
    # Los publica siempre en su orden de alta: una llamada escrita en otro diría un orden que no
    # es.
    with pytest.raises(ValueError, match="Se dan de alta en este orden"):
        de_los_cuatro_presupuestos(obra, "Prototipo 2", "Prototipo 10")
    with pytest.raises(ValueError, match="No es de los cuatro"):
        de_los_cuatro_presupuestos(obra, "Prototipo 3")
    # El control: nada se publicó, y en su orden sí.
    assert vigente.lista_de_presupuestos(obra).en_orden == []
    assert list(de_los_cuatro_presupuestos(obra, "Prototipo 10", "Prototipo 2")) == [
        "Prototipo 10",
        "Prototipo 2",
    ]


def test_la_lista_de_una_obra_de_un_solo_tipo_es_un_solo_grupo(obra):
    de_los_cuatro_presupuestos(obra, "Prototipo 10", "Prototipo 2")

    lista = vigente.lista_de_presupuestos(obra)

    assert _nombres(lista.en_orden) == ["Prototipo 2", "Prototipo 10"]
    assert _grupos(lista) == [("Vivienda", ["Prototipo 2", "Prototipo 10"])]
    assert lista.con_los_dos_tipos is False


def test_la_lista_de_una_obra_de_solo_urbanizacion_es_un_solo_grupo(obra):
    # El otro tipo solo: «trae los dos» no es «trae urbanización».
    de_los_cuatro_presupuestos(obra, "Banquetas", "Accesos")

    lista = vigente.lista_de_presupuestos(obra)

    assert _nombres(lista.en_orden) == ["Accesos", "Banquetas"]
    assert _grupos(lista) == [("Urbanización", ["Accesos", "Banquetas"])]
    assert lista.con_los_dos_tipos is False


def test_la_lista_agrupa_lo_de_cada_presupuesto_sin_los_que_no_traen_nada(obra):
    de_los_cuatro_presupuestos(obra)
    lista = vigente.lista_de_presupuestos(obra)

    def con_su_largo(presupuesto):
        return presupuesto.nombre, len(presupuesto.nombre)

    # Lo de cada presupuesto, en el orden común y bajo su tipo.
    assert [(g.clave, g.etiqueta, g.filas) for g in lista.agrupando(con_su_largo)] == [
        (tipo_de_presupuesto.VIVIENDA, "Vivienda", [("Prototipo 2", 11), ("Prototipo 10", 12)]),
        (tipo_de_presupuesto.URBANIZACION, "Urbanización", [("Accesos", 7), ("Banquetas", 9)]),
    ]

    def solo_el_10_y_accesos(presupuesto):
        return presupuesto.nombre if presupuesto.nombre in ("Prototipo 10", "Accesos") else None

    # El presupuesto que no trae nada (None) no sale; lo que es falso sin ser None, sí.
    assert [(g.etiqueta, g.filas) for g in lista.agrupando(solo_el_10_y_accesos)] == [
        ("Vivienda", ["Prototipo 10"]),
        ("Urbanización", ["Accesos"]),
    ]
    assert [(g.etiqueta, g.filas) for g in lista.agrupando(lambda p: 0)] == [
        ("Vivienda", [0, 0]),
        ("Urbanización", [0, 0]),
    ]

    def solo_la_urbanizacion(presupuesto):
        return presupuesto.nombre if presupuesto.tipo == tipo_de_presupuesto.URBANIZACION else None

    # Ni el tipo que se queda sin ninguno: un solo grupo, como una obra de un solo tipo.
    assert [(g.etiqueta, g.filas) for g in lista.agrupando(solo_la_urbanizacion)] == [
        ("Urbanización", ["Accesos", "Banquetas"])
    ]
    # Los grupos de la lista no cambian.
    assert _grupos(lista) == [
        ("Vivienda", ["Prototipo 2", "Prototipo 10"]),
        ("Urbanización", ["Accesos", "Banquetas"]),
    ]


def test_la_lista_y_la_consulta_no_llaman_igual_a_si_trae_los_dos_tipos():
    # En la consulta es un método (`.traen_los_dos_tipos()`, pregunta a la base) y en la lista,
    # un dato ya leído: con el mismo nombre, pasar de una a otra sin los paréntesis daba siempre
    # verdadero, sin error.
    assert callable(Presupuesto.objects.none().traen_los_dos_tipos)
    assert isinstance(vigente.ListaDePresupuestos.con_los_dos_tipos, property)
    assert not hasattr(vigente.ListaDePresupuestos, "traen_los_dos_tipos")


def test_los_tipos_que_la_obra_ya_tiene_y_el_que_le_falta(obra):
    de_los_cuatro_presupuestos(obra, "Banquetas", "Accesos")
    de_urbanizacion = vigente.lista_de_presupuestos(obra).agrupados

    # Los dos tipos siempre, el que falta sin filas; de los grupos ya leídos, sin reordenar.
    assert [
        (g.clave, g.etiqueta, _nombres(g.filas))
        for g in tipo_de_presupuesto.en_cada_tipo(de_urbanizacion)
    ] == [
        (tipo_de_presupuesto.VIVIENDA, "Vivienda", []),
        (tipo_de_presupuesto.URBANIZACION, "Urbanización", ["Accesos", "Banquetas"]),
    ]
    assert tipo_de_presupuesto.el_que_falta(de_urbanizacion) == tipo_de_presupuesto.VIVIENDA

    de_los_cuatro_presupuestos(obra, "Prototipo 10")
    de_los_dos = vigente.lista_de_presupuestos(obra).agrupados

    assert tipo_de_presupuesto.el_que_falta(de_los_dos) is None
    assert tipo_de_presupuesto.el_que_falta([]) is None
    assert [_nombres(g.filas) for g in tipo_de_presupuesto.en_cada_tipo([])] == [[], []]


def test_la_lista_de_una_obra_sin_presupuestos_esta_vacia(obra):
    de_los_cuatro_presupuestos(crear_obra("Los Fresnos"))  # los de otra obra no le cuentan

    lista = vigente.lista_de_presupuestos(obra)

    assert lista.en_orden == []
    assert lista.agrupados == []
    assert lista.con_los_dos_tipos is False


def test_un_presupuesto_sin_version_vigente_no_sale_ni_cuenta_como_otro_tipo(obra):
    publicados = de_los_cuatro_presupuestos(obra, "Prototipo 10", "Banquetas", "Prototipo 2")
    Presupuesto.objects.filter(pk=publicados["Banquetas"].pk).update(vigente=None)

    lista = vigente.lista_de_presupuestos(obra)

    # El control: los vigentes de la obra sí salen.
    assert _nombres(lista.en_orden) == ["Prototipo 2", "Prototipo 10"]
    assert _grupos(lista) == [("Vivienda", ["Prototipo 2", "Prototipo 10"])]
    assert lista.con_los_dos_tipos is False


def test_la_lista_hace_una_sola_consulta(obra, django_assert_num_queries):
    de_los_cuatro_presupuestos(obra)

    with django_assert_num_queries(1):
        lista = vigente.lista_de_presupuestos(obra)
        # Leer lo que trae, la versión vigente incluida, no consulta más.
        [(p.nombre, p.tipo, p.vigente.numero) for p in lista.en_orden]
        [g.etiqueta for g in lista.agrupados]
        assert lista.con_los_dos_tipos is True


def test_la_consulta_de_hoy_sigue_respondiendo_en_la_base(obra):
    publicados = de_los_cuatro_presupuestos(obra)

    consulta = vigente.presupuestos(obra)

    assert consulta.count() == 4
    assert set(consulta.values_list("vigente", flat=True)) == {
        p.vigente_id for p in publicados.values()
    }
    assert consulta.traen_los_dos_tipos() is True


def _suelto(pk: int, nombre: str, tipo=tipo_de_presupuesto.VIVIENDA) -> SimpleNamespace:
    return SimpleNamespace(pk=pk, nombre=nombre, tipo=tipo)


def test_los_lugares_de_unos_presupuestos_siguen_el_orden_comun():
    # Por pk (el orden de alta): Prototipo 10, Banquetas, Accesos, Prototipo 2.
    diez = _suelto(1, "Prototipo 10")
    banquetas = _suelto(2, "Banquetas", tipo_de_presupuesto.URBANIZACION)
    accesos = _suelto(3, "Accesos", tipo_de_presupuesto.URBANIZACION)
    dos = _suelto(4, "Prototipo 2")

    # Repetido o en otro orden de llegada, el mismo lugar: es de cada presupuesto.
    for llegan in ([diez, banquetas, accesos, dos], [accesos, dos, dos, banquetas, diez, accesos]):
        assert tipo_de_presupuesto.lugares(llegan) == {4: 0, 1: 1, 3: 2, 2: 3}
    # Entre los que llegan: sin «Prototipo 2», los demás se recorren.
    assert tipo_de_presupuesto.lugares([banquetas, diez]) == {1: 0, 2: 1}
    assert tipo_de_presupuesto.lugares([]) == {}


def test_dos_presupuestos_del_mismo_nombre_y_tipo_quedan_por_su_numero_llegue_como_llegue():
    # Dos obras con un «Prototipo 2» cada una (los lotes de varios contratos): el lugar no
    # depende de cuál llegue primero. Los pk, lejos uno del otro y el mayor primero.
    de_una, de_otra, tercero = (
        _suelto(90, "Prototipo 2"),
        _suelto(17, "Prototipo 2"),
        _suelto(5, "A"),
    )

    esperado = {5: 0, 17: 1, 90: 2}
    assert tipo_de_presupuesto.lugares([de_una, de_otra, tercero]) == esperado
    assert tipo_de_presupuesto.lugares([de_otra, tercero, de_una]) == esperado
    assert tipo_de_presupuesto.lugares(iter([tercero, de_una, de_otra])) == esperado


def test_por_tipo_parte_lo_de_cada_presupuesto_por_su_tipo_sin_reordenarlo(obra):
    publicados = de_los_cuatro_presupuestos(obra)
    # Lo de cada presupuesto (algo con su `.presupuesto`), en un orden que no es el común.
    filas = [
        SimpleNamespace(presupuesto=publicados[nombre])
        for nombre in ("Accesos", "Prototipo 10", "Banquetas", "Prototipo 2")
    ]

    vivienda, urbanizacion = tipo_de_presupuesto.por_tipo(filas)

    assert _nombres(f.presupuesto for f in vivienda) == ["Prototipo 10", "Prototipo 2"]
    assert _nombres(f.presupuesto for f in urbanizacion) == ["Accesos", "Banquetas"]


def test_por_tipo_pregunta_por_el_tipo_del_presupuesto():
    # Solo con `.tipo`: la regla no se vuelve a escribir con el nivel de lotificación.
    de_vivienda = SimpleNamespace(presupuesto=SimpleNamespace(tipo=tipo_de_presupuesto.VIVIENDA))
    de_urbanizacion = SimpleNamespace(
        presupuesto=SimpleNamespace(tipo=tipo_de_presupuesto.URBANIZACION)
    )

    assert tipo_de_presupuesto.por_tipo([de_urbanizacion, de_vivienda]) == (
        [de_vivienda],
        [de_urbanizacion],
    )
    assert not hasattr(vigente, "por_tipo")
    assert "por_tipo" not in vigente.__all__
