"""Guardar la ficha de un proveedor, los datos de una empresa o la firma de autorización de una obra
desde una pantalla que se abrió antes de que otra persona los cambiara: solo se guarda lo que cambió
quien la envía (`cuentas.lo_mostrado`), y en la firma, cuyos tres datos son de la misma persona,
nada si alguno cambió. Cada caso envía el formulario tal como se pintó al abrir.

Los datos son los de `compras.tests.validacion`: Ana Ruiz administra y Luis Mora edita pedidos."""

import pytest
from django.urls import reverse

from compras import empresas, firmas_de_autorizacion, proveedores
from compras.tests.logos_y_firmas import con_firma, firma_de, subir
from compras.tests.validacion import CEMENTOS, EL_15, con_comprobantes, escenario, validado
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, texto
from tests.envio import como_datos, envio_al_abrir, lo_que_manda
from tests.imagenes import png

pytestmark = pytest.mark.django_db

PROVEEDOR = "[data-datos-del-proveedor]"
EMPRESA = "[data-datos-de-la-empresa]"
FIRMA = "[data-subida]"

VIEJO, NUEVO = "ventas@viejo.mx", "ventas@nuevo.mx"
RFC_DE_PAPELERIA = "PCE180720AB3"
OTRO_RFC = "PCE180720CD4"


@pytest.fixture
def g(archivos_en_memoria):
    g = escenario()
    g.beto = crear_administrador("beto")
    return g


def _abre(client, usuario, url, formulario) -> dict:
    client.force_login(usuario)
    return envio_al_abrir(client, url, formulario)


# El proveedor.


@pytest.fixture
def papeleria(g):
    proveedores.cambiar(g.luis, g.papeleria, "Papelería Centro", correo=VIEJO)
    return g.papeleria


def _ficha(proveedor) -> str:
    return reverse("compras:proveedor", args=[proveedor.pk])


def _del_proveedor(proveedor) -> tuple[str, str, str]:
    proveedor.refresh_from_db()
    return proveedor.nombre, proveedor.correo, proveedor.rfc


def test_capturar_el_rfc_no_regresa_el_correo(client, g, papeleria):
    envio = _abre(client, g.luis, _ficha(papeleria), PROVEEDOR)
    proveedores.cambiar(g.beto, papeleria, "Papelería Centro", correo=NUEVO)

    respuesta = client.post(_ficha(papeleria), {**envio, "rfc": RFC_DE_PAPELERIA})

    assert respuesta.status_code == 302
    assert _del_proveedor(papeleria) == ("Papelería Centro", NUEVO, RFC_DE_PAPELERIA)


def test_cambiar_el_correo_no_borra_el_rfc_que_otro_acaba_de_capturar(client, g, papeleria):
    envio = _abre(client, g.luis, _ficha(papeleria), PROVEEDOR)
    proveedores.cambiar(
        g.beto, papeleria, "Papelería del Centro", correo=VIEJO, rfc=RFC_DE_PAPELERIA
    )

    assert client.post(_ficha(papeleria), {**envio, "correo": NUEVO}).status_code == 302

    assert _del_proveedor(papeleria) == ("Papelería del Centro", NUEVO, RFC_DE_PAPELERIA)


def test_si_los_dos_capturan_un_rfc_distinto_queda_el_primero_y_lo_dice(client, g, papeleria):
    envio = _abre(client, g.luis, _ficha(papeleria), PROVEEDOR)
    proveedores.cambiar(g.beto, papeleria, "Papelería Centro", correo=VIEJO, rfc=RFC_DE_PAPELERIA)

    respuesta = client.post(_ficha(papeleria), {**envio, "correo": NUEVO, "rfc": OTRO_RFC})

    assert respuesta.status_code == 200
    assert (
        texto(elemento(respuesta.text, "#id_rfc_error"))
        == f"Cambió mientras capturabas: ahora dice «{RFC_DE_PAPELERIA}». Vuelve a revisarlo."
    )
    assert _del_proveedor(papeleria) == ("Papelería Centro", VIEJO, RFC_DE_PAPELERIA)


def test_si_lo_validan_mientras_tanto_cambiar_el_correo_no_choca_con_el_rfc_fijo(
    client, g, papeleria
):
    """A quien edita pedidos, el RFC de un validado le sale fijo: el que mostraba su ficha, que no
    tocó, ni se guarda ni lo detiene; otro que escriba, sí."""
    envio = _abre(client, g.luis, _ficha(papeleria), PROVEEDOR)
    proveedores.cambiar(g.beto, papeleria, "Papelería Centro", correo=VIEJO, rfc=RFC_DE_PAPELERIA)
    validado(papeleria, g.ana, EL_15)

    con_otro = client.post(_ficha(papeleria), {**envio, "correo": NUEVO, "rfc": OTRO_RFC})
    assert con_otro.status_code == 200
    assert _del_proveedor(papeleria) == ("Papelería Centro", VIEJO, RFC_DE_PAPELERIA)

    assert client.post(_ficha(papeleria), {**envio, "correo": NUEVO}).status_code == 302
    assert _del_proveedor(papeleria) == ("Papelería Centro", NUEVO, RFC_DE_PAPELERIA)


