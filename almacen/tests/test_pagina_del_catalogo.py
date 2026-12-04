"""La página del catálogo de unidades (menú General): cada nombre, también las unidades de Opus
de los insumos, con las claves en que es unidad de compra. Quien da de alta unidades en alguna
obra agrega un nombre, después de ver los parecidos; el administrador renombra o borra uno que
no es unidad de Opus de ningún insumo, y borra solo uno que nadie usa.

Arboleda tiene el cemento MAT-CEM en ton y la arena MAT-ARE en m3; Fresnos, el cemento MAT-CEM
en ton y la cal MAT-CAL en kg."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, unidades
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@dataclass
class _Obras:
    admin: object
    residente: object  # de Arboleda: da de alta unidades ahí
    almacenista: object  # de Arboleda: solicita ajustes ahí
    compras: object
    cemento: object  # de Arboleda
    arena: object  # de Arboleda
    cal: object  # de Fresnos


@pytest.fixture
def o():
    admin = crear_administrador()
    arboleda, fresnos = crear_obra("Arboleda"), crear_obra("Fresnos")
    residente, almacenista = crear_usuario("residente"), crear_usuario("almacenista")
    asignar(residente, "residente", arboleda)
    asignar(almacenista, "almacenista", arboleda)
    _insumo(fresnos, "MAT-CEM", "ton")
    return _Obras(
        admin=admin,
        residente=residente,
        almacenista=almacenista,
        compras=crear_usuario("compras"),
        cemento=_insumo(arboleda, "MAT-CEM", "ton"),
        arena=_insumo(arboleda, "MAT-ARE", "m3"),
        cal=_insumo(fresnos, "MAT-CAL", "kg"),
    )


def _pagina(client, usuario) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse("almacen:catalogo"))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _nombres(html: str) -> list[str]:
    """Las marcas `data-nombre` de los renglones del catálogo, en su orden."""
    return [re.search(r'data-nombre="([^"]+)"', e)[1] for e in elementos(html, "[data-nombre]")]


def _textos(html: str, selector: str) -> list[str]:
    return [" ".join(re.sub(r"<[^>]+>", " ", e).split()) for e in elementos(html, selector)]


def _a_mano(o, nombre):
    """`nombre`, agregado a mano al catálogo por el residente desde Arboleda."""
    return unidades.agregar_nombre(o.residente, nombre, obra=o.cemento.obra)


def _renombrar(client, nombre, nuevo):
    return client.post(
        reverse("almacen:renombrar_nombre", args=[nombre.pk]), {"nombre": nuevo}, follow=True
    )


def _borrar(client, nombre):
    return client.post(reverse("almacen:borrar_nombre", args=[nombre.pk]), follow=True)


def _mensajes(respuesta) -> list[str]:
    """Los mensajes de la página a la que llegó (`follow=True`), como se leen."""
    return _textos(respuesta.content.decode(), "[data-mensaje]")


def test_lista_cada_nombre_con_las_claves_en_que_se_usa_tambien_las_unidades_de_opus(client, o):
    unidades.definir(o.compras, o.cemento, "SACO", D("0.05"))
    unidades.definir(o.compras, o.cal, "Saco.", D("25"))  # el mismo nombre, en otra clave
    unidades.definir(o.compras, o.cal, "TON", D("1000"))  # la de Opus del cemento
    unidades.definir(o.compras, o.arena, "CUBETA", D("0.02"))

    html = _pagina(client, o.residente)

    assert _nombres(html) == ["CUBETA", "KG", "M3", "SACO", "TON"]
    saco, ton, kg = (elemento(html, f'[data-nombre="{n}"]') for n in ("SACO", "TON", "KG"))
    assert _textos(saco, "[data-escrito]") == ["SACO"]
    assert _textos(saco, "[data-clave]") == ["MAT-CAL", "MAT-CEM"]
    assert "data-de-opus" not in saco
    # La de Opus del cemento también es unidad de compra de la cal.
    assert _textos(ton, "[data-escrito]") == ["ton"]
    assert _textos(ton, "[data-clave]") == ["MAT-CAL"]
    assert "data-de-opus" in ton
    # Una que solo es de Opus está en el catálogo, sin claves.
    assert _textos(kg, "[data-escrito]") == ["kg"]
    assert _textos(kg, "[data-clave]") == []
    assert "data-de-opus" in kg
    cubeta = elemento(html, '[data-nombre="CUBETA"]')
    assert _textos(cubeta, "[data-clave]") == ["MAT-ARE"]


def test_quien_da_de_alta_unidades_agrega_un_nombre_despues_de_ver_los_parecidos(client, o):
    unidades.definir(o.compras, o.cal, "TONELADAS", D("1000"))
    unidades.definir(o.compras, o.cemento, "SACO", D("0.05"))
    client.force_login(o.residente)

    respuesta = client.post(reverse("almacen:catalogo"), {"nombre": "Tonelada"})

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    # Se parece a la de Opus del cemento y a otra de la tabla; todavía no se agrega.
    parecidos = elemento(html, "[data-parecidos]")
    assert _textos(parecidos, "[data-parecido]") == ["ton", "TONELADAS"]
    assert "TONELADA" not in _nombres(html)
    assert "SACO" in _nombres(html)

    respuesta = client.post(reverse("almacen:catalogo"), {"nombre": "Tonelada", "confirmar": "1"})

    assert respuesta.status_code == 302
    html = _pagina(client, o.residente)
    assert _nombres(html) == ["KG", "M3", "SACO", "TON", "TONELADA", "TONELADAS"]
    nueva = elemento(html, '[data-nombre="TONELADA"]')
    assert _textos(nueva, "[data-escrito]") == ["Tonelada"]
    assert _textos(nueva, "[data-clave]") == []


def test_un_nombre_sin_parecidos_se_agrega_y_uno_que_ya_esta_no(client, o):
    unidades.definir(o.compras, o.cemento, "SACO", D("0.05"))
    client.force_login(o.residente)

    respuesta = client.post(reverse("almacen:catalogo"), {"nombre": "saco."})

    assert respuesta.status_code == 200
    assert "ya está en el catálogo" in elemento(respuesta.content.decode(), "[data-agregar-nombre]")
    # Sin parecidos, se agrega sin preguntar.
    respuesta = client.post(reverse("almacen:catalogo"), {"nombre": "Cubeta"})

    assert respuesta.status_code == 302
    html = _pagina(client, o.residente)
    assert _nombres(html) == ["CUBETA", "KG", "M3", "SACO", "TON"]
    assert _textos(elemento(html, '[data-nombre="SACO"]'), "[data-escrito]") == ["SACO"]


def test_el_administrador_sin_permisos_de_rol_ve_el_catalogo_pero_no_agrega(client, o):
    html = _pagina(client, o.admin)

    assert "data-agregar-nombre" not in html
    assert "KG" in _nombres(html)
    respuesta = client.post(reverse("almacen:catalogo"), {"nombre": "Cubeta"})
    assert respuesta.status_code == 403
    # Quien da de alta unidades sí agrega.
    assert elemento(_pagina(client, o.residente), "[data-agregar-nombre]")


def test_el_administrador_renombra_y_lo_ya_capturado_conserva_el_nombre_con_que_se_capturo(
    client, o
):
    saco = unidades.definir(o.compras, o.cemento, "SACO", D("0.05"))
    ajuste = ajustes.solicitar(
        o.almacenista, o.cemento, D("4"), en_mas=True, motivo="error_de_captura", unidad=saco
    )
    client.force_login(o.admin)

    respuesta = _renombrar(client, saco.del_catalogo, "Bulto")

    assert _mensajes(respuesta) == ["«SACO» ahora se llama «Bulto»."]
    html = _pagina(client, o.admin)
    assert _nombres(html) == ["BULTO", "KG", "M3", "TON"]
    bulto = elemento(html, '[data-nombre="BULTO"]')
    assert _textos(bulto, "[data-escrito]") == ["Bulto"]
    assert _textos(bulto, "[data-clave]") == ["MAT-CEM"]
    assert [str(u) for u in unidades.de(o.cemento)] == ["1 Bulto = 0.05 ton"]
    # El ajuste se capturó en SACO.
    client.force_login(o.almacenista)
    bandeja = client.get(reverse("almacen:ajustes", args=[o.cemento.obra.pk]))
    capturado = " ".join(elemento(bandeja.content.decode(), f"#ajuste-{ajuste.pk}").split())
    assert "4 SACO en más" in capturado
    assert "Bulto" not in capturado


def test_un_nombre_que_es_unidad_de_opus_no_se_renombra_ni_se_borra(client, o):
    kg = _a_mano(o, "Kg.")  # la de Opus de la cal: entra a la tabla, sin uso
    _a_mano(o, "CAJA")

    html = _pagina(client, o.admin)

    de_opus = elemento(html, '[data-nombre="KG"]')
    assert "data-renombrar" not in de_opus
    assert "data-borrar" not in de_opus
    # En la misma pantalla, uno que no es de Opus sí.
    caja = elemento(html, '[data-nombre="CAJA"]')
    assert elemento(caja, "[data-renombrar]")
    assert elemento(caja, "[data-borrar]")

    respuesta = _renombrar(client, kg, "Kilo")

    assert _mensajes(respuesta) == ["«kg» es la unidad de Opus de algún insumo: no se renombra."]
    assert _nombres(respuesta.content.decode()) == ["CAJA", "KG", "M3", "TON"]
    respuesta = _borrar(client, kg)
    assert _mensajes(respuesta) == ["«kg» es la unidad de Opus de algún insumo: no se borra."]
    kg.refresh_from_db()  # sigue en la tabla (en la página saldría igual, por ser de Opus)


def test_el_renglon_de_una_unidad_de_opus_no_repite_que_no_se_renombra_ni_se_borra(client, o):
    _a_mano(o, "CAJA")

    html = _pagina(client, o.admin)

    de_opus = elemento(html, '[data-nombre="KG"]')
    assert "no se renombra" not in de_opus
    assert "Es de Opus" not in html
    # Control: su primera columna sí dice que es de Opus.
    assert _textos(de_opus, "[data-de-opus]") == ["Unidad de Opus"]
    # La columna de acciones conserva su encabezado, solo para lectores de pantalla.
    encabezados = elemento(html, "[data-encabezados]")
    assert _textos(encabezados, "[data-encabezado]")[-1] == "Acciones"
    assert '<span class="solo-lector">Acciones</span>' in encabezados
    assert elemento(elemento(html, '[data-nombre="CAJA"]'), "[data-renombrar]")


def test_un_nombre_en_uso_no_se_borra_y_uno_sin_uso_si(client, o):
    saco = unidades.definir(o.compras, o.cemento, "SACO", D("0.05")).del_catalogo
    unidades.definir(o.compras, o.cal, "SACO", D("25"))
    caja = _a_mano(o, "CAJA")

    html = _pagina(client, o.admin)

    en_uso = elemento(html, '[data-nombre="SACO"]')
    assert "data-borrar" not in en_uso
    assert elemento(en_uso, "[data-renombrar]")  # en uso, sí se renombra
    assert elemento(elemento(html, '[data-nombre="CAJA"]'), "[data-borrar]")

    respuesta = _borrar(client, saco)

    assert _mensajes(respuesta) == ["«SACO» se usa en MAT-CAL, MAT-CEM: no se borra."]
    assert _nombres(respuesta.content.decode()) == ["CAJA", "KG", "M3", "SACO", "TON"]
    respuesta = _borrar(client, caja)
    assert _mensajes(respuesta) == ["«CAJA» se borró del catálogo."]
    assert _nombres(respuesta.content.decode()) == ["KG", "M3", "SACO", "TON"]


def test_solo_el_administrador_renombra_o_borra(client, o):
    caja = _a_mano(o, "CAJA")

    html = _pagina(client, o.residente)

    assert "data-renombrar" not in html
    assert "data-borrar" not in html
    assert _renombrar(client, caja, "CAJON").status_code == 403
    assert _borrar(client, caja).status_code == 403
    assert "CAJA" in _nombres(_pagina(client, o.residente))
    # El administrador, en la misma pantalla, sí.
    del_administrador = elemento(_pagina(client, o.admin), '[data-nombre="CAJA"]')
    assert elemento(del_administrador, "[data-renombrar]")
    assert elemento(del_administrador, "[data-borrar]")


def test_no_se_renombra_con_el_nombre_de_otro_del_catalogo(client, o):
    caja = _a_mano(o, "CAJA")
    _a_mano(o, "CUBETA")
    client.force_login(o.admin)

    for otro in ("Cubeta.", "TON"):  # uno de la tabla y uno de Opus
        respuesta = _renombrar(client, caja, otro)
        assert _mensajes(respuesta) == [f"«{otro}» ya está en el catálogo."]
    # Escribirlo de otro modo sí.
    respuesta = _renombrar(client, caja, "Caja")

    assert _mensajes(respuesta) == ["«CAJA» ahora se llama «Caja»."]
    html = respuesta.content.decode()
    assert _nombres(html) == ["CAJA", "CUBETA", "KG", "M3", "TON"]
    assert _textos(elemento(html, '[data-nombre="CAJA"]'), "[data-escrito]") == ["Caja"]


def test_el_administrador_marca_revisado_un_nombre_agregado_a_mano_y_no_el_de_una_unidad(client, o):
    caja = _a_mano(o, "CAJA")
    # Nuevo, con su unidad: se revisa con ella, en la página de unidades.
    unidades.definir(o.compras, o.cemento, "SACO", D("0.05"))

    html = _pagina(client, o.admin)

    assert elemento(elemento(html, '[data-nombre="CAJA"]'), "[data-revisar-nombre]")
    assert "data-revisar-nombre" not in elemento(html, '[data-nombre="SACO"]')
    respuesta = client.post(reverse("almacen:revisar_nombre", args=[caja.pk]), follow=True)
    assert _mensajes(respuesta) == ["«CAJA» revisado."]
    revisado = elemento(respuesta.content.decode(), '[data-nombre="CAJA"]')
    assert "data-revisar-nombre" not in revisado
    assert elemento(revisado, "[data-renombrar]")  # control: el renglón sigue, con sus acciones
