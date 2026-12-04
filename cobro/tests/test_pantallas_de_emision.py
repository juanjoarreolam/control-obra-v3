"""Las pantallas de emitir y cancelar la estimación al cliente y el historial del contrato (#206).
Emite y cancela quien prepara (y ve) las estimaciones; descarga el PDF emitido quien tiene «ver
estimaciones al cliente» y nadie más ve sus montos (ADR 0004). La imagen de firma solo sale
dentro del PDF emitido: en ninguna pantalla ni en el PDF de borrador (ADR 0007)."""

import datetime
from decimal import Decimal as D

import pytest
from django.template import defaultfilters
from django.urls import reverse

import archivos
from cobro import borradores, emision
from cobro.models import Firmante, FotoDeLaEstimacion, Papel, PlanoDeConjunto
from cobro.tests.imagenes import foto, png, tamanos_de_imagenes
from cobro.tests.utiles import a_mano, capturar, emitir, ligado
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

PRECIO = D("987654.32")  # el P.A. de la banqueta: un monto que no aparece por casualidad
LIQUIDO = D("938271.60")  # el PRECIO menos el 5 % de retención (49,382.72)
FIRMAS = [(123, 45), (131, 47)]  # el tamaño de las dos imágenes de firma; ninguna otra lo tiene


def _con(clave, obra):
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)
    return usuario


@pytest.fixture
def firmas(del_valle):
    claves = []
    for papel, tamano in zip(Papel, FIRMAS, strict=True):
        clave = archivos.guardar("firmas/", png(*tamano, transparente=True), "image/png")
        Firmante.objects.create(
            contrato=del_valle,
            papel=papel,
            nombre=f"Firmante {papel.label}",
            cargo="Firma",
            firma=clave,
        )
        claves.append(clave)
    return claves


@pytest.fixture
def banqueta(control, del_valle):
    concepto = a_mano(del_valle, control, precio=PRECIO)
    concepto.planos.add(
        PlanoDeConjunto.objects.create(
            contrato=del_valle,
            nombre="Conjunto etapa 1",
            archivo=archivos.guardar("planos/", png(300, 200), "image/png"),
            subido_por=control,
            subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
        )
    )
    return concepto


