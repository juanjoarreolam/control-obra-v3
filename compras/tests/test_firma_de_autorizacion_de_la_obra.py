"""La firma de autorización es de la obra (spec #28, ticket #29): el administrador la sube, la
cambia o la quita en «Firmas de autorización» (Administración), con el cargo de quien firma
(obligatorio) y su nombre (opcional), y cada cambio queda en el historial. La imagen se sube
directo al bucket y, al guardarla, el servidor la abre: rechaza lo que no sea un PNG o un JPEG
legible y guarda una copia reducida a la caja de la firma. La empresa ya no tiene firma.

Lo que el pedido toma al emitirse está en `test_pedido_toma_la_firma_de_su_obra`; lo que el PDF
imprime, en `test_pdf_de_compras`; la concurrencia, en `test_firma_al_emitir_concurrente`."""

import io
import re

import pytest
from django.urls import NoReverseMatch, reverse
from PIL import Image

import archivos
from compras import empresas, firmas_de_autorizacion
from compras.models import FirmaDeAutorizacion
from compras.tests.logos_y_firmas import con_firma, firma_de, subir
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento
from tests.imagenes import jpeg, png

pytestmark = pytest.mark.django_db

GERENTE = "Gerente de obra"
DANIEL = "Daniel Reyes Luna"
FIRMA = png(1040, 360, transparente=True)  # su copia, reducida a la caja: 478 × 165
OTRA = png(700, 200)  # su copia: 531 × 152


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda")


@pytest.fixture
def cumbres():
    return crear_obra("Cumbres")


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def firmada(admin, arboleda, archivos_en_memoria):
    """Arboleda con la firma de Daniel Reyes Luna, «Gerente de obra»."""
    con_firma(archivos_en_memoria, admin, arboleda, FIRMA, cargo=GERENTE, nombre=DANIEL)
    return arboleda


def _url(nombre: str, obra=None) -> str:
    return reverse(f"compras:{nombre}", args=[obra.pk] if obra is not None else [])


def _subir_por_la_pantalla(client, archivos_en_memoria, obra, datos, tipo="image/png") -> str:
    """Lo que hace static/js/adjunto.js: pide la subida a la app, la sube al bucket y deja la
    ficha en el formulario."""
    respuesta = client.post(
        _url("subida_de_la_firma_de_autorizacion", obra), {"tipo": tipo, "tamano": len(datos)}
    )
    assert respuesta.status_code == 200, respuesta.content
    subida = respuesta.json()
    archivos_en_memoria.subir(subida["url"], datos, subida["cabeceras"])
    return subida["ficha"]


def _firmar(client, archivos_en_memoria, obra, datos=FIRMA, tipo="image/png", **campos):
    """Sube la imagen por la pantalla y guarda la firma con `campos` (cargo y nombre)."""
    ficha = _subir_por_la_pantalla(client, archivos_en_memoria, obra, datos, tipo)
    return client.post(_url("firma_de_autorizacion", obra), {"firma": ficha, **campos})


def _historial() -> list[str]:
    return list(Cambio.objects.order_by("pk").values_list("descripcion", flat=True))


def _tamano(archivos_en_memoria, clave: str) -> tuple[int, int]:
    return Image.open(io.BytesIO(archivos_en_memoria.objetos[clave])).size


def _seccion(client, obra) -> str:
    return elemento(client.get(_url("firma_de_autorizacion", obra)).text, "[data-firma]")


def _campo(seccion: str, nombre: str) -> str:
    """La etiqueta del campo `nombre` del formulario de la firma, con su valor si lo trae."""
    (campo,) = re.findall(rf'<input[^>]*name="{nombre}"[^>]*>', seccion)
    return campo


# Guardar la firma de una obra.


