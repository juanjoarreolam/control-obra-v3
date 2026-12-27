"""Pantallas de proveedores, cotizaciones y comparativo, para el celular de compras."""

import datetime
import html
import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from django.utils import timezone

from almacen import unidades
from compras import bolsa, comparativo, cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Condiciones, Precio
from compras.models import Cotizacion, Flete, FormaDePago, Proveedor
from compras.tests.utiles import (
    arboleda,
    cemento_en_dos_requisiciones,
    contabilidad_de_serie,
    requisita,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from tests.consultas import anotar_consultas, roles_leidos
from tests.elementos import elemento, elementos, mensajes, texto
from tests.enviados import IDS_CON_NO_EXISTE, NO_SON_PK

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


def _requisitar(g, insumo, cantidad, unidad=None, edificio=1):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(edificio)], insumo, D(cantidad), unidad=unidad)
    requisiciones.enviar(g.residente, requisicion)


def _cotizar(g, nombre, *precios):
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, nombre)
    return cotizaciones.capturar(g.compras, g.obra, proveedor, list(precios))


def _datos(proveedor_pk, precios):
    """Lo que envía el formulario de una cotización sin condiciones: `{insumo: precio}`."""
    datos = {"proveedor": proveedor_pk, "fecha": "2026-10-14", "otras_condiciones": ""}
    for insumo, precio in precios.items():
        datos[f"precio-i{insumo.pk}"] = precio
        datos[f"unidad-i{insumo.pk}"] = ""
    return datos


def test_compras_da_de_alta_un_proveedor_y_el_residente_no(client, g):
    client.force_login(g.compras)
    assert reverse("compras:proveedores") in client.get(reverse("inicio")).text

    respuesta = client.post(
        reverse("compras:proveedores"), {"nombre": "Cemex", "correo": "ventas@cemex.mx"}
    )

    assert respuesta.status_code == 302
    assert "Cemex" in client.get(respuesta.url).text
    client.force_login(g.residente)
    assert client.get(reverse("compras:proveedores")).status_code == 200
    assert client.post(reverse("compras:proveedores"), {"nombre": "Holcim"}).status_code == 403
    assert list(Proveedor.objects.values_list("nombre", flat=True)) == ["Cemex"]


@pytest.mark.parametrize(
    "siguiente", ["https://otro.sitio/", "/\\otro.sitio/", "/\t/otro.sitio/", "javascript:alert(1)"]
)
def test_volver_desde_proveedores_a_otro_sitio_lleva_al_destino_por_omision(client, g, siguiente):
    client.force_login(g.compras)
    url = f"{reverse('compras:proveedores')}?{urlencode({'siguiente': siguiente})}"

    pagina = client.get(url).text
    respuesta = client.post(url, {"nombre": "Cemex"})

    assert ">Volver</a>" not in pagina
    assert "otro.sitio" not in pagina and "javascript:" not in pagina
    assert respuesta.url == reverse("compras:proveedores")


def test_volver_desde_proveedores_a_la_cotizacion_sigue_funcionando(client, g):
    client.force_login(g.compras)
    cotizacion = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    url = f"{reverse('compras:proveedores')}?{urlencode({'siguiente': cotizacion})}"

    pagina = client.get(url).text
    respuesta = client.post(url, {"nombre": "Cemex"})

    assert f'<a href="{cotizacion}">Volver</a>' in pagina
    assert respuesta.url == f"{cotizacion}?proveedor={Proveedor.objects.get().pk}"


def test_tras_darlo_de_alta_la_cotizacion_lo_trae_elegido(client, g, cemento):
    _requisitar(g, cemento, "3")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    elegida = _cotizar(g, "Cemex", Precio(cemento, D("285")))
    client.force_login(g.compras)

    def elegido(html: str) -> list[str]:
        campo = re.search(r'<select name="proveedor".*?</select>', html, re.DOTALL)[0]
        return re.findall(r"<option value=\"\d+\" selected>([^<]*)</option>", campo)

    for numero, captura in enumerate(
        [
            reverse("compras:nueva_cotizacion", args=[g.obra.pk]),
            # La que ya traía otro en la dirección lo cambia por el nuevo.
            f"{reverse('compras:nueva_cotizacion', args=[g.obra.pk])}?proveedor={cemex.pk}",
            reverse("compras:cotizacion", args=[elegida.pk]),
        ]
    ):
        url = f"{reverse('compras:proveedores')}?{urlencode({'siguiente': captura})}"
        nombre = f"Aceros del Norte {numero}"
        assert elegido(client.get(captura).text) != [nombre]

        regreso = client.post(url, {"nombre": nombre}, follow=True)

        assert regreso.status_code == 200
        assert elegido(regreso.text) == [nombre]
        assert regreso.request["QUERY_STRING"].count("proveedor=") == 1


