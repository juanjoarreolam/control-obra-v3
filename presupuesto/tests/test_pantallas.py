"""Pantallas de presupuesto: publicar versiones y el visor del árbol."""

import gzip
import json
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from archivos import turno
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import (
    asignar,
    crear_administrador,
    crear_obra,
    crear_usuario,
    nombrar,
)
from presupuesto.models import ArchivoSubido, Presupuesto
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    modificado_en_opus,
    muros_del_3_de_vuelta,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

TOTAL_DEL_FIRME = "13360.80"  # Firme del Edificio 1: 120.004 m2 × 111.34
IMPORTE_DEL_CEMENTO = "13040.41"  # Cemento explotado en el Edificio 1 (13,040.408)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def como_admin(client):
    client.force_login(crear_administrador())
    return client


def _subir(client, obra, contenido, nombre="arboleda.presupuesto.json.gz"):
    archivo = SimpleUploadedFile(nombre, contenido, content_type="application/gzip")
    return client.post(reverse("presupuesto:subir", args=[obra.pk]), {"archivo": archivo})


def test_el_administrador_sube_revisa_y_publica_la_primera_version(como_admin, obra):
    respuesta = _subir(como_admin, obra, archivo_sintetico())
    assert respuesta.status_code == 302

    revision = como_admin.get(respuesta.url).text
    assert "Versión base" in revision
    assert "Arboleda sintético" in revision

    publicada = como_admin.post(
        respuesta.url, {"destino": "", "nombre": "Prototipo A", "tipo": "urbanizacion"}
    )

    presupuesto = Presupuesto.objects.get(obra=obra)
    assert presupuesto.nombre == "Prototipo A"
    assert publicada.url == reverse("presupuesto:presupuesto", args=[presupuesto.pk])
    # Sin cuentas: en la versión 1 no hay una anterior con la cual comparar.
    assert mensajes(como_admin.get(publicada.url).text) == [
        "Versión 1 de Prototipo A publicada. Publicado como presupuesto de urbanización."
    ]


def test_publicar_cuenta_los_renglones_nuevos_y_no_los_llama_pendientes(como_admin, obra):
    presupuesto = publicar_sintetico(obra).presupuesto

    def publicar(contenido):
        respuesta = _subir(como_admin, obra, contenido)
        return como_admin.post(respuesta.url, {}, follow=True).text

    con_uno = publicar(modificado_en_opus())
    con_tres = publicar(muros_del_3_de_vuelta())

    tipo = "Publicado como presupuesto de urbanización."
    assert mensajes(con_uno) == [
        f"Versión 2 de {presupuesto} publicada: 1 renglón nuevo y 2 retirados. {tipo}"
    ]
    assert mensajes(con_tres) == [
        f"Versión 3 de {presupuesto} publicada: 3 renglones nuevos y 1 retirado. {tipo}"
    ]


