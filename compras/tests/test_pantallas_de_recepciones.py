"""Pantallas de recepción: el almacenista recibe desde el celular, con la cámara, y compras cierra
con faltante desde el pedido. La foto va al doble del bucket (`archivos_en_memoria`)."""

import json
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import libro, unidades
from compras import cotizaciones, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Recepcion
from compras.tests.utiles import arboleda, campos_por_insumo
from cuentas.tests.montos import muestra_monto
from obras import avisos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.capturas import botones_de_maximo, capturas, topes
from tests.elementos import elemento, etiqueta, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 4471"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def pedido(g, robledo):
    """10 bultos de cemento pedidos a Cemex en kilos (500 kilos a 4.10 sin IVA)."""
    return _pedido_de_cemento(g, robledo, edificio=1)


def _pedido_de_cemento(g, empresa, *, edificio):
    """Requisita 10 bultos de cemento para los muros del `edificio` y se los pide a Cemex en
    kilos (todo lo que falta por pedir en la obra)."""
    cemento = g.insumo("MAT-CEM")
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    kilo = next(iter(unidades.de(cemento)), None) or unidades.definir(
        g.compras, cemento, "kilo", D("0.02")
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(edificio)], cemento, D("10"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("4.10"), kilo)])
    return pedidos.crear(g.compras, g.obra, cemex, empresa, pedidos.propuesta(g.obra, cemex))


def campo_de_recibir(client, renglon) -> str:
    """Abre Recibir del pedido de `renglon` como `client` y lee el nombre del campo de la cantidad
    de su insumo del pedido (`campos_por_insumo`, por su descripción)."""
    pantalla = client.get(reverse("compras:recibir", args=[renglon.pedido_id])).content.decode()
    return campos_por_insumo(pantalla)[renglon.descripcion]


def _abierto(client, pedido) -> dict[str, list[str]]:
    """Recibir de `pedido` recién abierto como `client`: lo que manda su formulario, con el token
    del registro común (`tests.envio.envio_al_abrir`)."""
    return envio_al_abrir(client, reverse("compras:recibir", args=[pedido.pk]))


def _subir_foto(client, pedido, archivos_en_memoria) -> str:
    """Lo que hace static/js/remision.js: pide la subida, sube al bucket y devuelve la ficha."""
    respuesta = client.post(
        reverse("compras:subida_de_remision", args=[pedido.pk]),
        {"tipo": "image/jpeg", "tamano": len(FOTO)},
    )
    assert respuesta.status_code == 200
    subida = json.loads(respuesta.content)
    archivos_en_memoria.subir(subida["url"], FOTO, subida["cabeceras"])
    assert subida["ver"].startswith("https://bucket.prueba/")
    return subida["ficha"]