def test_un_proveedor_repetido_no_se_da_de_alta(client, g):
    proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)

    respuesta = client.post(reverse("compras:proveedores"), {"nombre": "CEMEX"})

    assert respuesta.status_code == 200
    assert "ya existe" in respuesta.text


def test_compras_corrige_un_proveedor(client, g):
    cemex = proveedores.dar_de_alta(g.compras, "Cemx")
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:proveedor", args=[cemex.pk]), {"nombre": "Cemex", "correo": ""}
    )

    assert respuesta.status_code == 302
    cemex.refresh_from_db()
    assert cemex.nombre == "Cemex"


def test_el_administrador_da_de_alta_y_corrige_proveedores_aunque_no_abra_pedidos(client, g):
    """Con la facultad «Subir facturas» los edita desde el flujo de facturas; quien no la tiene
    ni abre pedidos en ninguna obra sigue con 403."""
    cemx = proveedores.dar_de_alta(g.compras, "Cemx")
    lista, ficha = reverse("compras:proveedores"), reverse("compras:proveedor", args=[cemx.pk])
    admin = crear_administrador("publica")
    client.force_login(admin)

    assert lista in elemento(client.get(reverse("inicio")).text, "#menu")
    alta = client.post(
        lista, {"nombre": "Holcim", "correo": "ventas@holcim.mx", "rfc": "hol850101ab3"}
    )
    assert alta.status_code == 302
    assert f'href="{ficha}"' in elemento(client.get(lista).text, "#contenido")
    corregido = client.post(
        ficha, {"nombre": "Cemex", "correo": "ventas@cemex.mx", "rfc": "CEM880726UE5"}
    )
    assert corregido.status_code == 302

    assert list(Proveedor.objects.values_list("nombre", "correo", "rfc")) == [
        ("Cemex", "ventas@cemex.mx", "CEM880726UE5"),
        ("Holcim", "ventas@holcim.mx", "HOL850101AB3"),
    ]
    solo_requisiciones = con_rol(
        admin, crear_usuario("solo-requisiciones"), g.obra, Accion.EDITAR_REQUISICIONES
    )
    client.force_login(solo_requisiciones)
    assert client.get(lista).status_code == 403
    assert client.post(lista, {"nombre": "Fortaleza"}).status_code == 403
    assert client.get(ficha).status_code == 403
    assert client.post(ficha, {"nombre": "Cemex Norte", "correo": ""}).status_code == 403
    assert list(Proveedor.objects.values_list("nombre", flat=True)) == ["Cemex", "Holcim"]


def test_compras_captura_una_cotizacion_de_lo_por_pedir(client, g, cemento):
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    _requisitar(g, cemento, "100", unidad=kilo)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)
    assert reverse("compras:cotizaciones", args=[g.obra.pk]) in client.get(reverse("inicio")).text
    nueva = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    pantalla = client.get(nueva).text
    assert "Cemento gris" in pantalla and "Guantes de carnaza" in pantalla

    for campo in ("vigencia", "dias_de_entrega", "flete", "forma_de_pago", "dias_de_credito"):
        assert f'name="{campo}"' in pantalla

    respuesta = client.post(
        nueva,
        {
            "proveedor": cemex.pk,
            "fecha": "2026-10-14",
            "vigencia": "2026-10-31",
            "dias_de_entrega": "2",
            "flete": "incluido",
            "forma_de_pago": "credito",
            "dias_de_credito": "30",
            "otras_condiciones": "Descarga por cuenta de la obra",
            f"precio-i{cemento.pk}": "4.25",
            f"unidad-i{cemento.pk}": kilo.pk,
            f"precio-a{guantes.pk}": "",
        },
    )

    assert respuesta.status_code == 302
    cotizacion = Cotizacion.objects.get()
    assert (
        cotizacion.proveedor,
        cotizacion.vigencia,
        cotizacion.dias_de_entrega,
        cotizacion.flete,
        cotizacion.forma_de_pago,
        cotizacion.dias_de_credito,
        cotizacion.otras_condiciones,
    ) == (
        cemex,
        datetime.date(2026, 10, 31),
        2,
        "incluido",
        "credito",
        30,
        "Descarga por cuenta de la obra",
    )
    assert [(r.item, r.precio, r.unidad) for r in cotizacion.renglones.all()] == [
        (cemento, D("4.25"), "kilo")
    ]
    pantalla = client.get(respuesta.url).text
    assert "Cemex" in pantalla