def test_arboleda_sin_firma_queda_con_la_que_sube_el_administrador(
    client, admin, arboleda, archivos_en_memoria
):
    client.force_login(admin)
    assert "Sin firma" in _seccion(client, arboleda)
    antes = _historial()

    respuesta = _firmar(client, archivos_en_memoria, arboleda, cargo=GERENTE, nombre=DANIEL)

    assert respuesta.status_code == 302
    assert respuesta.url == _url("firma_de_autorizacion", arboleda)
    imagen, cargo, nombre = firma_de(arboleda)
    assert imagen.startswith(firmas_de_autorizacion.prefijo(arboleda))
    assert (cargo, nombre) == (GERENTE, DANIEL)
    assert _tamano(archivos_en_memoria, imagen) == (478, 165)  # reducida a la caja de la firma
    assert _historial()[len(antes) :] == [
        "Puso la firma de autorización de la obra «Bosques Arboleda»: Gerente de obra, "
        "Daniel Reyes Luna."
    ]
    (cambio,) = Cambio.objects.filter(descripcion__contains="firma")
    assert cambio.quien == admin
    seccion = _seccion(client, arboleda)
    assert f'src="{archivos.url(imagen)}"' in seccion
    assert GERENTE in seccion and DANIEL in seccion
    assert "Sin firma" not in seccion


def test_una_firma_nueva_sin_imagen_pide_la_imagen_y_no_guarda_nada(client, admin, arboleda):
    client.force_login(admin)
    antes = _historial()

    respuesta = client.post(
        _url("firma_de_autorizacion", arboleda), {"firma": "", "cargo": GERENTE, "nombre": DANIEL}
    )

    assert respuesta.status_code == 200
    assert "Sube la imagen de la firma." in elemento(respuesta.text, "[data-firma]")
    assert not FirmaDeAutorizacion.objects.exists()
    assert _historial() == antes


def test_un_cargo_en_blanco_pide_el_cargo_y_no_guarda_nada(
    client, admin, arboleda, archivos_en_memoria
):
    client.force_login(admin)
    antes = _historial()

    respuesta = _firmar(client, archivos_en_memoria, arboleda, cargo="   ", nombre=DANIEL)

    assert respuesta.status_code == 200
    assert "Escribe el cargo de quien firma." in elemento(respuesta.text, "[data-firma]")
    assert firma_de(arboleda) == ("", "", "")
    assert _historial() == antes


def test_el_servicio_tampoco_guarda_un_cargo_en_blanco(admin, arboleda, archivos_en_memoria):
    ficha = subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(arboleda), FIRMA)

    with pytest.raises(
        firmas_de_autorizacion.FirmaRechazada, match=r"^Escribe el cargo de quien firma\.$"
    ):
        firmas_de_autorizacion.guardar(admin, arboleda, cargo="   ", nombre=DANIEL, ficha=ficha)

    assert firma_de(arboleda) == ("", "", "")
    # Control: con su cargo, la misma ficha sí la guarda.
    firmas_de_autorizacion.guardar(admin, arboleda, cargo=GERENTE, ficha=ficha)
    assert firma_de(arboleda)[1:] == (GERENTE, "")


def test_cambiar_el_cargo_sin_imagen_nueva_conserva_la_imagen(
    client, admin, firmada, archivos_en_memoria
):
    imagen = firma_de(firmada)[0]
    client.force_login(admin)
    antes = _historial()

    respuesta = client.post(
        _url("firma_de_autorizacion", firmada),
        {"firma": "", "cargo": "Director de obra", "nombre": DANIEL},
    )

    assert respuesta.status_code == 302
    assert firma_de(firmada) == (imagen, "Director de obra", DANIEL)
    assert _historial()[len(antes) :] == [
        "Cambió la firma de autorización de la obra «Bosques Arboleda»: Director de obra, "
        "Daniel Reyes Luna."
    ]


