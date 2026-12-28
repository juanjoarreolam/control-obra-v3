"""Pantallas de empresas y pedidos."""

import datetime
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from django.utils import timezone

from almacen import unidades
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Condiciones, Precio
from compras.models import (
    Empresa,
    EstadoDePedido,
    EstadoDeRenglon,
    EstadoDeRequisicion,
    Flete,
    FormaDePago,
    Pedido,
)
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    cantidad_en_el_pedido_nuevo,
    clave_en_el_pedido_nuevo,
)
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.capturas import botones_de_maximo, capturas, topes
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, texto
from tests.enviados import IDS, MUY_LARGO, NO_SE_LEEN
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


def _requisitar(g, clave, cantidad):
    requisicion = requisiciones.crear(g.residente, g.obra)
    renglones = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo(clave), D(cantidad), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return renglones


def _listo_para_pedir(g, proveedor, cantidad="3", precio="195"):
    (renglon,) = _requisitar(g, "MAT-CEM", cantidad)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo("MAT-CEM"), D(precio))])
    return renglon


def _pedido(g, proveedor, empresa, **opciones):
    _listo_para_pedir(g, proveedor, **opciones)
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


# Empresas.


def test_el_administrador_da_de_alta_y_corrige_empresas_y_nadie_mas(client, g, admin):
    client.force_login(admin)
    assert reverse("compras:empresas") in client.get(reverse("inicio")).text

    respuesta = client.post(
        reverse("compras:empresas"),
        {
            "nombre": "Constructora Robledo SA de CV",
            "clave": "ca",
            "rfc": "caa010101ab0",
            "domicilio": "",
        },
    )

    assert respuesta.status_code == 302
    empresa = Empresa.objects.get()
    assert (empresa.clave, empresa.rfc) == ("CA", "CAA010101AB0")
    url = reverse("compras:empresa", args=[empresa.pk])
    respuesta = client.post(
        url,
        {"nombre": "Constructora Robledo", "clave": "CA", "rfc": "CAA010101AB1", "domicilio": ""},
    )
    assert respuesta.status_code == 302
    empresa.refresh_from_db()
    assert (empresa.nombre, empresa.rfc) == ("Constructora Robledo", "CAA010101AB1")

    client.force_login(g.compras)
    assert client.get(reverse("compras:empresas")).status_code == 403
    assert (
        client.post(reverse("compras:empresas"), {"nombre": "X", "clave": "X"}).status_code == 403
    )
    assert client.get(url).status_code == 403
    respuesta = client.post(url, {"nombre": "X", "clave": "X", "rfc": "XAXX010101000"})
    assert respuesta.status_code == 403
    empresa.refresh_from_db()
    assert (empresa.nombre, empresa.clave, empresa.rfc) == (
        "Constructora Robledo",
        "CA",
        "CAA010101AB1",
    )


def test_una_clave_repetida_no_se_da_de_alta(client, admin, robledo):
    client.force_login(admin)

    respuesta = client.post(
        reverse("compras:empresas"), {"nombre": "Otra", "clave": "ca", "rfc": "OTR010101AB1"}
    )

    assert respuesta.status_code == 200
    assert "ya es de otra empresa" in respuesta.text


# Armar y emitir.


@pytest.mark.parametrize("proveedor", [*NO_SE_LEEN, "0"], ids=[*IDS, "cero"])
def test_el_pedido_nuevo_de_un_proveedor_que_no_es_un_pk_da_404(client, g, cemex, proveedor):
    """«abc», «²» y 4,301 cifras (más de las que `int` lee) daban error 500; como `?proveedor=0`,
    ningún proveedor: 404."""
    _listo_para_pedir(g, cemex)
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk])

    assert client.get(url, {"proveedor": proveedor}).status_code == 404
    # Control: con el proveedor de lo listo para pedir, la pantalla sale.
    assert client.get(url, {"proveedor": cemex.pk}).status_code == 200


