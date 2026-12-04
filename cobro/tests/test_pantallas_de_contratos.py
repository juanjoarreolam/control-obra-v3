"""Pantallas del contrato con el cliente (#201): control de obra lo captura con sus lotes,
anticipos, convenios y planos; quien ve estimaciones al cliente lo consulta; nadie más ve sus
montos (ADR 0004). Los firmantes, en `test_pantallas_de_firmantes`."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from cobro import contratos
from cobro.tests.utiles import contrato, empresa
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import publicar_sintetico
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

ORIGINAL = D("9876543.21")
VIGENTE = D("9976543.28")  # + 123,456.78 - 23,456.71
ANTICIPOS = (D("1234567.89"), D("765432.10"))
SUMA_DE_ANTICIPOS = D("1999999.99")
APOYO = D("345678.91")
MONTOS = (ORIGINAL, VIGENTE, *ANTICIPOS, SUMA_DE_ANTICIPOS, APOYO)


@pytest.fixture
def obra():
    obra = crear_obra()
    publicar_sintetico(obra, nivel_de_lotificacion=2)
    return obra


@pytest.fixture
def lotes(obra):
    (presupuesto,) = vigente.presupuestos(obra)
    return vigente.lotes(presupuesto)


def _con(clave, obra, nombre=None):
    usuario = crear_usuario(nombre or clave)
    asignar(usuario, clave, obra)
    return usuario


@pytest.fixture
def control(obra):
    return _con("control-de-obra", obra, "control")


@pytest.fixture
def del_valle(obra, control):
    elegido = contrato(
        obra,
        quien=control,
        monto_original=ORIGINAL,
        apoyo_complementario=APOYO,
        fecha_del_apoyo=datetime.date(2026, 11, 20),
    )
    for numero, monto in zip(("1", "2"), ANTICIPOS, strict=True):
        contratos.agregar_anticipo(
            elegido, numero=numero, fecha=datetime.date(2026, 10, 10), monto=monto
        )
    for numero, monto in (("CM-01", D("123456.78")), ("CM-02", D("-23456.71"))):
        contratos.agregar_convenio(
            control,
            elegido,
            numero=numero,
            fecha=datetime.date(2027, 3, 1),
            inicio=datetime.date(2026, 10, 1),
            fin=datetime.date(2027, 12, 31),
            monto=monto,
            tipos=["monto"],
            descripcion="Ajuste de metas",
        )
    return elegido


def _pantallas(obra, contrato) -> list[str]:
    return [
        reverse("cobro:contratos", args=[obra.pk]),
        reverse("cobro:contrato", args=[contrato.pk]),
        reverse("cobro:editar", args=[contrato.pk]),
        reverse("cobro:lotes", args=[contrato.pk]),
        reverse("cobro:convenio", args=[contrato.pk]),
    ]


def test_control_de_obra_da_de_alta_un_contrato_desde_la_lista(client, obra, control):
    client.force_login(control)
    lista = client.get(reverse("cobro:contratos", args=[obra.pk]))
    assert "Nuevo contrato" in lista.text

    respuesta = client.post(
        reverse("cobro:contratos", args=[obra.pk]),
        {
            "numero": "INF-0042",
            "empresa": empresa().pk,
            "inicio": "2026-10-01",
            "fin": "2027-09-30",
            "monto_original": "9876543.21",
            "viviendas": "48",
            "retencion": "5",
        },
    )

    (nuevo,) = contratos.de_la_obra(obra)
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("cobro:contrato", args=[nuevo.pk])
    assert nuevo.numero == "INF-0042" and nuevo.creado_por == control
    assert muestra_monto(client.get(reverse("cobro:contratos", args=[obra.pk])), ORIGINAL)


def test_la_lista_de_empresas_del_contrato_nuevo_arranca_en_elige_una_opcion(client, obra, control):
    empresa()
    client.force_login(control)

    texto = client.get(reverse("cobro:contratos", args=[obra.pk])).text

    lista = elemento(texto, "#id_empresa")
    assert re.search(r'<option value=""[^>]*>Elige una opción</option>', lista)
    assert "Constructora del Valle de Ayala</option>" in lista  # control: trae las empresas
    assert "Select an option" not in texto


def test_la_vista_del_contrato_muestra_el_monto_vigente_los_anticipos_y_el_apoyo(
    client, control, del_valle
):
    client.force_login(control)

    html = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text

    for monto in MONTOS:
        assert muestra_monto(html, monto), monto
    assert "Monto vigente" in html and "Apoyo complementario" in html
    assert "CM-01" in html and "CM-02" in html


def test_contabilidad_consulta_el_contrato_pero_no_lo_captura(client, obra, del_valle):
    client.force_login(_con("contabilidad", obra))

    html = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text
    editar = client.get(reverse("cobro:editar", args=[del_valle.pk]))
    anticipo = client.post(
        reverse("cobro:anticipos", args=[del_valle.pk]),
        {"numero": "3", "fecha": "2027-01-01", "monto": "1000"},
    )

    assert muestra_monto(html, VIGENTE)
    assert "Agregar anticipo" not in html
    assert editar.status_code == anticipo.status_code == 403
    assert len(contratos.resumen(del_valle).anticipos) == 2


@pytest.mark.parametrize("clave", ["residente", "almacenista", "compras"])
def test_quien_no_ve_estimaciones_al_cliente_no_entra_ni_ve_montos(client, obra, del_valle, clave):
    usuario = _con(clave, obra)
    client.force_login(usuario)

    for url in _pantallas(obra, del_valle):
        assert client.get(url).status_code == 403, url
    for url in (reverse("obras:obra", args=[obra.pk]), reverse("inicio")):
        html = client.get(url).text
        assert reverse("cobro:contratos", args=[obra.pk]) not in html, url
        assert not any(muestra_monto(html, monto) for monto in MONTOS), url


def test_preparar_sin_ver_estimaciones_no_entra_a_capturar(client, obra, del_valle):
    # Capturar el contrato es verlo con sus montos: hacen falta los dos permisos.
    rol = Rol.objects.create(
        clave="solo-prepara", nombre="Solo prepara", permisos=["estimaciones.preparar"]
    )
    usuario = crear_usuario("solo-prepara")
    asignar(usuario, rol.clave, obra)
    client.force_login(usuario)

    for url in _pantallas(obra, del_valle):
        assert client.get(url).status_code == 403, url


def test_el_administrador_sin_rol_en_la_obra_no_ve_el_contrato(client, del_valle):
    client.force_login(crear_administrador())

    assert client.get(reverse("cobro:contrato", args=[del_valle.pk])).status_code == 403


def test_agregar_un_lote_que_ya_esta_en_otro_contrato_lo_rechaza_con_su_numero(
    client, obra, control, lotes, del_valle
):
    contratos.agregar_lotes(del_valle, [lotes[0]])
    otro = contrato(obra, "INF-0002", quien=control)
    client.force_login(control)

    pantalla = client.get(reverse("cobro:lotes", args=[otro.pk])).text
    respuesta = client.post(reverse("cobro:lotes", args=[otro.pk]), {"lote": [lotes[0].pk]})

    assert lotes[0].nombre not in pantalla  # ni se ofrece
    assert lotes[1].nombre in pantalla
    assert respuesta.status_code == 200
    assert f"ya está en el contrato {del_valle.numero}" in respuesta.text
    assert contratos.lotes(otro) == []


def test_control_de_obra_agrega_y_quita_lotes(client, control, lotes, del_valle):
    client.force_login(control)

    agregar = client.post(
        reverse("cobro:lotes", args=[del_valle.pk]), {"lote": [lotes[0].pk, lotes[2].pk]}
    )
    vista = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text
    client.post(reverse("cobro:quitar_lote", args=[del_valle.pk]), {"lote": lotes[0].pk})

    assert agregar.status_code == 302
    assert lotes[0].nombre in vista and lotes[2].nombre in vista
    assert [f.lote for f in contratos.lotes(del_valle)] == [lotes[2]]


def test_el_aviso_de_viviendas_es_permanente_en_la_vista_del_contrato(client, control, del_valle):
    client.force_login(control)

    html = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text

    assert "Los lotes del contrato suman 0 viviendas y el contrato dice 48." in html


def test_control_de_obra_captura_un_convenio_y_cambia_el_monto_vigente(client, control, del_valle):
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:convenio", args=[del_valle.pk]),
        {
            "numero": "CM-03",
            "fecha": "2027-05-01",
            "inicio": "2026-10-01",
            "fin": "2028-03-31",
            "monto": "-76543.28",
            "tipos": ["monto", "plazo"],
            "descripcion": "Reducción de metas y ampliación de plazo",
        },
    )

    assert respuesta.status_code == 302
    assert contratos.monto_vigente(del_valle) == D("9900000.00")
    assert muestra_monto(client.get(reverse("cobro:contrato", args=[del_valle.pk])), D("9900000"))


def test_control_de_obra_agrega_y_quita_anticipos(client, control, del_valle):
    client.force_login(control)

    client.post(
        reverse("cobro:anticipos", args=[del_valle.pk]),
        {"numero": "3", "fecha": "2027-01-15", "monto": "0.01"},
    )
    tercero = contratos.resumen(del_valle).anticipos[-1]
    client.post(reverse("cobro:quitar_anticipo", args=[tercero.pk]))

    assert [a.numero for a in contratos.resumen(del_valle).anticipos] == ["1", "2"]


def test_control_de_obra_edita_el_contrato(client, control, del_valle):
    client.force_login(control)
    formulario = client.get(reverse("cobro:editar", args=[del_valle.pk])).text
    assert 'value="INF-0001"' in formulario

    client.post(
        reverse("cobro:editar", args=[del_valle.pk]),
        {
            "numero": "INF-0001-A",
            "empresa": empresa().pk,
            "inicio": "2026-10-01",
            "fin": "2027-12-31",
            "monto_original": "9876543.21",
            "viviendas": "40",
            "retencion": "2.5",
        },
    )

    del_valle.refresh_from_db()
    assert del_valle.numero == "INF-0001-A" and del_valle.viviendas == 40
    assert del_valle.apoyo_complementario is None


def test_control_de_obra_sube_un_plano_de_conjunto_y_lo_reemplaza(
    client, control, del_valle, archivos_en_memoria
):
    client.force_login(control)
    plano = b"%PDF-1.7 plano inventado"

    def subir(tipo):
        datos = client.post(
            reverse("cobro:subida_de_plano", args=[del_valle.pk]),
            {"tipo": tipo, "tamano": len(plano)},
        ).json()
        archivos_en_memoria.subir(datos["url"], plano, datos["cabeceras"])
        return datos["ficha"]

    client.post(
        reverse("cobro:planos", args=[del_valle.pk]),
        {"nombre": "Conjunto etapa 1", "plano": subir("application/pdf")},
    )
    (subido,) = del_valle.planos.all()
    client.post(reverse("cobro:reemplazar_plano", args=[subido.pk]), {"plano": subir("image/png")})
    html = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text

    subido.refresh_from_db()
    assert subido.archivo.endswith(".png")
    assert "Conjunto etapa 1" in html
    assert archivos.url(subido.archivo).replace("&", "&amp;") in html


def test_la_subida_de_un_plano_es_de_quien_prepara(client, obra, del_valle, archivos_en_memoria):
    client.force_login(_con("contabilidad", obra))

    respuesta = client.post(
        reverse("cobro:subida_de_plano", args=[del_valle.pk]),
        {"tipo": "application/pdf", "tamano": 100},
    )

    assert respuesta.status_code == 403