def test_una_cotizacion_sin_condiciones_se_sigue_capturando_en_pantalla(client, g, cemento):
    _requisitar(g, cemento, "3")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:nueva_cotizacion", args=[g.obra.pk]),
        {"proveedor": cemex.pk, "fecha": "2026-10-14", f"precio-i{cemento.pk}": "195"},
    )

    assert respuesta.status_code == 302
    cotizacion = Cotizacion.objects.get()
    assert (cotizacion.vigencia, cotizacion.flete, cotizacion.forma_de_pago) == (None, "", "")


def test_dias_de_credito_sin_credito_no_se_capturan_en_pantalla(client, g, cemento):
    _requisitar(g, cemento, "3")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:nueva_cotizacion", args=[g.obra.pk]),
        {
            "proveedor": cemex.pk,
            "fecha": "2026-10-14",
            "forma_de_pago": "contado",
            "dias_de_credito": "30",
            f"precio-i{cemento.pk}": "195",
        },
    )

    assert respuesta.status_code == 200
    assert "solo con crédito" in respuesta.text
    assert not Cotizacion.objects.exists()


def test_una_cotizacion_con_el_ano_mal_escrito_vuelve_con_lo_capturado(client, g, cemento):
    _requisitar(g, cemento, "3")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)
    en_un_ano = timezone.localdate() + datetime.timedelta(days=365)

    respuesta = client.post(
        reverse("compras:nueva_cotizacion", args=[g.obra.pk]),
        {**_datos(cemex.pk, {cemento: "100"}), "fecha": en_un_ano.isoformat()},
    )

    assert respuesta.status_code == 200
    (errores,) = re.findall(r'<ul class="errorlist.*?</ul>', respuesta.text, re.S)
    assert "La fecha de la cotización no puede ser futura." in errores
    (campo,) = re.findall(rf'<input[^>]*name="precio-i{cemento.pk}"[^>]*>', respuesta.text)
    assert 'value="100"' in campo
    assert not Cotizacion.objects.exists()


def test_una_cotizacion_sin_precios_no_se_captura(client, g, cemento):
    _requisitar(g, cemento, "3")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:nueva_cotizacion", args=[g.obra.pk]),
        {"proveedor": cemex.pk, "fecha": "2026-10-14", f"precio-i{cemento.pk}": ""},
    )

    assert respuesta.status_code == 200
    assert "al menos un precio" in respuesta.text
    assert not Cotizacion.objects.exists()


def test_quien_no_edita_pedidos_no_captura_cotizaciones(client, g, cemento):
    _requisitar(g, cemento, "3")
    cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    url = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    datos = {"proveedor": cemex.pk, "fecha": "2026-10-14", f"precio-i{cemento.pk}": "195"}
    client.force_login(g.residente)

    assert client.get(url).status_code == 403
    assert client.post(url, datos).status_code == 403
    assert not Cotizacion.objects.exists()
    # Los mismos datos, de compras, sí se capturan.
    client.force_login(g.compras)
    assert client.post(url, datos).status_code == 302
    assert Cotizacion.objects.count() == 1


def test_compras_corrige_los_precios_de_una_cotizacion(client, g, cemento):
    _requisitar(g, cemento, "3")
    cotizacion = _cotizar(g, "Cemex", Precio(cemento, D("1950")))
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:cotizacion", args=[cotizacion.pk]),
        _datos(cotizacion.proveedor_id, {cemento: "195"}),
    )

    assert respuesta.status_code == 302
    assert [r.precio for r in cotizacion.renglones.all()] == [D("195")]


def test_quien_abre_las_cotizaciones_sin_editarlas_no_las_corrige(client, g, cemento):
    _requisitar(g, cemento, "3")
    cotizacion = _cotizar(g, "Cemex", Precio(cemento, D("1950")))
    url = reverse("compras:cotizacion", args=[cotizacion.pk])
    datos = _datos(cotizacion.proveedor_id, {cemento: "195"})
    client.force_login(g.residente)

    # Control: la abre (la consulta sin formulario).
    pantalla = client.get(url)
    assert pantalla.status_code == 200
    assert f'name="precio-i{cemento.pk}"' not in pantalla.text
    assert client.post(url, datos).status_code == 403
    assert [r.precio for r in cotizacion.renglones.all()] == [D("1950")]


