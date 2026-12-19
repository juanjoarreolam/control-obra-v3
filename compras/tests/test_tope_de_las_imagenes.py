"""El tope de las imágenes que abre el servidor (`compras.imagenes.abrir`): 25 megapíxeles (40
el plano, en los modos que ocupan menos), revisados con lo que declara el archivo, antes de
decodificarlo, y solo en los formatos que se piden. Lo usan el logo de la empresa, la firma de
autorización y el PDF de la estimación (`cobro/tests/test_tope_de_las_imagenes.py`)."""

import io

import pytest
from PIL import Image, ImageFile

from compras import empresas, firmas_de_autorizacion, imagenes
from compras.tests.logos_y_firmas import con_firma, con_logo, firma_de
from obras.tests.utiles import crear_administrador, crear_obra


def _de(ancho: int, alto: int, formato: str = "PNG", modo: str = "1", **opciones) -> bytes:
    """Una imagen de un color: pesa unos KB, tenga las dimensiones que tenga."""
    salida = io.BytesIO()
    Image.new(modo, (ancho, alto), 1).save(salida, formato, **opciones)
    return salida.getvalue()


@pytest.fixture
def decodificadas(monkeypatch):
    """El tamaño de cada imagen que se llega a decodificar."""
    tamanos = []
    cargar = ImageFile.ImageFile.load

    def anotar(imagen):
        tamanos.append(imagen.size)
        return cargar(imagen)

    monkeypatch.setattr(ImageFile.ImageFile, "load", anotar)
    return tamanos


def test_una_de_25_megapixeles_se_abre_y_una_mayor_se_rechaza_sin_decodificarla(decodificadas):
    justa, mayor = _de(5000, 5000), _de(5000, 5001)

    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(mayor)

    assert decodificadas == []
    assert imagenes.abrir(justa).size == (5000, 5000)
    assert decodificadas


def test_una_foto_jpeg_de_48_megapixeles_se_abre_reducida_si_se_va_a_reducir(decodificadas):
    foto = _de(8000, 6000, "JPEG", "L")

    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(foto)

    assert decodificadas == []
    # A la cuarta parte: lo más chico que todavía da el lado que se pide.
    assert imagenes.abrir(foto, lado=1600).size == (2000, 1500)
    # Una PNG no se puede decodificar reducida: esa no pasa.
    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(_de(8000, 6000), lado=1600)


def test_una_foto_jpeg_progresiva_mayor_que_el_tope_se_rechaza_aunque_se_vaya_a_reducir(
    decodificadas,
):
    # La progresiva ocupa en memoria la foto entera aunque se decodifique reducida.
    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(_de(5000, 5001, "JPEG", "L", progressive=True), lado=1600)

    assert decodificadas == []
    justa = imagenes.abrir(_de(5000, 5000, "JPEG", "L", progressive=True), lado=1600)
    assert justa.size == (2500, 2500)


def test_con_otro_tope_la_que_lo_pasa_se_rechaza_sin_decodificarla(decodificadas):
    justa, mayor = _de(8000, 5000), _de(8000, 5001)

    with pytest.raises(imagenes.ImagenDemasiadoGrande) as rechazo:
        imagenes.abrir(mayor, pixeles=imagenes.PIXELES_DE_UN_PLANO)

    assert (rechazo.value.ancho, rechazo.value.alto) == (8000, 5001)
    assert decodificadas == []
    assert imagenes.abrir(justa, pixeles=imagenes.PIXELES_DE_UN_PLANO).size == (8000, 5000)
    with pytest.raises(imagenes.ImagenDemasiadoGrande):
        imagenes.abrir(justa)  # sin pedirlo, el de todas


@pytest.mark.parametrize(
    ("modo", "cabe"),
    [
        *((modo, True) for modo in ("1", "L", "P", "RGB")),  # un byte o tres por pixel
        *((modo, False) for modo in ("LA", "RGBA", "I;16")),
    ],
)
def test_el_tope_mayor_vale_solo_en_los_modos_de_un_byte_o_de_tres_por_pixel(
    decodificadas, modo, cabe
):
    de_26_megapixeles = _de(5200, 5000, modo=modo)

    if cabe:
        abierta = imagenes.abrir(de_26_megapixeles, pixeles=imagenes.PIXELES_DE_UN_PLANO)
        assert (abierta.mode, abierta.size) == (modo, (5200, 5000))
    else:
        with pytest.raises(imagenes.ImagenDemasiadoGrande):
            imagenes.abrir(de_26_megapixeles, pixeles=imagenes.PIXELES_DE_UN_PLANO)
        assert decodificadas == []
        chica = imagenes.abrir(_de(520, 500, modo=modo), pixeles=imagenes.PIXELES_DE_UN_PLANO)
        assert chica.size == (520, 500)  # control: ese modo sí se abre


