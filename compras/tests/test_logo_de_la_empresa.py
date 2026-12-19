"""El logo de la empresa (#653), en su pantalla: el administrador lo sube directo al bucket (como
la firma de un firmante), lo cambia o lo quita, y cada cambio queda en el historial. Al
guardarlo, el servidor abre la imagen: rechaza lo que no sea un PNG o un JPEG legible y guarda
una copia reducida, que es la que imprime el PDF (lo que el PDF trae se prueba en
`test_pdf_de_compras`). La firma de autorización ya no es de la empresa, sino de la obra
(spec #28): se prueba en `test_firma_de_autorizacion_de_la_obra`; aquí, que la ficha de su subida no
sirve para un logo."""

import io

import pytest
from django.urls import reverse
from PIL import Image

import archivos
from compras import empresas, firmas_de_autorizacion
from compras.models import Empresa
from compras.tests.logos_y_firmas import con_logo, firma_de, subir
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento
from tests.imagenes import jpeg, png

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def norte(admin):
    return empresas.dar_de_alta(admin, "Edificaciones del Norte SA", clave="EN", rfc="EDN020202CD2")


def _url(nombre: str, empresa) -> str:
    return reverse(f"compras:{nombre}", args=[empresa.pk])


def _subir_por_la_pantalla(client, archivos_en_memoria, url, datos, tipo="image/png") -> str:
    """Lo que hace static/js/adjunto.js: pide la subida a la app, la sube al bucket y deja la
    ficha en el formulario."""
    respuesta = client.post(url, {"tipo": tipo, "tamano": len(datos)})
    assert respuesta.status_code == 200, respuesta.content
    subida = respuesta.json()
    archivos_en_memoria.subir(subida["url"], datos, subida["cabeceras"])
    return subida["ficha"]


def _historial() -> list[str]:
    return list(Cambio.objects.order_by("pk").values_list("descripcion", flat=True))


def _gif() -> bytes:
    salida = io.BytesIO()
    Image.new("RGB", (40, 20), "navy").save(salida, "GIF")
    return salida.getvalue()


# El logo.


def test_el_administrador_sube_el_logo_y_la_pantalla_muestra_la_copia_que_se_imprime(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    assert "Sin logo" in elemento(client.get(_url("empresa", robledo)).text, "[data-logo]")
    ficha = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_del_logo", robledo), png(1600, 400)
    )

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    assert respuesta.status_code == 302
    assert respuesta.url == _url("empresa", robledo)
    robledo.refresh_from_db()
    assert robledo.logo.startswith(empresas.prefijo_del_logo(robledo))
    logo = elemento(client.get(_url("empresa", robledo)).text, "[data-logo]")
    assert f'src="{archivos.url(robledo.logo)}"' in logo
    assert "Sin logo" not in logo
    (cambio,) = Cambio.objects.filter(descripcion__contains="logo")
    assert cambio.quien == admin and "Constructora Robledo SA de CV" in cambio.descripcion


@pytest.mark.parametrize(
    "datos",
    [
        pytest.param(b"\x89PNG no es una imagen", id="no-es-imagen"),
        pytest.param(_gif(), id="gif"),
        pytest.param(png(800, 300)[:300], id="png-cortado"),
    ],
)
def test_lo_que_no_es_un_png_o_un_jpeg_legible_se_rechaza_al_guardarlo(
    client, admin, robledo, archivos_en_memoria, datos
):
    client.force_login(admin)
    ficha = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_del_logo", robledo), datos
    )

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    assert respuesta.status_code == 200
    assert "El logo no se puede leer: vuelve a subirlo como imagen PNG o JPEG." in elemento(
        respuesta.text, "[data-logo]"
    )
    robledo.refresh_from_db()
    assert robledo.logo == ""
    assert not Cambio.objects.filter(descripcion__contains="logo").exists()


def test_la_foto_jpeg_con_una_segunda_imagen_se_guarda_como_un_jpeg_de_una_sola(
    client, admin, robledo, archivos_en_memoria
):
    # Como la guardan algunos celulares en modo retrato: la imagen que se ve y, dentro, la de
    # profundidad (Pillow la llama «MPO»). Lo que imprime el PDF se prueba en test_pdf_de_compras.
    client.force_login(admin)
    ficha = _subir_por_la_pantalla(
        client,
        archivos_en_memoria,
        _url("subida_del_logo", robledo),
        jpeg(2000, 1000, segunda=(500, 250)),
        tipo="image/jpeg",
    )

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert robledo.logo.startswith(empresas.prefijo_del_logo(robledo))
    assert robledo.logo.endswith(".jpg")  # guardada como image/jpeg
    copia = Image.open(io.BytesIO(archivos_en_memoria.objetos[robledo.logo]))
    assert (copia.format, getattr(copia, "n_frames", 1), copia.size) == ("JPEG", 1, (520, 260))
    assert list(
        Cambio.objects.filter(descripcion__contains="logo").values_list("descripcion", flat=True)
    ) == ["Puso el logo de la empresa «Constructora Robledo SA de CV»."]


