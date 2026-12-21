"""Las imágenes que el PDF de la estimación no decodifica: por sus dimensiones (más de 25
megapíxeles; un plano, más de 40 en blanco y negro, gris, paleta o color sin transparencia), por
su formato (una foto que no es JPEG, PNG ni WebP; un plano que no es PNG) o por un EXIF que no se
entiende (`compras.imagenes.abrir`). Salen como las ilegibles: un recuadro en el borrador y un
rechazo en el definitivo. Una foto JPEG de celular sí sale, aunque sea de 48 megapíxeles."""

import datetime
import io

import pytest
from PIL import Image, ImageFile

import archivos
from cobro import borradores, pdf
from cobro.models import Firmante, FotoDeLaEstimacion, Papel, PlanoDeConjunto
from cobro.tests.imagenes import paginas, plano_png, png, tamanos_de_imagenes
from cobro.tests.utiles import a_mano
from tests.imagenes import jpeg

pytestmark = pytest.mark.django_db

SIN_FOTO = "No se pudo leer la imagen."
SIN_PLANO = "No se pudo leer el plano."


def _de(ancho: int, alto: int, formato: str = "PNG", modo: str = "1", **opciones) -> bytes:
    """Una imagen de un color: pesa unos KB, tenga las dimensiones que tenga."""
    salida = io.BytesIO()
    Image.new(modo, (ancho, alto), 1).save(salida, formato, **opciones)
    return salida.getvalue()


MAYOR = _de(5000, 5001)


@pytest.fixture
def estimacion(archivos_en_memoria, control, del_valle):
    """Arma el borrador del concepto URB-9.1 con estas fotos (contenido y tipo) y este plano."""

    def armar(*fotos, plano=None):
        banqueta = a_mano(del_valle, control, clave="URB-9.1")
        if plano:
            banqueta.planos.add(
                PlanoDeConjunto.objects.create(
                    contrato=del_valle,
                    nombre="Conjunto etapa 1",
                    archivo=archivos.guardar("planos/", plano, "image/png"),
                    subido_por=control,
                    subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
                )
            )
        borrador = borradores.crear(control, del_valle)
        borradores.a_mano(borrador, banqueta, volumen=1, renglones=[("Calle", 1)])
        for datos, tipo in fotos:
            FotoDeLaEstimacion.objects.create(
                estimacion=borrador,
                concepto=banqueta,
                clave=archivos.guardar("fotos/", datos, tipo),
            )
        return borrador

    return armar


def _dibujadas(datos: bytes) -> list[tuple[int, int]]:
    return sorted(tamano for pagina in tamanos_de_imagenes(datos) for tamano in pagina)


def test_una_foto_de_mas_de_25_megapixeles_sale_como_ilegible_y_las_demas_si_salen(estimacion):
    borrador = estimacion((MAYOR, "image/png"), (png(800, 600), "image/png"))

    datos = pdf.de_la_estimacion(borrador)

    assert sum(hoja.count(SIN_FOTO) for hoja in paginas(datos)) == 1
    assert _dibujadas(datos) == [(800, 600)]


@pytest.mark.parametrize(
    ("ancho", "alto"), [(4000, 3000), (5712, 4284), (8000, 6000)], ids=["12-mp", "24-mp", "48-mp"]
)
def test_una_foto_de_celular_sale_reducida(estimacion, ancho, alto):
    foto = _de(ancho, alto, "JPEG", "L")

    datos = pdf.de_la_estimacion(estimacion((foto, "image/jpeg")), definitivo=True)

    assert _dibujadas(datos) == [(1600, 1200)]


def test_una_foto_tomada_de_lado_sale_derecha(estimacion):
    datos = pdf.de_la_estimacion(estimacion((jpeg(2000, 1000, de_lado=True), "image/jpeg")))

    assert _dibujadas(datos) == [(800, 1600)]


def test_el_definitivo_no_sale_con_una_foto_de_mas_de_25_megapixeles(estimacion):
    with pytest.raises(pdf.PdfRechazado, match=r"Una foto de URB-9\.1 no se puede leer"):
        pdf.de_la_estimacion(estimacion((MAYOR, "image/png")), definitivo=True)


def test_una_imagen_que_pillow_no_abre_por_enorme_tambien_es_ilegible(estimacion):
    enorme = _de(13_500, 13_500)  # 182 megapíxeles: Pillow lanza su propio error

    datos = pdf.de_la_estimacion(estimacion((enorme, "image/png"), plano=enorme))

    hojas = paginas(datos)
    assert sum(hoja.count(SIN_FOTO) for hoja in hojas) == 1
    assert sum(hoja.count(SIN_PLANO) for hoja in hojas) == 1


def _con_otro_plano(datos: bytes) -> None:
    plano = PlanoDeConjunto.objects.get()
    plano.archivo = archivos.guardar("planos/", datos, "image/png")
    plano.save()


def test_un_plano_de_40_megapixeles_se_dibuja_reducido_y_uno_mayor_sale_como_ilegible(estimacion):
    # Un plano se escanea grande: su tope es mayor que el de las demás imágenes.
    mayor = estimacion(plano=_de(8000, 5001))

    datos = pdf.de_la_estimacion(mayor)

    assert sum(hoja.count(SIN_PLANO) for hoja in paginas(datos)) == 1
    assert _dibujadas(datos) == []
    with pytest.raises(pdf.PdfRechazado, match=r"El plano «Conjunto etapa 1» de URB-9\.1 no"):
        pdf.de_la_estimacion(mayor, definitivo=True)
    _con_otro_plano(_de(8000, 5000))
    # Reducido a lo ancho de la hoja a 300 dpi.
    assert _dibujadas(pdf.de_la_estimacion(mayor)) == [(3016, 1885)]


