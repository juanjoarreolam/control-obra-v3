"""Pantallas de la salida con fotos (spec #1, ticket #5): la salida nueva y el envío por concepto
suben las fotos como el avance, el detalle de la salida las muestra a quien la abre y la lista
marca las salidas que llevan. Con el almacenamiento caído, ninguna pantalla se queda esperándolo.

Caso base: Bosques Arboleda (`obra_con_almacen`), con cemento gris en existencia."""

import json
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

import archivos
from almacen import salidas
from almacen.tests.fotos_de_salidas import foto_de_salida
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda
from tests.fotos import subida_por_la_pantalla

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff cemento en el frente"
RECIBE = {"unidad": "", "recibe": "", "otro": "Don Chuy", "nota": ""}
SIN_ALMACENAMIENTO = (
    "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."
)


@pytest.fixture
def g():
    return obra_con_almacen()


@pytest.fixture
def de_requisiciones(g):
    """El cemento llegó con requisiciones para Muros de los edificios 1 y 2: su salida nueva es
    un envío por concepto a esas dos partidas."""
    salidas.registrar_propuestas("prueba-con-fotos", lambda insumo: [g.muros(1), g.muros(2)])
    yield
    salidas.registrar_propuestas("prueba-con-fotos", None)


def _subir_foto(client, obra, archivos_en_memoria) -> str:
    """Lo que hace static/js/fotos-de-avance.js: pide la subida a la URL del formulario
    (`data-subida`), sube al bucket y devuelve la ficha."""
    url = reverse("almacen:subida_de_foto", args=[obra.pk])
    return subida_por_la_pantalla(client, url, archivos_en_memoria, FOTO)


def _captura(g, insumo, partida) -> str:
    return reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={insumo.pk}&p={partida.pk}"


def _envio(g, insumo) -> str:
    """La salida nueva de un insumo que llegó con requisiciones (`de_requisiciones`)."""
    return reverse("almacen:nueva_salida", args=[g.obra.pk]) + f"?insumo={insumo.pk}"


def _pantalla(g, cual: str, insumo) -> tuple[str, dict]:
    """La captura de una partida o el envío por concepto: su URL y unas cantidades que caben en
    10 de existencia."""
    if cual == "captura":
        return _captura(g, insumo, g.muros(1)), {"cantidad": "3"}
    return _envio(g, insumo), {f"cantidad-{g.muros(1).pk}": "3", f"cantidad-{g.muros(2).pk}": "2"}


def _lo_que_manda(pagina: str) -> dict[str, list[str]]:
    """Lo que manda el formulario de la pantalla abierta `pagina`, con su token (spec #61): un
    formulario se registra una vez."""
    return como_datos(lo_que_manda(pagina, PROTEGIDO))


def _con_sus_fotos(g) -> list[tuple[D, list[str]]]:
    """Las salidas de la obra, cada una con las claves de sus fotos, ordenadas."""
    return sorted(
        (s.cantidad, [f.clave for f in s.fotos.all()]) for s in salidas.de_la_obra(g.obra)
    )


def _donde_subir(pagina: str) -> str:
    """Lo que lee static/js/subir-foto.js: a dónde pide la subida (`data-subida`) el formulario
    que lleva la entrada de las fotos."""
    apertura = etiqueta(pagina, "[data-subida]")
    assert apertura.startswith("<form")
    assert 'type="file"' in elemento(elemento(pagina, "[data-subida]"), "[data-fotos]")
    return unescape(re.search(r'data-subida="([^"]*)"', apertura)[1])


def _guiones_de_fotos(pagina: str) -> list[str]:
    """Los dos scripts del componente de fotos que carga la página, en su orden."""
    guiones = re.findall(r'<script src="[^"]*/js/([^"]+)" defer></script>', pagina)
    return [guion for guion in guiones if guion in ("subir-foto.js", "fotos-de-avance.js")]


# subir-foto.js va antes: fotos-de-avance.js sube cada foto con su `subirFoto`.
GUIONES_DE_FOTOS = ["subir-foto.js", "fotos-de-avance.js"]


def _fotos_listas(pagina: str) -> dict[str, list[str]]:
    """Los campos ocultos de las fotos ya subidas (`data-vistas`), como los manda el navegador
    al reenviar el formulario: {nombre del campo: sus valores}."""
    campos: dict[str, list[str]] = {}
    ocultos = re.findall(
        r'<input type="hidden" name="([^"]*)" value="([^"]*)">', elemento(pagina, "[data-vistas]")
    )
    for nombre, valor in ocultos:
        campos.setdefault(nombre, []).append(unescape(valor))
    return campos