def test_cambiar_la_firma_con_imagen_nueva_cambia_la_imagen(
    client, admin, firmada, archivos_en_memoria
):
    primera = firma_de(firmada)[0]
    client.force_login(admin)
    antes = _historial()

    respuesta = _firmar(
        client, archivos_en_memoria, firmada, OTRA, cargo="Director de obra", nombre=DANIEL
    )

    assert respuesta.status_code == 302
    imagen, cargo, nombre = firma_de(firmada)
    assert imagen not in ("", primera)
    assert _tamano(archivos_en_memoria, imagen) == (531, 152)
    assert (cargo, nombre) == ("Director de obra", DANIEL)
    assert primera in archivos_en_memoria.objetos  # en el bucket nada se sobrescribe
    assert _historial()[len(antes) :] == [
        "Cambió la firma de autorización con otra imagen de la obra «Bosques Arboleda»: "
        "Director de obra, Daniel Reyes Luna."
    ]


def test_la_firma_de_cumbres_puede_llevar_solo_el_cargo(
    client, admin, cumbres, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = _firmar(
        client, archivos_en_memoria, cumbres, png(600, 300), cargo="Superintendente", nombre=""
    )

    assert respuesta.status_code == 302
    imagen, cargo, nombre = firma_de(cumbres)
    assert imagen and (cargo, nombre) == ("Superintendente", "")
    ultimo = _historial()[-1]
    assert ultimo.endswith(": Superintendente.")
    assert ultimo == "Puso la firma de autorización de la obra «Cumbres»: Superintendente."
    assert "Superintendente" in _seccion(client, cumbres)


def test_un_pdf_no_se_sube_como_firma(client, admin, arboleda, archivos_en_memoria):
    client.force_login(admin)
    url = _url("subida_de_la_firma_de_autorizacion", arboleda)

    un_pdf = client.post(url, {"tipo": "application/pdf", "tamano": 150_000})

    assert un_pdf.status_code == 400
    assert un_pdf.json()["error"] == "La firma se sube como imagen PNG o JPEG."
    # Control: un PNG del mismo tamaño sí.
    assert client.post(url, {"tipo": "image/png", "tamano": 150_000}).status_code == 200


def test_la_subida_admite_un_png_o_un_jpeg_de_hasta_2_mb(
    client, admin, arboleda, archivos_en_memoria
):
    client.force_login(admin)
    url = _url("subida_de_la_firma_de_autorizacion", arboleda)
    dos_mb = 2 * 1024 * 1024

    png_de_2_mb = client.post(url, {"tipo": "image/png", "tamano": dos_mb})
    un_jpeg = client.post(url, {"tipo": "image/jpeg", "tamano": 150_000})
    de_mas = client.post(url, {"tipo": "image/png", "tamano": dos_mb + 1})

    assert (png_de_2_mb.status_code, un_jpeg.status_code) == (200, 200)
    assert png_de_2_mb.json()["ficha"] and un_jpeg.json()["ficha"]
    assert de_mas.status_code == 400
    assert de_mas.json()["error"] == "La firma debe pesar menos de 2 MB."


def test_si_el_almacenamiento_no_responde_la_subida_avisa_para_reintentar(
    client, admin, arboleda, archivos_en_memoria
):
    client.force_login(admin)
    url = _url("subida_de_la_firma_de_autorizacion", arboleda)
    assert client.post(url, {"tipo": "image/png", "tamano": 1000}).status_code == 200

    archivos_en_memoria.caido = True

    respuesta = client.post(url, {"tipo": "image/png", "tamano": 1000})
    assert respuesta.status_code == 503
    assert "intenta de nuevo" in respuesta.json()["error"]


def test_bytes_basura_subidos_como_png_se_rechazan_con_el_mensaje_de_hoy(
    client, admin, arboleda, archivos_en_memoria
):
    client.force_login(admin)
    antes = _historial()

    respuesta = _firmar(
        client, archivos_en_memoria, arboleda, b"\x89PNG no es una imagen", cargo=GERENTE
    )

    assert respuesta.status_code == 200
    assert "La firma no se puede leer: vuelve a subirla como imagen PNG o JPEG." in elemento(
        respuesta.text, "[data-firma]"
    )
    assert firma_de(arboleda) == ("", "", "")
    assert _historial() == antes


def test_la_firma_en_una_foto_jpeg_con_una_segunda_imagen_se_guarda_de_una_sola(
    client, admin, arboleda, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = _firmar(
        client,
        archivos_en_memoria,
        arboleda,
        jpeg(1040, 360, segunda=(260, 90)),
        "image/jpeg",
        cargo=GERENTE,
    )

    assert respuesta.status_code == 302
    imagen = firma_de(arboleda)[0]
    assert imagen.endswith(".jpg")
    copia = Image.open(io.BytesIO(archivos_en_memoria.objetos[imagen]))
    assert (copia.format, getattr(copia, "n_frames", 1), copia.size) == ("JPEG", 1, (478, 165))


def test_la_firma_en_una_foto_jpeg_con_una_segunda_imagen_que_ya_cabe_se_guarda_de_una_sola(
    client, admin, arboleda, archivos_en_memoria
):
    # 300 × 100 cabe en la caja de la firma (531 × 165): sin reducirla, la copia tampoco lleva la
    # segunda imagen.
    client.force_login(admin)

    respuesta = _firmar(
        client,
        archivos_en_memoria,
        arboleda,
        jpeg(300, 100, segunda=(60, 20)),
        "image/jpeg",
        cargo=GERENTE,
    )

    assert respuesta.status_code == 302
    imagen = firma_de(arboleda)[0]
    assert imagen.endswith(".jpg")
    copia = Image.open(io.BytesIO(archivos_en_memoria.objetos[imagen]))
    assert (copia.format, getattr(copia, "n_frames", 1), copia.size) == ("JPEG", 1, (300, 100))


def test_ni_la_ficha_de_cumbres_ni_la_del_logo_de_robledo_sirven_para_arboleda(
    client, admin, firmada, cumbres, robledo, archivos_en_memoria
):
    client.force_login(admin)
    antes = firma_de(firmada)
    de_cumbres = _subir_por_la_pantalla(client, archivos_en_memoria, cumbres, OTRA)
    del_logo = client.post(
        reverse("compras:subida_del_logo", args=[robledo.pk]),
        {"tipo": "image/png", "tamano": len(OTRA)},
    ).json()
    archivos_en_memoria.subir(del_logo["url"], OTRA, del_logo["cabeceras"])

    for ficha in (de_cumbres, del_logo["ficha"]):
        respuesta = client.post(
            _url("firma_de_autorizacion", firmada),
            {"firma": ficha, "cargo": "Director de obra", "nombre": DANIEL},
        )
        assert respuesta.status_code == 200
        assert "La firma no es válida" in elemento(respuesta.text, "[data-firma]")
        assert firma_de(firmada) == antes
    assert firma_de(cumbres) == ("", "", "")
    # Control: la ficha de la subida de Arboleda, en Arboleda, sí guarda.
    respuesta = _firmar(
        client, archivos_en_memoria, firmada, OTRA, cargo="Director de obra", nombre=DANIEL
    )
    assert respuesta.status_code == 302
    imagen, cargo, _ = firma_de(firmada)
    assert imagen not in ("", antes[0]) and cargo == "Director de obra"


def test_el_formulario_de_arboleda_llega_con_el_cargo_y_el_nombre_guardados(
    client, admin, firmada, cumbres
):
    client.force_login(admin)

    de_arboleda = _seccion(client, firmada)

    assert f'value="{GERENTE}"' in _campo(de_arboleda, "cargo")
    assert f'value="{DANIEL}"' in _campo(de_arboleda, "nombre")
    # Cumbres, sin firma, llega con los dos en blanco.
    de_cumbres = _seccion(client, cumbres)
    assert "value=" not in _campo(de_cumbres, "cargo")
    assert "value=" not in _campo(de_cumbres, "nombre")


# Quitar la firma.


def test_el_administrador_quita_la_firma_de_arboleda(client, admin, firmada):
    client.force_login(admin)
    antes = _historial()

    respuesta = client.post(_url("quitar_la_firma_de_autorizacion", firmada))

    assert respuesta.status_code == 302
    assert respuesta.url == _url("firma_de_autorizacion", firmada)
    assert firma_de(firmada) == ("", "", "")
    assert _historial()[len(antes) :] == [
        "Quitó la firma de autorización de la obra «Bosques Arboleda»."
    ]
    assert "Sin firma" in _seccion(client, firmada)


def test_quitar_la_firma_que_cumbres_no_tiene_no_hace_nada(admin, firmada, cumbres):
    antes = _historial()

    firmas_de_autorizacion.quitar(admin, cumbres)

    assert firma_de(cumbres) == ("", "", "")
    assert _historial() == antes
    # Control: la de Arboleda, que sí la tiene, sí se quita y queda en el historial.
    firmas_de_autorizacion.quitar(admin, firmada)
    assert _historial()[len(antes) :] == [
        "Quitó la firma de autorización de la obra «Bosques Arboleda»."
    ]
    # Y quitada, quitarla de nuevo tampoco escribe.
    firmas_de_autorizacion.quitar(admin, firmada)
    assert len(_historial()) == len(antes) + 1


def test_quitar_la_firma_y_pedir_su_subida_solo_van_por_post(client, admin, firmada):
    client.force_login(admin)
    antes = firma_de(firmada)
    quitar = _url("quitar_la_firma_de_autorizacion", firmada)
    subida = _url("subida_de_la_firma_de_autorizacion", firmada)
    de_la_subida = {"tipo": "image/png", "tamano": 10}

    assert client.get(quitar).status_code == 405
    assert client.get(subida, de_la_subida).status_code == 405
    assert firma_de(firmada) == antes
    # Control: por POST, la subida da su ficha y la firma se quita.
    assert client.post(subida, de_la_subida).json()["ficha"]
    assert client.post(quitar).status_code == 302
    assert firma_de(firmada) == ("", "", "")


# La pantalla.


def test_la_lista_dice_la_firma_de_cada_obra_o_sin_firma(client, admin, firmada, cumbres):
    client.force_login(admin)

    respuesta = client.get(_url("firmas_de_autorizacion"))

    assert respuesta.status_code == 200
    de_arboleda = elemento(respuesta.text, '[data-obra="Bosques Arboleda"]')
    de_cumbres = elemento(respuesta.text, '[data-obra="Cumbres"]')
    assert GERENTE in de_arboleda and DANIEL in de_arboleda
    assert "Sin firma" not in de_arboleda
    assert "Sin firma" in de_cumbres
    assert GERENTE not in de_cumbres
    assert _url("firma_de_autorizacion", cumbres) in de_cumbres


def test_quitada_la_firma_la_lista_dice_sin_firma(client, admin, firmada):
    firmas_de_autorizacion.quitar(admin, firmada)
    client.force_login(admin)

    de_arboleda = elemento(
        client.get(_url("firmas_de_autorizacion")).text, '[data-obra="Bosques Arboleda"]'
    )

    assert "Sin firma" in de_arboleda and GERENTE not in de_arboleda


def test_si_el_almacenamiento_no_responde_la_pantalla_lo_dice_en_lugar_de_la_firma(
    client, admin, firmada, archivos_en_memoria
):
    client.force_login(admin)
    archivos_en_memoria.caido = True

    respuesta = client.get(_url("firma_de_autorizacion", firmada))

    assert respuesta.status_code == 200
    seccion = elemento(respuesta.text, "[data-firma]")
    assert "No se puede mostrar la firma ahora" in seccion and "<img" not in seccion
    # Lo que no pide el almacenamiento sí sale: quién firma y el botón para quitarla.
    assert DANIEL in seccion and GERENTE in seccion and "Quitar firma" in seccion


def _menu(client) -> str:
    return elemento(client.get(reverse("inicio")).text, "#menu")


def test_el_menu_de_administracion_del_administrador_lleva_a_firmas_de_autorizacion(client, admin):
    client.force_login(admin)

    administracion = elemento(_menu(client), '[data-modulo="Administración"]')

    assert "Firmas de autorización" in administracion
    assert f'href="{_url("firmas_de_autorizacion")}"' in administracion
    assert "Empresas" in administracion
    # Junto a «Empresas»: una liga va pegada a la otra.
    ligas = re.findall(r'href="([^"]*)"', administracion)
    lugar = ligas.index(_url("firmas_de_autorizacion")) - ligas.index(reverse("compras:empresas"))
    assert abs(lugar) == 1, ligas


def test_quien_no_es_administrador_no_entra_ni_ve_la_liga(
    client, admin, firmada, archivos_en_memoria
):
    compras = crear_usuario("compras")
    asignar(compras, "compras", firmada)
    antes = firma_de(firmada)
    ficha = subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(firmada), OTRA)
    client.force_login(compras)

    respuestas = {
        "lista": client.get(_url("firmas_de_autorizacion")),
        "pantalla": client.get(_url("firma_de_autorizacion", firmada)),
        "guardar": client.post(
            _url("firma_de_autorizacion", firmada), {"firma": ficha, "cargo": "Otro"}
        ),
        "quitar": client.post(_url("quitar_la_firma_de_autorizacion", firmada)),
        "subida": client.post(
            _url("subida_de_la_firma_de_autorizacion", firmada),
            {"tipo": "image/png", "tamano": 10},
        ),
    }

    assert {que: r.status_code for que, r in respuestas.items()} == dict.fromkeys(respuestas, 403)
    assert firma_de(firmada) == antes
    # Por su URL, no por su texto: un grupo de una sola liga se pinta con el título del grupo.
    suyo = _menu(client)
    assert _url("firmas_de_autorizacion") not in suyo
    assert "Firmas de autorización" not in suyo
    # Control, en su mismo menú: los pedidos de Arboleda sí están.
    assert f'href="{reverse("compras:pedidos", args=[firmada.pk])}"' in suyo
    # Control: el administrador sí entra, sí ve la liga y sí guarda con la misma ficha.
    client.force_login(admin)
    assert client.get(_url("firmas_de_autorizacion")).status_code == 200
    assert f'href="{_url("firmas_de_autorizacion")}"' in _menu(client)
    guardar = client.post(_url("firma_de_autorizacion", firmada), {"firma": ficha, "cargo": "Otro"})
    assert guardar.status_code == 302
    assert firma_de(firmada)[1] == "Otro"


# La empresa ya no tiene firma.


def test_la_pantalla_de_robledo_ya_no_tiene_firma_de_autorizacion(client, admin, robledo):
    client.force_login(admin)

    contenido = elemento(
        client.get(reverse("compras:empresa", args=[robledo.pk])).text, "#contenido"
    )

    assert "Firma de autorización" not in contenido
    assert "Guardar firma" not in contenido
    assert "data-firma" not in contenido
    # Control: la del logo sigue.
    assert "Logo" in elemento(contenido, "[data-logo]")


def test_las_rutas_de_la_firma_de_la_empresa_ya_no_existen(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    empresa = reverse("compras:empresa", args=[robledo.pk])

    for nombre in ("firma_de_la_empresa", "quitar_la_firma", "subida_de_la_firma"):
        with pytest.raises(NoReverseMatch):
            reverse(f"compras:{nombre}", args=[robledo.pk])
    for ruta in ("firma/", "firma/quitar/", "firma/subida/"):
        assert client.post(empresa + ruta, {"tipo": "image/png", "tamano": 10}).status_code == 404
    # Control: las del logo, sí.
    subida = client.post(empresa + "logo/subida/", {"tipo": "image/png", "tamano": 10})
    assert subida.status_code == 200