def test_el_presupuesto_dice_renglones_nuevos_y_no_pendientes(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    publicar_sintetico(obra, muros_del_3_de_vuelta())
    _ver(client, "control-de-obra", obra)
    url = reverse("presupuesto:presupuesto", args=[presupuesto.pk])

    de_la_3 = client.get(url).text
    de_la_2 = client.get(url, {"version": "2"}).text

    explicacion = "Renglones que no venían en la versión anterior."
    nuevos_3, nuevos_2 = (elemento(h, "[data-renglones-nuevos]") for h in (de_la_3, de_la_2))
    assert texto(nuevos_3).startswith(
        f"3 renglones nuevos en esta versión {explicacion} Clave Descripción"
    )
    assert texto(nuevos_2).startswith(
        f"1 renglón nuevo en esta versión {explicacion} Clave Descripción"
    )
    assert "3 nuevos · 1 retirado" in texto(elemento(de_la_3, "[data-version='3']"))


def test_publicar_otra_vez_el_mismo_respaldo_avisa_que_no_deja_nuevos_ni_retirados(
    como_admin, obra
):
    presupuesto = publicar_sintetico(obra).presupuesto
    respuesta = _subir(como_admin, obra, archivo_sintetico())

    revision = como_admin.get(respuesta.url).text
    publicada = como_admin.post(respuesta.url, {}, follow=True).text

    assert "Versión 2 de Arboleda sintético" in revision
    assert "0 renglones nuevos" in revision
    assert "0 retirados" in revision
    assert (
        "Versión 2 de Arboleda sintético publicada: 0 renglones nuevos y 0 retirados." in publicada
    )
    assert presupuesto.versiones.count() == 2


def test_la_revision_cuenta_los_renglones_nuevos_y_retirados_en_singular_y_en_plural(
    como_admin, obra
):
    publicar_sintetico(obra)
    respuesta = _subir(como_admin, obra, modificado_en_opus())  # 1 renglón nuevo y 2 retirados

    cambios = texto(elemento(como_admin.get(respuesta.url).text, "[data-cambios]"))

    assert cambios.startswith("1 renglón nuevo (")
    assert ") y 2 retirados respecto de la versión vigente." in cambios
    # Al revés: publicada esa, el archivo de antes trae 2 renglones nuevos y retira 1.
    publicar_sintetico(obra, modificado_en_opus())
    respuesta = _subir(como_admin, obra, archivo_sintetico())
    cambios = texto(elemento(como_admin.get(respuesta.url).text, "[data-cambios]"))
    assert cambios.startswith("2 renglones nuevos (")
    assert ") y 1 retirado respecto de la versión vigente." in cambios


def _revision(client, obra, contenido) -> str:
    return client.get(_subir(client, obra, contenido).url).text


def _que_cambian(revision: str, marca: str) -> list[str]:
    """Lo que dice cada renglón nuevo (`data-nuevo`) o retirado de la revisión."""
    detalle = elemento(revision, "[data-que-renglones]")
    return [texto(fila) for fila in elementos(detalle, f"[{marca}]")]


def test_la_revision_nombra_los_renglones_nuevos_y_los_retirados_con_su_lote(como_admin, obra):
    publicar_sintetico(obra, nivel_de_lotificacion=2)

    revision = _revision(como_admin, obra, modificado_en_opus())

    assert _que_cambian(revision, "data-nuevo") == [
        "C-MURO Muro de block Entrega de Edificio 1 Nuevo"
    ]
    assert _que_cambian(revision, "data-retirado") == [
        "Muros Entrega de Edificio 3 Retirado",
        "C-MURO Muro de block Entrega de Edificio 3 Retirado",
    ]
    # Sin montos: el del muro nuevo, 10 m2 a $113.40, no sale.
    la_version = elemento(revision, "[data-la-version]")
    assert "$" not in la_version
    assert not muestra_monto(la_version, "1134.00")


def test_la_revision_de_un_presupuesto_sin_lotes_los_nombra_sin_lote(como_admin, obra):
    publicar_sintetico(obra)

    revision = _revision(como_admin, obra, modificado_en_opus())

    assert _que_cambian(revision, "data-nuevo") == ["C-MURO Muro de block — Nuevo"]


# El muro del Edificio 1, de 40 m2 a 41.
UN_M2_MAS = {"Cantidad": D("41"), "Total": D("4649.40")}


def _con_otras_cifras(importe: str = "53690.40", **de_cada_renglon) -> bytes:
    """El sintético con los campos dados en cada renglón («r22» → {"Cantidad": D("41")}) y el
    `importe` del proyecto."""
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D(importe)}
    renglones = [
        {**r, **de_cada_renglon.get(f"r{r['RenglonDePresupuestoId']}", {})}
        for r in opus_sintetico.renglones()
    ]
    return archivo_sintetico(renglones=renglones, proyecto=proyecto)


@pytest.mark.parametrize(
    ("cambia", "dice"),
    [
        (
            {"importe": "53803.80", "r22": UN_M2_MAS},
            "Además, 1 concepto cambia de cantidad o de precio.",
        ),
        (
            {"importe": "53803.80", "r22": UN_M2_MAS, "r32": {"PrecioUnitario": D("113.41")}},
            "Además, 2 conceptos cambian de cantidad o de precio.",
        ),
        # La base guarda seis decimales: el séptimo no es un cambio. Tampoco el nombre, pero ya no
        # es el mismo archivo.
        (
            {"r22": {"Cantidad": D("40.0000001"), "Descripcion": "Muro de block"}},
            "Los conceptos que siguen no cambian de cantidad ni de precio.",
        ),
        ({}, "Este archivo es igual a la versión vigente."),
    ],
    ids=["cantidad", "cantidad_y_precio", "solo_el_nombre", "igual"],
)
def test_la_revision_dice_cuantos_conceptos_cambian_de_cantidad_o_de_precio(
    como_admin, obra, cambia, dice
):
    publicar_sintetico(obra)

    revision = _revision(como_admin, obra, _con_otras_cifras(**cambia))

    assert texto(elemento(revision, "[data-cambios]")).startswith("0 renglones nuevos")
    assert texto(elemento(revision, "[data-cantidad-o-precio]")) == dice
    assert not elementos(revision, "[data-que-renglones]")


