"""El uso del CFDI (#653): el habitual de cada empresa, el que compras elige en el pedido y en la
solicitud de cotización, y lo que la pantalla del pedido dice de él.

Robledo factura habitualmente con G01 (adquisición de mercancías) y Norte con I01
(construcciones): un formulario que propusiera el de otra empresa, o el primero del catálogo, da
otro resultado."""

import io
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from pypdf import PdfReader

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Empresa, EstadoDePedido, Pedido
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    cantidad_en_el_pedido_nuevo,
    clave_en_el_pedido_nuevo,
)
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, opciones
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


def _descripciones() -> list[str]:
    return list(Cambio.objects.order_by("pk").values_list("descripcion", flat=True))


# El uso habitual de la empresa.


def test_la_empresa_guarda_su_uso_habitual_y_cada_cambio_queda_en_el_historial(admin):
    robledo = empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1", uso_del_cfdi="G01"
    )
    norte = empresas.dar_de_alta(
        admin, "Edificaciones del Norte SA", clave="EN", rfc="EDN020202CD2"
    )
    assert (robledo.uso_del_cfdi, norte.uso_del_cfdi) == ("G01", "")

    empresas.cambiar(
        admin, robledo, robledo.nombre, clave="CA", rfc=robledo.rfc, uso_del_cfdi="I01"
    )
    empresas.cambiar(admin, norte, norte.nombre, clave="EN", rfc=norte.rfc, uso_del_cfdi="G03")

    robledo.refresh_from_db()
    norte.refresh_from_db()
    assert (robledo.uso_del_cfdi, norte.uso_del_cfdi) == ("I01", "G03")
    alta_de_robledo, alta_de_norte, cambio_de_robledo, cambio_de_norte = _descripciones()
    assert "G01 Adquisición de mercancías" in alta_de_robledo
    assert "uso" not in alta_de_norte
    assert "I01 Construcciones" in cambio_de_robledo
    assert "G03 Gastos en general" in cambio_de_norte

    empresas.cambiar(admin, robledo, robledo.nombre, clave="CA", rfc=robledo.rfc, uso_del_cfdi="")

    robledo.refresh_from_db()
    assert robledo.uso_del_cfdi == ""
    assert "uso habitual del CFDI I01 Construcciones → vacío" in _descripciones()[-1]


def test_un_uso_fuera_del_catalogo_no_se_guarda(admin):
    # P01 «Por definir» era de CFDI 3.3: el catálogo de 4.0 ya no lo trae.
    with pytest.raises(empresas.EmpresaRechazada, match="catálogo"):
        empresas.dar_de_alta(
            admin,
            "Constructora Robledo SA de CV",
            clave="CA",
            rfc="CAA010101AB1",
            uso_del_cfdi="P01",
        )

    assert not Empresa.objects.exists()


def test_el_uso_se_elige_entre_sin_uso_y_las_once_claves_del_catalogo(client, admin):
    client.force_login(admin)

    campo = elemento(client.get(reverse("compras:empresas")).text, "#id_uso_del_cfdi")

    # La tabla de la spec #653, con las erratas del SAT corregidas.
    assert opciones(campo) == [
        ("", "Sin uso del CFDI"),
        ("G01", "G01 Adquisición de mercancías"),
        ("G03", "G03 Gastos en general"),
        ("I01", "I01 Construcciones"),
        ("I02", "I02 Mobiliario y equipo de oficina por inversiones"),
        ("I03", "I03 Equipo de transporte"),
        ("I04", "I04 Equipo de cómputo y accesorios"),
        ("I05", "I05 Dados, troqueles, moldes, matrices y herramental"),
        ("I06", "I06 Comunicaciones telefónicas"),
        ("I07", "I07 Comunicaciones satelitales"),
        ("I08", "I08 Otra maquinaria y equipo"),
        ("S01", "S01 Sin efectos fiscales"),
    ]


def test_cambiar_la_empresa_sin_decir_su_uso_habitual_lo_conserva(admin, robledo):
    # Como las llamadas de antes del uso: no lo nombran.
    empresas.cambiar(
        admin, robledo, robledo.nombre, clave="CA", rfc=robledo.rfc, domicilio="Av. Juárez 5"
    )

    robledo.refresh_from_db()
    assert (robledo.domicilio, robledo.uso_del_cfdi) == ("Av. Juárez 5", "G01")
    assert "uso" not in _descripciones()[-1]