@pytest.mark.parametrize(
    "campo",
    [
        f"cantidad-i{MUY_LARGO}-l1-p1",
        f"cantidad-i1-l{MUY_LARGO}-p1",
        f"cantidad-i1-s1-x{MUY_LARGO}",
        f"cantidad-b{MUY_LARGO}",
    ],
    ids=["insumo", "lote", "partida", "articulo"],
)
def test_el_campo_de_un_lugar_de_4301_cifras_se_ignora_como_el_que_no_es_de_un_lugar(
    client, g, cemex, robledo, campo
):
    """El pk de 4,301 cifras en el nombre de un campo de cantidad daba error 500 al leerlo
    (tarjeta 10 de la revisión de arquitectura del 9 dic 2026): no se lee, así que no es el campo
    de un lugar; se ignora, y el pedido se arma con lo demás. Va como lo manda el formulario, sin
    `enctype`."""
    renglon = _listo_para_pedir(g, cemex, cantidad="10")
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    datos = {
        "token": envio_al_abrir(client, url)["token"][0],
        "empresa": robledo.pk,
        "condiciones": "Entrega en obra",
        cantidad_en_el_pedido_nuevo(renglon): "4",
        f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "8",
        campo: "3",
    }

    respuesta = client.post(url, urlencode(datos), content_type="application/x-www-form-urlencoded")

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    assert respuesta.url == reverse("compras:pedido", args=[pedido.pk])
    assert [(r.cantidad, r.tasa_de_iva) for r in pedido.renglones.all()] == [(D("4"), 8)]


def test_compras_arma_el_pedido_de_lo_listo_para_pedir_con_la_empresa_propuesta(
    client, g, cemex, robledo
):
    renglon = _listo_para_pedir(g, cemex, cantidad="10")
    client.force_login(g.compras)
    lista = client.get(reverse("compras:pedidos", args=[g.obra.pk]))
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    assert url.replace("&", "&amp;") in lista.text or url in lista.text

    formulario = client.get(url)
    assert formulario.status_code == 200
    assert formulario.context["form"]["empresa"].value() == robledo.pk
    cantidad = cantidad_en_el_pedido_nuevo(renglon)
    assert formulario.context["form"][cantidad].value() == D("10")

    respuesta = client.post(
        url,
        {
            "token": envio_al_abrir(client, url)["token"][0],
            "empresa": robledo.pk,
            "condiciones": "Entrega en obra",
            cantidad: "4",
            f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "8",
        },
    )

    pedido = Pedido.objects.get()
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("compras:pedido", args=[pedido.pk])
    assert (pedido.folio, pedido.condiciones) == ("CA-1", "Entrega en obra")
    assert [(r.cantidad, r.tasa_de_iva) for r in pedido.renglones.all()] == [(D("4"), 8)]
    renglon.refresh_from_db()
    assert renglon.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA


def test_lo_que_se_quita_del_pedido_no_se_pide(client, g, cemex, robledo):
    (renglon,) = _requisitar(g, "MAT-CEM", "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("2"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(guantes, D("40"))],
    )
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"

    client.post(
        url,
        {
            "token": envio_al_abrir(client, url)["token"][0],
            "empresa": robledo.pk,
            cantidad_en_el_pedido_nuevo(guantes): "2",
            f"iva-{clave_en_el_pedido_nuevo(guantes)}": "16",
            f"quitar-{clave_en_el_pedido_nuevo(renglon.insumo)}": "on",
            cantidad_en_el_pedido_nuevo(renglon): "3",
            f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "16",
        },
    )

    assert [r.origen for r in Pedido.objects.get().renglones.all()] == [guantes]


def test_el_pedido_nuevo_dice_de_donde_viene_cada_renglon(client, g, cemex, robledo):
    (renglon,) = _requisitar(g, "MAT-CEM", "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(guantes, D("40"))],
    )
    client.force_login(g.compras)

    pantalla = client.get(
        reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    )

    clave = clave_en_el_pedido_nuevo(renglon.insumo)
    cemento = elemento(pantalla.text, f"[data-de-insumo={clave}]")
    assert "Cemento gris" in texto(elemento(cemento, f"#insumo-{clave}-nombre"))
    # Su partida en el renglón y su lote en la banda (spec #745); el folio de la requisición, no:
    # va una sola vez, en el encabezado del insumo (ticket #747).
    partidas = elemento(cemento, "[data-partidas]")
    assert texto(elemento(partidas, "[data-su-partida]")) == "Muros"
    assert texto(elemento(partidas, "[data-banda]")) == "Entrega de Edificio 1 1"
    assert "data-folio" not in partidas and "R-1" not in texto(partidas)
    assert texto(elemento(cemento, "[data-folios-del-insumo]")) == "R-1"
    assert "Por pedir 3 bulto" in texto(elemento(cemento, "[data-campo-del-pedido]"))
    clave = clave_en_el_pedido_nuevo(guantes)
    de_la_bolsa = elemento(pantalla.text, f"[data-de-insumo={clave}]")
    assert "Guantes de carnaza" in texto(elemento(de_la_bolsa, f"#insumo-{clave}-nombre"))
    assert texto(elemento(de_la_bolsa, "[data-folio]")) == "B-1"
    assert texto(elemento(de_la_bolsa, "[data-cargado-a]")) == "bolsa de la obra"