def test_la_foto_jpeg_con_una_segunda_imagen_que_ya_cabe_tambien_se_guarda_de_una_sola(
    client, admin, robledo, archivos_en_memoria
):
    # 400 × 200 cabe en la caja del logo (768 × 260): la copia no se reduce, y tampoco lleva la
    # segunda imagen.
    client.force_login(admin)
    ficha = _subir_por_la_pantalla(
        client,
        archivos_en_memoria,
        _url("subida_del_logo", robledo),
        jpeg(400, 200, segunda=(100, 50)),
        tipo="image/jpeg",
    )

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert robledo.logo.endswith(".jpg")
    copia = Image.open(io.BytesIO(archivos_en_memoria.objetos[robledo.logo]))
    assert (copia.format, getattr(copia, "n_frames", 1), copia.size) == ("JPEG", 1, (400, 200))


def test_una_imagen_descomunal_se_rechaza_antes_de_abrirla(
    client, admin, robledo, archivos_en_memoria
):
    # 9500 × 9500 (90 MP) de un bit: pesa unos KB, pero abierta para reducirla ocuparía cientos
    # de MB del servidor.
    salida = io.BytesIO()
    Image.new("1", (9500, 9500), 1).save(salida, "PNG")
    client.force_login(admin)
    url = _url("subida_del_logo", robledo)
    ficha = _subir_por_la_pantalla(client, archivos_en_memoria, url, salida.getvalue())

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    assert (
        "El logo mide 9500 × 9500 píxeles y se admiten hasta 25 megapíxeles: vuelve a subirlo con "
        "menos píxeles."
    ) in elemento(respuesta.text, "[data-logo]")
    robledo.refresh_from_db()
    assert robledo.logo == ""
    # Control: uno de tamaño de logo sí entra por la misma pantalla.
    ficha = _subir_por_la_pantalla(client, archivos_en_memoria, url, png(1600, 400))
    assert client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha}).status_code == 302


def test_el_logo_subido_para_otra_empresa_no_sirve(
    client, admin, robledo, norte, archivos_en_memoria
):
    client.force_login(admin)
    ficha = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_del_logo", norte), png(1600, 400)
    )

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    assert "El logo no es válido" in elemento(respuesta.text, "[data-logo]")
    robledo.refresh_from_db()
    assert robledo.logo == ""


def test_la_ficha_de_la_firma_de_una_obra_no_sirve_para_un_logo(
    client, admin, robledo, archivos_en_memoria
):
    arboleda = crear_obra("Bosques Arboleda")
    client.force_login(admin)
    de_la_firma = _subir_por_la_pantalla(
        client,
        archivos_en_memoria,
        reverse("compras:subida_de_la_firma_de_autorizacion", args=[arboleda.pk]),
        png(1600, 400),
    )

    respuesta = client.post(_url("logo_de_la_empresa", robledo), {"logo": de_la_firma})

    assert respuesta.status_code == 200
    assert "El logo no es válido" in elemento(respuesta.text, "[data-logo]")
    robledo.refresh_from_db()
    assert robledo.logo == ""
    # Control: la misma ficha sí sirve para la firma de su obra.
    firmas_de_autorizacion.guardar(admin, arboleda, cargo="Gerente de obra", ficha=de_la_firma)
    assert firma_de(arboleda)[0].startswith(firmas_de_autorizacion.prefijo(arboleda))


def test_el_administrador_cambia_el_logo_y_lo_quita(client, admin, robledo, archivos_en_memoria):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    primero = robledo.logo
    client.force_login(admin)
    ficha = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_del_logo", robledo), png(900, 900)
    )

    client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha})

    robledo.refresh_from_db()
    assert robledo.logo not in ("", primero)
    assert primero in archivos_en_memoria.objetos  # en el bucket nada se sobrescribe

    respuesta = client.post(_url("quitar_el_logo", robledo))

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert robledo.logo == ""
    assert "Sin logo" in elemento(client.get(_url("empresa", robledo)).text, "[data-logo]")
    puso, cambio, quito = Cambio.objects.filter(descripcion__contains="logo").order_by("pk")
    assert "Puso el logo" in puso.descripcion
    assert "Cambió el logo" in cambio.descripcion
    assert "Quitó el logo" in quito.descripcion