def test_el_administrador_elige_el_uso_habitual_al_dar_de_alta_y_al_corregir_la_empresa(
    client, admin
):
    client.force_login(admin)
    alta = client.get(reverse("compras:empresas"))
    opciones = elemento(alta.text, "#id_uso_del_cfdi")
    assert "Sin uso del CFDI" in opciones and "S01 Sin efectos fiscales" in opciones

    client.post(
        reverse("compras:empresas"),
        {
            "nombre": "Constructora Robledo SA de CV",
            "clave": "CA",
            "rfc": "CAA010101AB1",
            "uso_del_cfdi": "I05",
        },
    )

    empresa = Empresa.objects.get()
    assert empresa.uso_del_cfdi == "I05"
    url = reverse("compras:empresa", args=[empresa.pk])
    campo = elemento(client.get(url).text, "#id_uso_del_cfdi")
    assert '<option value="I05" selected>' in campo
    client.post(
        url, {"nombre": empresa.nombre, "clave": "CA", "rfc": empresa.rfc, "uso_del_cfdi": "I08"}
    )
    empresa.refresh_from_db()
    assert empresa.uso_del_cfdi == "I08"


# El uso del pedido.


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1", uso_del_cfdi="G01"
    )


@pytest.fixture
def norte(admin):
    return empresas.dar_de_alta(
        admin, "Edificaciones del Norte SA", clave="EN", rfc="EDN020202CD2", uso_del_cfdi="I01"
    )


