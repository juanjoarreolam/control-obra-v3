"""El logo y la firma de autorización de la empresa (#653), en su pantalla: el administrador los
sube directo al bucket (como la firma de un firmante), los cambia o los quita, y cada cambio
queda en el historial. Al guardarlos, el servidor abre la imagen: rechaza lo que no sea un PNG o
un JPEG legible y guarda una copia reducida, que es la que imprime el PDF (lo que el PDF trae
se prueba en `test_pdf_de_compras`)."""

import io
import re

import pytest
from django.urls import reverse
from PIL import Image

import archivos
from compras import empresas
from compras.models import Empresa
from compras.tests.imagenes_de_la_empresa import con_firma, con_logo, subir
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_usuario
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

    assert "El logo no se puede leer" in elemento(respuesta.text, "[data-logo]")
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


# Lo que el navegador puede subir, para el logo y para la firma.

DOS_MB = 2 * 1024 * 1024


@pytest.mark.parametrize(
    "subida, sujeto",
    [("subida_del_logo", "El logo"), ("subida_de_la_firma", "La firma")],
)
def test_la_subida_admite_un_png_o_un_jpeg_de_hasta_2_mb(
    client, admin, robledo, archivos_en_memoria, subida, sujeto
):
    client.force_login(admin)
    url = _url(subida, robledo)

    png_de_2_mb = client.post(url, {"tipo": "image/png", "tamano": DOS_MB})
    un_jpeg = client.post(url, {"tipo": "image/jpeg", "tamano": 150_000})
    un_webp = client.post(url, {"tipo": "image/webp", "tamano": 150_000})
    de_mas = client.post(url, {"tipo": "image/png", "tamano": DOS_MB + 1})

    assert (png_de_2_mb.status_code, un_jpeg.status_code) == (200, 200)
    assert png_de_2_mb.json()["ficha"] and un_jpeg.json()["ficha"]
    assert (un_webp.status_code, de_mas.status_code) == (400, 400)
    assert un_webp.json()["error"] == f"{sujeto} se sube como imagen PNG o JPEG."
    assert de_mas.json()["error"] == f"{sujeto} debe pesar menos de 2 MB."


@pytest.mark.parametrize("subida", ["subida_del_logo", "subida_de_la_firma"])
def test_si_el_almacenamiento_no_responde_la_subida_avisa_para_reintentar(
    client, admin, robledo, archivos_en_memoria, subida
):
    client.force_login(admin)
    url = _url(subida, robledo)
    assert client.post(url, {"tipo": "image/png", "tamano": 1000}).status_code == 200

    archivos_en_memoria.caido = True

    respuesta = client.post(url, {"tipo": "image/png", "tamano": 1000})
    assert respuesta.status_code == 503
    assert "intenta de nuevo" in respuesta.json()["error"]


# La firma de autorización.

FIRMA = png(1040, 360, transparente=True)


def _firmar(client, archivos_en_memoria, empresa, datos=FIRMA, tipo="image/png", **campos):
    """Sube la imagen por la pantalla y guarda la firma con `campos` (cargo y nombre)."""
    ficha = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_de_la_firma", empresa), datos, tipo
    )
    return client.post(_url("firma_de_la_empresa", empresa), {"firma": ficha, **campos})