def test_un_respaldo_de_otra_fecha_sin_cambios_no_es_el_mismo_archivo(como_admin, obra):
    publicar_sintetico(obra)
    respaldo = {**opus_sintetico.tablas().respaldo, "BackupFinishDate": "2026-11-19T23:30:00"}

    revision = _revision(como_admin, obra, archivo_sintetico(respaldo=respaldo))

    assert texto(elemento(revision, "[data-cantidad-o-precio]")) == (
        "Los conceptos que siguen no cambian de cantidad ni de precio."
    )


def test_la_revision_de_la_version_base_no_compara(como_admin, obra):
    revision = _revision(como_admin, obra, archivo_sintetico())

    assert "Versión base" in revision
    assert not elementos(revision, "[data-cantidad-o-precio]")


def test_la_revision_muestra_la_fecha_del_respaldo_como_la_escribio_opus(como_admin, obra):
    respaldo = {**opus_sintetico.tablas().respaldo, "BackupFinishDate": "2026-10-19T23:30:00"}
    respuesta = _subir(como_admin, obra, archivo_sintetico(respaldo=respaldo))

    revision = como_admin.get(respuesta.url).text

    assert texto(elemento(revision, "[data-fecha-del-respaldo]")) == "19 Oct 2026, 23:30"
    assert "2026-10-19T23:30" not in revision


@pytest.mark.parametrize(
    ("de_opus", "se_lee"),
    [
        ("19/10/2026 23:30", ["19/10/2026 23:30"]),
        ("None", ["None"]),
        ("", []),
        # Control: con zona, la hora es la que escribió Opus, sin correrla a la de la obra.
        ("2026-10-19T23:30:00-03:00", ["19 Oct 2026, 23:30"]),
    ],
)
def test_una_fecha_del_respaldo_que_no_se_puede_leer_se_pinta_tal_cual(
    como_admin, obra, de_opus, se_lee
):
    respaldo = {**opus_sintetico.tablas().respaldo, "BackupFinishDate": de_opus}
    respuesta = _subir(como_admin, obra, archivo_sintetico(respaldo=respaldo))

    revision = como_admin.get(respuesta.url)

    assert revision.status_code == 200
    del_respaldo = elemento(revision.text, "[data-respaldo]")
    assert "arboleda-sintetico.bak" in del_respaldo
    fechas = [texto(f) for f in elementos(del_respaldo, "[data-fecha-del-respaldo]")]
    assert fechas == se_lee
    assert ("(" in texto(del_respaldo)) == bool(se_lee)


def test_un_archivo_que_no_es_del_importador_se_rechaza(como_admin, obra):
    respuesta = _subir(como_admin, obra, b"no es un archivo del importador")

    assert respuesta.status_code == 200
    assert "no es un archivo del importador de Opus" in respuesta.text


def test_un_archivo_de_otra_version_se_rechaza_citandola_traiga_lo_que_traiga(como_admin, obra):
    # Medio par suelto no se puede escribir en la página: se cita con «?» en su lugar.
    contenido = json.loads(gzip.decompress(archivo_sintetico()))
    contenido["version"] = "7" + chr(0xD800) + "7"

    respuesta = _subir(como_admin, obra, gzip.compress(json.dumps(contenido).encode()))

    assert respuesta.status_code == 200
    error = texto(elemento(respuesta.text, "#id_archivo_error"))
    assert error.startswith("El archivo es la versión 7?7 del archivo; esta app lee la 2.")
    assert not ArchivoSubido.objects.exists()


def test_un_archivo_con_el_gzip_danado_se_rechaza_con_mensaje(como_admin, obra):
    datos = archivo_sintetico()
    danado = datos[:10] + b"\xff" * 30 + datos[40:]

    respuesta = _subir(como_admin, obra, danado)

    assert respuesta.status_code == 200
    assert "El archivo no es válido" in respuesta.text


def test_un_proyecto_de_opus_con_nombre_muy_largo_se_publica_con_el_nombre_recortado(
    como_admin, obra
):
    largo = "Fraccionamiento " * 20  # 320 caracteres; el nombre del presupuesto admite 200
    respuesta = _subir(como_admin, obra, de_otro_archivo(nombre=largo))

    revision = como_admin.get(respuesta.url)
    publicada = como_admin.post(respuesta.url, {"destino": "", "tipo": "urbanizacion"})

    assert largo in revision.text  # El proyecto de Opus se muestra completo.
    assert publicada.status_code == 302
    presupuesto = Presupuesto.objects.get(obra=obra)
    assert len(presupuesto.nombre) == 200
    assert presupuesto.vigente.origen["proyecto"] == largo