def test_compras_corrige_las_condiciones_de_una_cotizacion(client, g, cemento, time_machine):
    # El día de la captura: con el reloj real, desde el 15 Nov 2026 saldría vencida.
    time_machine.move_to(datetime.datetime(2026, 10, 14, 18, tzinfo=datetime.UTC), tick=False)
    _requisitar(g, cemento, "3")
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(cemento, D("195"))],
        fecha=datetime.date(2026, 10, 14),
        condiciones=Condiciones(
            dias_de_entrega=5, forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15
        ),
    )
    url = reverse("compras:cotizacion", args=[cotizacion.pk])
    client.force_login(g.compras)
    pantalla = client.get(url).text
    condiciones = elemento(pantalla, "[data-condiciones]")
    assert "Entrega en 5 días" in condiciones
    assert "Crédito a 15 días" in condiciones
    # El formulario de corrección trae lo capturado.
    assert re.search(r'name="dias_de_entrega"[^>]*value="5"', pantalla)

    respuesta = client.post(
        url,
        {
            "proveedor": cemex.pk,
            "fecha": "2026-10-14",
            "vigencia": "2026-11-14",
            "dias_de_entrega": "3",
            "flete": "aparte",
            "forma_de_pago": "contado",
            "dias_de_credito": "",
            f"precio-i{cemento.pk}": "195",
            f"unidad-i{cemento.pk}": "",
        },
    )

    assert respuesta.status_code == 302
    cotizacion.refresh_from_db()
    assert (
        cotizacion.vigencia,
        cotizacion.dias_de_entrega,
        cotizacion.flete,
        cotizacion.forma_de_pago,
        cotizacion.dias_de_credito,
    ) == (datetime.date(2026, 11, 14), 3, "aparte", "contado", None)
    # El formulario de corrección también trae «Flete aparte» y «Contado», en sus opciones.
    condiciones = elemento(client.get(url).text, "[data-condiciones]")
    linea = "Vigente hasta el 14 Nov 2026 · Entrega en 3 días · Flete aparte · Contado"
    assert linea in condiciones


def test_el_comparativo_de_tres_cotizaciones_muestra_el_costo_de_opus_en_cada_unidad(
    client, g, cemento
):
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    tonelada = unidades.definir(g.compras, cemento, "tonelada", D("20"))
    _requisitar(g, cemento, "100", unidad=kilo)
    _cotizar(g, "Cemex", Precio(cemento, D("4.5"), kilo))
    _cotizar(g, "Holcim", Precio(cemento, D("4100"), tonelada))
    _cotizar(g, "El Clavo", Precio(cemento, D("210")))
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:comparativo_de_insumo", args=[cemento.pk])).text

    for proveedor in ("Cemex", "Holcim", "El Clavo"):
        assert proveedor in pantalla
    # Costo de Opus convertido a cada unidad de compra: 4 / kilo, 4,000 / tonelada, 200 / bulto.
    assert "4,000.00 / tonelada" in pantalla
    assert "4.00 / kilo" in pantalla
    assert "200.00 / bulto" in pantalla
    assert "+2.5 %" in pantalla


def test_compras_elige_el_proveedor_en_el_comparativo(client, g, cemento):
    _requisitar(g, cemento, "3")
    _cotizar(g, "Cemex", Precio(cemento, D("195")))
    _cotizar(g, "Holcim", Precio(cemento, D("190")))
    cemex = proveedores.buscar("Cemex")
    client.force_login(g.compras)
    url = reverse("compras:comparativo_de_insumo", args=[cemento.pk])

    respuesta = client.post(url, {"proveedor": cemex.pk})

    assert respuesta.status_code == 302
    assert comparativo.de(cemento).elegida.proveedor == cemex
    client.force_login(g.residente)
    assert client.post(url, {"proveedor": cemex.pk}).status_code == 403


