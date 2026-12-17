"""Subida directa del navegador al bucket (R2) con URL firmada, y su confirmación al guardar.

Con el doble en memoria (`archivos_en_memoria`, en el conftest raíz): `subir` hace lo que haría
el navegador con la URL firmada.
"""

import logging

import pytest
from botocore.exceptions import ConnectTimeoutError, ReadTimeoutError
from botocore.stub import Stubber
from django.core import signing

import archivos
from archivos.memoria import EnMemoria

MEGA = 1024 * 1024
FOTO = b"\xff\xd8\xff una foto de la remision"


def test_una_foto_subida_se_confirma_con_su_ficha(archivos_en_memoria):
    subida = archivos.subida("fotos/remisiones/", "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)

    clave = archivos.confirmar(subida.ficha, "fotos/remisiones/")

    assert clave.startswith("fotos/remisiones/")
    assert clave.endswith(".jpg")
    assert archivos.url(clave).startswith(f"https://bucket.prueba/{clave}?")


def test_cada_subida_tiene_su_propia_clave(archivos_en_memoria):
    una = archivos.subida("fotos/remisiones/", "image/jpeg", MEGA)
    otra = archivos.subida("fotos/remisiones/", "image/jpeg", MEGA)

    assert una.url != otra.url


def test_no_se_confirma_lo_que_no_llego_al_bucket(archivos_en_memoria):
    subida = archivos.subida("fotos/remisiones/", "image/jpeg", MEGA)

    with pytest.raises(archivos.ArchivoRechazado, match="no terminó de subirse"):
        archivos.confirmar(subida.ficha, "fotos/remisiones/")


@pytest.mark.parametrize(
    "alterada",
    [
        lambda clave: "",
        lambda clave: "a:b:c",
        lambda clave: clave,
        lambda clave: signing.dumps(clave, salt="otra"),
    ],
    ids=["vacia", "sin-firma", "la-clave-sola", "de-otra-sal"],
)
def test_no_se_confirma_una_ficha_alterada(archivos_en_memoria, alterada):
    """La foto sí llegó al bucket y con su ficha se confirma: lo que se rechaza es la ficha."""
    subida = archivos.subida("fotos/remisiones/", "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)

    with pytest.raises(archivos.ArchivoRechazado, match="La foto no es válida"):
        archivos.confirmar(alterada(subida.clave), "fotos/remisiones/")
    assert archivos.confirmar(subida.ficha, "fotos/remisiones/") == subida.clave


def test_no_se_confirma_con_otro_prefijo(archivos_en_memoria):
    subida = archivos.subida("fotos/avance/", "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)

    with pytest.raises(archivos.ArchivoRechazado):
        archivos.confirmar(subida.ficha, "fotos/remisiones/")


@pytest.mark.parametrize(
    ("tipo", "tamano", "mensaje"),
    [
        ("application/pdf", MEGA, "Solo se suben fotos"),
        ("image/jpeg", 0, "La foto debe pesar menos de 10 MB"),
        ("image/jpeg", 10 * MEGA + 1, "La foto debe pesar menos de 10 MB"),
    ],
    ids=["pdf", "vacia", "10-mb-y-un-byte"],
)
def test_solo_sube_imagenes_de_hasta_10_mb(archivos_en_memoria, tipo, tamano, mensaje):
    assert archivos.subida("fotos/remisiones/", "image/jpeg", 10 * MEGA).clave.endswith(".jpg")
    with pytest.raises(archivos.ArchivoRechazado, match=mensaje):
        archivos.subida("fotos/remisiones/", tipo, tamano)


def test_sin_bucket_configurado_no_hay_subida(settings):
    settings.R2_ENDPOINT_URL = ""

    with pytest.raises(archivos.ArchivoRechazado, match="R2"):
        archivos.subida("fotos/remisiones/", "image/jpeg", MEGA)


@pytest.mark.parametrize("operacion", ["subir", "confirmar", "bajar"])
def test_si_el_bucket_no_responde_se_pide_intentar_de_nuevo(archivos_en_memoria, operacion):
    subida = archivos.subida("fotos/remisiones/", "image/jpeg", len(FOTO))
    clave = archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    archivos_en_memoria.caido = True

    # Es un rechazo más: quien ya atrapa `ArchivoRechazado` muestra el mensaje y no un error 500.
    with pytest.raises(archivos.ArchivoRechazado, match="intenta de nuevo") as rechazo:
        if operacion == "subir":
            archivos.subida("fotos/remisiones/", "image/jpeg", len(FOTO))
        elif operacion == "confirmar":
            archivos.confirmar(subida.ficha, "fotos/remisiones/")
        else:
            archivos.url(clave)
    assert isinstance(rechazo.value, archivos.AlmacenamientoNoDisponible)


# Otros formatos: cada quien pide la subida con el suyo (#201).

PLANO = b"%PDF-1.7 un plano de conjunto"


def test_un_plano_en_pdf_se_sube_y_se_confirma_con_su_formato(archivos_en_memoria):
    subida = archivos.subida("planos/", "application/pdf", len(PLANO), formato=archivos.PLANOS)
    archivos_en_memoria.subir(subida.url, PLANO, subida.cabeceras)

    clave = archivos.confirmar(subida.ficha, "planos/", formato=archivos.PLANOS)

    assert clave.endswith(".pdf")


@pytest.mark.parametrize(
    ("tipo", "tamano", "mensaje"),
    [
        ("image/jpeg", MEGA, "PDF o PNG"),
        ("application/pdf", 31 * MEGA, "El plano debe pesar menos de 30 MB"),
    ],
)
def test_un_plano_solo_en_pdf_o_png_de_hasta_30_mb(archivos_en_memoria, tipo, tamano, mensaje):
    with pytest.raises(archivos.ArchivoRechazado, match=mensaje):
        archivos.subida("planos/", tipo, tamano, formato=archivos.PLANOS)


def test_un_pdf_no_se_sube_como_foto_aunque_si_como_plano(archivos_en_memoria):
    with pytest.raises(archivos.ArchivoRechazado, match="Solo se suben fotos"):
        archivos.subida("fotos/remisiones/", "application/pdf", MEGA)


def test_una_firma_se_sube_como_png_o_jpeg(archivos_en_memoria):
    assert archivos.subida("firmas/", "image/png", MEGA, formato=archivos.FIRMAS).clave.endswith(
        ".png"
    )
    assert archivos.subida("firmas/", "image/jpeg", MEGA, formato=archivos.FIRMAS).clave.endswith(
        ".jpg"
    )
    with pytest.raises(archivos.ArchivoRechazado, match="La firma se sube como imagen"):
        archivos.subida("firmas/", "application/pdf", MEGA, formato=archivos.FIRMAS)


def test_el_mensaje_de_confirmar_habla_del_archivo_de_su_formato(archivos_en_memoria):
    subida = archivos.subida("planos/", "image/png", MEGA, formato=archivos.PLANOS)

    with pytest.raises(archivos.ArchivoRechazado, match="El plano no terminó de subirse"):
        archivos.confirmar(subida.ficha, "planos/", formato=archivos.PLANOS)


# Bytes desde el servidor: el PDF de la estimación al cliente lee fotos, planos y firmas, y la
# emitida se guarda (#205, #206); el XML de una factura se guarda al subirla (#449).

PDF = b"%PDF-1.7 una estimacion emitida"


def test_lo_que_el_servidor_guarda_se_lee_y_se_ve(archivos_en_memoria):
    clave = archivos.guardar("estimaciones/contrato-1/", PDF, "application/pdf")

    assert clave.startswith("estimaciones/contrato-1/")
    assert clave.endswith(".pdf")
    assert archivos.leer(clave) == PDF
    assert archivos.tamano(clave) == len(PDF)
    assert archivos.url(clave).startswith(f"https://bucket.prueba/{clave}?")


def test_el_servidor_guarda_el_xml_de_una_factura(archivos_en_memoria):
    xml = b'<?xml version="1.0"?><cfdi:Comprobante Version="4.0"/>'

    clave = archivos.guardar("facturas/", xml, "application/xml")

    assert clave.startswith("facturas/")
    assert clave.endswith(".xml")
    assert archivos.leer(clave) == xml


def test_cada_guardado_tiene_su_propia_clave(archivos_en_memoria):
    una = archivos.guardar("estimaciones/", PDF, "application/pdf")
    otra = archivos.guardar("estimaciones/", PDF, "application/pdf")

    assert una != otra


def test_un_archivo_que_no_esta_en_el_bucket_no_se_lee(archivos_en_memoria):
    with pytest.raises(archivos.ArchivoRechazado, match="ya no está en el almacenamiento") as r:
        archivos.leer("fotos/avance/no-existe.jpg")
    assert isinstance(r.value, archivos.ArchivoInexistente)
    with pytest.raises(archivos.ArchivoInexistente):
        archivos.tamano("fotos/avance/no-existe.jpg")


@pytest.mark.parametrize("operacion", ["leer", "guardar", "tamano"])
def test_si_el_bucket_no_responde_al_servidor_se_pide_intentar_de_nuevo(
    archivos_en_memoria, operacion
):
    clave = archivos.guardar("estimaciones/", PDF, "application/pdf")
    archivos_en_memoria.caido = True

    with pytest.raises(archivos.AlmacenamientoNoDisponible, match="intenta de nuevo"):
        if operacion == "leer":
            archivos.leer(clave)
        elif operacion == "guardar":
            archivos.guardar("estimaciones/", PDF, "application/pdf")
        else:
            archivos.tamano(clave)


# El cliente del almacenamiento corta su propia espera (#795): gunicorn, con hilos, no la corta.

BUCKET_QUE_NO_RESPONDE = ("http://127.0.0.1:9", "k", "s", "b")
PREFIJO_DE_OBRA = "fotos/avance/obra-12/"
AVISO = "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."


def test_el_cliente_espera_5_s_para_conectar_y_10_por_respuesta_con_dos_intentos():
    from archivos.s3 import S3

    config = S3(*BUCKET_QUE_NO_RESPONDE).cliente.meta.config

    assert config.connect_timeout == 5
    assert config.read_timeout == 10
    assert config.retries["total_max_attempts"] == 2


def test_cada_cliente_tiene_su_propia_sesion_de_boto3(monkeypatch):
    """Una sesión de boto3 no se puede usar desde varios hilos a la vez, y el web atiende con hilos
    (`gunicorn.conf.py`)."""
    import boto3

    from archivos.s3 import S3

    sesiones = []

    class Sesion(boto3.session.Session):
        def client(self, *args, **kwargs):
            sesiones.append(self)
            return super().client(*args, **kwargs)

    monkeypatch.setattr(boto3.session, "Session", Sesion)
    monkeypatch.setattr(boto3, "DEFAULT_SESSION", None)

    S3(*BUCKET_QUE_NO_RESPONDE)
    S3(*BUCKET_QUE_NO_RESPONDE)

    assert len(set(sesiones)) == 2
    assert boto3.DEFAULT_SESSION is None


def test_el_cliente_sigue_firmando_con_estilo_de_ruta():
    from archivos.s3 import S3

    url = S3(*BUCKET_QUE_NO_RESPONDE).url_de_subida("fotos/a.jpg", "image/jpeg", 10, 60)

    assert url.startswith("http://127.0.0.1:9/b/fotos/a.jpg")
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url


class _QueSeAgota(EnMemoria):
    """Como R2 cuando no contesta a tiempo: botocore lanza su error de tiempo agotado."""

    def existe(self, clave: str) -> bool:
        raise ReadTimeoutError(endpoint_url="http://127.0.0.1:9/b/" + clave)

    def guardar(self, clave: str, datos: bytes, tipo: str) -> None:
        raise ConnectTimeoutError(endpoint_url="http://127.0.0.1:9/b/" + clave)


@pytest.fixture
def bucket_que_se_agota():
    doble = _QueSeAgota()
    anterior = archivos.usar(doble)
    yield doble
    archivos.usar(anterior)


def test_si_el_bucket_tarda_en_contestar_confirmar_pide_intentar_de_nuevo(bucket_que_se_agota):
    subida = archivos.subida(PREFIJO_DE_OBRA, "image/jpeg", len(FOTO))

    with pytest.raises(archivos.AlmacenamientoNoDisponible) as rechazo:
        archivos.confirmar(subida.ficha, PREFIJO_DE_OBRA)
    assert str(rechazo.value) == AVISO
    assert isinstance(rechazo.value.__cause__, ReadTimeoutError)


def test_si_el_bucket_tarda_en_conectar_guardar_pide_intentar_de_nuevo(bucket_que_se_agota):
    with pytest.raises(archivos.AlmacenamientoNoDisponible) as rechazo:
        archivos.guardar("estimaciones/", PDF, "application/pdf")
    assert str(rechazo.value) == AVISO
    assert isinstance(rechazo.value.__cause__, ConnectTimeoutError)


def test_un_head_que_responde_404_sigue_siendo_una_foto_que_no_termino_de_subirse():
    from archivos.s3 import S3

    s3 = S3(*BUCKET_QUE_NO_RESPONDE)
    anterior = archivos.usar(s3)
    try:
        subida = archivos.subida(PREFIJO_DE_OBRA, "image/jpeg", len(FOTO))
        with Stubber(s3.cliente) as stub:
            stub.add_client_error(
                "head_object",
                service_error_code="404",
                http_status_code=404,
                expected_params={"Bucket": "b", "Key": subida.clave},
            )
            with pytest.raises(archivos.ArchivoRechazado) as rechazo:
                archivos.confirmar(subida.ficha, PREFIJO_DE_OBRA)
            stub.assert_no_pending_responses()
    finally:
        archivos.usar(anterior)
    assert str(rechazo.value) == "La foto no terminó de subirse: vuelve a intentarlo."
    assert not isinstance(rechazo.value, archivos.AlmacenamientoNoDisponible)


# Borrar un objeto (#112): suave; quien borra nunca se frena por el bucket.

FACTURA = b"<factura/>"
EGRESO = b"<egreso/>"


def _avisos(caplog):
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_borrar_quita_ese_objeto_y_deja_los_demas(archivos_en_memoria):
    a = archivos.guardar("facturas/", FACTURA, "application/xml")
    b = archivos.guardar("facturas/", EGRESO, "application/xml")

    archivos.borrar(a)

    with pytest.raises(archivos.ArchivoInexistente):
        archivos.leer(a)
    assert archivos.leer(b) == EGRESO


def test_borrar_no_quita_las_claves_que_empiezan_igual(archivos_en_memoria):
    archivos_en_memoria.objetos.update(
        {
            "facturas/2026/12/abc.xml": b"<abc/>",
            "facturas/2026/12/abcd.xml": b"<abcd/>",
            "facturas/2026/12/abc.xml.bak": b"<bak/>",
        }
    )

    archivos.borrar("facturas/2026/12/abc.xml")

    assert archivos_en_memoria.objetos == {
        "facturas/2026/12/abcd.xml": b"<abcd/>",
        "facturas/2026/12/abc.xml.bak": b"<bak/>",
    }


def test_borrar_quita_tambien_una_foto_subida(archivos_en_memoria):
    xml = archivos.guardar("facturas/", FACTURA, "application/xml")
    subida = archivos.subida("fotos/remisiones/", "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    foto = archivos.confirmar(subida.ficha, "fotos/remisiones/")

    archivos.borrar(foto)

    with pytest.raises(archivos.ArchivoInexistente):
        archivos.leer(foto)
    assert archivos.leer(xml) == FACTURA


def test_borrar_lo_que_no_existe_no_truena_ni_avisa(archivos_en_memoria, caplog):
    caplog.set_level(logging.DEBUG)

    archivos.borrar("facturas/2026/12/nunca-existio.xml")

    assert _avisos(caplog) == []


def test_borrar_dos_veces_da_lo_mismo_que_una(archivos_en_memoria, caplog):
    caplog.set_level(logging.DEBUG)
    a = archivos.guardar("facturas/", FACTURA, "application/xml")
    b = archivos.guardar("facturas/", EGRESO, "application/xml")
    archivos.borrar(a)

    archivos.borrar(a)

    assert _avisos(caplog) == []
    assert archivos_en_memoria.objetos == {b: EGRESO}


def test_si_el_bucket_no_responde_borrar_avisa_y_no_truena(archivos_en_memoria, caplog):
    clave = archivos.guardar("facturas/", FACTURA, "application/xml")
    archivos_en_memoria.caido = True

    archivos.borrar(clave)

    [aviso] = _avisos(caplog)
    assert aviso.levelno == logging.WARNING
    assert aviso.getMessage() == f"No se pudo borrar del bucket: {clave}"

    # Al volver el bucket, el objeto sigue ahí; borrarlo ahora sí lo quita, sin aviso.
    archivos_en_memoria.caido = False
    assert archivos.leer(clave) == FACTURA
    caplog.clear()
    archivos.borrar(clave)
    assert _avisos(caplog) == []
    assert clave not in archivos_en_memoria.objetos


def test_la_falla_del_bucket_solo_se_traga_al_borrar(archivos_en_memoria):
    clave = archivos.guardar("facturas/", FACTURA, "application/xml")
    archivos_en_memoria.caido = True

    archivos.borrar(clave)

    with pytest.raises(archivos.AlmacenamientoNoDisponible) as rechazo:
        archivos.leer(clave)
    assert str(rechazo.value) == AVISO


def test_sin_bucket_configurado_borrar_avisa_y_no_truena(settings, caplog):
    settings.R2_ENDPOINT_URL = ""
    with pytest.raises(archivos.ArchivoRechazado, match="No hay dónde guardar fotos: faltan"):
        archivos.leer("facturas/2026/12/abc.xml")
    caplog.clear()

    archivos.borrar("facturas/2026/12/abc.xml")

    [aviso] = _avisos(caplog)
    assert aviso.levelno == logging.WARNING
    assert aviso.getMessage() == "No se pudo borrar del bucket: facturas/2026/12/abc.xml"


def test_el_cliente_borra_solo_la_clave_que_se_le_da():
    from archivos.s3 import S3

    s3 = S3(*BUCKET_QUE_NO_RESPONDE)
    anterior = archivos.usar(s3)
    try:
        with Stubber(s3.cliente) as stub:
            stub.add_response(
                "delete_object", {}, expected_params={"Bucket": "b", "Key": "facturas/a.xml"}
            )
            archivos.borrar("facturas/a.xml")
            stub.assert_no_pending_responses()
    finally:
        archivos.usar(anterior)


def test_si_el_cliente_falla_al_borrar_avisa_y_no_truena(caplog):
    from archivos.s3 import S3

    s3 = S3(*BUCKET_QUE_NO_RESPONDE)
    anterior = archivos.usar(s3)
    try:
        with Stubber(s3.cliente) as stub:
            stub.add_client_error(
                "delete_object", service_error_code="InternalError", http_status_code=500
            )
            archivos.borrar("facturas/a.xml")
            stub.assert_no_pending_responses()
    finally:
        archivos.usar(anterior)
    [aviso] = _avisos(caplog)
    assert aviso.levelno == logging.WARNING
    assert aviso.getMessage() == "No se pudo borrar del bucket: facturas/a.xml"