def test_la_confirmacion_del_rfc_lleva_lo_que_mostraba_la_ficha(client, g):
    """Entre la confirmación y su envío también cambian las cosas: lo que no se tocó no regresa."""
    con_comprobantes(g)
    proveedores.cambiar(g.ana, g.cementos, "Cementos del Valle", correo=VIEJO, rfc=CEMENTOS)
    envio = _abre(client, g.ana, _ficha(g.cementos), PROVEEDOR)
    pide = client.post(_ficha(g.cementos), {**envio, "rfc": OTRO_RFC})
    confirmar = como_datos(lo_que_manda(pide.text, "[data-confirmar]"))
    proveedores.cambiar(g.beto, g.cementos, "Cementos del Valle", correo=NUEVO, rfc=CEMENTOS)

    assert client.post(_ficha(g.cementos), confirmar).status_code == 302

    assert _del_proveedor(g.cementos) == ("Cementos del Valle", NUEVO, OTRO_RFC)


# La empresa.


def test_corregir_el_domicilio_no_regresa_el_rfc_y_el_historial_dice_lo_de_antes(client, g):
    url = reverse("compras:empresa", args=[g.alfa.pk])
    anterior, corregido = g.alfa.rfc, "CAL150311ZZ9"
    envio = _abre(client, g.ana, url, EMPRESA)
    empresas.cambiar(g.beto, g.alfa, g.alfa.nombre, clave="CA", rfc=corregido)

    respuesta = client.post(url, {**envio, "domicilio": "Av. Juárez 5\r\nCentro"})

    assert respuesta.status_code == 302
    g.alfa.refresh_from_db()
    assert (g.alfa.rfc, g.alfa.domicilio) == (corregido, "Av. Juárez 5\r\nCentro")
    de_ana, de_beto = Cambio.objects.all()[:2]
    assert de_beto.quien == g.beto
    assert (
        de_beto.descripcion
        == f"Cambió la empresa «Constructora Alfa» (CA): RFC {anterior} → {corregido}."
    )
    assert de_ana.quien == g.ana
    assert "domicilio vacío → Av. Juárez 5" in de_ana.descripcion
    assert "RFC" not in de_ana.descripcion


def test_si_otro_cambio_el_mismo_dato_de_la_empresa_no_se_guarda_nada(client, g):
    url = reverse("compras:empresa", args=[g.alfa.pk])
    envio = _abre(client, g.ana, url, EMPRESA)
    empresas.cambiar(g.beto, g.alfa, g.alfa.nombre, clave="CA", rfc=g.alfa.rfc, uso_del_cfdi="G03")

    respuesta = client.post(url, {**envio, "clave": "AL", "uso_del_cfdi": "I01"})

    assert respuesta.status_code == 200
    assert "ahora dice «G03 Gastos en general»" in elemento(
        respuesta.text, "#id_uso_del_cfdi_error"
    )
    g.alfa.refresh_from_db()
    assert (g.alfa.clave, g.alfa.uso_del_cfdi) == ("CA", "G03")


# La firma de autorización.

PEREZ, LOPEZ = png(400, 100), png(300, 90)


def _url_de_la_firma(g) -> str:
    return reverse("compras:firma_de_autorizacion", args=[g.torre.pk])


def test_corregir_el_cargo_no_le_pone_el_nombre_de_una_a_la_firma_de_otra(
    client, g, archivos_en_memoria
):
    con_firma(archivos_en_memoria, g.ana, g.torre, PEREZ, cargo="Director", nombre="Raúl Pérez")
    envio = _abre(client, g.ana, _url_de_la_firma(g), FIRMA)
    de_lopez = con_firma(
        archivos_en_memoria, g.beto, g.torre, LOPEZ, cargo="Gerente", nombre="Eva López"
    )

    respuesta = client.post(_url_de_la_firma(g), {**envio, "cargo": "Director general"})

    assert respuesta.status_code == 200
    assert firma_de(g.torre) == de_lopez
    assert (
        "La firma de «Torre Norte» cambió mientras tenías abierta la pantalla: ahora es de Eva "
        "López, Gerente. Vuelve a revisarla."
    ) in texto(elemento(respuesta.text, "[data-firma]"))

    # La pantalla vuelve con la firma de ahora y el cargo que escribió; si lo reenvía, se guarda.
    de_nuevo = como_datos(lo_que_manda(respuesta.text, FIRMA))
    assert (de_nuevo["cargo"], de_nuevo["nombre"]) == (["Director general"], ["Eva López"])
    assert client.post(_url_de_la_firma(g), de_nuevo).status_code == 302
    assert firma_de(g.torre) == (de_lopez[0], "Director general", "Eva López")