@pytest.mark.parametrize("proveedor", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_elegir_un_proveedor_que_no_es_un_pk_pide_elegirlo(client, g, cemento, proveedor):
    """«abc», «²» y 4,301 cifras (más de las que `int` lee) daban error 500; como un proveedor que
    no existe, piden elegir uno."""
    _requisitar(g, cemento, "3")
    _cotizar(g, "Cemex", Precio(cemento, D("195")))
    _cotizar(g, "Holcim", Precio(cemento, D("190")))
    cemex = proveedores.buscar("Cemex")
    client.force_login(g.compras)
    url = reverse("compras:comparativo_de_insumo", args=[cemento.pk])

    respuesta = client.post(url, {"proveedor": proveedor}, follow=True)

    assert mensajes(respuesta.text) == ["Elige un proveedor."]
    # Control: el proveedor que cotizó se elige.
    client.post(url, {"proveedor": cemex.pk})
    assert comparativo.de(cemento).elegida.proveedor == cemex


def test_con_una_sola_cotizacion_el_insumo_queda_listo_para_pedir(client, g, cemento):
    _requisitar(g, cemento, "3")
    _cotizar(g, "Cemex", Precio(cemento, D("195")))
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:cotizaciones", args=[g.obra.pk])).text

    assert "Cemento gris" in pantalla
    assert "Listo para pedir a Cemex" in pantalla


def test_la_lista_muestra_las_50_cotizaciones_mas_recientes_de_la_mas_reciente_a_la_mas_antigua(
    client, g, cemento
):
    _requisitar(g, cemento, "3")
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    inicio = datetime.date(2026, 1, 1)
    # Capturadas en otro orden que el de sus fechas (7 y 55 son primos entre sí).
    capturadas = [
        cotizaciones.capturar(
            g.compras,
            g.obra,
            cemex,
            [Precio(cemento, D("195"))],
            fecha=inicio + datetime.timedelta(days=(7 * i) % 55),
        )
        for i in range(55)
    ]
    mas_recientes = sorted(capturadas, key=lambda c: (c.fecha, c.pk), reverse=True)[:50]
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:cotizaciones", args=[g.obra.pk])).text

    enlazadas = [int(pk) for pk in re.findall(r'href="/compras/cotizaciones/(\d+)/"', pantalla)]
    assert enlazadas == [c.pk for c in mas_recientes]
    # El encabezado dice que hay más y cuántas son en total.
    assert texto(elemento(pantalla, "#capturadas")) == "Capturadas las últimas 50 de 55"


@pytest.mark.parametrize("cuantas", [2, 50])
def test_si_caben_todas_el_encabezado_solo_dice_cuantas_cotizaciones_hay(client, g, cuantas):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    Cotizacion.objects.bulk_create(
        Cotizacion(
            obra=g.obra, proveedor=cemex, capturada_por=g.compras, fecha=datetime.date(2026, 1, 9)
        )
        for _ in range(cuantas)
    )
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:cotizaciones", args=[g.obra.pk])).text

    assert texto(elemento(pantalla, "#capturadas")) == f"Capturadas {cuantas}"


def test_el_comparativo_de_un_articulo_de_la_bolsa_solo_trae_precios(client, g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    _cotizar(g, "El Clavo", Precio(guantes, D("45")))
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:comparativo_de_articulo", args=[guantes.pk])).text

    assert "El Clavo" in pantalla
    assert "45.00 / par" in pantalla
    assert "Opus" not in pantalla


# Montos llamativos: un precio por camión y el costo de Opus convertido (200 × 1,234.5678).
PRECIO = D("987654.32")
COSTO_DE_OPUS = D("246913.56")


def test_quien_no_debe_ver_montos_no_los_ve_en_cotizaciones_ni_comparativo(client, g, cemento):
    camion = unidades.definir(g.compras, cemento, "camión", D("1234.5678"))
    # Requisitado en camión (2.4691356 bultos): la lista y el comparativo dan el costo de Opus
    # por camión, el monto llamativo.
    _requisitar(g, cemento, "0.002", unidad=camion)
    cotizacion = _cotizar(g, "Cemex", Precio(cemento, PRECIO, camion))
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    pantallas = [
        reverse("compras:cotizaciones", args=[g.obra.pk]),
        reverse("compras:cotizacion", args=[cotizacion.pk]),
        reverse("compras:comparativo_de_insumo", args=[cemento.pk]),
    ]

    for url in pantallas:
        client.force_login(g.compras)
        pantalla = client.get(url)
        assert muestra_monto(pantalla, PRECIO), url
        assert muestra_monto(pantalla, COSTO_DE_OPUS), url
        client.force_login(almacenista)
        pantalla = client.get(url)
        assert pantalla.status_code == 200
        assert "Cemex" in pantalla.text
        assert not muestra_monto(pantalla, PRECIO), url
        assert not muestra_monto(pantalla, COSTO_DE_OPUS), url


def _cotizacion_vencida_y_otra_vigente(g, cemento):
    """Cemex, vencida hace 5 días; Holcim, sin vigencia. Cada una con sus condiciones."""
    hoy = timezone.localdate()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    holcim = proveedores.obtener_o_dar_de_alta(g.compras, "Holcim")
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(cemento, D("190"))],
        fecha=hoy - datetime.timedelta(days=20),
        condiciones=Condiciones(
            vigencia=hoy - datetime.timedelta(days=5),
            dias_de_entrega=1,
            flete=Flete.APARTE,
            forma_de_pago=FormaDePago.CONTADO,
        ),
    )
    cotizaciones.capturar(
        g.compras,
        g.obra,
        holcim,
        [Precio(cemento, D("195"))],
        condiciones=Condiciones(
            dias_de_entrega=4,
            flete=Flete.INCLUIDO,
            forma_de_pago=FormaDePago.CREDITO,
            dias_de_credito=30,
            otras="Descarga por cuenta de la obra",
        ),
    )
    return cemex, holcim