def _fotos_del_detalle(client, salida) -> str:
    """La sección de fotos del detalle de la salida, para quien tiene la sesión."""
    respuesta = client.get(reverse("almacen:salida", args=[salida.pk]))
    assert respuesta.status_code == 200
    return elemento(respuesta.content.decode(), "[data-fotos-de-la-salida]")


def _enlaces(fotos_del_detalle: str) -> list[tuple[str, str]]:
    """De cada foto del detalle, a dónde lleva y qué imagen pinta: (href, src)."""
    encontrados = re.findall(r'<a href="([^"]*)"><img [^>]*src="([^"]*)"', fotos_del_detalle)
    return [(unescape(href), unescape(src)) for href, src in encontrados]


def _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch) -> list[str]:
    """Las claves por las que se le pregunta al almacenamiento desde ahora, en su orden: cada
    una es una consulta por la red, responda o no."""
    consultadas = []
    existe = archivos_en_memoria.existe

    def contada(clave):
        consultadas.append(clave)
        return existe(clave)

    monkeypatch.setattr(archivos_en_memoria, "existe", contada)
    return consultadas


def test_solo_quien_edita_el_almacen_pide_la_url_para_subir_una_foto(
    client, g, archivos_en_memoria
):
    residente = crear_usuario("residente")  # ve las salidas, no las registra
    asignar(residente, "residente", g.obra)
    client.force_login(residente)
    assert client.get(reverse("almacen:salidas", args=[g.obra.pk])).status_code == 200

    url = reverse("almacen:subida_de_foto", args=[g.obra.pk])
    assert client.post(url, {"tipo": "image/jpeg", "tamano": len(FOTO)}).status_code == 403

    # Control positivo: el almacenista sí obtiene su URL firmada.
    client.force_login(g.almacenista)
    assert _subir_foto(client, g.obra, archivos_en_memoria)


def test_la_subida_dice_si_la_foto_no_sirve_o_si_el_almacenamiento_no_responde(
    client, g, archivos_en_memoria
):
    client.force_login(g.almacenista)
    url = reverse("almacen:subida_de_foto", args=[g.obra.pk])

    no_es_foto = client.post(url, {"tipo": "text/plain", "tamano": len(FOTO)})
    archivos_en_memoria.caido = True
    sin_bucket = client.post(url, {"tipo": "image/jpeg", "tamano": len(FOTO)})

    # 400: la foto no sirve, no tiene caso repetirla. 503: vale la pena intentar de nuevo.
    assert no_es_foto.status_code == 400 and json.loads(no_es_foto.content)["error"]
    assert json.loads(no_es_foto.content)["error"] != SIN_ALMACENAMIENTO
    assert sin_bucket.status_code == 503
    assert json.loads(sin_bucket.content) == {"error": SIN_ALMACENAMIENTO}


def test_la_salida_nueva_sube_fotos_y_las_registra(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url = _captura(g, cemento, g.muros(1))

    formulario = client.get(url).content.decode()
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(2)]
    respuesta = client.post(
        url, {**_lo_que_manda(formulario), "cantidad": "3", **RECIBE, "foto": fichas}
    )

    fotos = elemento(formulario, "[data-selector-de-fotos]")
    assert 'type="file"' in fotos and "multiple" in fotos
    assert _donde_subir(formulario) == reverse("almacen:subida_de_foto", args=[g.obra.pk])
    assert 'data-tope-de-fotos="5"' in fotos
    assert 'data-aviso-de-tope="Una salida lleva a lo más 5 fotos."' in fotos
    assert _guiones_de_fotos(formulario) == GUIONES_DE_FOTOS
    (salida,) = salidas.de_la_obra(g.obra)
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("almacen:salida", args=[salida.pk])
    claves = list(archivos_en_memoria.objetos)
    assert [foto.clave for foto in salida.fotos.all()] == claves
    assert len(claves) == 2


