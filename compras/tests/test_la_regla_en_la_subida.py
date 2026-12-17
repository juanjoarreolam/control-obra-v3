"""La regla del ADR 0033 en la subida (`compras.facturas.subir`): a la app solo entra un
comprobante (factura, egreso o complemento de pago) si su emisor es un proveedor validado al que
la empresa que lo recibe le emitió algún pedido. Lo que no la cumple no se guarda: por el script,
«por reintentar»; a mano, «rechazada»; las dos con el mismo motivo, sin ningún RFC.

Se prueba por HTTP: la entrada del script con su token y la pantalla «Subir facturas».
"""

import re
from html import unescape

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from compras import empresas, proveedores, token_del_script
from compras.models import (
    Comprobante,
    EstadoDePedido,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.cfdis import EMISOR, RECEPTOR, egreso_por, en_zip, factura_por, xml
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elementos

pytestmark = pytest.mark.django_db

ALFA = "CAL150311QX2"  # Constructora Alfa
BETA = "IBE180922LM7"  # Inmobiliaria Beta
CEMENTOS = "CVA101215AB3"  # Cementos del Valle
ACEROS = "ANO0907223T8"  # Aceros del Norte
PAPELERIA = "PCE880726UE5"  # Papelería Centro
GASOLINERA = "GSU050505HT9"  # Gasolinera Sur: no es proveedor de nadie

REGLA = "Su emisor no es un proveedor validado al que esa empresa le emitió algún pedido."
SUBIR = "compras:subir_facturas"
ENTRADA = "compras:entrada_del_script"


def _uuid(n: int) -> str:
    """Un UUID distinto para cada comprobante de un caso, como se guarda."""
    return f"1A2B3C4D-5E6F-4A7B-8C9D-{n:012d}"


def _cfdi(n: int, emisor: str, receptor: str, tipo: str = "ingreso") -> bytes:
    """El XML `tipo` (ingreso, egreso o pago) de `emisor` a `receptor`, con el UUID `_uuid(n)`."""
    return xml(tipo, uuid=_uuid(n).lower(), emisor=emisor, receptor=receptor)


def _de(contenido: bytes, emisor: str, receptor: str) -> bytes:
    """`contenido` (de `factura_por` o `egreso_por`, de EMISOR a RECEPTOR) de `emisor` a
    `receptor`."""
    for antes, despues in ((EMISOR, emisor), (RECEPTOR, receptor)):
        assert f'Rfc="{antes}"'.encode() in contenido
        contenido = contenido.replace(f'Rfc="{antes}"'.encode(), f'Rfc="{despues}"'.encode())
    return contenido


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def alfa(admin):
    return empresas.dar_de_alta(admin, "Constructora Alfa", clave="ALFA", rfc=ALFA)


@pytest.fixture
def beta(admin):
    return empresas.dar_de_alta(admin, "Inmobiliaria Beta", clave="BETA", rfc=BETA)


@pytest.fixture
def torre():
    return crear_obra("Torre Norte")


@pytest.fixture
def pino():
    return crear_obra("Casa Pino")


def _proveedor(admin, nombre: str, rfc: str = "", *, validado: bool = True):
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    if validado:
        proveedores.validar(admin, proveedor)
    return proveedor


@pytest.fixture
def cementos(admin):
    """Validado, sin pedidos: cada prueba le arma los suyos."""
    return _proveedor(admin, "Cementos del Valle", CEMENTOS)


@pytest.fixture
def aceros(admin):
    """Con RFC, sin validar."""
    return _proveedor(admin, "Aceros del Norte", ACEROS, validado=False)


# Cómo queda cada estado del pedido: con fecha de emisión, o sin ella si nunca se emitió.
_EMITIDO_EN = {
    EstadoDePedido.POR_AUTORIZAR: False,
    EstadoDePedido.RECHAZADO: False,
    "cancelado_por_autorizar": False,
    EstadoDePedido.EMITIDO: True,
    EstadoDePedido.CERRADO: True,
    "cancelado_emitido": True,
}


def _pedido(admin, obra, empresa, proveedor, como=EstadoDePedido.EMITIDO) -> Pedido:
    """Un pedido de `empresa` a `proveedor` en `obra`, en el estado `como` (o cancelado
    antes o después de emitirse: «cancelado_por_autorizar», «cancelado_emitido»), con la fecha de
    emisión que deja `compras.pedidos`: solo si se emitió."""
    estado = EstadoDePedido.CANCELADO if como.startswith("cancelado_") else como
    return Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        estado=estado,
        emitido_en=timezone.now() if _EMITIDO_EN[como] else None,
        creado_por=admin,
    )