CONDICIONES_DE_LAS_DOS = (
    "Entrega en 1 día",
    "Flete aparte",
    "Contado",
    "Entrega en 4 días",
    "Flete incluido",
    "Crédito a 30 días",
)


def test_el_comparativo_muestra_las_condiciones_y_avisa_la_vencida_y_deja_elegirla(
    client, g, cemento
):
    _requisitar(g, cemento, "3")
    cemex, _ = _cotizacion_vencida_y_otra_vigente(g, cemento)
    url = reverse("compras:comparativo_de_insumo", args=[cemento.pk])
    client.force_login(g.compras)

    pantalla = client.get(url).text

    for condicion in (*CONDICIONES_DE_LAS_DOS, "Descarga por cuenta de la obra"):
        assert condicion in pantalla, condicion
    assert pantalla.count("Vencida") == 1
    respuesta = client.post(url, {"proveedor": cemex.pk})
    assert respuesta.status_code == 302
    assert comparativo.de(cemento).elegida.proveedor == cemex
    assert "La cotización elegida está vencida" in client.get(url).text


# Capturar o corregir una cotización es capturar sus precios: pide editar pedidos y ver costos.

PRECIO_DEL_CEMENTO = D("1950.37")
PRECIO_DE_LA_ARENA = D("312.84")


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def sin_costos(g, admin):
    """Edita pedidos en la obra, sin «ver costos»."""
    return con_rol(admin, crear_usuario("sin-costos"), g.obra, "pedidos.editar")


@pytest.fixture
def con_costos(g, admin):
    """Edita pedidos y ve costos en la obra."""
    return con_rol(admin, crear_usuario("con-costos"), g.obra, "pedidos.editar", "costos.ver")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


def _cotizacion_de_dos_precios(g, cemento, arena):
    _requisitar(g, cemento, "3")
    _requisitar(g, arena, "0.5")
    return _cotizar(
        g, "Cemex", Precio(cemento, PRECIO_DEL_CEMENTO), Precio(arena, PRECIO_DE_LA_ARENA)
    )


def test_quien_edita_pedidos_sin_ver_costos_consulta_la_cotizacion_sin_formulario_ni_precios(
    client, g, cemento, arena, sin_costos, con_costos
):
    cotizacion = _cotizacion_de_dos_precios(g, cemento, arena)
    url = reverse("compras:cotizacion", args=[cotizacion.pk])

    client.force_login(sin_costos)
    pantalla = client.get(url)

    assert pantalla.status_code == 200
    assert "Cemex" in elemento(pantalla.text, "#contenido")  # control: sí la consulta
    assert "data-correccion" not in pantalla.text
    assert f'name="precio-i{cemento.pk}"' not in pantalla.text
    assert not muestra_monto(pantalla, PRECIO_DEL_CEMENTO)
    assert not muestra_monto(pantalla, PRECIO_DE_LA_ARENA)

    # Control positivo: con «ver costos», el formulario trae los precios.
    client.force_login(con_costos)
    formulario = elemento(client.get(url).text, "[data-correccion]")
    assert muestra_monto(formulario, PRECIO_DEL_CEMENTO)
    assert muestra_monto(formulario, PRECIO_DE_LA_ARENA)