def test_la_salida_que_vuelve_con_errores_conserva_sus_fotos(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "2")
    client.force_login(g.almacenista)
    ficha = _subir_foto(client, g.obra, archivos_en_memoria)
    url = _captura(g, cemento, g.muros(1))
    abierta = envio_al_abrir(client, url)

    respuesta = client.post(url, {**abierta, "cantidad": "3", **RECIBE, "foto": [ficha]})

    html = respuesta.content.decode()
    assert respuesta.status_code == 200
    assert "Sale más de la existencia" in texto(elemento(html, "[data-subida]"))
    subidas = elemento(html, "[data-vistas]")
    assert f'value="{ficha}"' in subidas and 'src="https://bucket.prueba/' in subidas
    assert not salidas.de_la_obra(g.obra).exists()
    # La ficha vuelve en el campo que la pantalla manda: al corregir la cantidad, viaja otra vez.
    assert _fotos_listas(html) == {"foto": [ficha]}
    corregida = client.post(url, {**abierta, "cantidad": "2", **RECIBE, **_fotos_listas(html)})
    (salida,) = salidas.de_la_obra(g.obra)
    assert corregida.status_code == 302
    assert [foto.clave for foto in salida.fotos.all()] == list(archivos_en_memoria.objetos)


@pytest.mark.parametrize("pantalla", ["captura", "envio"])
@pytest.mark.parametrize(
    ("distintas", "veces", "vuelven"), [(1, 300, 1), (5, 1, 5), (6, 1, 5), (12, 2, 5)]
)
def test_al_volver_con_errores_se_consulta_cada_foto_una_vez_y_a_lo_mas_las_que_lleva_una_salida(
    client,
    g,
    de_requisiciones,
    archivos_en_memoria,
    monkeypatch,
    pantalla,
    distintas,
    veces,
    vuelven,
):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url, cantidades = _pantalla(g, pantalla, cemento)
    abierta = envio_al_abrir(client, url)
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(distintas)]
    consultadas = _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch)

    # Una cantidad que no se lee: el formulario vuelve sin que la salida pregunte por las fotos.
    ilegibles = dict.fromkeys(cantidades, "tres")
    respuesta = client.post(url, {**abierta, **ilegibles, **RECIBE, "foto": fichas * veces})

    assert respuesta.status_code == 200
    assert not salidas.de_la_obra(g.obra).exists()
    assert len(consultadas) == vuelven
    assert _fotos_listas(respuesta.text) == {"foto": fichas[:vuelven]}


def test_la_salida_con_seis_fotos_se_rechaza_en_la_pantalla(client, g, archivos_en_memoria):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(6)]

    url = _captura(g, cemento, g.muros(1))
    respuesta = client.post(
        url, {**envio_al_abrir(client, url), "cantidad": "3", **RECIBE, "foto": fichas}
    )

    assert respuesta.status_code == 200
    formulario = texto(elemento(respuesta.content.decode(), "[data-subida]"))
    assert "Una salida lleva a lo más 5 fotos." in formulario
    assert not salidas.de_la_obra(g.obra).exists()


def test_el_envio_por_concepto_sube_fotos_que_quedan_en_cada_salida(
    client, g, de_requisiciones, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url = _envio(g, cemento)

    formulario = client.get(url).content.decode()
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(2)]
    respuesta = client.post(
        url,
        {
            **_lo_que_manda(formulario),
            f"cantidad-{g.muros(1).pk}": "3",
            f"cantidad-{g.muros(2).pk}": "2",
            **RECIBE,
            "foto": fichas,
        },
    )

    assert 'type="file"' in elemento(formulario, "[data-selector-de-fotos]")
    # El almacenista sí puede subirlas desde esta pantalla: el formulario dice a dónde y la
    # página carga el componente.
    assert _donde_subir(formulario) == reverse("almacen:subida_de_foto", args=[g.obra.pk])
    assert _guiones_de_fotos(formulario) == GUIONES_DE_FOTOS
    assert respuesta.status_code == 302
    envio = list(salidas.de_la_obra(g.obra))
    assert len(envio) == 2
    claves = list(archivos_en_memoria.objetos)
    assert [[f.clave for f in s.fotos.all()] for s in envio] == [claves, claves]