@pytest.mark.parametrize(
    ("antes", "ahora", "de_quien"),
    [("Raúl Pérez", "Eva López", "Eva López, Director"), ("", "", "Director")],
    ids=["la-imagen-y-el-nombre", "solo-la-imagen"],
)
def test_con_el_mismo_cargo_corregirlo_tampoco_se_lo_pone_a_la_firma_de_otra(
    client, g, archivos_en_memoria, antes, ahora, de_quien
):
    """El cargo no lo cambió nadie más: lo que choca es la imagen, o el nombre, que ella no tocó."""
    con_firma(archivos_en_memoria, g.ana, g.torre, PEREZ, cargo="Director", nombre=antes)
    envio = _abre(client, g.ana, _url_de_la_firma(g), FIRMA)
    la_otra = con_firma(archivos_en_memoria, g.beto, g.torre, LOPEZ, cargo="Director", nombre=ahora)

    respuesta = client.post(_url_de_la_firma(g), {**envio, "cargo": "Director general"})

    assert respuesta.status_code == 200
    assert firma_de(g.torre) == la_otra
    assert (
        "La firma de «Torre Norte» cambió mientras tenías abierta la pantalla: ahora es de "
        f"{de_quien}. Vuelve a revisarla."
    ) in texto(elemento(respuesta.text, "[data-firma]"))


def test_guardar_la_firma_sin_cambiar_nada_no_deja_renglon_en_el_historial(
    client, g, archivos_en_memoria
):
    firma = con_firma(
        archivos_en_memoria, g.ana, g.torre, PEREZ, cargo="Director", nombre="Raúl Pérez"
    )
    envio = _abre(client, g.ana, _url_de_la_firma(g), FIRMA)
    antes = Cambio.objects.count()

    assert client.post(_url_de_la_firma(g), envio).status_code == 302

    assert firma_de(g.torre) == firma
    assert Cambio.objects.count() == antes
    # Control: el mismo envío con otro cargo sí deja el suyo.
    client.post(_url_de_la_firma(g), {**envio, "cargo": "Gerente"})
    assert Cambio.objects.count() == antes + 1
    assert Cambio.objects.first().descripcion == (
        "Cambió la firma de autorización de la obra «Torre Norte»: Gerente, Raúl Pérez."
    )


def test_sin_que_nadie_la_toque_el_cargo_se_corrige_y_conserva_la_imagen(
    client, g, archivos_en_memoria
):
    imagen, _, _ = con_firma(
        archivos_en_memoria, g.ana, g.torre, PEREZ, cargo="Director", nombre="Raúl Pérez"
    )
    envio = _abre(client, g.ana, _url_de_la_firma(g), FIRMA)

    respuesta = client.post(_url_de_la_firma(g), {**envio, "cargo": "Director general"})

    assert respuesta.status_code == 302
    assert firma_de(g.torre) == (imagen, "Director general", "Raúl Pérez")


def test_la_primera_firma_no_tapa_la_que_otro_puso_mientras_tanto(client, g, archivos_en_memoria):
    envio = _abre(client, g.ana, _url_de_la_firma(g), FIRMA)
    de_lopez = con_firma(
        archivos_en_memoria, g.beto, g.torre, LOPEZ, cargo="Gerente", nombre="Eva López"
    )
    ficha = subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(g.torre), PEREZ)
    datos = {**envio, "firma": ficha, "cargo": "Director", "nombre": "Raúl Pérez"}

    respuesta = client.post(_url_de_la_firma(g), datos)

    assert respuesta.status_code == 200
    assert firma_de(g.torre) == de_lopez


def test_la_clave_de_la_imagen_que_manda_la_pantalla_no_se_guarda(client, g, archivos_en_memoria):
    imagen, _, _ = con_firma(archivos_en_memoria, g.ana, g.torre, PEREZ, cargo="Director")
    envio = _abre(client, g.ana, _url_de_la_firma(g), FIRMA)

    client.post(_url_de_la_firma(g), {**envio, "cargo": "Gerente", "imagen": "otra/clave.png"})

    assert firma_de(g.torre)[0] == imagen