def test_cada_renglon_del_pedido_trae_lo_por_pedir_como_maximo(client, g, cemex, robledo):
    (renglon,) = _requisitar(g, "MAT-CEM", "10")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.03"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("4.1"), kilo), Precio(guantes, D("40"))],
    )
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"

    pantalla = client.get(url)

    # Cada insumo del pedido lleva antes de sus renglones su total, con su máximo (#670): aquí, de
    # un renglón cada uno, el mismo.
    por_renglon = [[(u["tope"], u["cifra"], u["opus"]) for u in c] for c in capturas(pantalla.text)]
    assert por_renglon == [
        [("333.3333333333", "333.3333", "= 10 bulto de Opus")],
        [("333.3333333333", "333.3333", "= 10 bulto de Opus")],
        [("2", "2", "")],
        [("2", "2", "")],
    ]
    assert botones_de_maximo(pantalla.text) == 4
    # Sigue proponiendo lo por pedir al abrirse.
    cantidad = cantidad_en_el_pedido_nuevo(renglon)
    assert pantalla.context["form"][cantidad].value() == D("333.3333333333")

    respuesta = client.post(
        url,
        {
            "token": pantalla.context["form"]["token"].value(),
            "empresa": robledo.pk,
            cantidad: topes(pantalla.text)[1][""],
            f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "16",
            f"iva-{clave_en_el_pedido_nuevo(guantes)}": "16",
        },
    )

    assert respuesta.status_code == 302
    renglon.refresh_from_db()
    assert renglon.estado == EstadoDeRenglon.PEDIDO


def test_pedir_mas_de_lo_que_falta_se_rechaza_en_la_pantalla(client, g, cemex, robledo):
    renglon = _listo_para_pedir(g, cemex, cantidad="3")
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"

    respuesta = client.post(
        url,
        {
            "token": envio_al_abrir(client, url)["token"][0],
            "empresa": robledo.pk,
            cantidad_en_el_pedido_nuevo(renglon): "5",
            f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "16",
        },
    )

    assert respuesta.status_code == 200
    # En su campo, con lo por pedir de su partida (spec #745).
    [del_cemento] = elementos(respuesta.text, "[data-campo-del-pedido]")
    assert "Rebasa lo por pedir: 3 bulto." in texto(elemento(del_cemento, "[data-error-del-campo]"))
    assert not Pedido.objects.exists()


def _formulario_de_pedido(client, url, renglon, empresa, cantidad):
    """Lo que manda el navegador con el formulario que se acaba de abrir (con su token)."""
    token = client.get(url).context["form"]["token"].value()
    return {
        "token": token,
        "empresa": empresa.pk,
        cantidad_en_el_pedido_nuevo(renglon): cantidad,
        f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "16",
    }


def test_un_doble_clic_emite_un_solo_pedido_y_el_segundo_envio_lleva_a_el(
    client, g, cemex, robledo
):
    renglon = _listo_para_pedir(g, cemex, cantidad="10")
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    datos = _formulario_de_pedido(client, url, renglon, robledo, "4")

    primera = client.post(url, datos, follow=True)
    segunda = client.post(url, datos, follow=True)

    pedido = Pedido.objects.get()
    assert primera.redirect_chain == [(reverse("compras:pedido", args=[pedido.pk]), 302)]
    assert segunda.redirect_chain == [(reverse("compras:pedido", args=[pedido.pk]), 302)]
    assert mensajes_con_su_nivel(segunda.text) == [
        (
            "Ese formulario ya se había enviado: no se creó otro pedido. Para crear otro, abre el "
            "formulario de nuevo.",
            "info",
        )
    ]
    renglon.refresh_from_db()
    assert renglon.por_pedir == D("6")