def test_sin_ver_costos_no_se_captura_ni_se_corrige_una_cotizacion(
    client, g, cemento, arena, sin_costos, con_costos
):
    cotizacion = _cotizacion_de_dos_precios(g, cemento, arena)
    nueva = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    correccion = reverse("compras:cotizacion", args=[cotizacion.pk])
    holcim = proveedores.dar_de_alta(g.compras, "Holcim")
    originales = [PRECIO_DEL_CEMENTO, PRECIO_DE_LA_ARENA]
    datos = _datos(holcim.pk, {cemento: "195", arena: "31"})

    client.force_login(sin_costos)
    assert client.post(nueva, datos).status_code == 403
    assert client.post(correccion, datos).status_code == 403
    assert Cotizacion.objects.count() == 1
    cotizacion.refresh_from_db()
    assert cotizacion.proveedor.nombre == "Cemex"
    assert sorted(r.precio for r in cotizacion.renglones.all()) == sorted(originales)

    # Control positivo: con «ver costos», las dos guardan.
    client.force_login(con_costos)
    assert client.post(nueva, datos).status_code == 302
    assert Cotizacion.objects.count() == 2
    assert client.post(correccion, datos).status_code == 302
    cotizacion.refresh_from_db()
    assert cotizacion.proveedor == holcim
    assert sorted(r.precio for r in cotizacion.renglones.all()) == [D("31"), D("195")]


def test_la_lista_ofrece_capturar_cotizaciones_solo_a_quien_ve_costos(
    client, g, cemento, sin_costos, con_costos
):
    _requisitar(g, cemento, "3")
    url = reverse("compras:cotizaciones", args=[g.obra.pk])
    nueva = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    solicitud = reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])

    client.force_login(sin_costos)
    pantalla = client.get(url).text
    assert nueva not in pantalla
    # Control: pedir cotización no cambia, la misma pantalla se la ofrece.
    assert solicitud in elemento(pantalla, "[data-acciones]")

    client.force_login(con_costos)
    assert nueva in elemento(client.get(url).text, "[data-acciones]")


def test_el_comparativo_ofrece_capturar_otra_cotizacion_solo_a_quien_ve_costos(
    client, g, cemento, arena, sin_costos, con_costos
):
    _cotizacion_de_dos_precios(g, cemento, arena)
    _cotizar(g, "Holcim", Precio(cemento, D("1890.15")))
    url = reverse("compras:comparativo_de_insumo", args=[cemento.pk])
    nueva = reverse("compras:nueva_cotizacion", args=[g.obra.pk])

    client.force_login(sin_costos)
    pantalla = client.get(url).text
    assert nueva not in pantalla
    # Control: elegir no cambia, la misma pantalla se lo ofrece.
    assert "Elegir a " in elemento(pantalla, "#contenido")

    client.force_login(con_costos)
    assert nueva in elemento(client.get(url).text, "[data-acciones]")


def test_corregir_un_precio_conserva_el_de_un_articulo_que_se_cancelo_despues(client, g, cemento):
    """La pantalla prellena el precio del artículo cancelado; corregir otro no lo pierde."""
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    _requisitar(g, cemento, "3")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizacion = _cotizar(g, "Cemex", Precio(cemento, D("4.5"), kilo), Precio(guantes, D("45")))
    bolsa.cancelar(g.residente, guantes, "Ya no hace falta")
    url = reverse("compras:cotizacion", args=[cotizacion.pk])
    client.force_login(g.compras)
    prellenado = client.get(url).context["form"].initial
    assert prellenado[f"precio-a{guantes.pk}"] == D("45")
    datos = {campo: "" if valor is None else valor for campo, valor in prellenado.items()}
    datos[f"precio-i{cemento.pk}"] = "4.8"

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 302
    assert [(r.item, r.precio, r.unidad) for r in cotizacion.renglones.all()] == [
        (cemento, D("4.8"), "kilo"),
        (guantes, D("45"), "par"),
    ]

    # Control: con otro precio para el artículo cancelado no se corrige, y dice por qué.
    datos[f"precio-i{cemento.pk}"] = "5.1"
    datos[f"precio-a{guantes.pk}"] = "46"
    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    rechazo = html.unescape(re.sub(r"<[^>]+>", " ", elemento(respuesta.text, "[data-rechazo]")))
    assert f"{guantes} está cancelado." in rechazo
    assert [r.precio for r in cotizacion.renglones.all()] == [D("4.8"), D("45")]


# «De dónde sale lo por pedir»: el folio liga solo a quien abre esa requisición (spec #753, A9).
# El caso base de la spec #745 sin pedir: R-1 la pide el residente y R-2, «requisita», que abre
# los pedidos y edita sus requisiciones sin ver las de los demás.