def _borrador(control, del_valle, banqueta):
    elegido = borradores.crear(control, del_valle)
    borradores.a_mano(elegido, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    FotoDeLaEstimacion.objects.create(
        estimacion=elegido,
        concepto=banqueta,
        clave=archivos.guardar("fotos/", foto(), "image/jpeg"),
    )
    return elegido


@pytest.fixture
def borrador(control, del_valle, banqueta, firmas):
    return _borrador(control, del_valle, banqueta)


@pytest.fixture
def emitida(control, borrador):
    return emision.emitir(control, borrador)


# Emitir.


def test_control_de_obra_emite_el_borrador_desde_su_pantalla(client, control, borrador):
    client.force_login(control)
    pantalla = client.get(reverse("cobro:borrador", args=[borrador.pk]))
    assert reverse("cobro:emitir", args=[borrador.pk]) in pantalla.text

    respuesta = client.post(reverse("cobro:emitir", args=[borrador.pk]), follow=True)

    borrador.refresh_from_db()
    assert borrador.es_emitida and borrador.pdf
    assert respuesta.redirect_chain[-1][0] == reverse("cobro:estimacion", args=[borrador.pk])
    assert "emitida" in respuesta.text
    assert "Emitió" in respuesta.text


def test_emitir_sin_foto_avisa_nombrando_el_concepto_y_sigue_en_borrador(
    client, control, borrador, banqueta
):
    FotoDeLaEstimacion.objects.filter(estimacion=borrador).delete()
    client.force_login(control)

    respuesta = client.post(reverse("cobro:emitir", args=[borrador.pk]), follow=True)

    assert f"«{banqueta.clave}» no tiene foto" in respuesta.text
    borrador.refresh_from_db()
    assert borrador.es_borrador


# Descargar.


@pytest.mark.parametrize("clave", ["control-de-obra", "contabilidad", "direccion"])
def test_quien_ve_estimaciones_al_cliente_descarga_el_pdf_emitido_tal_cual_se_guardo(
    client, obra, emitida, archivos_en_memoria, clave
):
    client.force_login(_con(clave, obra))

    respuesta = client.get(reverse("cobro:pdf", args=[emitida.pk]))

    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == "application/pdf"
    assert "borrador" not in respuesta["Content-Disposition"]
    assert respuesta.content == archivos_en_memoria.objetos[emitida.pdf]


def test_la_descarga_sirve_el_guardado_aunque_cambien_el_plano_y_la_firma(
    client, control, emitida, del_valle
):
    client.force_login(control)
    url = reverse("cobro:pdf", args=[emitida.pk])
    primera = client.get(url).content

    plano = del_valle.planos.get()
    plano.archivo = archivos.guardar("planos/", png(500, 400, (200, 0, 0)), "image/png")
    plano.save()
    firmante = del_valle.firmantes.get(papel=Papel.REALIZO)
    firmante.firma = archivos.guardar("firmas/", png(99, 33), "image/png")
    firmante.save()

    assert client.get(url).content == primera


@pytest.mark.parametrize("clave", ["residente", "almacenista", "compras"])
def test_quien_no_ve_estimaciones_al_cliente_no_descarga_ni_ve_montos_ni_emite_ni_cancela(
    client, obra, del_valle, banqueta, firmas, control, clave
):
    emitida = emision.emitir(control, _borrador(control, del_valle, banqueta))
    client.force_login(_con(clave, obra))

    for url in [
        reverse("cobro:pdf", args=[emitida.pk]),
        reverse("cobro:estimacion", args=[emitida.pk]),
        reverse("cobro:estimaciones", args=[del_valle.pk]),
        reverse("cobro:cancelar", args=[emitida.pk]),
    ]:
        respuesta = client.get(url)
        assert respuesta.status_code == 403, url
        assert not muestra_monto(respuesta, PRECIO), url
        assert b"%PDF" not in respuesta.content, url
    assert (
        client.post(reverse("cobro:cancelar", args=[emitida.pk]), {"motivo": "x"}).status_code
        == 403
    )
    siguiente = borradores.crear(control, del_valle)
    assert client.post(reverse("cobro:emitir", args=[siguiente.pk])).status_code == 403
    emitida.refresh_from_db()
    assert emitida.es_emitida


def test_contabilidad_ve_y_descarga_pero_no_emite_ni_cancela(
    client, obra, del_valle, banqueta, firmas, control
):
    emitida = emision.emitir(control, _borrador(control, del_valle, banqueta))
    siguiente = _borrador(control, del_valle, banqueta)
    client.force_login(_con("contabilidad", obra))

    resumen = client.get(reverse("cobro:estimacion", args=[emitida.pk]))
    descarga = client.get(reverse("cobro:pdf", args=[emitida.pk]))

    assert muestra_monto(resumen, PRECIO)
    assert descarga.status_code == 200
    assert descarga["Content-Type"] == "application/pdf"
    assert reverse("cobro:cancelar", args=[emitida.pk]) not in resumen.text
    assert client.get(reverse("cobro:cancelar", args=[emitida.pk])).status_code == 403
    assert client.post(reverse("cobro:emitir", args=[siguiente.pk])).status_code == 403


def test_preparar_sin_ver_estimaciones_no_emite_ni_cancela(
    client, obra, del_valle, banqueta, firmas, control
):
    emitida = emision.emitir(control, _borrador(control, del_valle, banqueta))
    siguiente = _borrador(control, del_valle, banqueta)
    Rol.objects.create(
        clave="solo-prepara", nombre="Solo prepara", permisos=["estimaciones.preparar"]
    )
    client.force_login(_con("solo-prepara", obra))

    assert client.get(reverse("cobro:pdf", args=[emitida.pk])).status_code == 403
    assert client.get(reverse("cobro:cancelar", args=[emitida.pk])).status_code == 403
    assert client.post(reverse("cobro:emitir", args=[siguiente.pk])).status_code == 403


# Cancelar.


def test_cancelar_con_un_borrador_despues_pide_confirmar_que_se_borra(
    client, control, del_valle, banqueta, emitida
):
    siguiente = _borrador(control, del_valle, banqueta)
    client.force_login(control)
    url = reverse("cobro:cancelar", args=[emitida.pk])

    pantalla = client.get(url)
    assert f"borrador de la {siguiente.numero}" in pantalla.text
    sin_confirmar = client.post(url, {"motivo": "Periodo equivocado"})
    assert sin_confirmar.status_code == 200
    assert del_valle.estimaciones.filter(pk=siguiente.pk).exists()

    respuesta = client.post(url, {"motivo": "Periodo equivocado", "borrar_borrador": "on"})

    nuevo = borradores.de(del_valle)
    assert nuevo.numero == emitida.numero and nuevo.pk != siguiente.pk
    assert respuesta.url == reverse("cobro:borrador", args=[nuevo.pk])
    emitida.refresh_from_db()
    assert emitida.es_cancelada


def test_el_borrador_precargado_avisa_la_unidad_de_la_cancelada_que_ya_no_esta_terminada(
    client, obra, control, del_valle, lotes, muros, firmas, archivos_en_memoria
):
    ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    emitida = emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]], 75)
    nuevo = emision.cancelar(control, emitida, "Revisar el edificio 1")
    client.force_login(control)

    pantalla = client.get(reverse("cobro:borrador", args=[nuevo.pk]))

    assert "Unidades: 1 entran" in pantalla.text
    # El aviso nombra la unidad: la clave del concepto ya sale en el encabezado de su fila.
    assert f"{lotes[0].nombre} · Lote completo viene de la estimación cancelada" in pantalla.text