def test_repetir_el_envio_cuando_ya_no_queda_nada_por_pedir_tambien_lleva_al_pedido(
    client, g, cemex, robledo
):
    renglon = _listo_para_pedir(g, cemex, cantidad="4")
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    datos = _formulario_de_pedido(client, url, renglon, robledo, "4")

    client.post(url, datos)
    segunda = client.post(url, datos)

    assert segunda.url == reverse("compras:pedido", args=[Pedido.objects.get().pk])


def test_un_formulario_nuevo_si_crea_otro_pedido(client, g, cemex, robledo):
    renglon = _listo_para_pedir(g, cemex, cantidad="10")
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    primero = _formulario_de_pedido(client, url, renglon, robledo, "4")
    client.post(url, primero)
    segundo = _formulario_de_pedido(client, url, renglon, robledo, "4")

    client.post(url, segundo)

    assert primero["token"] != segundo["token"]
    assert sorted(p.folio for p in Pedido.objects.all()) == ["CA-1", "CA-2"]
    renglon.refresh_from_db()
    assert renglon.por_pedir == D("2")


def test_el_boton_se_deshabilita_al_enviar(client, g, cemex, robledo):
    _listo_para_pedir(g, cemex)
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"

    pantalla = client.get(url).text

    assert "data-enviar-una-vez" in pantalla
    assert "js/enviar-una-vez.js" in pantalla


def test_quien_no_edita_pedidos_no_los_arma(client, g, cemex, robledo):
    _listo_para_pedir(g, cemex)
    client.force_login(g.residente)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"

    assert client.get(url).status_code == 403
    assert client.post(url, {"empresa": robledo.pk}).status_code == 403


# Autorizar, rechazar y cancelar.


def _sobre_el_umbral(g, proveedor, empresa, quien=None):
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    _listo_para_pedir(g, proveedor)
    return pedidos.crear(
        quien or g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def test_direccion_autoriza_desde_el_pedido_y_ve_el_comparativo(client, g, cemex, robledo):
    pedido = _sobre_el_umbral(g, cemex, robledo)
    url = reverse("compras:pedido", args=[pedido.pk])

    client.force_login(g.compras)
    pantalla = client.get(url)
    assert "Por autorizar" in pantalla.text
    assert reverse("compras:autorizar_pedido", args=[pedido.pk]) not in pantalla.text
    assert "Cotizaciones de este insumo" not in pantalla.text  # solo quien autoriza las ve
    assert client.post(reverse("compras:autorizar_pedido", args=[pedido.pk])).status_code == 403

    client.force_login(g.direccion)
    pantalla = client.get(url)
    assert reverse("compras:autorizar_pedido", args=[pedido.pk]) in pantalla.text
    # Las ofertas, sin salir del pedido; el enlace «Ver comparativo» lo tiene cualquiera.
    ofertas = elemento(pantalla.text, "[data-ofertas]")
    assert "Cotizaciones de este insumo (1)" in ofertas
    assert "Cemex" in ofertas and "$195.00 / bulto" in ofertas
    respuesta = client.post(reverse("compras:autorizar_pedido", args=[pedido.pk]))

    assert respuesta.status_code == 302
    pedido.refresh_from_db()
    assert (pedido.estado, pedido.folio) == (EstadoDePedido.EMITIDO, "CA-1")


def test_direccion_ve_las_condiciones_y_el_aviso_de_vencida_al_autorizar(client, g, cemex, robledo):
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    _requisitar(g, "MAT-CEM", "3")
    hoy = timezone.localdate()
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195"))],
        fecha=hoy - datetime.timedelta(days=20),
        condiciones=Condiciones(
            vigencia=hoy - datetime.timedelta(days=1),
            dias_de_entrega=2,
            flete=Flete.INCLUIDO,
            forma_de_pago=FormaDePago.CREDITO,
            dias_de_credito=15,
        ),
    )
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    client.force_login(g.direccion)

    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    assert "La cotización de Cemex está vencida" in pantalla
    for condicion in ("Entrega en 2 días", "Flete incluido", "Crédito a 15 días"):
        assert condicion in pantalla, condicion