def test_el_almacenista_recibe_desde_el_celular_con_la_camara(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    url = reverse("compras:recibir", args=[pedido.pk])
    (kilos,) = pedido.renglones.all()

    formulario = client.get(url)
    assert formulario.status_code == 200
    html = formulario.content.decode()
    assert 'type="file"' in html and 'accept="image/*"' in html
    assert -1 < html.find("js/subir-foto.js") < html.find("js/remision.js")  # la de antes
    assert "<script>" not in html  # CSP: nada en línea

    ficha = _subir_foto(client, pedido, archivos_en_memoria)
    respuesta = client.post(
        url,
        _abierto(client, pedido)
        | {campo_de_recibir(client, kilos): "200", "remision": "4471", "foto": ficha},
    )

    (recepcion,) = pedido.recepciones.all()
    assert respuesta.status_code == 302
    assert respuesta["Location"] == reverse("compras:recepcion", args=[recepcion.pk])
    assert libro.existencia(g.insumo("MAT-CEM")) == D("4")
    detalle = client.get(respuesta["Location"]).content.decode()
    assert f'src="https://bucket.prueba/{recepcion.foto}?' in detalle
    assert "4471" in detalle


def test_sin_foto_la_pantalla_lo_dice_y_no_recibe(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    (kilos,) = pedido.renglones.all()

    respuesta = client.post(
        reverse("compras:recibir", args=[pedido.pk]),
        _abierto(client, pedido) | {campo_de_recibir(client, kilos): "200", "foto": ""},
    )

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert "foto de la remisión" in html
    assert not pedido.recepciones.exists()
    # El selector de la foto anuncia su error; recién abierta la pantalla no lleva ninguno.
    (del_error,) = re.findall(r'aria-describedby="([^"]+)"', etiqueta(html, "#foto-de-remision"))
    assert "foto de la remisión" in texto(elemento(html, f"#{del_error}"))
    abierta = client.get(reverse("compras:recibir", args=[pedido.pk])).content.decode()
    assert "aria-describedby" not in etiqueta(abierta, "#foto-de-remision")


def test_quien_no_edita_el_almacen_no_recibe_ni_sube_fotos(client, g, pedido, archivos_en_memoria):
    client.force_login(g.compras)

    assert client.get(reverse("compras:recibir", args=[pedido.pk])).status_code == 403
    assert (
        client.post(
            reverse("compras:subida_de_remision", args=[pedido.pk]),
            {"tipo": "image/jpeg", "tamano": "100"},
        ).status_code
        == 403
    )


def test_la_subida_rechaza_lo_que_no_es_foto(client, almacenista, pedido, archivos_en_memoria):
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("compras:subida_de_remision", args=[pedido.pk]),
        {"tipo": "application/pdf", "tamano": "100"},
    )

    assert respuesta.status_code == 400
    assert "fotos" in json.loads(respuesta.content)["error"]


def test_la_lista_de_recepciones_muestra_lo_por_recibir(client, g, almacenista, pedido):
    client.force_login(almacenista)

    respuesta = client.get(reverse("compras:recepciones", args=[g.obra.pk]))

    assert respuesta.status_code == 200
    assert reverse("compras:recibir", args=[pedido.pk]) in respuesta.content.decode()


@pytest.mark.parametrize(
    ("cuantas", "titulo", "salen"),
    [(3, "Últimas recepciones", 3), (51, "Las últimas 50 recepciones", 50)],
)
def test_la_lista_de_recepciones_dice_que_son_las_ultimas_50_cuando_no_caben_mas(
    client, g, almacenista, pedido, cuantas, titulo, salen
):
    Recepcion.objects.bulk_create(
        Recepcion(pedido=pedido, foto=f"remision-{n}.jpg", recibida_por=almacenista)
        for n in range(cuantas)
    )
    client.force_login(almacenista)

    pantalla = client.get(reverse("compras:recepciones", args=[g.obra.pk])).text

    assert texto(elemento(pantalla, "#ultimas")) == titulo
    assert len(set(re.findall(r'href="/compras/recepciones/(\d+)/"', pantalla))) == salen


def test_compras_cierra_con_faltante_desde_el_pedido(
    client, g, almacenista, pedido, archivos_en_memoria
):
    (kilos,) = pedido.renglones.all()
    ficha = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(ficha.url, FOTO, ficha.cabeceras)
    recepciones.recibir(almacenista, pedido, {kilos: D("350")}, ficha_de_la_foto=ficha.ficha)
    url = reverse("compras:pedido", args=[pedido.pk])

    client.force_login(almacenista)
    assert "Cerrar con faltante" not in client.get(url).content.decode()
    client.force_login(g.compras)
    pantalla = client.get(url).content.decode()
    assert "Cerrar con faltante" in pantalla
    assert "Cancelar pedido" not in pantalla
    assert "350" in pantalla  # lo recibido

    client.post(reverse("compras:cerrar_pedido", args=[pedido.pk]), {"motivo": "No hay más"})

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO


def test_las_pantallas_de_recepcion_no_muestran_montos(
    client, g, almacenista, pedido, archivos_en_memoria
):
    # 500 kilos a 4.10: 2,050.00 sin IVA y 2,378.00 con IVA. Nadie ve montos al recibir.
    client.force_login(almacenista)
    (kilos,) = pedido.renglones.all()
    ficha = _subir_foto(client, pedido, archivos_en_memoria)
    client.post(
        reverse("compras:recibir", args=[pedido.pk]),
        _abierto(client, pedido) | {campo_de_recibir(client, kilos): "100", "foto": ficha},
    )
    (recepcion,) = pedido.recepciones.all()
    pantalla_de_recibir = client.get(reverse("compras:recibir", args=[pedido.pk]))
    assert not muestra_monto(pantalla_de_recibir, D("4.10"))

    # Compras sí ve costos (en el pedido), pero las pantallas de recepción no los traen.
    client.force_login(g.compras)
    assert muestra_monto(client.get(reverse("compras:pedido", args=[pedido.pk])), D("2378.00"))
    for url in (
        reverse("compras:recepcion", args=[recepcion.pk]),
        reverse("compras:recepciones", args=[g.obra.pk]),
    ):
        texto = client.get(url).content.decode()
        assert not muestra_monto(texto, D("2378.00")), url
        assert not muestra_monto(texto, D("4.10")), url


def test_una_recepcion_que_el_almacen_rechaza_muestra_el_motivo_con_lo_capturado(
    client, g, almacenista, pedido, archivos_en_memoria
):
    # Una milmillonésima de kilo son 2E-11 bultos: en el almacén (diez decimales) no entra nada.
    client.force_login(almacenista)
    (kilos,) = pedido.renglones.all()
    ficha = _subir_foto(client, pedido, archivos_en_memoria)

    respuesta = client.post(
        reverse("compras:recibir", args=[pedido.pk]),
        _abierto(client, pedido)
        | {campo_de_recibir(client, kilos): "0.000000001", "remision": "4471", "foto": ficha},
    )

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert f"{kilos.insumo.descripcion}: La cantidad que entra debe ser mayor que cero." in html
    assert 'value="0.000000001"' in html and 'value="4471"' in html
    assert f'value="{ficha}"' in html
    assert not pedido.recepciones.exists()
    assert libro.existencias(g.obra) == {}


def test_si_el_bucket_no_responde_al_pedir_la_subida_se_pide_intentar_de_nuevo(
    client, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    archivos_en_memoria.caido = True

    respuesta = client.post(
        reverse("compras:subida_de_remision", args=[pedido.pk]),
        {"tipo": "image/jpeg", "tamano": len(FOTO)},
    )

    assert respuesta.status_code == 503
    assert "intenta de nuevo" in json.loads(respuesta.content)["error"]


def test_si_el_bucket_no_responde_al_recibir_se_conserva_lo_capturado(
    client, g, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    (kilos,) = pedido.renglones.all()
    ficha = _subir_foto(client, pedido, archivos_en_memoria)
    archivos_en_memoria.caido = True
    envio = _abierto(client, pedido) | {
        campo_de_recibir(client, kilos): "200",
        "remision": "4471",
        "foto": ficha,
    }

    respuesta = client.post(reverse("compras:recibir", args=[pedido.pk]), envio)

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert "intenta de nuevo" in html
    assert 'value="200"' in html and 'value="4471"' in html and f'value="{ficha}"' in html
    assert not pedido.recepciones.exists()

    # Cuando el bucket vuelve, el mismo formulario con la misma foto sirve.
    archivos_en_memoria.caido = False
    client.post(reverse("compras:recibir", args=[pedido.pk]), envio)
    assert pedido.recepciones.count() == 1


def test_si_el_bucket_no_responde_al_ver_la_foto_se_pide_intentar_de_nuevo(
    client, almacenista, pedido, archivos_en_memoria
):
    client.force_login(almacenista)
    (kilos,) = pedido.renglones.all()
    ficha = _subir_foto(client, pedido, archivos_en_memoria)
    client.post(
        reverse("compras:recibir", args=[pedido.pk]),
        _abierto(client, pedido) | {campo_de_recibir(client, kilos): "200", "foto": ficha},
    )
    (recepcion,) = pedido.recepciones.all()
    archivos_en_memoria.caido = True

    respuesta = client.get(reverse("compras:recepcion", args=[recepcion.pk]))

    assert respuesta.status_code == 200
    assert "intenta de nuevo" in respuesta.content.decode()


def test_la_foto_subida_para_un_pedido_no_sirve_para_otro_de_la_obra(
    client, g, almacenista, pedido, robledo, archivos_en_memoria
):
    otro = _pedido_de_cemento(g, robledo, edificio=2)
    client.force_login(almacenista)
    ficha = _subir_foto(client, pedido, archivos_en_memoria)

    respuesta = client.post(
        reverse("compras:recibir", args=[otro.pk]),
        _abierto(client, otro)
        | {campo_de_recibir(client, otro.renglones.get()): "200", "foto": ficha},
    )

    assert respuesta.status_code == 200
    # La pantalla de recibir siempre dice «foto»: el campo, su etiqueta, la URL de subida.
    assert "La foto no es válida" in respuesta.content.decode()
    assert not otro.recepciones.exists()


def test_la_foto_subida_en_una_obra_no_sirve_para_un_pedido_de_otra(
    client, g, almacenista, pedido, robledo, archivos_en_memoria
):
    alameda = arboleda(obra="Alameda", sufijo="-alameda")
    asignar(almacenista, "almacenista", alameda.obra)
    de_alameda = _pedido_de_cemento(alameda, robledo, edificio=1)
    client.force_login(almacenista)
    ficha = _subir_foto(client, pedido, archivos_en_memoria)

    respuesta = client.post(
        reverse("compras:recibir", args=[de_alameda.pk]),
        _abierto(client, de_alameda)
        | {campo_de_recibir(client, de_alameda.renglones.get()): "200", "foto": ficha},
    )

    assert respuesta.status_code == 200
    # La pantalla de recibir siempre dice «foto»: el campo, su etiqueta, la URL de subida.
    assert "La foto no es válida" in respuesta.content.decode()
    assert not de_alameda.recepciones.exists()


def test_la_foto_de_una_recepcion_no_sirve_para_otra(
    client, g, almacenista, pedido, archivos_en_memoria
):
    # Recibir abierto de nuevo con la misma foto: otra recepción no se la lleva. El doble envío del
    # mismo formulario lo reconoce su token, no la foto (`test_recibir_una_vez`).
    client.force_login(almacenista)
    (kilos,) = pedido.renglones.all()
    ficha = _subir_foto(client, pedido, archivos_en_memoria)
    url = reverse("compras:recibir", args=[pedido.pk])
    client.post(
        url, _abierto(client, pedido) | {campo_de_recibir(client, kilos): "200", "foto": ficha}
    )

    respuesta = client.post(
        url, _abierto(client, pedido) | {campo_de_recibir(client, kilos): "200", "foto": ficha}
    )

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.content.decode(), "[data-errores-de-la-recepcion]")) == (
        "Esa foto de la remisión ya se usó en otra recepción: toma una nueva."
    )
    assert pedido.recepciones.count() == 1
    assert libro.existencia(g.insumo("MAT-CEM")) == D("4")


def test_sin_errores_generales_recibir_no_pinta_su_caja_de_errores(
    client, almacenista, pedido, archivos_en_memoria
):
    # Vacía, la caja ocupaba su lugar en la columna del formulario: un hueco arriba de la foto.
    client.force_login(almacenista)
    url = reverse("compras:recibir", args=[pedido.pk])

    abierto = client.get(url).content.decode()

    assert "data-errores-de-la-recepcion" not in abierto
    assert "data-foto-de-remision" in abierto  # control: el formulario sí se pinta
    # Control: con un error general, la caja sí se pinta, con él.
    sin_cantidades = _abierto(client, pedido) | {
        "foto": _subir_foto(client, pedido, archivos_en_memoria)
    }
    rechazo = client.post(url, sin_cantidades).content.decode()
    assert texto(elemento(rechazo, "[data-errores-de-la-recepcion]")) == (
        "Anota cuánto llegó de al menos un insumo."
    )


def test_la_recepcion_trae_lo_por_recibir_de_cada_renglon_como_maximo_y_llego_todo(
    client, g, almacenista, pedido, archivos_en_memoria
):
    (kilos,) = pedido.renglones.all()
    ficha = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(ficha.url, FOTO, ficha.cabeceras)
    recepciones.recibir(almacenista, pedido, {kilos: D("200")}, ficha_de_la_foto=ficha.ficha)
    client.force_login(almacenista)
    url = reverse("compras:recibir", args=[pedido.pk])

    pantalla = client.get(url).content.decode()

    (captura,) = capturas(pantalla)
    assert [(u["tope"], u["cifra"], u["opus"]) for u in captura] == [
        ("300", "300", "= 6 bulto de Opus")
    ]
    assert botones_de_maximo(pantalla) == 1
    assert "data-todo" in pantalla and "Llegó todo" in pantalla

    (maximos,) = topes(pantalla)
    ficha = _subir_foto(client, pedido, archivos_en_memoria)
    respuesta = client.post(
        url,
        _abierto(client, pedido) | {campo_de_recibir(client, kilos): maximos[""], "foto": ficha},
    )

    assert respuesta.status_code == 302
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.CERRADO
    assert not [r for r in avisos.bandeja(g.compras) if "más de lo pedido" in r.aviso.texto]