def test_subir_y_revisar_un_presupuesto_van_de_uno_en_uno_con_lo_demas_pesado(
    como_admin, obra, monkeypatch
):
    """Cada uno lee el archivo entero en memoria (`archivos.turno`)."""
    revision = _subir(como_admin, obra, archivo_sintetico()).url
    monkeypatch.setattr(turno, "ESPERA", 0.05)

    with turno.de_uno_en_uno():
        al_subir = _subir(como_admin, obra, modificado_en_opus())
        al_revisar = como_admin.get(revision)
        formulario = como_admin.get(reverse("presupuesto:subir", args=[obra.pk]))

    assert (al_subir.status_code, al_revisar.status_code) == (503, 503)
    assert formulario.status_code == 200  # vacío no lee ningún archivo: no espera turno
    assert ArchivoSubido.objects.count() == 1
    assert como_admin.get(revision).status_code == 200
    assert _subir(como_admin, obra, modificado_en_opus()).status_code == 302


def test_la_ruta_de_publicar_lleva_a_la_obra_solo_a_quien_la_ve(client, obra):
    """El administrador publica sin rol en la obra: su ruta va a la lista de obras, que sí abre."""
    administrador = crear_administrador()
    client.force_login(administrador)
    presupuesto = reverse("presupuesto:presupuesto", args=[publicar_sintetico(obra).presupuesto.pk])
    revision = _subir(client, obra, modificado_en_opus()).url
    pantallas = [reverse("presupuesto:subir", args=[obra.pk]), revision, presupuesto]
    a_la_obra = f'href="{reverse("obras:obra", args=[obra.pk])}">{obra.nombre}</a>'
    a_la_lista = f'href="{reverse("obras:lista")}">{obra.nombre}</a>'

    def rutas():
        return [elemento(client.get(url).text, "[data-migas]") for url in pantallas]

    for ruta in rutas():
        assert a_la_lista in ruta and a_la_obra not in ruta

    asignar(administrador, "residente", obra)  # control: con rol en la obra

    for ruta in rutas():
        assert a_la_obra in ruta and a_la_lista not in ruta


def test_solo_el_administrador_publica(client, obra):
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    archivo = publicar_sintetico(obra).archivo
    client.force_login(control)

    assert client.get(reverse("presupuesto:subir", args=[obra.pk])).status_code == 403
    assert client.get(reverse("presupuesto:revisar", args=[archivo.pk])).status_code == 403


def test_el_administrador_resuelve_en_pantalla_la_clave_que_no_coincide(como_admin, obra):
    publicar_sintetico(obra)
    recursos = recursos_con("MAT-CEM", UnidadMedida="saco", Descripcion="Cemento CPC 30R")
    respuesta = _subir(como_admin, obra, de_otro_archivo(recursos=recursos))

    revision = como_admin.get(respuesta.url).text
    nuevo = {"destino": "", "nombre": "Urbanización", "tipo": "urbanizacion"}
    sin_decidir = como_admin.post(respuesta.url, nuevo)
    decidido = como_admin.post(respuesta.url, {**nuevo, "resolucion-MAT-CEM": "archivo"})

    assert "MAT-CEM" in revision
    assert "saco" in revision
    assert "Falta decidir la unidad y descripción de: MAT-CEM." in sin_decidir.text
    assert decidido.status_code == 302
    assert Presupuesto.objects.filter(obra=obra, nombre="Urbanización").exists()


def _ver(client, rol, obra):
    usuario = crear_usuario(rol)
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


def _url_renglon(presupuesto, opus_id, vista="renglon", version=None):
    url = reverse(
        f"presupuesto:{vista}", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )
    return url if version is None else f"{url}?version={version}"