def test_el_envio_que_vuelve_con_errores_conserva_su_foto_y_sirve_al_corregirlo(
    client, g, de_requisiciones, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url = _envio(g, cemento)
    ficha = _subir_foto(client, g.obra, archivos_en_memoria)
    uno, dos = f"cantidad-{g.muros(1).pk}", f"cantidad-{g.muros(2).pk}"
    abierto = envio_al_abrir(client, url)

    rechazado = client.post(url, {**abierto, uno: "6", dos: "5", **RECIBE, "foto": [ficha]})

    html = rechazado.content.decode()
    assert rechazado.status_code == 200
    assert "no se registró ninguna" in texto(elemento(html, "[data-subida]"))
    assert not salidas.de_la_obra(g.obra).exists()
    assert _fotos_listas(html) == {"foto": [ficha]}
    assert 'src="https://bucket.prueba/' in elemento(html, "[data-vistas]")

    corregido = client.post(url, {**abierto, uno: "6", dos: "4", **RECIBE, **_fotos_listas(html)})

    assert corregido.status_code == 302
    (clave,) = archivos_en_memoria.objetos
    assert sorted(
        (s.cantidad, [f.clave for f in s.fotos.all()]) for s in salidas.de_la_obra(g.obra)
    ) == [
        (D("4"), [clave]),
        (D("6"), [clave]),
    ]


@pytest.mark.parametrize("pantalla", ["captura", "envio"])
def test_el_formulario_que_se_manda_dos_veces_con_la_misma_foto_se_registra_una_vez(
    client, g, de_requisiciones, archivos_en_memoria, pantalla
):
    """Atrás del navegador o el doble toque mandan el mismo formulario, con la misma ficha, otra
    vez: se registra una vez, por su token (spec #61). La ficha no hace de token: las fotos nunca
    impiden sacar material (spec #1), así que otro formulario con la misma foto registra otra."""
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url, cantidades = _pantalla(g, pantalla, cemento)
    ficha = _subir_foto(client, g.obra, archivos_en_memoria)
    datos = {**cantidades, **RECIBE, "foto": [ficha]}
    abierta = envio_al_abrir(client, url)

    primera = client.post(url, {**abierta, **datos})
    segunda = client.post(url, {**abierta, **datos})

    assert (primera.status_code, segunda.status_code) == (302, 302)
    assert segunda.url == primera.url
    (clave,) = archivos_en_memoria.objetos
    if pantalla == "captura":
        una_vez = [(D("3"), [clave])]
    else:
        una_vez = [(D("2"), [clave]), (D("3"), [clave])]
    assert _con_sus_fotos(g) == una_vez
    # Control: el formulario abierto de nuevo, con la misma foto, sí registra otra vez.
    otra = client.post(url, {**envio_al_abrir(client, url), **datos})
    assert otra.status_code == 302
    assert _con_sus_fotos(g) == sorted(una_vez * 2)


# Con el almacenamiento caído (cada consulta que no contesta son unos 30 s): tras su rechazo, la
# pantalla no le vuelve a preguntar por las fotos para pintarlas.


@pytest.mark.parametrize("pantalla", ["captura", "envio"])
def test_con_el_almacenamiento_caido_la_salida_lo_consulta_una_vez_y_vuelve_sin_las_fotos(
    client, g, de_requisiciones, archivos_en_memoria, monkeypatch, pantalla
):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url, cantidades = _pantalla(g, pantalla, cemento)
    abierta = envio_al_abrir(client, url)
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(3)]
    consultadas = _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch)
    archivos_en_memoria.caido = True

    respuesta = client.post(url, {**abierta, **cantidades, **RECIBE, "foto": fichas})

    html = respuesta.content.decode()
    assert respuesta.status_code == 200
    assert SIN_ALMACENAMIENTO in texto(elemento(html, "[data-subida]"))
    assert len(consultadas) == 1
    assert not salidas.de_la_obra(g.obra).exists()
    # Las fotos no vuelven: sin el almacenamiento no se sabe cuáles sirven.
    assert _fotos_listas(html) == {}


@pytest.mark.parametrize("pantalla", ["captura", "envio"])
def test_con_el_almacenamiento_caido_el_formulario_incompleto_lo_consulta_una_vez(
    client, g, de_requisiciones, archivos_en_memoria, monkeypatch, pantalla
):
    """Sin cantidades no se intenta la salida: solo se vuelve a pintar el formulario con las
    fotos ya subidas, y para en la primera que el almacenamiento no contesta."""
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url, _ = _pantalla(g, pantalla, cemento)
    abierta = envio_al_abrir(client, url)
    fichas = [_subir_foto(client, g.obra, archivos_en_memoria) for _ in range(3)]

    # Control: con el almacenamiento sano, el formulario incompleto vuelve con las 3.
    sano = client.post(url, {**abierta, **RECIBE, "foto": fichas})
    assert not sano.context["form"].is_valid()
    assert _fotos_listas(sano.content.decode()) == {"foto": fichas}

    consultadas = _consultas_al_almacenamiento(archivos_en_memoria, monkeypatch)
    archivos_en_memoria.caido = True
    respuesta = client.post(url, {**abierta, **RECIBE, "foto": fichas})

    assert respuesta.status_code == 200
    assert len(consultadas) == 1
    assert _fotos_listas(respuesta.content.decode()) == {}
    assert not salidas.de_la_obra(g.obra).exists()