def test_el_administrador_captura_la_firma_con_el_cargo_y_el_nombre_de_quien_firma(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    assert "Sin firma" in elemento(client.get(_url("empresa", robledo)).text, "[data-firma]")

    respuesta = _firmar(
        client,
        archivos_en_memoria,
        robledo,
        cargo="Director general",
        nombre="Ing. Rodrigo Salas Montemayor",
    )

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert robledo.firma.startswith(empresas.prefijo_de_la_firma(robledo))
    assert (robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == (
        "Director general",
        "Ing. Rodrigo Salas Montemayor",
    )
    firma = elemento(client.get(_url("empresa", robledo)).text, "[data-firma]")
    assert f'src="{archivos.url(robledo.firma)}"' in firma
    assert "Director general" in firma and "Ing. Rodrigo Salas Montemayor" in firma
    assert "Sin firma" not in firma
    (cambio,) = Cambio.objects.filter(descripcion__contains="firma")
    assert cambio.quien == admin
    assert "Constructora Robledo SA de CV" in cambio.descripcion
    assert "Director general" in cambio.descripcion


def test_la_firma_puede_llevar_solo_el_cargo(client, admin, robledo, archivos_en_memoria):
    client.force_login(admin)

    _firmar(client, archivos_en_memoria, robledo, cargo="Dirección de construcción", nombre="")

    robledo.refresh_from_db()
    assert (robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == (
        "Dirección de construcción",
        "",
    )
    assert robledo.firma


def test_cambiar_el_cargo_o_el_nombre_conserva_la_imagen(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    _firmar(client, archivos_en_memoria, robledo, cargo="Director general", nombre="Rodrigo Salas")
    robledo.refresh_from_db()
    imagen = robledo.firma

    respuesta = client.post(
        _url("firma_de_la_empresa", robledo),
        {"firma": "", "cargo": "Director de obra", "nombre": "Rodrigo Salas M."},
    )

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert (robledo.firma, robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == (
        imagen,
        "Director de obra",
        "Rodrigo Salas M.",
    )
    assert Cambio.objects.filter(descripcion__contains="firma").count() == 2


def test_otra_imagen_cambia_la_firma(client, admin, robledo, archivos_en_memoria):
    client.force_login(admin)
    _firmar(client, archivos_en_memoria, robledo, cargo="Director general")
    robledo.refresh_from_db()
    primera = robledo.firma

    _firmar(client, archivos_en_memoria, robledo, png(600, 200), cargo="Director general")

    robledo.refresh_from_db()
    assert robledo.firma not in ("", primera)
    ultimo = Cambio.objects.filter(descripcion__contains="firma").latest("pk")
    assert "otra imagen" in ultimo.descripcion


def test_una_firma_nueva_necesita_su_imagen_y_su_cargo(client, admin, robledo, archivos_en_memoria):
    client.force_login(admin)

    sin_imagen = client.post(
        _url("firma_de_la_empresa", robledo), {"firma": "", "cargo": "Director general"}
    )
    sin_cargo = _firmar(client, archivos_en_memoria, robledo, cargo="  ", nombre="Rodrigo Salas")

    assert "Sube la imagen de la firma" in elemento(sin_imagen.text, "[data-firma]")
    assert "Escribe el cargo de quien firma" in elemento(sin_cargo.text, "[data-firma]")
    robledo.refresh_from_db()
    assert (robledo.firma, robledo.cargo_de_la_firma) == ("", "")
    assert not Cambio.objects.filter(descripcion__contains="firma").exists()


def test_la_firma_no_se_guarda_sin_el_cargo_de_quien_firma(admin, robledo, archivos_en_memoria):
    ficha = subir(archivos_en_memoria, empresas.prefijo_de_la_firma(robledo), FIRMA)

    with pytest.raises(empresas.EmpresaRechazada, match="Escribe el cargo de quien firma"):
        empresas.guardar_firma(admin, robledo, cargo="  ", nombre="Rodrigo Salas", ficha=ficha)

    robledo.refresh_from_db()
    assert (robledo.firma, robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == ("", "", "")
    # Control: con su cargo, la misma ficha sí la guarda.
    empresas.guardar_firma(admin, robledo, cargo="Director general", ficha=ficha)
    robledo.refresh_from_db()
    assert robledo.firma.startswith(empresas.prefijo_de_la_firma(robledo))
    assert robledo.cargo_de_la_firma == "Director general"


def test_la_firma_en_una_foto_jpeg_con_una_segunda_imagen_se_guarda(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = _firmar(
        client,
        archivos_en_memoria,
        robledo,
        jpeg(1040, 360, segunda=(260, 90)),
        "image/jpeg",
        cargo="Director general",
    )

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert robledo.firma.startswith(empresas.prefijo_de_la_firma(robledo))
    assert robledo.firma.endswith(".jpg")
    copia = Image.open(io.BytesIO(archivos_en_memoria.objetos[robledo.firma]))
    assert (copia.format, getattr(copia, "n_frames", 1), copia.size) == ("JPEG", 1, (478, 165))
    assert robledo.cargo_de_la_firma == "Director general"


def test_la_firma_en_una_foto_jpeg_con_una_segunda_imagen_que_ya_cabe_se_guarda_de_una_sola(
    client, admin, robledo, archivos_en_memoria
):
    # 300 × 100 cabe en la caja de la firma (531 × 165): sin reducirla, la copia tampoco lleva la
    # segunda imagen.
    client.force_login(admin)

    respuesta = _firmar(
        client,
        archivos_en_memoria,
        robledo,
        jpeg(300, 100, segunda=(60, 20)),
        "image/jpeg",
        cargo="Director general",
    )

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert robledo.firma.endswith(".jpg")
    copia = Image.open(io.BytesIO(archivos_en_memoria.objetos[robledo.firma]))
    assert (copia.format, getattr(copia, "n_frames", 1), copia.size) == ("JPEG", 1, (300, 100))


def test_una_firma_que_no_es_un_png_o_un_jpeg_legible_se_rechaza(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = _firmar(client, archivos_en_memoria, robledo, _gif(), cargo="Director general")

    assert "La firma no se puede leer" in elemento(respuesta.text, "[data-firma]")
    robledo.refresh_from_db()
    assert robledo.firma == ""


def test_ni_el_logo_ni_la_firma_de_otra_empresa_sirven_como_su_firma(
    client, admin, robledo, norte, archivos_en_memoria
):
    client.force_login(admin)
    de_norte = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_de_la_firma", norte), FIRMA
    )
    su_logo = _subir_por_la_pantalla(
        client, archivos_en_memoria, _url("subida_del_logo", robledo), FIRMA
    )

    for ficha in (de_norte, su_logo):
        respuesta = client.post(
            _url("firma_de_la_empresa", robledo), {"firma": ficha, "cargo": "Director general"}
        )
        assert "La firma no es válida" in elemento(respuesta.text, "[data-firma]")
    robledo.refresh_from_db()
    assert robledo.firma == ""


def test_el_administrador_quita_la_firma(client, admin, robledo, archivos_en_memoria):
    client.force_login(admin)
    _firmar(client, archivos_en_memoria, robledo, cargo="Director general", nombre="Rodrigo Salas")

    respuesta = client.post(_url("quitar_la_firma", robledo))

    assert respuesta.status_code == 302
    robledo.refresh_from_db()
    assert (robledo.firma, robledo.cargo_de_la_firma, robledo.nombre_de_la_firma) == ("", "", "")
    assert "Sin firma" in elemento(client.get(_url("empresa", robledo)).text, "[data-firma]")
    ultimo = Cambio.objects.filter(descripcion__contains="firma").latest("pk")
    assert "Quitó la firma" in ultimo.descripcion


def test_quitar_el_logo_o_la_firma_que_no_tiene_no_queda_en_el_historial(
    admin, robledo, norte, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, norte, png(300, 120))
    con_firma(archivos_en_memoria, admin, norte, FIRMA, cargo="Director general")
    antes = _historial()

    empresas.quitar_logo(admin, robledo)
    empresas.quitar_firma(admin, robledo)

    assert _historial() == antes
    # Control: a la que sí los tiene, quitarlos sí queda en el historial.
    empresas.quitar_logo(admin, norte)
    empresas.quitar_firma(admin, norte)
    assert _historial()[len(antes) :] == [
        "Quitó el logo de la empresa «Edificaciones del Norte SA».",
        "Quitó la firma de autorización de la empresa «Edificaciones del Norte SA».",
    ]


def test_si_el_almacenamiento_no_responde_la_pantalla_lo_dice_en_lugar_del_logo_y_la_firma(
    client, admin, robledo, archivos_en_memoria
):
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    con_firma(archivos_en_memoria, admin, robledo, FIRMA, cargo="Director general", nombre="Ana")
    client.force_login(admin)
    archivos_en_memoria.caido = True

    respuesta = client.get(_url("empresa", robledo))

    assert respuesta.status_code == 200
    logo = elemento(respuesta.text, "[data-logo]")
    firma = elemento(respuesta.text, "[data-firma]")
    assert "No se puede mostrar el logo ahora" in logo and "<img" not in logo
    assert "No se puede mostrar la firma ahora" in firma and "<img" not in firma
    # Lo que no pide el almacenamiento sí sale: quién firma y los botones para quitarlos.
    assert "Ana" in firma and "Director general" in firma
    assert "Quitar logo" in logo and "Quitar firma" in firma


def test_guardar_los_datos_de_una_empresa_leida_antes_no_borra_su_logo_ni_su_firma(
    admin, robledo, archivos_en_memoria
):
    # Como cuando otro administrador sube el logo y la firma mientras este corrige el domicilio.
    leida_antes = Empresa.objects.get(pk=robledo.pk)
    con_logo(archivos_en_memoria, admin, robledo, png(1600, 400))
    con_firma(archivos_en_memoria, admin, robledo, FIRMA, cargo="Director general", nombre="Ana")

    empresas.cambiar(
        admin, leida_antes, robledo.nombre, clave="CA", rfc=robledo.rfc, domicilio="Av. Juárez 5"
    )

    guardada = Empresa.objects.get(pk=robledo.pk)
    assert guardada.domicilio == "Av. Juárez 5"
    assert (guardada.logo, guardada.firma) == (robledo.logo, robledo.firma) != ("", "")
    assert (guardada.cargo_de_la_firma, guardada.nombre_de_la_firma) == ("Director general", "Ana")


def test_la_etiqueta_del_nombre_de_quien_firma_lleva_a_su_campo_y_no_a_la_razon_social(
    client, admin, robledo
):
    client.force_login(admin)

    html = client.get(_url("empresa", robledo)).text

    ids = re.findall(r'\sid="([^"]+)"', elemento(html, "#contenido"))
    assert sorted({i for i in ids if ids.count(i) > 1}) == []
    firma = elemento(html, "[data-firma]")
    (campo,) = re.findall(r'<label for="([^"]+)"[^>]*>Nombre \(opcional\)', firma)
    assert re.search(rf'<input type="text" name="nombre"[^>]* id="{campo}"', firma)
    # Control: la de la razón social sigue llevando a su propio campo, el de los datos.
    datos = elemento(html, "[data-datos-de-la-empresa]")
    (razon_social,) = re.findall(r'<label for="([^"]+)"[^>]*>Razón social', datos)
    assert razon_social != campo
    assert re.search(rf'<input type="text" name="nombre"[^>]* id="{razon_social}"', datos)


def test_solo_el_administrador_captura_o_quita_la_firma(
    client, admin, robledo, archivos_en_memoria
):
    client.force_login(admin)
    _firmar(client, archivos_en_memoria, robledo, cargo="Director general")
    robledo.refresh_from_db()
    antes = (robledo.firma, robledo.cargo_de_la_firma)
    client.force_login(crear_usuario("compras"))

    subida = client.post(_url("subida_de_la_firma", robledo), {"tipo": "image/png", "tamano": 10})
    guardar = client.post(_url("firma_de_la_empresa", robledo), {"cargo": "Otro", "firma": ""})
    quitar = client.post(_url("quitar_la_firma", robledo))

    assert (subida.status_code, guardar.status_code, quitar.status_code) == (403, 403, 403)
    robledo.refresh_from_db()
    assert (robledo.firma, robledo.cargo_de_la_firma) == antes
