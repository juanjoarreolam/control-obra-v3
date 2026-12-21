"""El contrato entre la app y el script del SAT: `sat` no importa `compras` (corre en otra cuenta,
sin Django), así que cada lado escribe su parte. Aquí, donde se pueden importar los dos, se
comparan: un cambio de un solo lado deja al script enviando lo que la entrada ya no acepta."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from compras import empresas, facturas, proveedores, sacar_comprobantes, token_del_script
from compras.models import (
    Comprobante,
    ComprobanteSacado,
    EstadoDePedido,
    Pedido,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.cfdis import EMISOR, RECEPTOR, xml
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from sat import aviso, servicios, subida
from sat.configuracion import Configuracion, Empresa
from sat.descarga import Registro, Reporte
from sat.tests import dobles
from sat.tests.dobles import RelojSimulado
from tests.proveedores_validados import proveedor_validado


def test_el_script_envia_a_la_entrada_lo_que_ella_acepta():
    # 20 contestan pronto; con 50 el envío pasaba de un minuto (el 502 del 14 y 15 dic).
    assert subida.POR_ENVIO == facturas.COMPROBANTES_POR_SUBIDA == 20
    assert reverse("compras:entrada_del_script") == servicios.ENTRADA


def test_el_script_conoce_cada_resultado_que_la_entrada_contesta():
    # «Guardada sin mostrar» ya no existe (ADR 0033): lo que no cumple la regla no se guarda.
    assert list(facturas.QuePaso.values) == ["nueva", "repetida", "rechazada", "por_reintentar"]
    assert list(subida.QUE_PASO) == list(facturas.QuePaso.values)
    # Y lo anota con el mismo nombre que la subida a mano.
    assert [uno for uno, _ in subida.QUE_PASO.values()] == [
        que.label.lower() for que in facturas.QuePaso
    ]
    # Y no da por entregado el resultado con que la app dice que no guardó nada y vale la pena
    # reintentar: lo que no cumple la regla, que el script deja en resguardo.
    assert set(subida.SE_REINTENTAN) == {facturas.QuePaso.POR_REINTENTAR.value}
    # La app simulada de las pruebas del script lo contesta con el mismo motivo.
    assert dobles.NO_CUMPLE_LA_REGLA == facturas.NO_CUMPLE_LA_REGLA


@pytest.mark.django_db
def test_la_que_firmo_una_autoridad_que_la_app_no_conoce_el_script_la_reconoce_por_su_codigo(
    noches, sello_en_memoria
):
    """La entrada de verdad contesta el código que el script compara: no la deja en resguardo, la
    cuenta por subir y como falla. La redacción del motivo no cuenta: aquí es otra."""
    proveedores.validar(noches.admin, noches.cementos)
    noches.pedido(noches.alfa)
    noches.archivo("A1.xml", _de_cementos(ALFA, 1))
    noches.archivo("A2.xml", _de_cementos(ALFA, 2))  # control: entra
    sello_en_memoria.rechazar(
        "5F3C9A1E-7B2D-4C8E-9A41-000000000001",
        "Su certificado es de una autoridad nueva del SAT.",
        reintentar=True,
    )

    entrega = noches.noche()

    assert noches.envios == [[], ["A1.xml", "A2.xml"]]
    assert noches.entregadas() == {"A2.xml": "nueva"}
    assert (entrega.entregadas, entrega.por_subir) == ({"ALFA": 1}, {"ALFA": 1})
    assert entrega.fallas == [
        "la app dejó por reintentar 1 factura: la firmó una autoridad del SAT que esta versión de "
        "la app no conoce. Se reenvía cada noche; entra cuando la app se actualice."
    ]
    assert "app: quedaron en resguardo 0 facturas." in noches.registro()


OBRA = "OBR180922LM7"  # una empresa del script que aún no está en la app


def _por_la_entrada(envios: list[list[str]]):
    """Lo que `requests.post` haría, pero contra la entrada de verdad: anota los nombres de cada
    envío y devuelve lo que la entrada contesta, como le llega al script."""
    cliente = Client(enforce_csrf_checks=True)

    def enviar(url, *, headers, files, timeout, allow_redirects):
        envios.append([nombre for _, (nombre, _, _) in files])
        archivos = [
            SimpleUploadedFile(nombre, contenido, content_type=tipo)
            for _, (nombre, contenido, tipo) in files
        ]
        contesta = cliente.post(urlsplit(url).path, {"xml": archivos}, headers=headers)
        return _respuesta(contesta.status_code, contesta.json())

    return enviar


@pytest.mark.django_db
def test_lo_de_una_empresa_sin_alta_el_script_no_lo_envia_y_entra_en_cuanto_se_da_de_alta(
    tmp_path, archivos_en_memoria
):
    """La factura de un receptor que no es empresa de la app no se envía: queda por reintentar
    en la clave de su empresa, y entra en cuanto se da de alta. La revisión de la instalación ve
    las mismas empresas que la entrada."""
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    token = token_del_script.generar(admin)
    archivo = tmp_path / "archivo"
    archivo.mkdir()
    (archivo / "A1532.xml").write_bytes(xml("ingreso"))
    de_obra = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", receptor=OBRA)
    (archivo / "O1.xml").write_bytes(de_obra)
    configuracion = Configuracion(
        carpeta=tmp_path,
        app="https://obra.example.com",
        aviso=tmp_path / "aviso.json",
        empresas=(
            Empresa("COD", RECEPTOR, Path("COD.cer"), Path("COD.key"), date(2026, 10, 1)),
            Empresa("OBRA", OBRA, Path("OBRA.cer"), Path("OBRA.key"), date(2026, 10, 20)),
        ),
    )
    envios = []
    app = servicios.AppPorHttp(
        configuracion.app,
        leer_contrasena=lambda servicio, usuario: token,
        enviar=_por_la_entrada(envios),
    )
    registro = Registro(tmp_path / "registro.txt", RelojSimulado(datetime(2026, 11, 10, 2, 17)))

    assert app.probar().empresas == {RECEPTOR}
    sin_alta = subida.subir(configuracion, app=app, registro=registro)
    obra_civil = empresas.dar_de_alta(admin, "Obra Civil del Norte", clave="OBRA", rfc=OBRA)
    proveedor_validado(obra_civil, EMISOR, quien=admin)
    assert app.probar().empresas == {RECEPTOR, OBRA}
    con_alta, despues = (subida.subir(configuracion, app=app, registro=registro) for _ in range(2))

    assert (sin_alta.entregadas, sin_alta.por_subir) == ({"COD": 1}, {"OBRA": 1})
    assert (con_alta.entregadas, con_alta.por_subir, con_alta.fallas) == ({"OBRA": 1}, {}, [])
    assert (despues.entregadas, despues.por_subir) == ({}, {})
    # La de la empresa sin alta cuenta por reintentar en su clave, y ya no tras el alta.
    assert (sin_alta.por_reintentar, sin_alta.fallas) == ({"OBRA": 1}, [])
    assert con_alta.por_reintentar["OBRA"] == 0
    # Cada subida empieza con la pregunta: un envío sin archivos.
    assert envios == [[], [], ["A1532.xml"], [], [], ["O1.xml"], []]
    assert json.loads((tmp_path / "entregadas.json").read_text(encoding="utf-8")) == {
        "A1532.xml": "nueva",
        "O1.xml": "nueva",
    }
    assert Comprobante.objects.count() == 2


def _respuesta(estado: int, datos: dict) -> requests.Response:
    """Lo que contesta la entrada, como le llega al script."""
    respuesta = requests.Response()
    respuesta.status_code = estado
    respuesta._content = json.dumps(datos).encode()
    return respuesta


# La entrada contesta sin 200 lo que no guardó y vale la pena reenviar: 400 (un envío sin
# archivos o de más de `COMPROBANTES_POR_SUBIDA`) y 503 (el almacenamiento falló: no guardó
# ninguna, `compras/tests/test_entrada_del_script.py`). 500 y 502: la app falló, o la instancia
# se reinició a medio envío. Solo el 401 dice que el token ya no sirve.
@pytest.mark.parametrize("estado", [400, 500, 502, 503])
def test_el_script_reenvia_la_noche_siguiente_lo_que_la_entrada_contesto_sin_200(tmp_path, estado):
    archivo = tmp_path / "archivo"
    archivo.mkdir()
    (archivo / "A1532.xml").write_bytes(xml("ingreso"))
    (archivo / "NC88.xml").write_bytes(xml("egreso"))
    demo = Empresa("COD", RECEPTOR, Path("COD.cer"), Path("COD.key"), date(2026, 10, 1))
    configuracion = Configuracion(
        carpeta=tmp_path,
        app="https://obra.example.com",
        aviso=tmp_path / "aviso.json",
        empresas=(demo,),
    )
    guardados: list[str] = []  # los UUID que la app contesta a la pregunta
    contesta = [
        _respuesta(estado, {"error": "No se guardó ninguna factura de esta subida."}),
        _respuesta(
            200,
            {
                "resultados": [
                    {"archivo": "A1532.xml", "que_paso": "nueva", "motivo": "", "uuid": "U1"},
                    {"archivo": "NC88.xml", "que_paso": "nueva", "motivo": "", "uuid": "U2"},
                ]
            },
        ),
    ]
    envios = []

    def enviar(url, *, headers, files, timeout, allow_redirects):
        if not files:  # la pregunta de cada subida
            return _respuesta(
                400,
                {
                    "error": "Elige al menos un XML o un ZIP.",
                    "empresas": [RECEPTOR],
                    "pares": [[RECEPTOR, EMISOR]],
                    "uuids": guardados,
                },
            )
        envios.append([nombre for _, (nombre, _, _) in files])
        respuesta = contesta.pop(0)
        if respuesta.status_code == 200:
            guardados.extend(
                ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18", "0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40"]
            )
        return respuesta

    app = servicios.AppPorHttp(
        configuracion.app,
        leer_contrasena=lambda servicio, usuario: "tok-4Qz8Lm2Rv7Xw",
        enviar=enviar,
    )
    registro = Registro(tmp_path / "registro.txt", RelojSimulado(datetime(2026, 11, 10, 2, 17)))

    sin_200, con_200, despues = (
        subida.subir(configuracion, app=app, registro=registro) for _ in range(3)
    )

    assert (sin_200.entregadas, sin_200.por_subir, sin_200.token_rechazado) == (
        {},
        {"COD": 2},
        False,
    )
    assert sin_200.fallas == [
        f"la app no respondió (contestó {estado}: No se guardó ninguna factura de esta subida.); "
        "quedan 2 facturas por subir para la corrida siguiente."
    ]
    # La corrida siguiente las reenvía; ya contestadas con 200, no (control).
    assert envios == [["A1532.xml", "NC88.xml"]] * 2
    assert (con_200.entregadas, con_200.por_subir, con_200.fallas) == ({"COD": 2}, {}, [])
    assert (despues.entregadas, despues.por_subir) == ({}, {})


# Lo que no cumple la regla, contra la entrada de verdad (ADR 0033). Empresas de la app:
# «Constructora Alfa» (CAL150311QX2, clave ALFA) e «Inmobiliaria Beta» (IBE180922LM7, BETA); la
# configuración del script tiene además GAMMA (IGA200101AB4). Proveedor: «Cementos del Valle»
# (CVA101215AB3). Los pedidos se arman directo en la base, con el estado y la fecha de emisión de
# cada caso.

ALFA, BETA, GAMMA = "CAL150311QX2", "IBE180922LM7", "IGA200101AB4"
CEMENTOS = "CVA101215AB3"


def _de_cementos(receptor: str, n: int, fecha: str = "2026-10-31T23:47:05") -> bytes:
    """Una factura de Cementos del Valle a `receptor`, con un UUID propio de `n`."""
    return xml(
        "ingreso",
        uuid=f"5f3c9a1e-7b2d-4c8e-9a41-{n:012d}",
        emisor=CEMENTOS,
        receptor=receptor,
        cambios={'Fecha="2026-10-31T23:47:05"': f'Fecha="{fecha}"'},
    )


class _Noches:
    """El script de Alfa, Beta y GAMMA contra la entrada de verdad: cada `noche()` es una subida,
    que empieza con la pregunta. `envios` tiene los nombres de cada envío que recibe la entrada;
    la pregunta, sin archivos."""

    def __init__(self, tmp_path: Path):
        self.admin = crear_administrador()
        self.alfa = empresas.dar_de_alta(self.admin, "Constructora Alfa", clave="ALFA", rfc=ALFA)
        self.beta = empresas.dar_de_alta(self.admin, "Inmobiliaria Beta", clave="BETA", rfc=BETA)
        self.obra = crear_obra("Torre Norte")
        self.cementos = proveedores.dar_de_alta(
            crear_usuario("compras"), "Cementos del Valle", rfc=CEMENTOS
        )
        token = token_del_script.generar(self.admin)
        self.carpeta = tmp_path
        (tmp_path / "archivo").mkdir()
        self.configuracion = Configuracion(
            carpeta=tmp_path,
            app="https://obra.example.com",
            aviso=tmp_path / "aviso.json",
            empresas=tuple(
                Empresa(clave, rfc, Path(f"{clave}.cer"), Path(f"{clave}.key"), date(2026, 10, 1))
                for clave, rfc in (("ALFA", ALFA), ("BETA", BETA), ("GAMMA", GAMMA))
            ),
        )
        self.envios: list[list[str]] = []
        self.app = servicios.AppPorHttp(
            self.configuracion.app,
            leer_contrasena=lambda servicio, usuario: token,
            enviar=_por_la_entrada(self.envios),
        )
        self.reloj = RelojSimulado(datetime(2026, 11, 10, 2, 17))

    def archivo(self, nombre: str, contenido: bytes) -> None:
        (self.carpeta / "archivo" / nombre).write_bytes(contenido)

    def pedido(self, empresa, estado=EstadoDePedido.EMITIDO) -> Pedido:
        """Un pedido de `empresa` a Cementos del Valle; con fecha de emisión si se emitió."""
        emitido = estado in (EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)
        return Pedido.objects.create(
            obra=self.obra,
            proveedor=self.cementos,
            empresa=empresa,
            estado=estado,
            emitido_en=timezone.now() if emitido else None,
            creado_por=self.admin,
        )

    def noche(self) -> subida.Entrega:
        registro = Registro(self.carpeta / "registro.txt", self.reloj)
        entrega = subida.subir(self.configuracion, app=self.app, registro=registro)
        registro.cerrar()
        self.reloj.pasar(timedelta(days=1))
        return entrega

    def entregadas(self) -> dict:
        ruta = self.carpeta / "entregadas.json"
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}

    def registro(self) -> str:
        return (self.carpeta / "registro.txt").read_text(encoding="utf-8")


@pytest.fixture
def noches(tmp_path, archivos_en_memoria):
    return _Noches(tmp_path)


def _subidas_del_script() -> list[str]:
    """Los renglones de subida del script en el historial de cambios."""
    subio = Cambio.objects.filter(descripcion__startswith="El script de descarga subió")
    return list(subio.values_list("descripcion", flat=True))


@pytest.mark.django_db
def test_lo_de_un_proveedor_sin_validar_no_llega_a_la_entrada_y_sube_la_noche_siguiente_a_validarlo(
    noches,
):
    noches.pedido(noches.alfa)
    noches.archivo("A1.xml", _de_cementos(ALFA, 1))

    noches.noche()

    # Solo la pregunta: lo que la regla deja en resguardo nunca llega a la entrada.
    assert noches.envios == [[]]
    assert (Comprobante.objects.count(), _subidas_del_script()) == (0, [])
    assert noches.entregadas() == {}

    proveedores.validar(noches.admin, noches.cementos)  # antes de que corra el script
    noches.noche()

    assert noches.envios == [[], [], ["A1.xml"]]
    assert noches.entregadas() == {"A1.xml": "nueva"}
    assert Comprobante.objects.count() == 1
    assert len(_subidas_del_script()) == 1  # control: la subida sí deja su renglón

    noches.noche()

    assert noches.envios[3:] == [[]]  # ya no se vuelve a enviar


@pytest.mark.django_db
def test_lo_de_un_proveedor_validado_sube_la_noche_siguiente_a_su_primer_pedido_de_esa_empresa(
    noches,
):
    proveedores.validar(noches.admin, noches.cementos)
    for n, fecha in (
        (1, "2026-10-14T09:30:00"),
        (2, "2026-10-21T16:05:00"),
        (3, "2026-11-02T11:40:00"),
    ):
        noches.archivo(f"A{n}.xml", _de_cementos(ALFA, n, fecha))
    noches.archivo("B1.xml", _de_cementos(BETA, 4))

    noches.noche()

    assert noches.envios == [[]]
    assert (Comprobante.objects.count(), _subidas_del_script()) == (0, [])

    noches.pedido(noches.alfa)  # el primero de Alfa a Cementos del Valle
    noches.noche()

    assert noches.envios == [[], [], ["A1.xml", "A2.xml", "A3.xml"]]
    assert sorted(Comprobante.objects.values_list("empresa__rfc", "uuid")) == [
        (ALFA, f"5F3C9A1E-7B2D-4C8E-9A41-{n:012d}") for n in (1, 2, 3)
    ]
    # El de Beta sigue en resguardo: Beta no le ha emitido pedidos.
    assert "app: quedó en resguardo 1 factura." in noches.registro().split("\n\n")[1]
    assert "B1.xml" not in noches.entregadas()


@pytest.mark.django_db
@pytest.mark.parametrize("estado", [EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.RECHAZADO])
def test_con_el_pedido_por_autorizar_o_rechazado_la_noche_siguiente_tampoco_sube(noches, estado):
    proveedores.validar(noches.admin, noches.cementos)
    noches.archivo("A1.xml", _de_cementos(ALFA, 1))
    noches.noche()

    noches.pedido(noches.alfa, estado)
    noches.noche()

    assert noches.envios == [[], []]
    assert (Comprobante.objects.count(), _subidas_del_script()) == (0, [])
    # Control: con el pedido emitido, sí.
    noches.pedido(noches.alfa)
    noches.noche()
    assert noches.envios[2:] == [[], ["A1.xml"]]


@pytest.mark.django_db
def test_lo_que_salio_de_la_app_vuelve_la_noche_siguiente_por_ligar_y_sin_su_marca(noches):
    proveedores.validar(noches.admin, noches.cementos)
    noches.pedido(noches.alfa)
    noches.archivo("A1.xml", _de_cementos(ALFA, 1))
    noches.archivo("A6.xml", _de_cementos(ALFA, 6))
    # Un egreso y un complemento de pago de Cementos del Valle a Alfa, que la app sigue guardando.
    noches.archivo("NC88.xml", xml("egreso", emisor=CEMENTOS, receptor=ALFA))
    noches.archivo("P41.xml", xml("pago", emisor=CEMENTOS, receptor=ALFA))
    noches.noche()
    for factura in Comprobante.objects.filter(tipo=TipoDeComprobante.FACTURA):
        facturas.marcar(noches.admin, factura)  # «no es de pedido»
    # A1 sale de la app como lo dejan la purga o quitar la validación: su fila se borra.
    Comprobante.objects.filter(uuid="5F3C9A1E-7B2D-4C8E-9A41-000000000001").delete()

    noches.noche()

    # Control: lo que no salió no se reenvía, sea factura, egreso o complemento de pago.
    todos = ["A1.xml", "A6.xml", "NC88.xml", "P41.xml"]
    assert noches.envios == [[], todos, [], ["A1.xml"]]
    assert noches.entregadas() == dict.fromkeys(todos, "nueva")
    situaciones = dict(Comprobante.objects.values_list("uuid", "situacion"))
    assert situaciones == {
        "5F3C9A1E-7B2D-4C8E-9A41-000000000001": SituacionDeLaFactura.POR_LIGAR,
        # Control: el que no salió conserva su marca.
        "5F3C9A1E-7B2D-4C8E-9A41-000000000006": SituacionDeLaFactura.NO_ES_DE_PEDIDO,
        "0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40": "",  # el egreso
        "F6C1A8E3-5D2B-4C9F-B7E0-9A4D3C2B1F85": "",  # el complemento de pago
    }
    a1 = Comprobante.objects.get(uuid="5F3C9A1E-7B2D-4C8E-9A41-000000000001")
    assert (a1.empresa, a1.decidida_por) == (noches.alfa, None)


@pytest.mark.django_db
def test_lo_de_gamma_no_llega_a_la_entrada_sin_su_alta_y_sube_con_ella_su_proveedor_y_su_pedido(
    noches,
):
    noches.archivo("G1.xml", _de_cementos(GAMMA, 1))

    sin_alta = noches.noche()

    assert noches.envios == [[]]
    assert not Comprobante.objects.exists()
    assert (sin_alta.por_reintentar, sin_alta.por_subir) == ({"GAMMA": 1}, {"GAMMA": 1})

    gamma = empresas.dar_de_alta(noches.admin, "Industrias Gamma", clave="GAMMA", rfc=GAMMA)
    proveedores.validar(noches.admin, noches.cementos)
    noches.pedido(gamma)
    con_alta = noches.noche()

    assert noches.envios == [[], [], ["G1.xml"]]
    assert noches.entregadas() == {"G1.xml": "nueva"}
    assert list(Comprobante.objects.values_list("empresa__rfc", flat=True)) == [GAMMA]
    reportes = {empresa.clave: Reporte() for empresa in noches.configuracion.empresas}
    aviso.escribir(noches.configuracion, datetime(2026, 11, 11, 2, 17), reportes, con_alta)
    estado = json.loads(noches.configuracion.aviso.read_text(encoding="utf-8"))
    assert (estado["empresas"]["GAMMA"]["por_reintentar"], estado["app"]["fallas_seguidas"]) == (
        0,
        0,
    )
    assert estado["empresas"]["GAMMA"]["entregadas"] == 1


@pytest.mark.django_db
def test_lo_que_saco_el_administrador_vuelve_esa_noche_rechazado_con_su_motivo_y_ya_no(noches):
    proveedores.validar(noches.admin, noches.cementos)
    noches.pedido(noches.alfa)
    noches.archivo("A1.xml", _de_cementos(ALFA, 1))
    noches.archivo("A6.xml", _de_cementos(ALFA, 6))
    noches.noche()
    a1 = Comprobante.objects.get(uuid="5F3C9A1E-7B2D-4C8E-9A41-000000000001")
    sacar_comprobantes.sacar(noches.admin, a1, "El proveedor dice que no la timbró")
    # A las 23:40 del 18 de diciembre en la hora de la app: el día es el 18, no el 19 en UTC.
    sacado_en = timezone.make_aware(datetime(2026, 12, 18, 23, 40))
    ComprobanteSacado.objects.update(sacado_en=sacado_en)

    esa_noche = noches.noche()

    # La app ya no lo guarda: el script lo vuelve a evaluar y lo reenvía; A6 no (control).
    assert noches.envios == [[], ["A1.xml", "A6.xml"], [], ["A1.xml"]]
    assert noches.entregadas() == {"A1.xml": "rechazada", "A6.xml": "nueva"}
    assert esa_noche.entregadas == {"ALFA": 1}
    assert (
        "A1.xml, rechazada: Lo sacó el administrador el 18/12/2026: El proveedor dice que no la "
        "timbró."
    ) in noches.registro()
    assert not Comprobante.objects.filter(uuid=a1.uuid).exists()

    noches.noche()

    assert noches.envios[4:] == [[]]  # la noche siguiente ya no lo envía
    assert ComprobanteSacado.objects.filter(uuid=a1.uuid).exists()