def test_el_detalle_muestra_sus_fotos_y_la_lista_marca_las_salidas_con_fotos(
    client, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    fichas = [foto_de_salida(archivos_en_memoria, g.obra, f"foto {i}".encode()) for i in range(2)]
    con_fotos = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy", fotos=fichas
    )
    sin_fotos = salidas.registrar(g.almacenista, cemento, g.muros(2), D("2"), recibe="Don Chuy")
    client.force_login(g.almacenista)

    claves = list(archivos_en_memoria.objetos)
    de_la_primera = _fotos_del_detalle(client, con_fotos)
    assert de_la_primera.count("<img") == 2
    assert all(f'src="https://bucket.prueba/{clave}' in de_la_primera for clave in claves)
    # Cada foto abre la suya, no otra.
    assert _enlaces(de_la_primera) == [(archivos.url(clave),) * 2 for clave in claves]
    de_la_segunda = _fotos_del_detalle(client, sin_fotos)
    assert "<img" not in de_la_segunda and "Sin fotos" in de_la_segunda

    lista = client.get(reverse("almacen:salidas", args=[g.obra.pk])).content.decode()
    renglones = {pk: elemento(lista, f"[data-salida={pk}]") for pk in (con_fotos.pk, sin_fotos.pk)}
    assert "data-con-fotos" in renglones[con_fotos.pk]
    assert "data-con-fotos" not in renglones[sin_fotos.pk]
    assert len(elementos(lista, "[data-con-fotos]")) == 1


@pytest.mark.parametrize("rol", ["residente", "control-de-obra", "direccion"])
def test_quien_solo_ve_las_salidas_ve_sus_fotos_y_la_marca_de_la_lista(
    client, g, archivos_en_memoria, rol
):
    cemento = g.entra("MAT-CEM", "10")
    fichas = [foto_de_salida(archivos_en_memoria, g.obra, f"foto {i}".encode()) for i in range(2)]
    con_fotos = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy", fotos=fichas
    )
    sin_fotos = salidas.registrar(g.almacenista, cemento, g.muros(2), D("2"), recibe="Don Chuy")
    quien = crear_usuario(f"solo-ve-{rol}")
    asignar(quien, rol, g.obra)
    client.force_login(quien)

    # Solo ve: no da salidas.
    assert client.get(reverse("almacen:nueva_salida", args=[g.obra.pk])).status_code == 403
    claves = list(archivos_en_memoria.objetos)
    assert _enlaces(_fotos_del_detalle(client, con_fotos)) == [
        (archivos.url(clave),) * 2 for clave in claves
    ]
    assert len(claves) == 2
    assert _enlaces(_fotos_del_detalle(client, sin_fotos)) == []
    lista = client.get(reverse("almacen:salidas", args=[g.obra.pk])).content.decode()
    assert "data-con-fotos" in elemento(lista, f"[data-salida={con_fotos.pk}]")
    assert "data-con-fotos" not in elemento(lista, f"[data-salida={sin_fotos.pk}]")


def test_con_el_almacenamiento_caido_el_detalle_abre_y_dice_por_que_no_muestra_las_fotos(
    client, g, archivos_en_memoria
):
    cemento = g.entra("MAT-CEM", "10")
    fichas = [foto_de_salida(archivos_en_memoria, g.obra, f"foto {i}".encode()) for i in range(2)]
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("3"), recibe="Don Chuy", fotos=fichas
    )
    client.force_login(g.almacenista)
    assert len(_enlaces(_fotos_del_detalle(client, salida))) == 2  # control: sano, las muestra

    archivos_en_memoria.caido = True
    fotos = _fotos_del_detalle(client, salida)

    assert "<img" not in fotos
    assert SIN_ALMACENAMIENTO in texto(fotos)
    assert "Sin fotos" not in fotos  # sí lleva: no es que no tenga
