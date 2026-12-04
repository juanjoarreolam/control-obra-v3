"""Pantalla de la solicitud de cotización: el PDF que compras arma para pedir precio."""

import io
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from pypdf import PdfReader

from almacen import unidades
from almacen.cifras import cifra
from almacen.models import UnidadPorOmision
from compras import bolsa, comparativo, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Cotizacion, Pedido
from compras.tests.utiles import arboleda
from cuentas.models import Cambio
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from tests.elementos import elegida, elemento, opciones, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(),
        "Constructora Robledo SA de CV",
        clave="CA",
        rfc="CAA010101AB1",
        domicilio="Av. Universidad 100, Durango",
    )


@pytest.fixture
def inmobiliaria():
    return empresas.dar_de_alta(
        crear_administrador("admin-2"),
        "Inmobiliaria",
        clave="IN",
        rfc="INM030303EF3",
        uso_del_cfdi="G03",
    )


@pytest.fixture
def cemex(g, inmobiliaria):
    """Su último pedido fue a Inmobiliaria."""
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    _requisitar(g, "MAT-ARE", "2")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-ARE"), D("400"))])
    pedidos.crear(g.compras, g.obra, cemex, inmobiliaria, pedidos.propuesta(g.obra, cemex))
    return cemex


def _requisitar(g, clave, cantidad, edificio=1):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(edificio)], g.insumo(clave), D(cantidad), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return requisicion


def _url(g):
    return reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])


def _texto_del_pdf(contenido: bytes) -> str:
    lector = PdfReader(io.BytesIO(contenido))
    return "\n".join(pagina.extract_text() for pagina in lector.pages)


def _datos(g, empresa, **campos):
    """Lo que manda el formulario con todo lo por cotizar incluido en su cantidad propuesta."""
    datos = {
        "empresa": empresa.pk,
        "lugar_de_entrega": "Calle Pino 12, Durango",
        "fecha_limite": "2026-10-25",
        "condiciones": "",
        "contacto": "Compras · compras@robledo.mx",
    }
    datos.update(campos)
    return datos