def test_direccion_rechaza_con_motivo(client, g, cemex, robledo):
    pedido = _sobre_el_umbral(g, cemex, robledo)
    client.force_login(g.direccion)
    # «Rechazar» va después de «Autorizar» y pide el motivo en su ventana.
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    ventana = elemento(pantalla, "#rechazar")
    assert pantalla.index(reverse("compras:autorizar_pedido", args=[pedido.pk])) < pantalla.index(
        'popovertarget="rechazar">Rechazar<'
    )
    assert reverse("compras:rechazar_pedido", args=[pedido.pk]) in ventana
    assert (
        texto(elemento(ventana, "#rechazar-titulo")) == "Rechazar pedido"
        and 'name="motivo"' in ventana
    )

    client.post(
        reverse("compras:rechazar_pedido", args=[pedido.pk]), {"motivo": "Pide otra cotización"}
    )

    pedido.refresh_from_db()
    assert (pedido.estado, pedido.motivo) == (EstadoDePedido.RECHAZADO, "Pide otra cotización")


def test_compras_cancela_con_motivo_y_dirección_no(client, g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo)
    url = reverse("compras:cancelar_pedido", args=[pedido.pk])

    client.force_login(g.direccion)
    assert client.post(url, {"motivo": "No"}).status_code == 403
    client.force_login(g.compras)
    respuesta = client.post(url, {"motivo": "No surte"})

    assert respuesta.status_code == 302
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CANCELADO


# PDF y montos.


def test_el_pdf_se_descarga_si_esta_emitido_y_quien_lo_baja_ve_costos(client, g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo)
    url = reverse("compras:pdf_del_pedido", args=[pedido.pk])
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)

    client.force_login(g.compras)
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == "application/pdf"
    assert respuesta["Content-Disposition"] == 'attachment; filename="pedido-CA-1.pdf"'
    assert respuesta.content.startswith(b"%PDF")
    assert url in client.get(reverse("compras:pedido", args=[pedido.pk])).text

    client.force_login(almacenista)
    assert client.get(url).status_code == 403
    assert url not in client.get(reverse("compras:pedido", args=[pedido.pk])).text


def test_un_pedido_por_autorizar_no_tiene_pdf(client, g, cemex, robledo):
    pedido = _sobre_el_umbral(g, cemex, robledo)
    client.force_login(g.compras)

    assert client.get(reverse("compras:pdf_del_pedido", args=[pedido.pk])).status_code == 404


TOTAL = D("987654.32")
PRECIO = D("851426.14")  # también el subtotal: es 1 bulto
IVA = D("136228.18")


def test_quien_no_debe_ver_montos_no_los_ve_en_los_pedidos(client, g, cemex, robledo):
    # 1 bulto a 851,426.14 + 16 % = 987,654.32 con IVA (queda por autorizar).
    pedido = _pedido(g, cemex, robledo, cantidad="1", precio="851426.14")
    assert (pedido.subtotal, pedido.iva, pedido.total) == (PRECIO, IVA, TOTAL)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)

    # La lista solo trae el total de cada pedido.
    for url, montos in (
        (reverse("compras:pedido", args=[pedido.pk]), (PRECIO, IVA, TOTAL)),
        (reverse("compras:pedidos", args=[g.obra.pk]), (TOTAL,)),
    ):
        client.force_login(g.compras)
        respuesta = client.get(url)
        assert all(muestra_monto(respuesta, monto) for monto in montos), url
        client.force_login(almacenista)
        respuesta = client.get(url)
        assert respuesta.status_code == 200
        assert not any(muestra_monto(respuesta, monto) for monto in (PRECIO, IVA, TOTAL)), url


def test_inicio_enlaza_los_pedidos_de_la_obra(client, g):
    client.force_login(g.compras)

    assert reverse("compras:pedidos", args=[g.obra.pk]) in client.get(reverse("inicio")).text


def test_la_requisicion_muestra_lo_pedido_en_parte(client, g, cemex, robledo):
    renglon = _listo_para_pedir(g, cemex, cantidad="10")
    pedidos.crear(g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D("4"), D("195"))])
    client.force_login(g.residente)

    pantalla = client.get(
        reverse("compras:requisicion", args=[renglon.requisicion_id]),
        {"insumo": renglon.insumo_id, "lote": renglon.lote_id},
    )

    del_renglon = elemento(pantalla.text, f"#renglon-{renglon.pk}")
    assert texto(elemento(del_renglon, "[data-pedido-en-parte]")) == "Pedido 4 bulto; faltan 6."