def test_el_visor_recorre_el_arbol_vigente_y_explota_un_agrupador(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _ver(client, "residente", obra)

    inicio = client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text
    edificio = client.get(_url_renglon(presupuesto, 20)).text
    explosion = client.get(_url_renglon(presupuesto, 20, "explosion")).text

    # El árbol vigente: su única fila, «Presupuesto» (renglón 2), con la liga a su renglón.
    liga = f'href="{_url_renglon(presupuesto, 2)}">Presupuesto</a>'
    assert liga in elemento(inicio, "[data-arbol]")
    assert "Cimentación" in edificio
    assert "Muros" in edificio
    assert "Cemento gris" in explosion
    assert "65.2020" in explosion  # bultos, en unidad de Opus
    assert "bulto" in explosion


@pytest.mark.parametrize("vista", ["renglon", "explosion"])
def test_quien_no_debe_ver_montos_no_los_ve_en_el_visor(client, obra, vista):
    presupuesto = publicar_sintetico(obra).presupuesto
    opus_id, monto = (23, TOTAL_DEL_FIRME) if vista == "renglon" else (20, IMPORTE_DEL_CEMENTO)
    url = _url_renglon(presupuesto, opus_id, vista)

    assert muestra_monto(_ver(client, "compras", obra).get(url), monto)
    assert not muestra_monto(_ver(client, "almacenista", obra).get(url), monto)


def test_las_versiones_anteriores_se_siguen_consultando(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    _ver(client, "control-de-obra", obra)

    vigente_3 = client.get(_url_renglon(presupuesto, 30)).text
    base_3 = client.get(_url_renglon(presupuesto, 30, version=1)).text
    versiones = client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text

    assert "Muros" not in vigente_3
    assert "Muros" in base_3
    assert "Versión base" in versiones
    assert "1 nuevo · 2 retirados" in texto(elemento(versiones, "[data-version='2']"))


def _version_mostrada(client, presupuesto, version: str):
    url = reverse("presupuesto:presupuesto", args=[presupuesto.pk])
    respuesta = client.get(url, {"version": version})
    assert respuesta.status_code == 200
    return texto(elemento(respuesta.text, "[data-version-mostrada]"))


# El número de `?version=` lo lee `cuentas.enviados` (tarjeta 10 de la revisión del 9 dic 2026):
# lo que no son dígitos ASCII, o no cabe, muestra la vigente, como «abc». Antes, con `int`, «-1» y
# uno de 25 cifras daban 404 y «+1» mostraba la versión 1. Decidido: se queda así.
@pytest.mark.parametrize(
    "version", ["-1", "+1", "1" * 25, "abc"], ids=["negativo", "con-signo", "25-cifras", "texto"]
)
def test_una_version_que_no_se_lee_muestra_la_vigente(client, obra, version):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    _ver(client, "control-de-obra", obra)

    assert _version_mostrada(client, presupuesto, version) == "versión vigente (2)"
    # Controles: la que existe se muestra; la que no existe da 404.
    assert _version_mostrada(client, presupuesto, "1") == "versión 1, no vigente"
    url = reverse("presupuesto:presupuesto", args=[presupuesto.pk])
    assert client.get(url, {"version": "99"}).status_code == 404


def _cambios(html, numero):
    """Lo que dice la columna «Cambios» (la última) del renglón de esa versión."""
    return texto(elemento(html, f"[data-version='{numero}']")).rsplit(" · ", 1)


def test_cada_version_cuenta_sus_renglones_nuevos_y_los_que_retira_de_la_anterior(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())  # 1 nuevo (40); retira 31 y 32
    publicar_sintetico(obra, muros_del_3_de_vuelta())  # vuelven 31 y 32, nuevo 41; retira 40
    _ver(client, "control-de-obra", obra)

    versiones = client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text

    assert _cambios(versiones, 1)[-1] == "0 retirados"
    assert _cambios(versiones, 1)[0].endswith(" 0 nuevos")
    assert _cambios(versiones, 2)[-1] == "2 retirados"
    assert _cambios(versiones, 2)[0].endswith(" 1 nuevo")
    # Contados contra la base, serían 0 retirados: se cuentan contra la anterior.
    assert _cambios(versiones, 3)[-1] == "1 retirado"
    assert _cambios(versiones, 3)[0].endswith(" 3 nuevos")


def _con_versiones(obra, cuantas):
    contenidos = [None, modificado_en_opus(), muros_del_3_de_vuelta(), modificado_en_opus()]
    for contenido in contenidos[:cuantas]:
        presupuesto = publicar_sintetico(obra, contenido).presupuesto
    return presupuesto


def _consultas_de_la_pagina(client, presupuesto):
    with CaptureQueriesContext(connection) as consultas:
        pagina = client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk]))
    return pagina.text, len(consultas)


