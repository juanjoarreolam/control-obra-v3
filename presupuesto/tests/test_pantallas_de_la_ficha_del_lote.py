"""La ficha del lote (manzana y etapa) y la lista de lotes de la obra."""

import re

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.roles import crear_rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, vigente, viviendas
from presupuesto.tests.utiles import (
    edificio_4_en_lugar_del_3,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def edificios(arboleda):
    """Los tres lotes del sintético: Entrega de Edificio 1, 2 y 3."""
    return vigente.lotes(publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto)


def como(client, clave, *obras):
    usuario = crear_usuario(clave)
    for obra in obras:
        asignar(usuario, clave, obra)
    client.force_login(usuario)
    return client


def _ficha(lote):
    return reverse("presupuesto:lote", args=[lote.pk])


def _lista(obra):
    return reverse("presupuesto:lotes", args=[obra.pk])


@pytest.mark.parametrize(
    ("etapa", "manzana", "dicho"),
    [
        (None, None, ""),
        ("Etapa 1", None, "de la Etapa 1"),
        ("Primera etapa", None, "de la Primera etapa"),
        ("Norte", None, "de la etapa Norte"),
        (None, "M1", "de la manzana M1"),
        (None, "Manzana 3", "de la Manzana 3"),
        ("Etapa 1", "M1", "de la Etapa 1, manzana M1"),
        ("Etapa 1", ficha_del_lote.SIN, "de la Etapa 1, sin manzana"),
        (ficha_del_lote.SIN, "M1", "de la manzana M1, sin etapa"),
        (ficha_del_lote.SIN, None, "de los lotes sin etapa"),
        (None, ficha_del_lote.SIN, "de los lotes sin manzana"),
        (ficha_del_lote.SIN, ficha_del_lote.SIN, "de los lotes sin etapa ni manzana"),
    ],
)
def test_el_filtro_dice_lo_filtrado_con_el_nombre_del_catalogo(arboleda, etapa, manzana, dicho):
    def valor(nombre, alta):
        if nombre is None or nombre == ficha_del_lote.SIN:
            return nombre or ""
        return alta(arboleda, nombre).pk

    datos = {
        "etapa": valor(etapa, ficha_del_lote.nueva_etapa),
        "manzana": valor(manzana, ficha_del_lote.nueva_manzana),
    }

    assert ficha_del_lote.FiltroDeLotes(arboleda, datos).de_lo_filtrado == dicho


def test_la_manzana_creada_desde_la_ficha_queda_en_el_catalogo_de_su_obra_y_no_en_otra(
    client, arboleda, edificios
):
    real_del_valle = crear_obra("Real del Valle")
    (ajeno, *_) = vigente.lotes(
        publicar_sintetico(real_del_valle, nivel_de_lotificacion=2).presupuesto
    )
    uno, dos, _ = edificios
    como(client, "control-de-obra", arboleda, real_del_valle)

    client.post(_ficha(uno), {"nueva_manzana": "Manzana 3"})
    (manzana,) = ficha_del_lote.manzanas(arboleda)
    client.post(_ficha(dos), {"manzana": manzana.pk, "etapa": ""})
    filtrada = client.get(_lista(arboleda), {"manzana": manzana.pk})

    assert manzana.nombre == "Manzana 3"
    assert [f.lote for f in filtrada.context["filas"]] == [uno, dos]
    assert ficha_del_lote.manzanas(real_del_valle) == []
    assert "Manzana 3" not in client.get(_ficha(ajeno)).text


def test_un_lote_retirado_conserva_su_manzana_y_su_etapa_y_sale_como_retirado(
    client, arboleda, edificios
):
    *_, tres = edificios
    como(client, "control-de-obra", arboleda)
    client.post(_ficha(tres), {"nueva_manzana": "Manzana 3"})
    client.post(_ficha(tres), {"nueva_etapa": "Etapa 1"})

    publicar_sintetico(arboleda, edificio_4_en_lugar_del_3())
    lista = client.get(_lista(arboleda))
    retirada = lista.context["filas"][-1]
    uno, *_ = edificios

    assert (retirada.lote, retirada.retirado) == (tres, True)
    assert (retirada.lote.manzana.nombre, retirada.lote.etapa.nombre) == ("Manzana 3", "Etapa 1")
    assert ">retirado</span>" in elemento(lista.text, f"[data-lote={tres.pk}]")
    assert "retirado" not in elemento(lista.text, f"[data-lote={uno.pk}]")
    assert ">retirado</span>" in elemento(client.get(_ficha(tres)).text, "[data-retirado]")


def test_la_lista_filtra_por_manzana_y_etapa_y_lo_sin_asignar_sale_sin_manzana_o_sin_etapa(
    client, arboleda, edificios
):
    uno, dos, tres = edificios
    como(client, "control-de-obra", arboleda)
    client.post(_ficha(uno), {"nueva_manzana": "Manzana 3"})
    client.post(_ficha(dos), {"nueva_etapa": "Etapa 1"})
    (etapa,) = ficha_del_lote.etapas(arboleda)

    def lotes(**filtro):
        return [f.lote for f in client.get(_lista(arboleda), filtro).context["filas"]]

    todos = client.get(_lista(arboleda)).text
    assert lotes() == [uno, dos, tres]
    assert lotes(manzana="sin") == [dos, tres]
    assert lotes(etapa="sin") == [uno, tres]
    assert lotes(manzana="sin", etapa=etapa.pk) == [dos]
    for lote in (dos, tres):
        assert "Sin manzana" in elemento(todos, f"[data-lote={lote.pk}]")
    assert "Sin manzana" not in elemento(todos, f"[data-lote={uno.pk}]")
    for lote in (uno, tres):
        assert "Sin etapa" in elemento(todos, f"[data-lote={lote.pk}]")
    assert "Sin etapa" not in elemento(todos, f"[data-lote={dos.pk}]")


def _grupos(html):
    """Cada grupo de la lista: su etiqueta, su cuenta y los pk de sus lotes, en orden."""
    return [
        (
            re.search(r'data-grupo="([^"]*)"', grupo)[1],
            re.sub(r"<[^>]+>", "", elemento(grupo, "[data-cuenta]")),
            [int(pk) for pk in re.findall(r'data-lote="(\d+)"', grupo)],
        )
        for grupo in elementos(html, "[data-grupo]")
    ]


@pytest.fixture
def con_manzanas(arboleda, edificios):
    """Con el Edificio 3 retirado y el 4 nuevo: la lista sale uno, dos, cuatro, tres (retirado).
    Uno y tres en la Manzana 10 (no consecutivos), cuatro en la 2 y dos sin manzana."""
    uno, dos, tres = edificios
    publicar_sintetico(arboleda, edificio_4_en_lugar_del_3())
    cuatro = vigente.lotes(uno.renglon.presupuesto)[-1]
    diez = ficha_del_lote.nueva_manzana(arboleda, "Manzana 10")
    dos_m = ficha_del_lote.nueva_manzana(arboleda, "Manzana 2")
    for lote, manzana in ((uno, diez), (tres, diez), (cuatro, dos_m)):
        ficha_del_lote.cambiar(lote, manzana=manzana, etapa=None)
    return uno, dos, tres, cuatro


def test_la_lista_agrupa_por_manzana_en_orden_natural_y_lo_sin_manzana_al_final(
    client, arboleda, con_manzanas
):
    uno, dos, tres, cuatro = con_manzanas
    como(client, "control-de-obra", arboleda)

    lista = client.get(_lista(arboleda), {"agrupar": "manzana"}).text

    assert _grupos(lista) == [
        ("Manzana 2", "1", [cuatro.pk]),
        ("Manzana 10", "2", [uno.pk, tres.pk]),
        ("Sin manzana", "1", [dos.pk]),
    ]


def test_la_lista_agrupa_por_etapa_aunque_la_manzana_de_los_lotes_sea_otra(
    client, arboleda, con_manzanas
):
    uno, dos, tres, cuatro = con_manzanas
    once = ficha_del_lote.nueva_etapa(arboleda, "Etapa 11")
    tres_e = ficha_del_lote.nueva_etapa(arboleda, "Etapa 3")
    for lote, etapa in ((uno, once), (dos, tres_e), (cuatro, once)):
        ficha_del_lote.cambiar(lote, manzana=lote.manzana, etapa=etapa)
    como(client, "control-de-obra", arboleda)

    lista = client.get(_lista(arboleda), {"agrupar": "etapa"}).text
    de_la_10 = client.get(_lista(arboleda), {"agrupar": "etapa", "manzana": uno.manzana.pk})

    assert _grupos(lista) == [
        ("Etapa 3", "1", [dos.pk]),
        ("Etapa 11", "2", [uno.pk, cuatro.pk]),
        ("Sin etapa", "1", [tres.pk]),
    ]
    assert _grupos(de_la_10.text) == [
        ("Etapa 11", "1", [uno.pk]),
        ("Sin etapa", "1", [tres.pk]),
    ]


def test_con_ninguno_la_lista_sale_plana(client, arboleda, con_manzanas):
    uno, dos, tres, cuatro = con_manzanas
    como(client, "control-de-obra", arboleda)

    plana = client.get(_lista(arboleda), {"agrupar": "ninguno"}).text
    agrupada = client.get(_lista(arboleda), {"agrupar": "manzana"}).text

    assert "data-grupo" not in plana
    assert "data-grupo" in agrupada  # el control: la misma lista sí agrupa
    lotes = [int(pk) for pk in re.findall(r'data-lote="(\d+)"', elemento(plana, "[data-lotes]"))]
    assert lotes == [uno.pk, dos.pk, cuatro.pk, tres.pk]


def _elegido(html):
    return re.findall(r'<option value="(\w+)" selected', elemento(html, "#agrupar"))


def test_agrupar_por_llega_elegido_segun_los_catalogos_de_la_obra(client, arboleda, edificios):
    uno, *_ = edificios
    como(client, "control-de-obra", arboleda)

    sin_catalogos = client.get(_lista(arboleda)).text
    ficha_del_lote.cambiar(
        uno, manzana=ficha_del_lote.nueva_manzana(arboleda, "Manzana 2"), etapa=None
    )
    con_manzanas = client.get(_lista(arboleda)).text
    ficha_del_lote.nueva_etapa(arboleda, "Etapa 1")  # aunque ningún lote la tenga aún
    con_etapas = client.get(_lista(arboleda)).text
    elegido_a_mano = client.get(_lista(arboleda), {"agrupar": "manzana"}).text
    inventado = client.get(_lista(arboleda), {"agrupar": "presupuesto"}).text

    assert _elegido(sin_catalogos) == ["ninguno"]
    assert "data-grupo" not in sin_catalogos
    assert _elegido(con_manzanas) == ["manzana"]
    assert [g[0] for g in _grupos(con_manzanas)] == ["Manzana 2", "Sin manzana"]
    assert _elegido(con_etapas) == ["etapa"]
    assert [g[0] for g in _grupos(con_etapas)] == ["Sin etapa"]
    assert _elegido(elegido_a_mano) == ["manzana"]
    assert _elegido(inventado) == ["etapa"]


def test_una_manzana_no_se_repite_en_la_obra_aunque_cambien_mayusculas_y_espacios(
    client, arboleda, edificios
):
    uno, dos, _ = edificios
    como(client, "control-de-obra", arboleda)
    client.post(_ficha(uno), {"nueva_manzana": "Manzana 3"})

    repetida = client.post(_ficha(dos), {"nueva_manzana": "  manzana   3 "}, follow=True)
    vacia = client.post(
        _ficha(dos), {"nueva_manzana": "   ", "dar_de_alta": "manzana"}, follow=True
    )

    assert "ya existe" in repetida.text
    assert "Escribe el nombre de la manzana" in vacia.text
    assert [m.nombre for m in ficha_del_lote.manzanas(arboleda)] == ["Manzana 3"]
    assert [f.lote.manzana for f in ficha_del_lote.lotes_de_la_obra(arboleda)][1] is None


def _llenada(client, lote, boton=None, **escrito) -> dict:
    """Lo que manda la ficha del lote con `escrito` en sus campos, al pulsar `boton` (su marca)."""
    html = client.get(_ficha(lote)).text
    datos = como_datos(lo_que_manda(html, "#ficha-del-lote", boton))
    assert set(escrito) <= set(datos)
    return datos | escrito


def _de_la_ficha(lote) -> tuple:
    lote.refresh_from_db()
    return (
        lote.manzana and lote.manzana.nombre,
        lote.etapa and lote.etapa.nombre,
        lote.orientacion,
    )


def test_la_manzana_la_etapa_y_la_orientacion_se_guardan_con_un_solo_boton(
    client, arboleda, edificios
):
    _, dos, _ = edificios
    manzana = ficha_del_lote.nueva_manzana(arboleda, "Manzana 1")
    etapa = ficha_del_lote.nueva_etapa(arboleda, "Etapa 1")
    como(client, "control-de-obra", arboleda)

    respuesta = client.post(
        _ficha(dos),
        _llenada(client, dos, manzana=manzana.pk, etapa=etapa.pk, orientacion_del_lote="Norte"),
        follow=True,
    )

    assert _de_la_ficha(dos) == ("Manzana 1", "Etapa 1", "Norte")
    assert mensajes(respuesta.text) == [f"Ficha de {dos.nombre} guardada."]
    contenido = elemento(respuesta.text, "#contenido")
    assert len(re.findall(r"<button[^>]*>\s*Guardar\s*</button>", contenido)) == 1


def test_dar_de_alta_una_manzana_o_una_etapa_guarda_lo_escrito_en_la_ficha(
    client, arboleda, edificios
):
    _, dos, _ = edificios
    etapa = ficha_del_lote.nueva_etapa(arboleda, "Etapa 1")
    como(client, "control-de-obra", arboleda)

    con_manzana = client.post(
        _ficha(dos),
        _llenada(
            client,
            dos,
            "[data-dar-de-alta=manzana]",
            etapa=etapa.pk,
            orientacion_del_lote="Norte",
            nueva_manzana="Manzana 3",
        ),
        follow=True,
    )
    assert _de_la_ficha(dos) == ("Manzana 3", "Etapa 1", "Norte")
    assert mensajes(con_manzana.text) == [
        f"Manzana «Manzana 3» dada de alta y asignada a {dos.nombre}. "
        f"Ficha de {dos.nombre} guardada."
    ]

    client.post(
        _ficha(dos),
        _llenada(
            client,
            dos,
            "[data-dar-de-alta=etapa]",
            orientacion_del_lote="Sur",
            nueva_etapa="Etapa 2",
        ),
    )
    assert _de_la_ficha(dos) == ("Manzana 3", "Etapa 2", "Sur")


def test_un_alta_rechazada_no_guarda_nada_y_vuelve_con_lo_escrito(client, arboleda, edificios):
    _, dos, _ = edificios
    ficha_del_lote.nueva_manzana(arboleda, "Manzana 3")
    etapa = ficha_del_lote.nueva_etapa(arboleda, "Etapa 1")
    como(client, "control-de-obra", arboleda)

    html = client.post(
        _ficha(dos),
        _llenada(
            client,
            dos,
            "[data-dar-de-alta=manzana]",
            etapa=etapa.pk,
            orientacion_del_lote="Norte",
            nueva_manzana="manzana 3",
        ),
    ).text

    assert mensajes(html) == [f"La manzana «manzana 3» ya existe en {arboleda}."]
    assert _de_la_ficha(dos) == (None, None, "")
    vuelve = dict(lo_que_manda(html, "#ficha-del-lote"))
    assert (vuelve["etapa"], vuelve["orientacion_del_lote"], vuelve["nueva_manzana"]) == (
        str(etapa.pk),
        "Norte",
        "manzana 3",
    )


def test_si_la_etapa_nueva_se_repite_la_manzana_nueva_tampoco_se_da_de_alta(
    client, arboleda, edificios
):
    """El alta de la manzana va antes que la de la etapa en el mismo envío: todo o nada."""
    _, dos, _ = edificios
    ficha_del_lote.nueva_etapa(arboleda, "Etapa 1")
    como(client, "control-de-obra", arboleda)

    def dar_de_alta(etapa):
        escrito = {"nueva_manzana": "Manzana 3", "nueva_etapa": etapa}
        datos = _llenada(client, dos, "[data-dar-de-alta=etapa]", **escrito)
        html = client.post(_ficha(dos), datos, follow=True).text
        return mensajes(html), [m.nombre for m in ficha_del_lote.manzanas(arboleda)]

    con_la_repetida = dar_de_alta("etapa 1")
    ficha = _de_la_ficha(dos)
    con_otra = dar_de_alta("Etapa 2")  # control: la misma manzana, con una etapa que no se repite

    assert con_la_repetida == ([f"La etapa «etapa 1» ya existe en {arboleda}."], [])
    assert ficha == (None, None, "")
    assert con_otra[1] == ["Manzana 3"]
    assert _de_la_ficha(dos) == ("Manzana 3", "Etapa 2", "")


def test_lo_que_no_viene_en_el_envio_se_queda_como_estaba(client, arboleda, edificios):
    uno, dos, _ = edificios
    manzana = ficha_del_lote.nueva_manzana(arboleda, "Manzana 3")
    for lote in (uno, dos):
        ficha_del_lote.cambiar(lote, manzana=manzana, etapa=None)
        viviendas.orientar_el_lote(lote, "Norte")
    como(client, "control-de-obra", arboleda)

    client.post(_ficha(uno), {"orientacion_del_lote": "Oriente"})
    # Control: lo que viene vacío sí se quita.
    client.post(_ficha(dos), {"manzana": "", "etapa": "", "orientacion_del_lote": ""})

    assert _de_la_ficha(uno) == ("Manzana 3", None, "Oriente")
    assert _de_la_ficha(dos) == (None, None, "")


def test_con_niveles_la_ficha_no_pide_la_orientacion_del_lote(client, arboleda):
    como(client, "control-de-obra", arboleda)
    presupuesto = prototipo_de_cuatro_niveles(arboleda, crear_usuario("quien-elige"), edificios=2)
    uno, _ = vigente.lotes(presupuesto)
    etapa = ficha_del_lote.nueva_etapa(arboleda, "Etapa 1")

    datos = _llenada(
        client,
        uno,
        "[data-dar-de-alta=manzana]",
        etapa=etapa.pk,
        nueva_manzana="Manzana 3",
    )
    client.post(_ficha(uno), datos)

    assert "orientacion_del_lote" not in datos
    assert _de_la_ficha(uno) == ("Manzana 3", "Etapa 1", "")


def test_quien_solo_consulta_lee_la_orientacion_en_la_ficha(client, arboleda, edificios):
    uno, dos, _ = edificios
    viviendas.orientar_el_lote(uno, "Norte")
    como(client, "residente", arboleda)

    def orientacion(lote):
        return texto(elemento(client.get(_ficha(lote)).text, "[data-orientacion-del-lote]"))

    assert orientacion(uno) == "Norte"
    assert orientacion(dos) == "Sin capturar"


def test_la_ficha_se_abre_desde_la_lista_de_lotes_de_su_presupuesto(client, arboleda, edificios):
    uno, *_ = edificios
    como(client, "residente", arboleda)

    presupuesto = client.get(reverse("presupuesto:presupuesto", args=[uno.renglon.presupuesto_id]))
    contenido = elemento(presupuesto.text, "#contenido")  # sin el menú, que también la enlaza

    assert f'href="{_ficha(uno)}"' in contenido
    assert f'href="{_lista(arboleda)}"' in contenido


def test_la_lista_de_lotes_es_un_modulo_de_la_obra(client, arboleda, edificios):
    como(client, "almacenista", arboleda)

    obra = client.get(reverse("obras:obra", args=[arboleda.pk]))

    assert f'href="{_lista(arboleda)}"' in obra.text


@pytest.mark.parametrize(
    "clave", ["residente", "compras", "almacenista", "direccion", "contabilidad"]
)
def test_quien_no_tiene_el_permiso_ve_la_ficha_y_no_puede_editarla(
    client, arboleda, edificios, clave
):
    uno, *_ = edificios
    manzana = ficha_del_lote.nueva_manzana(arboleda, "Manzana 3")
    ficha_del_lote.cambiar(uno, manzana=manzana, etapa=None)
    como(client, clave, arboleda)

    pantalla = client.get(_ficha(uno))
    cambio = client.post(_ficha(uno), {"manzana": "", "etapa": ""})
    alta = client.post(_ficha(uno), {"nueva_etapa": "Etapa 1"})

    assert "Manzana 3" in pantalla.text
    assert 'name="manzana"' not in pantalla.text
    assert 'name="nueva_manzana"' not in pantalla.text
    assert (cambio.status_code, alta.status_code) == (403, 403)
    assert [f.lote.manzana for f in ficha_del_lote.lotes_de_la_obra(arboleda)] == [
        manzana,
        None,
        None,
    ]
    assert ficha_del_lote.etapas(arboleda) == []


def test_quien_tenga_la_accion_en_un_rol_propio_edita_la_ficha(client, arboleda, edificios):
    uno, *_ = edificios
    admin = crear_administrador("otro-admin")
    rol = crear_rol(admin, nombre="Topografía", permisos=[Accion.EDITAR_LOTES])
    topografo = crear_usuario("topografo")
    asignar_rol(admin, topografo, rol, arboleda)
    client.force_login(topografo)

    client.post(_ficha(uno), {"nueva_etapa": "Etapa 1"})

    (etapa,) = ficha_del_lote.etapas(arboleda)
    assert [f.lote.etapa for f in ficha_del_lote.lotes_de_la_obra(arboleda)] == [etapa, None, None]


def test_quien_no_tiene_rol_en_la_obra_no_ve_sus_lotes(client, arboleda, edificios):
    uno, *_ = edificios
    como(client, "control-de-obra", crear_obra("Real del Valle"))

    assert client.get(_ficha(uno)).status_code == 403
    assert client.post(_ficha(uno), {"nueva_manzana": "Manzana 3"}).status_code == 403
    assert client.get(_lista(arboleda)).status_code == 403
    assert ficha_del_lote.manzanas(arboleda) == []


# Los importes del Edificio 1 en su renglón del árbol: el del lote mismo, el de su «Cimentación»
# y el de sus «Muros». Con la bolsa los ve compras; sin ella, el residente.
@pytest.mark.parametrize(
    ("clave", "montos"),
    [
        ("compras", ("17896.80", "13360.80", "4536.00")),
        ("residente", ("17772.44", "13332.44", "4440.00")),
    ],
)
def test_ni_la_ficha_ni_la_lista_de_lotes_muestran_montos(
    client, arboleda, edificios, clave, montos
):
    uno, *_ = edificios
    como(client, clave, arboleda)
    arbol = client.get(
        reverse("presupuesto:renglon", args=[uno.renglon.presupuesto_id, uno.renglon_id])
    )
    ficha = client.get(_ficha(uno))
    lista = client.get(_lista(arboleda))

    for monto in montos:
        assert muestra_monto(arbol, monto)
        assert not muestra_monto(ficha, monto)
        assert not muestra_monto(lista, monto)