@pytest.mark.parametrize(
    ("ancho", "alto", "dibujado"),
    [
        # Hasta 25 megapíxeles y el doble de la hoja a 300 dpi, se queda como está.
        (5000, 5000, (5000, 5000)),
        # Con más de 25 megapíxeles se reduce siempre, aunque no pase del doble de la hoja.
        (6000, 5000, (3016, 2513)),
    ],
)
def test_un_plano_de_mas_de_25_megapixeles_siempre_se_dibuja_reducido(
    estimacion, ancho, alto, dibujado
):
    datos = pdf.de_la_estimacion(estimacion(plano=_de(ancho, alto, modo="RGB")))

    assert _dibujadas(datos) == [dibujado]


def test_el_tope_mayor_del_plano_no_vale_para_uno_con_transparencia(estimacion):
    # Ocupa en memoria cuatro bytes por pixel: sigue con el tope de 25 megapíxeles.
    borrador = estimacion(plano=_de(5000, 5001, modo="RGBA"))

    datos = pdf.de_la_estimacion(borrador)

    assert sum(hoja.count(SIN_PLANO) for hoja in paginas(datos)) == 1
    _con_otro_plano(_de(5000, 5000, modo="RGBA"))
    assert _dibujadas(pdf.de_la_estimacion(borrador)) == [(5000, 5000)]


# Solo se abren los formatos de una foto y el de un plano.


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


def test_una_foto_o_un_plano_en_otro_formato_sale_como_ilegible_sin_decodificarse(
    estimacion, decodificadas
):
    icono = _de(128, 128, "ICO", "RGB")
    borrador = estimacion((icono, "image/png"), (png(800, 600), "image/png"), plano=icono)

    datos = pdf.de_la_estimacion(borrador)

    hojas = paginas(datos)
    assert sum(hoja.count(SIN_FOTO) for hoja in hojas) == 1
    assert sum(hoja.count(SIN_PLANO) for hoja in hojas) == 1
    assert _dibujadas(datos) == [(800, 600)]
    assert (800, 600) in decodificadas and (128, 128) not in decodificadas
    with pytest.raises(pdf.PdfRechazado, match="no se puede leer"):
        pdf.de_la_estimacion(borrador, definitivo=True)


@pytest.mark.parametrize(
    ("foto", "dibujada"),
    [
        (_de(800, 600, "JPEG", "L"), (800, 600)),
        (jpeg(800, 600, segunda=(400, 300)), (800, 600)),  # con otra imagen dentro
        (_de(800, 600, "WEBP", "RGB"), (800, 600)),
        (_de(800, 600, "GIF", "P"), None),
        (_de(800, 600, "TIFF", "RGB"), None),
        (_de(800, 600, "BMP", "RGB"), None),
    ],
    ids=["jpeg", "mpo", "webp", "gif", "tiff", "bmp"],
)
def test_de_una_foto_se_abren_jpeg_png_y_webp_y_nada_mas(estimacion, foto, dibujada):
    datos = pdf.de_la_estimacion(estimacion((foto, "image/jpeg"), (png(640, 480), "image/png")))

    assert _dibujadas(datos) == sorted({(640, 480), dibujada} - {None})
    assert sum(hoja.count(SIN_FOTO) for hoja in paginas(datos)) == (dibujada is None)


def test_un_plano_que_no_es_png_sale_como_ilegible(estimacion):
    borrador = estimacion(plano=_de(800, 600, "JPEG", "L"))

    assert sum(hoja.count(SIN_PLANO) for hoja in paginas(pdf.de_la_estimacion(borrador))) == 1
    _con_otro_plano(_de(800, 600))
    assert _dibujadas(pdf.de_la_estimacion(borrador)) == [(800, 600)]


def test_una_foto_con_un_exif_que_no_se_entiende_sale_como_ilegible(estimacion):
    con_exif_danado = _de(100, 50, modo="RGB", exif=b"Exif\0\0XXXX")
    borrador = estimacion((con_exif_danado, "image/png"), (png(800, 600), "image/png"))

    datos = pdf.de_la_estimacion(borrador)

    assert sum(hoja.count(SIN_FOTO) for hoja in paginas(datos)) == 1
    assert _dibujadas(datos) == [(800, 600)]
    with pytest.raises(pdf.PdfRechazado, match=r"Una foto de URB-9\.1 no se puede leer"):
        pdf.de_la_estimacion(borrador, definitivo=True)


def test_el_definitivo_no_sale_con_una_firma_de_mas_de_25_megapixeles(estimacion, del_valle):
    borrador = estimacion(plano=plano_png())
    ana = Firmante.objects.create(
        contrato=del_valle,
        papel=Papel.REALIZO,
        nombre="Ana Torres Ruiz",
        cargo="Representante legal",
        firma=archivos.guardar("firmas/", MAYOR, "image/png"),
    )

    with pytest.raises(pdf.PdfRechazado, match="La firma de Ana Torres Ruiz no se puede leer"):
        pdf.de_la_estimacion(borrador, definitivo=True)

    # Control: con una firma normal sí sale, y la lleva.
    ana.firma = archivos.guardar("firmas/", png(123, 45), "image/png")
    ana.save()
    assert (123, 45) in _dibujadas(pdf.de_la_estimacion(borrador, definitivo=True))