def _listo_para_pedir(g, proveedor, clave="MAT-CEM"):
    """2 unidades del insumo a 195, listas para pedirle a `proveedor` (el único que lo cotizó);
    devuelve su renglón."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo(clave), D("2"), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo(clave), D("195"))])
    return renglon


def _pedido(g, proveedor, empresa, clave="MAT-CEM", **opciones):
    _listo_para_pedir(g, proveedor, clave)
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        **opciones,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _url_del_pedido_nuevo(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def _uso_elegido(html: str) -> str:
    """El valor de la opción elegida en el campo del uso ("" es «Sin uso del CFDI»)."""
    campo = elemento(html, "#id_uso_del_cfdi")
    elegidas = re.findall(r'<option value="([^"]*)" selected>', campo)
    assert len(elegidas) == 1, campo
    return elegidas[0]


def _texto_del_pdf(contenido: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(contenido)).pages)


def test_el_formulario_del_pedido_propone_el_uso_habitual_de_la_empresa_propuesta(
    client, g, robledo, norte
):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    holcim = proveedores.obtener_o_dar_de_alta(g.compras, "Holcim")
    nuevo = proveedores.obtener_o_dar_de_alta(g.compras, "Materiales del Valle")
    _pedido(g, cemex, norte)
    _pedido(g, holcim, robledo, "MAT-ARE")
    _listo_para_pedir(g, cemex)
    _listo_para_pedir(g, holcim, "MAT-ARE")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, nuevo, [Precio(guantes, D("45"))])
    client.force_login(g.compras)

    # Cemex pidió por última vez a nombre de Norte; Holcim, de Robledo; al nuevo no se le propone
    # empresa (hay dos), ni uso.
    assert _uso_elegido(client.get(_url_del_pedido_nuevo(g, cemex)).text) == "I01"
    assert _uso_elegido(client.get(_url_del_pedido_nuevo(g, holcim)).text) == "G01"
    assert _uso_elegido(client.get(_url_del_pedido_nuevo(g, nuevo)).text) == ""
    opciones = elemento(client.get(_url_del_pedido_nuevo(g, nuevo)).text, "#id_uso_del_cfdi")
    assert "Sin uso del CFDI" in opciones and "I08 Otra maquinaria y equipo" in opciones


def _crear_por_el_formulario(client, g, proveedor, empresa, uso: str):
    renglon = _listo_para_pedir(g, proveedor)
    client.force_login(g.compras)
    url = _url_del_pedido_nuevo(g, proveedor)
    respuesta = client.post(
        url,
        {
            "token": envio_al_abrir(client, url)["token"][0],
            "empresa": empresa.pk,
            "uso_del_cfdi": uso,
            cantidad_en_el_pedido_nuevo(renglon): "2",
            f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "16",
        },
    )
    assert respuesta.status_code == 302, respuesta.content
    return Pedido.objects.get(pk=respuesta.url.rstrip("/").rsplit("/", 1)[1])


def test_compras_elige_otro_uso_y_el_pedido_lo_dice_en_su_pantalla_y_en_su_pdf(client, g, robledo):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")

    pedido = _crear_por_el_formulario(client, g, cemex, robledo, "I05")

    assert pedido.uso_del_cfdi == "I05"
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    assert "I05 Dados, troqueles, moldes, matrices y herramental" in elemento(
        pantalla, "[data-uso-del-cfdi]"
    )
    texto = " ".join(_texto_del_pdf(pedidos.pdf(pedido)).split())
    assert "Uso del CFDI: I05 Dados, troqueles, moldes, matrices y herramental" in texto
    assert "G01" not in texto


def test_un_pedido_sin_uso_lo_dice_en_su_pantalla_y_su_pdf_no_lo_lleva(client, g, robledo):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")

    pedido = _crear_por_el_formulario(client, g, cemex, robledo, "")

    assert pedido.uso_del_cfdi == ""
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    assert "Sin uso del CFDI" in elemento(pantalla, "[data-uso-del-cfdi]")
    texto = _texto_del_pdf(pedidos.pdf(pedido))
    assert "Uso del CFDI" not in texto
    # Control: el recuadro donde iría sí sale, con la razón social y el RFC.
    assert "FACTURAR A" in texto and "RFC CAA010101AB1" in texto


def test_sin_javascript_se_guarda_el_uso_que_muestra_aunque_se_elija_otra_empresa(
    client, g, robledo, norte
):
    # El formulario llegó con Robledo y su G01; compras eligió Norte (I01) y el campo siguió
    # diciendo G01: eso es lo que se guarda.
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    _pedido(g, cemex, robledo)

    pedido = _crear_por_el_formulario(client, g, cemex, norte, "G01")

    assert (pedido.empresa, pedido.uso_del_cfdi) == (norte, "G01")


def test_el_uso_del_pedido_queda_fijo_aunque_cambie_el_habitual_de_la_empresa(g, admin, robledo):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    pedido = _pedido(g, cemex, robledo, uso_del_cfdi="G01")

    empresas.cambiar(
        admin, robledo, robledo.nombre, clave="CA", rfc=robledo.rfc, uso_del_cfdi="G03"
    )

    pedido.refresh_from_db()
    assert pedido.uso_del_cfdi == "G01"
    texto = " ".join(_texto_del_pdf(pedidos.pdf(pedido)).split())
    assert "Uso del CFDI: G01 Adquisición de mercancías" in texto
    assert "G03" not in texto


def test_un_uso_fuera_del_catalogo_no_crea_el_pedido(g, robledo):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")

    with pytest.raises(pedidos.PedidoRechazado, match="catálogo"):
        _pedido(g, cemex, robledo, uso_del_cfdi="P01")

    assert not Pedido.objects.exists()


def test_el_pedido_por_autorizar_conserva_su_uso_al_emitirse(g, robledo):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    pedido = _pedido(g, cemex, robledo, uso_del_cfdi="I04")
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR

    pedidos.autorizar(g.direccion, pedido)

    texto = " ".join(_texto_del_pdf(pedidos.pdf(pedido)).split())
    assert "Uso del CFDI: I04 Equipo de cómputo y accesorios" in texto


# El uso de la solicitud de cotización: no se guarda, se imprime.


def _url_de_la_solicitud(g, proveedor=None) -> str:
    url = reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])
    return url + (f"?proveedor={proveedor.pk}" if proveedor else "")


def test_la_solicitud_no_propone_el_uso_por_el_proveedor_e_imprime_el_elegido(
    client, g, robledo, norte
):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    _pedido(g, cemex, norte)
    renglon = _listo_para_pedir(g, cemex)
    insumo = renglon.insumo
    client.force_login(g.compras)
    # Dos empresas: ninguna, ni la del último pedido a Cemex (#655). Con una sola llega su uso
    # (test_pantallas_de_solicitudes_de_cotizacion).
    assert _uso_elegido(client.get(_url_de_la_solicitud(g, cemex)).text) == ""
    assert _uso_elegido(client.get(_url_de_la_solicitud(g)).text) == ""

    respuesta = client.post(
        _url_de_la_solicitud(g, cemex),
        {
            "proveedor": cemex.pk,
            "empresa": norte.pk,
            "uso_del_cfdi": "I03",
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra",
            f"incluir-i{insumo.pk}": "on",
            f"cantidad-i{insumo.pk}": "2",
        },
    )

    texto = " ".join(_texto_del_pdf(respuesta.content).split())
    assert "Uso del CFDI: I03 Equipo de transporte" in texto
    assert "I01" not in texto


def test_la_solicitud_sin_uso_no_lo_imprime(client, g, robledo):
    renglon = _listo_para_pedir(g, proveedores.obtener_o_dar_de_alta(g.compras, "Cemex"))
    insumo = renglon.insumo
    client.force_login(g.compras)

    respuesta = client.post(
        _url_de_la_solicitud(g),
        {
            "empresa": robledo.pk,
            "uso_del_cfdi": "",
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra",
            f"incluir-i{insumo.pk}": "on",
            f"cantidad-i{insumo.pk}": "2",
        },
    )

    texto = _texto_del_pdf(respuesta.content)
    assert "Constructora Robledo SA de CV" in texto
    assert "Uso del CFDI" not in texto