def test_la_tabla_de_versiones_no_hace_mas_consultas_con_mas_versiones(client):
    chica, grande = crear_obra("Chica"), crear_obra("Grande")
    de_dos, de_cuatro = _con_versiones(chica, 2), _con_versiones(grande, 4)
    usuario = crear_usuario("control-de-obra")
    asignar(usuario, "control-de-obra", chica)
    asignar(usuario, "control-de-obra", grande)
    client.force_login(usuario)

    _, con_dos = _consultas_de_la_pagina(client, de_dos)
    pagina, con_cuatro = _consultas_de_la_pagina(client, de_cuatro)

    assert con_cuatro == con_dos
    # Control: la tabla trae las cuatro versiones, cada una con su número.
    renglones = elementos(pagina, "[data-version]")
    assert [r.split('data-version="')[1].split('"')[0] for r in renglones] == ["4", "3", "2", "1"]


def test_la_historia_de_versiones_nombra_a_quien_publico_con_su_nombre(client, obra):
    quien = nombrar(crear_administrador("asofia"), "Ana Sofía", "Treviño Morales")
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus(), quien=quien)
    _ver(client, "control-de-obra", obra)

    versiones = client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).text

    assert "Ana Sofía Treviño Morales (asofia)" in elemento(versiones, "[data-version='2']")
    assert "admin-presupuestos" in elemento(versiones, "[data-version='1']")


def test_quien_no_tiene_rol_en_la_obra_no_ve_su_presupuesto(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _ver(client, "residente", crear_obra("Real del Valle"))

    assert client.get(reverse("presupuesto:presupuesto", args=[presupuesto.pk])).status_code == 403
    assert client.get(_url_renglon(presupuesto, 20, "explosion")).status_code == 403


# Sin lo que va en porcentaje (Herramienta menor, `(%)mo`), por unidad: Muro 113.40 - 2.40 y Firme
# 111.34 - 0.24 (el muro que lleva dentro). Raíz: 3 × (40 × 111.00 + 120.004 × 111.10).
RAIZ_SIN_BOLSA = "53317.33"  # 53,317.3332, lo mismo que suma su explosión sin la bolsa
RAIZ_CON_BOLSA = "53690.40"  # el total de Opus


def test_sin_permiso_de_ver_la_bolsa_el_renglon_raiz_muestra_lo_mismo_que_su_explosion(
    client, obra
):
    presupuesto = publicar_sintetico(obra).presupuesto
    residente = _ver(client, "residente", obra)  # ve costos, no la bolsa

    renglon = residente.get(_url_renglon(presupuesto, 1))
    explosion = residente.get(_url_renglon(presupuesto, 1, "explosion"))

    assert muestra_monto(explosion, RAIZ_SIN_BOLSA)
    assert muestra_monto(renglon, RAIZ_SIN_BOLSA)
    assert not muestra_monto(renglon, RAIZ_CON_BOLSA)


def test_con_permiso_de_ver_la_bolsa_el_importe_incluye_lo_que_va_en_porcentaje(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    compras = _ver(client, "compras", obra)  # ve costos y la bolsa

    renglon = compras.get(_url_renglon(presupuesto, 1))

    assert muestra_monto(renglon, RAIZ_CON_BOLSA)
    assert not muestra_monto(renglon, RAIZ_SIN_BOLSA)


@pytest.mark.parametrize(
    ("opus_id", "sin_bolsa", "con_bolsa"),
    [
        # Edificio 1: su importe y el de sus agrupadores (Cimentación y Muros) en el árbol.
        (20, ["17772.44", "13332.44", "4440.00"], ["17896.80", "13360.80", "4536.00"]),
        # Muros: el concepto Muro (40 m2), su precio unitario y su importe.
        (21, ["111.00", "4440.00"], ["113.40", "4536.00"]),
        # Cimentación: el concepto Firme (120.004 m2).
        (23, ["111.10", "13332.44"], ["111.34", "13360.80"]),
    ],
)
def test_en_el_arbol_cada_agrupador_y_concepto_excluye_la_bolsa_si_no_se_puede_ver(
    client, obra, opus_id, sin_bolsa, con_bolsa
):
    presupuesto = publicar_sintetico(obra).presupuesto
    url = _url_renglon(presupuesto, opus_id)

    residente = _ver(client, "residente", obra).get(url)
    assert all(muestra_monto(residente, monto) for monto in sin_bolsa)
    assert not any(muestra_monto(residente, monto) for monto in con_bolsa)

    compras = _ver(client, "compras", obra).get(url)
    assert all(muestra_monto(compras, monto) for monto in con_bolsa)
    assert not any(muestra_monto(compras, monto) for monto in sin_bolsa)