def test_compras_descarga_la_solicitud_de_cotizacion_con_lo_que_eligio(client, g, robledo):
    _requisitar(g, "MAT-CEM", "10")
    _requisitar(g, "MAT-ARE", "2")
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)

    respuesta = client.post(
        _url(g),
        _datos(
            g,
            robledo,
            proveedor=cemex.pk,
            **{f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": "12.5"},
            **{f"cantidad-i{arena.pk}": "2"},
        ),
    )

    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == "application/pdf"
    assert respuesta["Content-Disposition"].startswith("attachment; filename=")
    texto = _texto_del_pdf(respuesta.content)
    assert "Constructora Robledo SA de CV" in texto
    assert "CAA010101AB1" in texto
    assert "Cemex" in texto
    assert "Cemento gris" in texto and "12.5" in texto
    assert "Arena" not in texto  # sin su casilla, no entra
    assert "Calle Pino 12, Durango" in texto
    assert "25/10/2026" in texto


def test_la_solicitud_de_cotizacion_no_lleva_precios_costos_partidas_lotes_ni_folios(
    client, g, robledo
):
    requisicion = _requisitar(g, "MAT-CEM", "10")
    cemento = g.insumo("MAT-CEM")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    holcim = proveedores.dar_de_alta(g.compras, "Holcim")
    cotizaciones.capturar(g.compras, g.obra, holcim, [Precio(cemento, D("187.35"))])
    client.force_login(g.compras)

    respuesta = client.post(
        _url(g),
        _datos(
            g,
            robledo,
            **{f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": "10"},
            **{f"incluir-a{guantes.pk}": "on", f"cantidad-a{guantes.pk}": "12"},
        ),
    )

    texto = _texto_del_pdf(respuesta.content)
    assert "Cemento gris" in texto and "Guantes de carnaza" in texto
    assert "187" not in texto  # el precio cotizado
    assert cifra(cemento.costo) not in texto  # el costo de Opus
    assert "$" not in texto
    assert "Holcim" not in texto
    assert requisicion.folio not in texto
    assert guantes.folio not in texto
    assert cemento.clave not in texto
    assert "Muros" not in texto  # la partida de control
    assert "Edificio" not in texto  # el lote


def test_el_lugar_de_entrega_se_propone_con_el_domicilio_de_la_ficha_de_la_obra(client, g):
    _requisitar(g, "MAT-CEM", "10")
    client.force_login(g.compras)
    sin_domicilio = client.get(_url(g)).text
    control = crear_usuario("control-de-la-ficha")
    asignar(control, "control-de-obra", g.obra)
    client.force_login(control)
    ficha = {"domicilio": "Calle Pino 12, Durango", "inicio_de_semana": 0}
    client.post(reverse("obras:ficha", args=[g.obra.pk]), ficha)

    client.force_login(g.compras)
    pantalla = client.get(_url(g)).text

    assert ">\nCalle Pino 12, Durango</textarea>" in pantalla
    assert ">\nBosques Arboleda</textarea>" in sin_domicilio  # sin domicilio, su nombre


def test_la_solicitud_de_cotizacion_propone_cantidades_y_contacto_pero_no_la_empresa_del_proveedor(
    client, g, robledo, inmobiliaria, cemex
):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("150"), unidad=kilo)
    requisiciones.enviar(g.residente, requisicion)
    g.compras.first_name, g.compras.last_name = "Lucía", "Pérez"
    g.compras.email = "lucia@robledo.mx"
    g.compras.save()
    client.force_login(g.compras)

    generica = client.get(_url(g)).text
    para_cemex = client.get(f"{_url(g)}?proveedor={cemex.pk}").text

    # Lo por pedir, en la unidad del comparativo (la que se requisitó).
    del_cemento = elemento(generica, f"[data-renglon=i{cemento.pk}]")
    assert f'name="cantidad-i{cemento.pk}" value="150"' in del_cemento
    assert elegida(elemento(del_cemento, f"[data-selector-de-unidad={cemento.pk}]")) == str(kilo.pk)
    assert ">\nLucía Pérez\nlucia@robledo.mx</textarea>" in generica
    # La empresa no se propone por el proveedor: con dos empresas, ninguna, también con la
    # dirección vieja que nombraba a Cemex (su último pedido fue a Inmobiliaria).
    empresa_para_cemex = elemento(para_cemex, "#id_empresa")
    assert elegida(empresa_para_cemex) == ""
    assert (str(inmobiliaria.pk), "Inmobiliaria") in opciones(empresa_para_cemex)  # sí se ofrece
    assert elegida(elemento(generica, "#id_empresa")) == ""


def test_sin_insumos_elegidos_ni_empresa_no_hay_pdf(client, g, robledo):
    _requisitar(g, "MAT-CEM", "10")
    client.force_login(g.compras)

    respuesta = client.post(_url(g), {**_datos(g, robledo), "empresa": ""})

    assert respuesta.status_code == 200
    assert respuesta["Content-Type"].startswith("text/html")
    assert "Elige al menos un insumo." in respuesta.text
    assert "Este campo es obligatorio." in respuesta.text  # la empresa


def test_solo_quien_edita_pedidos_arma_la_solicitud_de_cotizacion(client, g, robledo):
    _requisitar(g, "MAT-CEM", "10")
    cemento = g.insumo("MAT-CEM")
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    datos = _datos(g, robledo, **{f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": "10"})
    cotizaciones_de_la_obra = reverse("compras:cotizaciones", args=[g.obra.pk])

    client.force_login(g.compras)
    assert _url(g) in client.get(cotizaciones_de_la_obra).text
    assert client.get(_url(g)).status_code == 200

    for quien in (g.residente, almacenista):
        client.force_login(quien)
        assert client.post(_url(g), datos).status_code == 403
    client.force_login(g.residente)
    assert _url(g) not in client.get(cotizaciones_de_la_obra).text


def test_quien_solo_ve_los_pedidos_consulta_la_solicitud_de_cotizacion_sin_formulario(
    client, g, robledo
):
    _requisitar(g, "MAT-CEM", "10")
    cemento = g.insumo("MAT-CEM")
    ve = con_rol(crear_administrador("admin-ve"), crear_usuario("ve"), g.obra, "pedidos.ver")
    datos = _datos(g, robledo, **{f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": "10"})

    client.force_login(g.compras)
    assert 'method="post"' in elemento(client.get(_url(g)).text, "#contenido")

    client.force_login(ve)
    respuesta = client.get(_url(g))
    assert respuesta.status_code == 200
    contenido = elemento(respuesta.text, "#contenido")
    assert "Solicitud de cotización" in contenido
    assert 'method="post"' not in contenido
    assert 'name="proveedor"' not in contenido
    assert "Cemento gris" in elemento(contenido, "[data-por-cotizar]")
    assert client.post(_url(g), datos).status_code == 403


# Montos llamativos: el precio que Cemex cotizó por bulto de cemento y su costo de Opus.
PRECIO = D("987654.32")
COSTO_DE_OPUS = D("246913.56")


def test_los_montos_del_comparativo_no_llegan_a_la_solicitud_de_cotizacion(client, g):
    """La solicitud no lleva precios: el costo de Opus y las ofertas del comparativo no se pintan
    ni se le pasan a la plantilla (README, «Convenciones»), ni a quien solo ve los pedidos, ni a
    quien los edita sin ver costos, ni a compras, que sí los ve."""
    Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(costo=COSTO_DE_OPUS)
    _requisitar(g, "MAT-CEM", "10")
    cemento = g.insumo("MAT-CEM")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, PRECIO)])
    admin = crear_administrador("admin-de-montos")
    ve = con_rol(admin, crear_usuario("ve"), g.obra, "pedidos.ver")
    sin_costos = con_rol(admin, crear_usuario("sin-costos"), g.obra, "pedidos.editar")
    # Control: el comparativo del cemento sí los muestra a compras, y lo que trae los lleva.
    client.force_login(g.compras)
    del_cemento = client.get(reverse("compras:comparativo_de_insumo", args=[cemento.pk]))
    assert muestra_monto(del_cemento, PRECIO) and muestra_monto(del_cemento, COSTO_DE_OPUS)
    assert muestra_monto(repr(comparativo.por_cotizar(g.obra)), PRECIO)
    assert muestra_monto(repr(comparativo.por_cotizar(g.obra)), COSTO_DE_OPUS)

    for quien in (ve, sin_costos, g.compras):
        client.force_login(quien)
        respuesta = client.get(_url(g))
        assert "Cemento gris" in elemento(respuesta.text, "#contenido"), quien
        # Lo que la vista le pasa a la plantilla de cada renglón, sin pintarlo.
        a_la_plantilla = repr(
            [respuesta.context["renglones"], respuesta.context["form"].renglones()]
        )
        for monto in (PRECIO, COSTO_DE_OPUS):
            assert not muestra_monto(respuesta, monto), (quien, monto)
            assert not muestra_monto(a_la_plantilla, monto), (quien, monto)


def test_armar_la_solicitud_de_cotizacion_no_crea_registros(client, g, robledo):
    _requisitar(g, "MAT-CEM", "10")
    cemento = g.insumo("MAT-CEM")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    antes = {
        modelo: modelo.objects.count() for modelo in (Cambio, Cotizacion, Pedido, UnidadPorOmision)
    }
    # La requisición ya anotó la de Opus: descargar tampoco la vuelve a anotar (anotada_en).
    anotadas = list(UnidadPorOmision.objects.values_list("insumo", "tipo", "unidad", "anotada_en"))
    assert anotadas
    client.force_login(g.compras)

    respuesta = client.post(
        _url(g),
        _datos(
            g,
            robledo,
            proveedor=cemex.pk,
            **{f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": "10"},
        ),
    )

    assert respuesta["Content-Type"] == "application/pdf"
    assert {modelo: modelo.objects.count() for modelo in antes} == antes
    assert (
        list(UnidadPorOmision.objects.values_list("insumo", "tipo", "unidad", "anotada_en"))
        == anotadas
    )


# El proveedor, un campo de la captura (#655): sin «Elegir» y sin proponer la empresa.


def _incluir_cemento(g, cantidad="10"):
    _requisitar(g, "MAT-CEM", cantidad)
    cemento = g.insumo("MAT-CEM")
    return {f"incluir-i{cemento.pk}": "on", f"cantidad-i{cemento.pk}": cantidad}


def _botones(html: str) -> list[str]:
    return [texto(b) for b in re.findall(r"<button[^>]*>.*?</button>", html, re.S)]


def test_el_pdf_sale_para_el_proveedor_que_dice_el_campo(client, g, robledo, cemex):
    holcim = proveedores.dar_de_alta(g.compras, "Holcim")
    incluir = _incluir_cemento(g)
    client.force_login(g.compras)

    # Aun desde la dirección vieja que nombraba a Cemex, manda lo que dice el campo.
    respuesta = client.post(
        f"{_url(g)}?proveedor={cemex.pk}", _datos(g, robledo, proveedor=holcim.pk, **incluir)
    )

    assert respuesta["Content-Type"] == "application/pdf"
    texto_del_pdf = _texto_del_pdf(respuesta.content)
    assert "Holcim" in texto_del_pdf
    assert "Cemex" not in texto_del_pdf
    assert "holcim" in respuesta["Content-Disposition"]


def test_sin_proveedor_el_pdf_no_nombra_a_ninguno_y_va_a_quien_corresponda(
    client, g, robledo, cemex
):
    proveedores.dar_de_alta(g.compras, "Holcim")
    incluir = _incluir_cemento(g)
    client.force_login(g.compras)

    respuesta = client.post(
        f"{_url(g)}?proveedor={cemex.pk}", _datos(g, robledo, proveedor="", **incluir)
    )

    texto_del_pdf = _texto_del_pdf(respuesta.content)
    assert "A quien corresponda" in texto_del_pdf
    assert "Cemex" not in texto_del_pdf and "Holcim" not in texto_del_pdf
    assert "Constructora Robledo SA de CV" in texto_del_pdf  # control: sí es la solicitud


def test_el_proveedor_es_un_campo_de_la_captura_sin_boton_elegir(client, g, robledo, cemex):
    holcim = proveedores.dar_de_alta(g.compras, "Holcim")
    _incluir_cemento(g)
    client.force_login(g.compras)

    contenido = elemento(client.get(f"{_url(g)}?proveedor={cemex.pk}").text, "#contenido")

    botones = _botones(contenido)
    assert "Descargar PDF" in botones
    assert not [b for b in botones if "Elegir" in b], botones
    assert 'method="get"' not in contenido  # ya no hay formulario aparte
    captura = elemento(contenido, "[data-captura-de-la-solicitud]")
    proveedor = elemento(captura, "#id_proveedor")
    assert proveedor.startswith('<select name="proveedor"')
    assert opciones(proveedor) == [
        ("", "Sin proveedor: la misma para varios"),
        (str(cemex.pk), "Cemex"),
        (str(holcim.pk), "Holcim"),
    ]
    assert elegida(proveedor) == ""  # la dirección vieja ya no lo elige
    assert '<label for="id_proveedor">Proveedor (opcional)' in captura


def test_con_un_error_la_pantalla_regresa_con_el_proveedor_elegido(client, g, robledo, cemex):
    holcim = proveedores.dar_de_alta(g.compras, "Holcim")
    incluir = _incluir_cemento(g)
    client.force_login(g.compras)

    respuesta = client.post(
        _url(g), _datos(g, robledo, proveedor=holcim.pk, fecha_limite="", **incluir)
    )

    assert respuesta["Content-Type"].startswith("text/html")
    captura = elemento(respuesta.text, "[data-captura-de-la-solicitud]")
    assert "Este campo es obligatorio." in captura  # la fecha límite
    assert elegida(elemento(captura, "#id_proveedor")) == str(holcim.pk)
    assert elegida(elemento(captura, "#id_empresa")) == str(robledo.pk)


def test_elegir_proveedor_no_cambia_la_empresa_del_pdf(client, g, robledo, cemex):
    incluir = _incluir_cemento(g)
    client.force_login(g.compras)

    respuesta = client.post(
        f"{_url(g)}?proveedor={cemex.pk}", _datos(g, robledo, proveedor=cemex.pk, **incluir)
    )

    texto_del_pdf = _texto_del_pdf(respuesta.content)
    assert "Constructora Robledo SA de CV" in texto_del_pdf
    assert "Cemex" in texto_del_pdf
    assert "Inmobiliaria" not in texto_del_pdf


def test_con_una_sola_empresa_llega_elegida_con_su_uso_habitual(client, g, inmobiliaria, cemex):
    _incluir_cemento(g)
    client.force_login(g.compras)

    for url in (_url(g), f"{_url(g)}?proveedor={cemex.pk}"):
        pantalla = client.get(url).text
        assert elegida(elemento(pantalla, "#id_empresa")) == str(inmobiliaria.pk), url
        assert elegida(elemento(pantalla, "#id_uso_del_cfdi")) == "G03", url


def test_con_dos_empresas_la_direccion_vieja_del_proveedor_no_propone_el_uso_de_su_empresa(
    client, g, robledo, cemex
):
    _incluir_cemento(g)
    client.force_login(g.compras)

    pantalla = client.get(f"{_url(g)}?proveedor={cemex.pk}").text

    uso = elemento(pantalla, "#id_uso_del_cfdi")
    assert elegida(uso) == ""
    assert ("", "Sin uso del CFDI") in opciones(uso)
    assert ("G03", "G03 Gastos en general") in opciones(uso)  # el de Inmobiliaria sí se ofrece


def test_el_pedido_nuevo_si_propone_la_empresa_del_ultimo_pedido_del_proveedor(
    client, g, robledo, inmobiliaria, cemex
):
    _requisitar(g, "MAT-CEM", "3")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    client.force_login(g.compras)

    pantalla = client.get(
        reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    ).text

    assert elegida(elemento(pantalla, "#id_empresa")) == str(inmobiliaria.pk)


def test_ya_no_salen_los_textos_de_la_empresa_propuesta(client, g, robledo, cemex):
    _incluir_cemento(g)
    client.force_login(g.compras)

    pantalla = client.get(f"{_url(g)}?proveedor={cemex.pk}").text

    assert "Para Cemex." not in pantalla
    assert "Para <strong>" not in pantalla
    assert "y se propone la empresa de su último pedido" not in pantalla
    ayuda = elemento(elemento(pantalla, "[data-captura-de-la-solicitud]"), "#id_proveedor_helptext")
    assert texto(ayuda) == "Su nombre sale en el PDF."