@pytest.fixture
def con_pedido(admin, torre, alfa, cementos):
    """Cementos del Valle, validado, con un pedido emitido de Alfa en Torre Norte."""
    return _pedido(admin, torre, alfa, cementos)


@pytest.fixture
def script(admin):
    """Lo que manda el script: sin sesión, con el token en la cabecera."""
    token = token_del_script.generar(admin)
    cliente = Client(enforce_csrf_checks=True)

    def subir(*archivos: tuple[str, bytes]):
        datos = {"xml": [_xml(nombre, contenido) for nombre, contenido in archivos]}
        return cliente.post(reverse(ENTRADA), datos, headers={"Authorization": f"Bearer {token}"})

    return subir


@pytest.fixture
def a_mano(client, admin):
    """Lo que sube el administrador en «Subir facturas»: el texto de cada renglón."""
    client.force_login(admin)

    def subir(*archivos: tuple[str, bytes]) -> list[str]:
        datos = {"xml": [_xml(nombre, contenido) for nombre, contenido in archivos]}
        respuesta = client.post(reverse(SUBIR), datos)
        assert respuesta.status_code == 200
        return [_texto(r) for r in elementos(respuesta.text, "[data-resultado]")]

    return subir


def _xml(nombre: str, contenido: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile(nombre, contenido, content_type="text/xml")


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _que_paso(respuesta) -> list[tuple[str, str]]:
    assert respuesta.status_code == 200
    return [(r["que_paso"], r["motivo"]) for r in respuesta.json()["resultados"]]


def _resultados(respuesta) -> list[str]:
    return [que for que, _ in _que_paso(respuesta)]


# Lo que sube el script.


def test_la_factura_de_un_proveedor_validado_con_pedido_de_esa_empresa_entra(
    script, con_pedido, alfa, archivos_en_memoria
):
    assert _que_paso(script(("F1.xml", _cfdi(1, CEMENTOS, ALFA)))) == [("nueva", "")]

    (guardada,) = Comprobante.objects.all()
    assert (guardada.uuid, guardada.empresa) == (_uuid(1), alfa)
    assert list(archivos_en_memoria.objetos.values()) == [_cfdi(1, CEMENTOS, ALFA)]


def test_a_una_empresa_que_no_le_emitio_ningun_pedido_queda_por_reintentar_sin_guardar_nada(
    script, con_pedido, beta, archivos_en_memoria
):
    assert _que_paso(script(("F1.xml", _cfdi(1, CEMENTOS, BETA)))) == [("por_reintentar", REGLA)]

    assert not Comprobante.objects.filter(empresa=beta).exists()
    assert _cfdi(1, CEMENTOS, BETA) not in archivos_en_memoria.objetos.values()
    # Control: la suya a Alfa, en otro envío, entra.
    assert _resultados(script(("F2.xml", _cfdi(2, CEMENTOS, ALFA)))) == ["nueva"]


def test_la_de_un_proveedor_con_pedido_pero_sin_validar_queda_por_reintentar(
    admin, script, torre, alfa, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)

    assert _que_paso(script(("F1.xml", _cfdi(1, ACEROS, ALFA)))) == [("por_reintentar", REGLA)]
    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos


def test_la_de_un_proveedor_validado_sin_ningun_pedido_queda_por_reintentar(
    admin, script, alfa, archivos_en_memoria
):
    _proveedor(admin, "Papelería Centro", PAPELERIA)

    assert _que_paso(script(("F1.xml", _cfdi(1, PAPELERIA, ALFA)))) == [("por_reintentar", REGLA)]
    assert not Comprobante.objects.exists()


def test_la_de_un_emisor_que_no_es_proveedor_de_nadie_queda_por_reintentar(
    script, con_pedido, archivos_en_memoria
):
    assert _que_paso(script(("G1.xml", _cfdi(1, GASOLINERA, ALFA)))) == [("por_reintentar", REGLA)]
    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos


def test_la_que_no_cumple_no_tira_a_las_demas_del_envio(
    admin, script, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)

    respuesta = script(
        ("F1.xml", _cfdi(1, CEMENTOS, ALFA)),
        ("F2.xml", _cfdi(2, ACEROS, ALFA)),
        ("F3.xml", _cfdi(3, CEMENTOS, ALFA)),
    )

    assert _resultados(respuesta) == ["nueva", "por_reintentar", "nueva"]
    assert sorted(Comprobante.objects.values_list("uuid", flat=True)) == [_uuid(1), _uuid(3)]
    assert sorted(archivos_en_memoria.objetos.values()) == sorted(
        [_cfdi(1, CEMENTOS, ALFA), _cfdi(3, CEMENTOS, ALFA)]
    )


def test_los_rfc_se_comparan_en_mayusculas_y_sin_espacios(script, con_pedido, archivos_en_memoria):
    escritos = xml(
        "ingreso", uuid=_uuid(1).lower(), emisor="cva 101215ab3", receptor="cal150311qx2"
    )

    assert _resultados(script(("F1.xml", escritos))) == ["nueva"]
    assert Comprobante.objects.get().rfc_emisor == CEMENTOS


# Cuenta como pedido el que se emitió, aunque después se cerrara o se cancelara.


@pytest.mark.parametrize(
    "como, que_paso",
    [
        (EstadoDePedido.POR_AUTORIZAR, "por_reintentar"),
        (EstadoDePedido.RECHAZADO, "por_reintentar"),
        ("cancelado_por_autorizar", "por_reintentar"),
        (EstadoDePedido.EMITIDO, "nueva"),
        (EstadoDePedido.CERRADO, "nueva"),
        ("cancelado_emitido", "nueva"),
    ],
)
def test_cuenta_el_pedido_que_se_emitio_y_no_el_que_nunca_se_emitio(
    admin, script, torre, alfa, cementos, archivos_en_memoria, como, que_paso
):
    _pedido(admin, torre, alfa, cementos, como)

    assert _resultados(script(("F1.xml", _cfdi(1, CEMENTOS, ALFA)))) == [que_paso]
    assert Comprobante.objects.count() == (que_paso == "nueva")


def test_entre_un_pedido_rechazado_y_uno_cancelado_tras_emitirse_cuenta_el_segundo(
    admin, script, torre, alfa, cementos, archivos_en_memoria
):
    _pedido(admin, torre, alfa, cementos, EstadoDePedido.RECHAZADO)
    _pedido(admin, torre, alfa, cementos, "cancelado_emitido")

    assert _resultados(script(("F1.xml", _cfdi(1, CEMENTOS, ALFA)))) == ["nueva"]


def test_el_pedido_de_una_empresa_no_le_abre_la_puerta_a_la_otra(
    admin, script, torre, alfa, beta, cementos, archivos_en_memoria
):
    _pedido(admin, torre, alfa, cementos)
    _pedido(admin, torre, beta, cementos, EstadoDePedido.POR_AUTORIZAR)

    respuesta = script(("A.xml", _cfdi(1, CEMENTOS, ALFA)), ("B.xml", _cfdi(2, CEMENTOS, BETA)))

    assert _resultados(respuesta) == ["nueva", "por_reintentar"]
    assert list(Comprobante.objects.values_list("empresa__rfc", flat=True)) == [ALFA]


def test_la_regla_mira_empresa_y_proveedor_no_obra(
    admin, script, torre, pino, alfa, cementos, archivos_en_memoria
):
    _pedido(admin, pino, alfa, cementos)  # en Torre Norte no tiene ninguno

    assert _resultados(script(("F1.xml", _cfdi(1, CEMENTOS, ALFA)))) == ["nueva"]


# Lo que sube el administrador a mano.


def test_a_mano_la_que_no_cumple_sale_rechazada_con_el_mismo_motivo_y_no_se_guarda(
    admin, a_mano, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)  # con pedido, pero sin validar
    antes = Cambio.objects.count()

    f1, f2 = a_mano(("F1.xml", _cfdi(1, CEMENTOS, ALFA)), ("F2.xml", _cfdi(2, ACEROS, ALFA)))

    assert f1.startswith("F1.xml Nueva ")
    assert f2 == f"F2.xml Rechazada {REGLA}"
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [_uuid(1)]
    assert list(archivos_en_memoria.objetos.values()) == [_cfdi(1, CEMENTOS, ALFA)]
    (renglon,) = Cambio.objects.order_by("pk")[antes:]
    assert renglon.descripcion == (
        "Subió 2 archivos de facturas: 1 nueva, 0 repetidas y 1 rechazada."
    )


def test_a_mano_dentro_de_un_zip_tambien(
    admin, a_mano, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    lote = en_zip(("F1.xml", _cfdi(1, CEMENTOS, ALFA)), ("F2.xml", _cfdi(2, ACEROS, ALFA)))

    f1, f2 = a_mano(("lote.zip", lote))

    assert f1.startswith("lote.zip/F1.xml Nueva ")
    assert f2 == f"lote.zip/F2.xml Rechazada {REGLA}"
    assert Comprobante.objects.count() == 1


def test_a_mano_ya_validado_entra(admin, a_mano, torre, alfa, aceros, archivos_en_memoria):
    _pedido(admin, torre, alfa, aceros)
    assert a_mano(("F2.xml", _cfdi(2, ACEROS, ALFA))) == [f"F2.xml Rechazada {REGLA}"]

    proveedores.validar(admin, aceros)

    (f2,) = a_mano(("F2.xml", _cfdi(2, ACEROS, ALFA)))
    assert f2.startswith("F2.xml Nueva ")
    assert Comprobante.objects.get().uuid == _uuid(2)


def test_quien_no_es_administrador_sigue_sin_abrir_la_pantalla_de_subir(
    client, admin, torre, con_pedido, archivos_en_memoria
):
    compras = crear_usuario("compras")
    asignar(compras, "compras", torre)
    client.force_login(compras)
    assert client.get(reverse(SUBIR)).status_code == 403
    assert (
        client.post(reverse(SUBIR), {"xml": [_xml("F1.xml", _cfdi(1, CEMENTOS, ALFA))]}).status_code
        == 403
    )
    assert not Comprobante.objects.exists()
    # El administrador sí (control).
    client.force_login(admin)
    assert client.get(reverse(SUBIR)).status_code == 200


# Facturas, egresos y complementos de pago, y contratistas.


def test_vale_igual_para_ingresos_egresos_y_complementos_de_pago(
    admin, script, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    tipos = ("ingreso", "egreso", "pago")

    de_aceros = script(*((f"A{n}.xml", _cfdi(n, ACEROS, ALFA, t)) for n, t in enumerate(tipos)))
    de_cementos = script(
        *((f"C{n}.xml", _cfdi(10 + n, CEMENTOS, ALFA, t)) for n, t in enumerate(tipos))
    )

    assert _resultados(de_aceros) == ["por_reintentar"] * 3
    assert _resultados(de_cementos) == ["nueva"] * 3
    assert sorted(Comprobante.objects.values_list("tipo", flat=True)) == sorted(
        [TipoDeComprobante.FACTURA, TipoDeComprobante.EGRESO, TipoDeComprobante.COMPLEMENTO_DE_PAGO]
    )
    assert not Comprobante.objects.filter(rfc_emisor=ACEROS).exists()


@pytest.fixture
def ligada(admin, script, alfa, con_pedido, archivos_en_memoria):
    """Una factura de Cementos del Valle a Alfa, ligada a su pedido."""
    assert _resultados(
        script(("A7.xml", _de(factura_por(7, "1000.00", "160.00"), CEMENTOS, ALFA)))
    ) == ["nueva"]
    factura = Comprobante.objects.get()
    Comprobante.objects.filter(pk=factura.pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=con_pedido
    )
    factura.refresh_from_db()
    return factura


def _sigue_ligada(factura, pedido):
    factura.refresh_from_db()
    assert (factura.situacion, factura.pedido) == (SituacionDeLaFactura.LIGADA, pedido)


def test_la_sustituta_de_un_emisor_sin_validar_no_entra_ni_se_liga(
    admin, script, torre, alfa, con_pedido, aceros, ligada
):
    _pedido(admin, torre, alfa, aceros)
    sustituta = _de(
        factura_por(8, "1000.00", "160.00", relaciona=(("04", ligada.uuid),)), ACEROS, ALFA
    )

    assert _que_paso(script(("A8.xml", sustituta))) == [("por_reintentar", REGLA)]

    assert list(Comprobante.objects.all()) == [ligada]
    _sigue_ligada(ligada, con_pedido)


def test_el_egreso_de_un_emisor_sin_validar_que_relaciona_una_ligada_no_entra(
    admin, script, torre, alfa, con_pedido, aceros, ligada
):
    _pedido(admin, torre, alfa, aceros)
    relaciona = (("01", ligada.uuid),)
    de_aceros = _de(egreso_por(31, "100.00", "16.00", relaciona), ACEROS, ALFA)
    de_cementos = _de(egreso_por(32, "100.00", "16.00", relaciona), CEMENTOS, ALFA)

    assert _que_paso(script(("NC31.xml", de_aceros))) == [("por_reintentar", REGLA)]
    assert not Comprobante.objects.filter(tipo=TipoDeComprobante.EGRESO).exists()
    _sigue_ligada(ligada, con_pedido)
    # Control: el de Cementos del Valle, que relaciona su propia factura, entra.
    assert _resultados(script(("NC32.xml", de_cementos))) == ["nueva"]
    _sigue_ligada(ligada, con_pedido)


# Lo que hoy se rechaza por otra razón sigue igual y se revisa antes que la regla.


def test_a_un_receptor_que_no_es_empresa_de_la_app_le_toca_su_propio_motivo(
    script, a_mano, aceros, alfa, archivos_en_memoria
):
    ajena = _cfdi(1, ACEROS, "ZZZ010101AA1")
    sin_alta = "El receptor no es una empresa del grupo (RFC ZZZ010101AA1)."

    assert _que_paso(script(("Z1.xml", ajena))) == [("por_reintentar", sin_alta)]
    assert a_mano(("Z1.xml", ajena)) == [f"Z1.xml Rechazada {sin_alta}"]


def test_lo_que_el_lector_rechaza_sale_rechazado_con_su_motivo_aunque_el_emisor_no_cumpla(
    script, aceros, alfa, archivos_en_memoria
):
    cfdi_33 = (
        _cfdi(1, ACEROS, ALFA)
        .replace(
            b'xmlns:cfdi="http://www.sat.gob.mx/cfd/4"', b'xmlns:cfdi="http://www.sat.gob.mx/cfd/3"'
        )
        .replace(b'Version="4.0"', b'Version="3.3"')
    )
    traslado = _cfdi(2, ACEROS, ALFA).replace(b'TipoDeComprobante="I"', b'TipoDeComprobante="T"')

    ilegible, viejo, de_traslado = _que_paso(
        script(("roto.xml", _cfdi(3, ACEROS, ALFA)[:100]), ("V.xml", cfdi_33), ("T.xml", traslado))
    )

    assert ilegible[0] == viejo[0] == "rechazada"
    assert REGLA not in (ilegible[1], viejo[1])
    assert "3.3" in viejo[1]
    assert de_traslado == (
        "rechazada",
        "No es una factura, un egreso ni un complemento de pago: es de tipo T.",
    )
    assert not Comprobante.objects.exists()


def test_una_ya_guardada_sigue_repetida_sin_volver_a_consultar_el_sat(
    script, con_pedido, archivos_en_memoria, sat_en_memoria
):
    script(("F1.xml", _cfdi(1, CEMENTOS, ALFA)))
    consultas = len(sat_en_memoria.expresiones)

    assert _resultados(script(("copia.xml", _cfdi(1, CEMENTOS, ALFA)))) == ["repetida"]
    assert len(sat_en_memoria.expresiones) == consultas == 1


def test_una_ya_guardada_sigue_repetida_aunque_su_emisor_ya_no_cumpla_la_regla(
    script, a_mano, con_pedido, cementos, archivos_en_memoria
):
    """«Repetida» se decide antes que la regla."""
    script(("F1.xml", _cfdi(1, CEMENTOS, ALFA)))
    # Forzado en la base: quitarle la validación con el servicio sacaría la factura de la app.
    Proveedor.objects.filter(pk=cementos.pk).update(validado_en=None, validado_por=None)

    assert _que_paso(script(("copia.xml", _cfdi(1, CEMENTOS, ALFA)))) == [("repetida", "")]
    (copia,) = a_mano(("copia.xml", _cfdi(1, CEMENTOS, ALFA)))
    assert copia.startswith("copia.xml Repetida ")
    # Control: otra del mismo emisor, que la app no guarda, ya no cumple la regla.
    assert _que_paso(script(("F2.xml", _cfdi(2, CEMENTOS, ALFA)))) == [("por_reintentar", REGLA)]
    assert a_mano(("F2.xml", _cfdi(2, CEMENTOS, ALFA))) == [f"F2.xml Rechazada {REGLA}"]
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [_uuid(1)]


def test_la_regla_se_pregunta_antes_que_lo_que_no_cabe(
    admin, script, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    folio_largo = {'Folio="1532"': f'Folio="{"7" * 41}"'}
    de_aceros = xml(
        "ingreso", uuid=_uuid(1).lower(), emisor=ACEROS, receptor=ALFA, cambios=folio_largo
    )
    de_cementos = xml(
        "ingreso", uuid=_uuid(2).lower(), emisor=CEMENTOS, receptor=ALFA, cambios=folio_largo
    )

    assert _que_paso(script(("A.xml", de_aceros))) == [("por_reintentar", REGLA)]
    ((que_paso, motivo),) = _que_paso(script(("C.xml", de_cementos)))
    assert que_paso == "rechazada"
    assert motivo.startswith("No cabe en la app:")


# Lo que no cumple la regla no toca el bucket.


def test_con_el_bucket_caido_lo_que_no_cumple_contesta_200_por_reintentar(
    admin, script, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    archivos_en_memoria.caido = True

    assert _que_paso(script(("A.xml", _cfdi(1, ACEROS, ALFA)))) == [("por_reintentar", REGLA)]


def test_con_el_bucket_caido_y_algo_que_guardar_contesta_503_sin_guardar_nada(
    admin, script, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    archivos_en_memoria.caido = True

    respuesta = script(("A.xml", _cfdi(1, ACEROS, ALFA)), ("C.xml", _cfdi(2, CEMENTOS, ALFA)))

    assert respuesta.status_code == 503
    assert respuesta.json() == {
        "error": "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un "
        "momento. No se guardó ninguna factura de esta subida."
    }
    assert not Comprobante.objects.exists()


def test_a_mano_con_el_bucket_caido_cada_una_dice_su_motivo(
    admin, a_mano, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    archivos = (("A.xml", _cfdi(1, ACEROS, ALFA)), ("C.xml", _cfdi(2, CEMENTOS, ALFA)))
    archivos_en_memoria.caido = True

    assert a_mano(*archivos) == [
        f"A.xml Rechazada {REGLA}",
        "C.xml Rechazada No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en "
        "un momento.",
    ]
    assert not Comprobante.objects.exists()
    # Con el bucket sano, rechazada la de Aceros y nueva la de Cementos (control).
    archivos_en_memoria.caido = False
    de_aceros, de_cementos = a_mano(*archivos)
    assert de_aceros == f"A.xml Rechazada {REGLA}"
    assert de_cementos.startswith("C.xml Nueva ")


# La consulta de estatus en el SAT se hace solo de lo guardado.


def _consultados(sat_en_memoria) -> list[str]:
    return [e.split("&")[0].removeprefix("?id=") for e in sat_en_memoria.expresiones]


def test_solo_se_consulta_en_el_sat_lo_que_se_guardo(
    admin, script, torre, alfa, con_pedido, aceros, archivos_en_memoria, sat_en_memoria
):
    _pedido(admin, torre, alfa, aceros)

    script(("U1.xml", _cfdi(1, CEMENTOS, ALFA)), ("U2.xml", _cfdi(2, ACEROS, ALFA)))

    assert _consultados(sat_en_memoria) == [_uuid(1)]


def test_una_guardada_sin_consultar_se_consulta_al_volver_a_llegar(
    script, con_pedido, archivos_en_memoria, sat_en_memoria
):
    sat_en_memoria.sin_respuesta.add(_uuid(1))
    script(("U1.xml", _cfdi(1, CEMENTOS, ALFA)))
    assert Comprobante.objects.get().sin_consultar
    sat_en_memoria.sin_respuesta.clear()

    assert _resultados(script(("U1.xml", _cfdi(1, CEMENTOS, ALFA)))) == ["repetida"]
    assert _consultados(sat_en_memoria) == [_uuid(1), _uuid(1)]
    assert not Comprobante.objects.get().sin_consultar


# «Guardada sin mostrar» ya no existe.


def test_la_de_un_emisor_sin_proveedor_a_mano_sale_rechazada_y_ninguna_pantalla_dice_sin_mostrar(
    client, admin, a_mano, con_pedido, archivos_en_memoria
):
    (g1, c1) = a_mano(("G1.xml", _cfdi(1, GASOLINERA, ALFA)), ("C1.xml", _cfdi(2, CEMENTOS, ALFA)))

    assert g1 == f"G1.xml Rechazada {REGLA}"
    assert c1.startswith("C1.xml Nueva ")
    for pantalla in (reverse(SUBIR), f"{reverse('compras:facturas')}?pestana=por_ligar"):
        texto = _texto(client.get(pantalla).text)
        assert "sin mostrar" not in texto.lower()


def test_el_historial_cuenta_los_cuatro_resultados_del_script_y_tres_de_la_subida_a_mano(
    admin, script, a_mano, torre, alfa, con_pedido, aceros, archivos_en_memoria
):
    _pedido(admin, torre, alfa, aceros)
    a_mano(("R1.xml", _cfdi(9, CEMENTOS, ALFA)))
    antes = Cambio.objects.count()

    script(
        ("C1.xml", _cfdi(1, CEMENTOS, ALFA)),
        ("C2.xml", _cfdi(2, CEMENTOS, ALFA)),
        ("R1.xml", _cfdi(9, CEMENTOS, ALFA)),
        ("A1.xml", _cfdi(3, ACEROS, ALFA)),
    )
    a_mano(
        ("C3.xml", _cfdi(4, CEMENTOS, ALFA)),
        ("R1.xml", _cfdi(9, CEMENTOS, ALFA)),
        ("A1.xml", _cfdi(3, ACEROS, ALFA)),
    )

    assert [c.descripcion for c in Cambio.objects.order_by("pk")[antes:]] == [
        "El script de descarga subió 4 archivos de facturas: 2 nuevas, 1 repetida, 0 rechazadas "
        "y 1 por reintentar.",
        "Subió 3 archivos de facturas: 1 nueva, 1 repetida y 1 rechazada.",
    ]