DE_DONDE_SALE_EL_CEMENTO = [
    "R-1 · Muros · Entrega de Edificio 1 · 4 bulto",
    "R-1 · Muros · Entrega de Edificio 2 · 6 bulto",
    "R-2 · Cimentación · Entrega de Edificio 1 · 2 bulto",
    "R-2 · Muros · Entrega de Edificio 1 · 1 bulto",
    "R-2 · Muros · Entrega de Edificio 2 · 2 bulto",
    "R-2 · Muros · Entrega de Edificio 3 · 3 bulto",
]


@pytest.fixture
def de_dos_autores(g):
    """El caso base de la spec #745 por pedir, con R-2 de «requisita» (`g.requisita`), los
    guantes de la bolsa (`g.guantes`) y contabilidad de serie (`g.contabilidad`)."""
    g.requisita = requisita(g)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    g.guantes = cemento_en_dos_requisiciones(g, cemex, r2_por=g.requisita)
    g.contabilidad = contabilidad_de_serie(g)
    return g


def _de_donde_sale(html: str) -> list[tuple[str, str | None]]:
    """(texto, destino de su liga o None) de cada renglón de «De dónde sale lo por pedir»."""
    seccion = elemento(html, "[data-de-donde-sale]")
    return [
        (texto(renglon), next(iter(re.findall(r'<a [^>]*href="([^"]+)"', renglon)), None))
        for renglon in elementos(seccion, "[data-origen]")
    ]


def _a_la_requisicion(g, numero: int) -> str:
    return reverse("compras:requisicion", args=[g.obra.requisiciones.get(numero=numero).pk])


def _comparativo_del_cemento(client, quien, g) -> str:
    client.force_login(quien)
    return client.get(reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk])).text


def test_a_compras_de_donde_sale_le_liga_cada_folio(client, de_dos_autores):
    g = de_dos_autores
    r1, r2 = _a_la_requisicion(g, 1), _a_la_requisicion(g, 2)

    renglones = _de_donde_sale(_comparativo_del_cemento(client, g.compras, g))

    assert [t for t, _ in renglones] == DE_DONDE_SALE_EL_CEMENTO
    assert [liga for _, liga in renglones] == [r1, r1, r2, r2, r2, r2]


def test_a_contabilidad_de_donde_sale_le_dice_los_folios_sin_ligas(client, de_dos_autores):
    g = de_dos_autores

    html = _comparativo_del_cemento(client, g.contabilidad, g)

    renglones = _de_donde_sale(html)
    assert [t for t, _ in renglones] == DE_DONDE_SALE_EL_CEMENTO  # control: lo demás, igual
    assert [liga for _, liga in renglones] == [None] * 6
    assert _a_la_requisicion(g, 1) not in html
    assert _a_la_requisicion(g, 2) not in html


def test_a_requisita_de_donde_sale_le_liga_solo_la_suya(client, de_dos_autores):
    g = de_dos_autores
    r2 = _a_la_requisicion(g, 2)

    html = _comparativo_del_cemento(client, g.requisita, g)

    renglones = _de_donde_sale(html)
    assert [t for t, _ in renglones] == DE_DONDE_SALE_EL_CEMENTO
    assert [liga for _, liga in renglones] == [None, None, r2, r2, r2, r2]
    assert _a_la_requisicion(g, 1) not in html


def test_el_comparativo_de_un_articulo_de_la_bolsa_sigue_con_su_folio_como_texto(
    client, de_dos_autores
):
    g = de_dos_autores
    client.force_login(g.compras)

    html = client.get(reverse("compras:comparativo_de_articulo", args=[g.guantes.pk])).text

    [(renglon, liga)] = _de_donde_sale(html)
    assert renglon.startswith(f"{g.guantes.folio} · 2 par")  # control: el renglón sí sale
    assert liga is None


@pytest.mark.parametrize("quien", ["contabilidad", "compras"])
def test_el_comparativo_lee_una_vez_los_roles_de_quien_lo_abre(client, de_dos_autores, quien):
    g = de_dos_autores
    usuario = getattr(g, quien)
    client.force_login(usuario)
    comparativo = reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk])

    with anotar_consultas() as consultas:
        respuesta = client.get(comparativo)

    assert respuesta.status_code == 200
    assert roles_leidos(consultas, de=usuario) == 1
    # Control: preguntó por las dos requisiciones.
    assert len(_de_donde_sale(respuesta.text)) == 6