def test_solo_se_ofrece_cancelar_la_ultima_emitida(client, control, del_valle, banqueta, emitida):
    segunda = emision.emitir(control, _borrador(control, del_valle, banqueta))
    client.force_login(control)

    primera = client.get(reverse("cobro:estimacion", args=[emitida.pk]))
    ultima = client.get(reverse("cobro:estimacion", args=[segunda.pk]))

    assert reverse("cobro:cancelar", args=[emitida.pk]) not in primera.text
    assert reverse("cobro:cancelar", args=[segunda.pk]) in ultima.text
    rechazo = client.post(reverse("cobro:cancelar", args=[emitida.pk]), {"motivo": "Error"})
    assert "Solo se cancela la última" in rechazo.text
    emitida.refresh_from_db()
    assert emitida.es_emitida


def test_un_borrador_no_se_cancela(client, control, borrador):
    client.force_login(control)

    assert client.get(reverse("cobro:cancelar", args=[borrador.pk])).status_code == 404


def test_el_historial_lleva_estado_periodo_importe_liquido_pdf_y_quien(
    client, obra, control, del_valle, banqueta, emitida
):
    nuevo = emision.cancelar(control, emitida, "El cliente pidió otro periodo")
    # El reemplazo nace con lo de la cancelada: otro periodo y otro volumen, para que cada fila
    # tenga sus cifras.
    borradores.cambiar(
        nuevo, inicio=datetime.date(2026, 10, 3), fin=datetime.date(2026, 10, 17), viviendas=None
    )
    borradores.a_mano(nuevo, banqueta, volumen=D("2"), renglones=[("Calle Pino", D("2"))])
    nuevo.refresh_from_db()
    client.force_login(_con("contabilidad", obra))

    respuesta = client.get(reverse("cobro:estimaciones", args=[del_valle.pk]))

    assert "Historial del contrato" in respuesta.text
    # La carátula de arriba también pinta el borrador, su importe y su líquido: se busca en
    # cada fila del historial.
    cancelada = elemento(respuesta.text, f"[data-historial={emitida.pk}]")
    assert "etiqueta--cancelada" in cancelada
    assert f"Emitió {control}" in cancelada and f"Canceló {control}" in cancelada
    assert "El cliente pidió otro periodo" in cancelada
    assert reverse("cobro:pdf", args=[emitida.pk]) in cancelada
    del_borrador = elemento(respuesta.text, f"[data-historial={nuevo.pk}]")
    assert "etiqueta--borrador" in del_borrador
    assert reverse("cobro:pdf", args=[nuevo.pk]) in del_borrador
    # Importe y líquido: 1 × PRECIO en la cancelada y 2 × PRECIO en el borrador, con el 5 %.
    for fila, estimacion, importe, liquido in (
        (cancelada, emitida, PRECIO, LIQUIDO),
        (del_borrador, nuevo, D("1975308.64"), D("1876543.21")),
    ):
        inicio, fin = (defaultfilters.date(d, "j M Y") for d in (estimacion.inicio, estimacion.fin))
        assert f"{inicio} al {fin}" in fila
        assert muestra_monto(fila, importe) and muestra_monto(fila, liquido)


# La imagen de firma.


@pytest.mark.parametrize("clave", ["control-de-obra", "contabilidad", "direccion"])
def test_la_imagen_de_firma_no_sale_en_ninguna_pantalla_ni_en_el_pdf_de_borrador(
    client, obra, control, del_valle, banqueta, firmas, emitida, clave
):
    segunda = emision.emitir(control, _borrador(control, del_valle, banqueta))
    emision.cancelar(control, segunda, "Error de captura")
    nuevo = borradores.de(del_valle)
    client.force_login(_con(clave, obra))

    pantallas = [
        reverse("cobro:estimaciones", args=[del_valle.pk]),
        reverse("cobro:estimacion", args=[emitida.pk]),
        reverse("cobro:estimacion", args=[segunda.pk]),
        reverse("cobro:estimacion", args=[nuevo.pk]),
        reverse("cobro:contrato", args=[del_valle.pk]),
    ]
    if clave == "control-de-obra":
        pantallas += [
            reverse("cobro:borrador", args=[nuevo.pk]),
            reverse("cobro:cancelar", args=[emitida.pk]),
        ]
    for url in pantallas:
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        for firma in firmas:
            assert firma not in respuesta.text, url

    del_borrador = client.get(reverse("cobro:pdf", args=[nuevo.pk])).content
    assert all(not set(FIRMAS) & set(imagenes) for imagenes in tamanos_de_imagenes(del_borrador))
    for estimacion in (emitida, segunda):
        guardado = client.get(reverse("cobro:pdf", args=[estimacion.pk])).content
        assert all(set(FIRMAS) <= set(imagenes) for imagenes in tamanos_de_imagenes(guardado))