def test_solo_el_administrador_sube_o_quita_el_logo(client, admin, robledo, archivos_en_memoria):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    logo = robledo.logo
    ficha = subir(
        archivos_en_memoria,
        empresas.prefijo_del_logo(robledo),
        png(300, 120),
        formato=empresas.LOGOS,
    )
    client.force_login(crear_usuario("compras"))

    assert (
        client.post(
            _url("subida_del_logo", robledo), {"tipo": "image/png", "tamano": 10}
        ).status_code
        == 403
    )
    assert client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha}).status_code == 403
    assert client.post(_url("quitar_el_logo", robledo)).status_code == 403
    robledo.refresh_from_db()
    assert robledo.logo == logo
    # Control: el administrador sí, por las mismas rutas y con la misma ficha.
    client.force_login(admin)
    assert (
        client.post(
            _url("subida_del_logo", robledo), {"tipo": "image/png", "tamano": 10}
        ).status_code
        == 200
    )
    assert client.post(_url("logo_de_la_empresa", robledo), {"logo": ficha}).status_code == 302
    robledo.refresh_from_db()
    assert robledo.logo not in ("", logo)
    assert client.post(_url("quitar_el_logo", robledo)).status_code == 302
    robledo.refresh_from_db()
    assert robledo.logo == ""


# Lo que el navegador puede subir.

DOS_MB = 2 * 1024 * 1024


def test_la_subida_admite_un_png_o_un_jpeg_de_hasta_2_mb(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    url = _url("subida_del_logo", robledo)

    png_de_2_mb = client.post(url, {"tipo": "image/png", "tamano": DOS_MB})
    un_jpeg = client.post(url, {"tipo": "image/jpeg", "tamano": 150_000})
    un_webp = client.post(url, {"tipo": "image/webp", "tamano": 150_000})
    de_mas = client.post(url, {"tipo": "image/png", "tamano": DOS_MB + 1})

    assert (png_de_2_mb.status_code, un_jpeg.status_code) == (200, 200)
    assert png_de_2_mb.json()["ficha"] and un_jpeg.json()["ficha"]
    assert (un_webp.status_code, de_mas.status_code) == (400, 400)
    assert un_webp.json()["error"] == "El logo se sube como imagen PNG o JPEG."
    assert de_mas.json()["error"] == "El logo debe pesar menos de 2 MB."


def test_si_el_almacenamiento_no_responde_la_subida_avisa_para_reintentar(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    url = _url("subida_del_logo", robledo)
    assert client.post(url, {"tipo": "image/png", "tamano": 1000}).status_code == 200

    archivos_en_memoria.caido = True

    respuesta = client.post(url, {"tipo": "image/png", "tamano": 1000})
    assert respuesta.status_code == 503
    assert "intenta de nuevo" in respuesta.json()["error"]


# Lo que no tiene, lo que no se ve y lo que se guarda a la vez.


def test_quitar_el_logo_que_no_tiene_no_queda_en_el_historial(
    admin, robledo, norte, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, norte, png(300, 120))
    antes = _historial()

    empresas.quitar_logo(admin, robledo)

    assert _historial() == antes
    # Control: a la que sí lo tiene, quitarlo sí queda en el historial.
    empresas.quitar_logo(admin, norte)
    assert _historial()[len(antes) :] == [
        "Quitó el logo de la empresa «Edificaciones del Norte SA».",
    ]


def test_si_el_almacenamiento_no_responde_la_pantalla_lo_dice_en_lugar_del_logo(
    client, admin, robledo, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    client.force_login(admin)
    archivos_en_memoria.caido = True

    respuesta = client.get(_url("empresa", robledo))

    assert respuesta.status_code == 200
    logo = elemento(respuesta.text, "[data-logo]")
    assert "No se puede mostrar el logo ahora" in logo and "<img" not in logo
    # Lo que no pide el almacenamiento sí sale: el botón para quitarlo.
    assert "Quitar logo" in logo


def test_guardar_los_datos_de_una_empresa_leida_antes_no_borra_su_logo(
    admin, robledo, archivos_en_memoria
):
    # Como cuando otro administrador sube el logo mientras este corrige el domicilio.
    leida_antes = Empresa.objects.get(pk=robledo.pk)
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))

    empresas.cambiar(
        admin, leida_antes, robledo.nombre, clave="CA", rfc=robledo.rfc, domicilio="Av. Juárez 5"
    )

    guardada = Empresa.objects.get(pk=robledo.pk)
    assert guardada.domicilio == "Av. Juárez 5"
    assert guardada.logo == robledo.logo != ""