@pytest.mark.parametrize("formatos", [None, ("PNG", "JPEG", "MPO", "WEBP"), ("PNG",)])
def test_solo_se_abre_lo_que_viene_en_uno_de_los_formatos_que_se_piden(decodificadas, formatos):
    icono = _de(128, 128, "ICO", "RGB")
    opciones = {} if formatos is None else {"formatos": formatos}

    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(icono, **opciones)
    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(_de(300, 200, "GIF", "P"), **opciones)

    assert decodificadas == []
    assert imagenes.abrir(_de(300, 200), **opciones).size == (300, 200)
    # Control: sin decir el formato, Pillow sí lo abre y lo decodifica.
    assert Image.open(io.BytesIO(icono)).format == "ICO"
    assert (128, 128) in decodificadas


def test_no_hay_manera_de_pedir_cualquier_formato():
    with pytest.raises(imagenes.ImagenIlegible):
        imagenes.abrir(_de(300, 200), formatos=None)


@pytest.mark.django_db
def test_el_logo_y_la_firma_de_mas_de_25_megapixeles_no_se_guardan(archivos_en_memoria):
    admin = crear_administrador()
    robledo = empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    arboleda = crear_obra("Bosques Arboleda")
    mayor, justa = _de(5000, 5001), _de(5000, 5000)

    def firmar(datos):
        return con_firma(archivos_en_memoria, admin, arboleda, datos, cargo="Gerente de obra")

    with pytest.raises(empresas.EmpresaRechazada) as del_logo:
        con_logo(archivos_en_memoria, admin, robledo, mayor)
    with pytest.raises(firmas_de_autorizacion.FirmaRechazada) as de_la_firma:
        firmar(mayor)

    # Ya es un PNG: el mensaje dice qué le sobra.
    assert str(del_logo.value) == (
        "El logo mide 5000 × 5001 píxeles y se admiten hasta 25 megapíxeles: vuelve a subirlo "
        "con menos píxeles."
    )
    assert str(de_la_firma.value) == (
        "La firma mide 5000 × 5001 píxeles y se admiten hasta 25 megapíxeles: vuelve a subirla "
        "con menos píxeles."
    )

    robledo.refresh_from_db()
    assert robledo.logo == "" and firma_de(arboleda) == ("", "", "")
    # Control: las de 25 justos se guardan, reducidas.
    logo = con_logo(archivos_en_memoria, admin, robledo, justa).logo
    firma, _, _ = firmar(justa)
    for copia in (logo, firma):
        assert Image.open(io.BytesIO(archivos_en_memoria.objetos[copia])).height < 300


@pytest.mark.django_db
def test_el_logo_y_la_firma_en_una_foto_jpeg_de_48_megapixeles_se_guardan_reducidos(
    archivos_en_memoria, decodificadas
):
    admin = crear_administrador()
    robledo = empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    arboleda = crear_obra("Bosques Arboleda")
    foto = _de(8000, 6000, "JPEG", "L")

    logo = con_logo(archivos_en_memoria, admin, robledo, foto).logo
    firma, _, _ = con_firma(archivos_en_memoria, admin, arboleda, foto, cargo="Gerente de obra")

    # Cada una llena el alto de su caja a 300 dpi (2.2 cm y 1.4 cm), sin deformarse.
    assert Image.open(io.BytesIO(archivos_en_memoria.objetos[logo])).size == (346, 260)
    assert Image.open(io.BytesIO(archivos_en_memoria.objetos[firma])).size == (220, 165)
    # Se decodificaron ya reducidas (a la octava parte), no enteras.
    assert (8000, 6000) not in decodificadas and (1000, 750) in decodificadas
    # Una progresiva de ese tamaño no se puede decodificar reducida: esa dice lo que mide.
    with pytest.raises(empresas.EmpresaRechazada, match="El logo mide 8000 × 6000 píxeles"):
        con_logo(
            archivos_en_memoria, admin, robledo, _de(8000, 6000, "JPEG", "L", progressive=True)
        )
