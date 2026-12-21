"""Pantallas de la bolsa de la obra: el residente pide sin ver montos; compras ve los montos."""

from dataclasses import replace
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa
from compras.models import ArticuloDeLaBolsa, EstadoDeRenglon
from compras.tests.utiles import (
    arboleda,
    con_dos_presupuestos,
    con_dos_presupuestos_que_suman,
    urbanizacion_con_equipo_de_seguridad,
)
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
    nombrar,
)
from presupuesto.tests.utiles import (
    de_los_cuatro_presupuestos,
    modificado_en_opus,
    publicar_sintetico,
    renglon_de_opus,
    respaldo_de_los_cuatro,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

# Lo comprometido, llamativo para buscarlo. La herramienta menor del sintético (lo que va en
# `(%)mo`) suma 374.40288, y el total de su bolsa, al centavo, es $374.40.
COMPROMETIDO = D("987654.32")
HERRAMIENTA = D("374.40288")
TOTAL = D("374.40")
# La del sintético tras `modificado_en_opus` (Edificio 3 sin «Muros», Edificio 1 con otro muro).
HERRAMIENTA_MODIFICADA = D("302.40288")


@pytest.fixture
def g():
    return arboleda()


def _bolsa(g):
    return reverse("compras:bolsa", args=[g.obra.pk])


def test_el_residente_pide_un_articulo_desde_el_celular(client, g):
    client.force_login(g.residente)

    assert reverse("compras:bolsa", args=[g.obra.pk]) in client.get(reverse("inicio")).text
    pantalla = client.get(_bolsa(g)).text
    assert reverse("compras:pedir_a_la_bolsa", args=[g.obra.pk]) in pantalla

    respuesta = client.post(
        reverse("compras:pedir_a_la_bolsa", args=[g.obra.pk]),
        {
            "descripcion": "Guantes de carnaza",
            "unidad": "par",
            "cantidad": "12",
            "bolsa": "obra",
            "nota": "",
        },
    )

    assert respuesta.status_code == 302
    articulo = ArticuloDeLaBolsa.objects.get()
    assert (articulo.pedido_por, articulo.cantidad, articulo.bolsa) == (
        g.residente,
        D("12"),
        "obra",
    )
    pantalla = client.get(respuesta.url).text
    assert "B-1" in pantalla and "Guantes de carnaza" in pantalla


def test_un_articulo_sin_unidad_no_se_pide(client, g):
    client.force_login(g.residente)

    respuesta = client.post(
        reverse("compras:pedir_a_la_bolsa", args=[g.obra.pk]),
        {"descripcion": "Guantes", "unidad": "", "cantidad": "12"},
    )

    assert respuesta.status_code == 200
    assert not ArticuloDeLaBolsa.objects.exists()


def test_quien_no_debe_ver_montos_de_la_bolsa_no_los_ve_en_la_bolsa(client, g, pedidos):
    pedidos[g.obra.pk] = COMPROMETIDO
    bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    control = crear_usuario("control-2")
    asignar(control, "control-de-obra", g.obra)

    for quien_ve in (g.compras, g.direccion):
        client.force_login(quien_ve)
        pantalla = client.get(_bolsa(g))
        assert muestra_monto(pantalla, TOTAL)
        assert muestra_monto(pantalla, COMPROMETIDO)
    for quien_no in (g.residente, control):
        client.force_login(quien_no)
        pantalla = client.get(_bolsa(g))
        assert pantalla.status_code == 200
        assert "Guantes" in pantalla.text
        assert not muestra_monto(pantalla, TOTAL)
        assert not muestra_monto(pantalla, COMPROMETIDO)


MENOS = "\N{MINUS SIGN}"


@pytest.mark.parametrize(
    ("comprometido", "disponible", "rebasada"),
    [
        ("1624.40288", f"{MENOS}$1,250.00", True),
        ("374.40288", "$0.00", False),  # borde: ni un centavo más
        ("374.41", f"{MENOS}$0.01", True),  # un centavo real de más
        # Menos de medio centavo bajo el total al centavo ($374.40): no la rebasa. Con el total
        # sin redondear, el disponible sería -0.00012 y la rebasaría.
        ("374.403", "$0.00", False),
        ("374.404", "$0.00", False),
        # Medio centavo bajo cero con el total ya en $374.40: -0.005 es -$0.01, y la rebasa. Con
        # el total sin redondear, el disponible sería -0.00212 y saldría «$0.00».
        ("374.405", f"{MENOS}$0.01", True),
        # Medio centavo sobre cero: 0.005 es $0.01. Se redondea la resta; redondeando antes lo
        # comprometido (a 374.40), el disponible saldría «$0.00».
        ("374.395", "$0.01", False),
        ("124.40288", "$250.00", False),  # control
    ],
)
def test_el_disponible_lleva_el_signo_antes_del_peso(
    client, g, pedidos, comprometido, disponible, rebasada
):
    pedidos[g.obra.pk] = D(comprometido)

    for quien_ve in (g.compras, g.direccion):
        client.force_login(quien_ve)
        html = client.get(_bolsa(g)).text

        assert texto(elemento(html, "[data-disponible]")) == f"Disponible {disponible}"
        al_lado = texto(elemento(html, "[data-disponible-al-lado]"))
        assert al_lado == disponible + (" (rebasada)" if rebasada else "")
        assert [texto(e) for e in elementos(html, "[data-rebasada]")] == (
            ["Rebasada"] if rebasada else []
        )
        assert "$-" not in html


def test_quien_no_ve_montos_de_la_bolsa_no_ve_el_disponible_rebasado(client, g, pedidos):
    pedidos[g.obra.pk] = D("1624.40288")
    bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    control = crear_usuario("control-2")
    asignar(control, "control-de-obra", g.obra)

    for quien_no in (g.residente, control):
        client.force_login(quien_no)
        html = client.get(_bolsa(g)).text
        assert texto(elemento(html, "#lo-pedido")) == "Lo pedido 1"  # la pantalla sí abre
        assert "Guantes de carnaza" in elemento(html, "#contenido")  # lo que pidió, sí
        assert not elementos(html, "[data-disponible]")
        assert not elementos(html, "[data-disponible-al-lado]")
        assert not elementos(html, "[data-rebasada]")
        assert "Rebasada" not in html
        assert "1,250.00" not in html
        assert "374.40" not in html
    # Control: compras sí lo ve, con su etiqueta.
    client.force_login(g.compras)
    html = client.get(_bolsa(g)).text
    assert texto(elemento(html, "[data-disponible]")) == f"Disponible {MENOS}$1,250.00"
    assert [texto(e) for e in elementos(html, "[data-rebasada]")] == ["Rebasada"]


@pytest.mark.parametrize(
    "comprometido",
    [
        "100.40288",  # 374.40 - 100.40288 = 273.99712, al centavo
        # 374.40 - 100.39788 = 274.00212, al centavo. Con el total sin redondear, el disponible
        # sería 274.005, que se lee «$274.01».
        "100.39788",
    ],
)
def test_compras_ve_el_total_de_la_bolsa_al_centavo(client, g, pedidos, comprometido):
    pedidos[g.obra.pk] = D(comprometido)
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$374.40"
    assert texto(elemento(html, "[data-disponible]")) == "Disponible $274.00"


def test_el_desglose_del_total_dice_el_tipo_de_cada_presupuesto(client, g):
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    de_cada_insumo = [texto(celda) for celda in elementos(html, "[data-del-presupuesto]")]
    assert de_cada_insumo == [f"{g.presupuesto.nombre} · Vivienda"]


def test_quien_no_debe_ver_montos_de_la_bolsa_no_ve_la_herramienta_en_porcentaje(client, g):
    # En la explosión de la raíz, la herramienta menor es la bolsa del presupuesto.
    raiz = renglon_de_opus(g.presupuesto, 1)  # la raíz del sintético
    url = reverse("presupuesto:explosion", args=[g.presupuesto.pk, raiz.pk])
    cemento = D("39121.22")  # 3 edificios × 13,040.408

    client.force_login(g.compras)
    pantalla = client.get(url)
    assert muestra_monto(pantalla, HERRAMIENTA.quantize(D("0.01")))
    assert muestra_monto(pantalla, D("53691.74"))  # el importe de todo

    client.force_login(g.residente)
    pantalla = client.get(url)
    assert muestra_monto(pantalla, cemento)  # sí ve costos
    assert "Herramienta menor" in pantalla.text
    assert not muestra_monto(pantalla, HERRAMIENTA.quantize(D("0.01")))
    assert not muestra_monto(pantalla, D("53691.74"))  # restándole todo lo demás daría la bolsa


def test_la_pantalla_ofrece_lo_que_otra_app_le_registra_a_quien_esa_app_se_lo_da(
    client, g, monkeypatch
):
    def a_direccion(usuario, obra):
        return f"/otra-app/{obra.pk}/" if usuario == g.direccion else None

    # Solo esta: las que registren las apps de arriba las vigilan sus propias pruebas.
    monkeypatch.setattr(bolsa, "OTRAS_LIGAS", {"Otra pantalla": a_direccion})

    client.force_login(g.direccion)
    (liga,) = elementos(client.get(_bolsa(g)).text, "[data-otra-liga]")
    assert f'href="/otra-app/{g.obra.pk}/"' in liga
    assert "Otra pantalla" in liga

    client.force_login(g.residente)
    html = client.get(_bolsa(g)).text
    assert "Lo pedido" in elemento(html, "#contenido")
    assert elementos(html, "[data-otra-liga]") == []


def test_compras_rechaza_y_quien_pidio_cancela_desde_la_bolsa(client, g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))

    client.force_login(g.compras)
    pantalla = client.get(_bolsa(g)).text
    assert reverse("compras:rechazar_articulo", args=[guantes.pk]) in pantalla
    assert reverse("compras:cancelar_articulo", args=[guantes.pk]) not in pantalla
    client.post(reverse("compras:rechazar_articulo", args=[guantes.pk]), {"motivo": "Hay"})

    client.force_login(g.residente)
    pantalla = client.get(_bolsa(g)).text
    assert reverse("compras:rechazar_articulo", args=[casco.pk]) not in pantalla
    client.post(reverse("compras:cancelar_articulo", args=[casco.pk]), {"motivo": "Ya no"})
    assert (
        client.post(
            reverse("compras:rechazar_articulo", args=[casco.pk]), {"motivo": "x"}
        ).status_code
        == 403
    )

    guantes.refresh_from_db()
    casco.refresh_from_db()
    assert (guantes.estado, casco.estado) == (EstadoDeRenglon.RECHAZADO, EstadoDeRenglon.CANCELADO)


def test_la_bolsa_nombra_con_su_nombre_a_quien_rechazo_y_a_quien_cancelo(client, g):
    nombrar(g.compras, "Mariana", "Quiñones Leal")
    nombrar(g.residente, "Ana Sofía", "Treviño Morales")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    bolsa.pedir(g.residente, g.obra, "Botas", "par", D("2"))  # sigue por pedir
    bolsa.rechazar(g.compras, guantes, "Hay guantes en el almacén")
    bolsa.cancelar(g.residente, casco, "Ya llegaron del otro frente")

    client.force_login(g.compras)
    resueltos = [texto(r) for r in elementos(client.get(_bolsa(g)).text, "[data-resuelto]")]

    # Del más reciente al más viejo: el casco (B-2) y luego los guantes (B-1); las botas no.
    assert len(resueltos) == 2
    assert resueltos[0].startswith("Canceló Ana Sofía Treviño Morales (residente) · ")
    assert resueltos[1].startswith("Rechazó Mariana Quiñones Leal (compras) · ")


def test_rechazar_en_la_bolsa_pide_abrirla(client, g):
    """Rechazar renglones no abre la bolsa: quien solo rechaza recibe 403; con ver la bolsa,
    rechaza."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    admin = crear_administrador("admin-de-la-bolsa")
    solo_rechaza = con_rol(
        admin, crear_usuario("solo-rechaza"), g.obra, Accion.RECHAZAR_REQUISICIONES
    )
    abre_y_rechaza = con_rol(
        admin,
        crear_usuario("abre-y-rechaza"),
        g.obra,
        Accion.VER_BOLSA,
        Accion.RECHAZAR_REQUISICIONES,
    )

    client.force_login(solo_rechaza)
    rechazar_guantes = reverse("compras:rechazar_articulo", args=[guantes.pk])
    assert client.post(rechazar_guantes, {"motivo": "Hay"}).status_code == 403

    client.force_login(abre_y_rechaza)
    rechazar_casco = reverse("compras:rechazar_articulo", args=[casco.pk])
    assert client.post(rechazar_casco, {"motivo": "Hay"}).status_code == 302

    guantes.refresh_from_db()
    casco.refresh_from_db()
    assert (guantes.estado, casco.estado) == (EstadoDeRenglon.POR_PEDIR, EstadoDeRenglon.RECHAZADO)


def test_quien_solo_pide_ve_solo_lo_suyo_y_quien_no_tiene_rol_no_entra(client, g):
    bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    solo_pide = crear_usuario("solo-pide")
    rol = Rol.objects.create(nombre="Solo pide", permisos=[Accion.EDITAR_REQUISICIONES])
    asignar_rol(g.direccion, solo_pide, rol, g.obra)
    bolsa.pedir(solo_pide, g.obra, "Botas", "par", D("1"))

    client.force_login(solo_pide)
    pantalla = client.get(_bolsa(g)).text
    assert "Botas" in pantalla and "Guantes" not in pantalla
    client.force_login(g.residente)
    assert "Botas" in client.get(_bolsa(g)).text  # ve requisiciones: ve todo
    client.force_login(crear_usuario("extrano"))
    assert client.get(_bolsa(g)).status_code == 403


def test_el_desglose_del_total_lista_los_presupuestos_en_el_orden_comun(client):
    """Spec #572: cada uno de los cuatro presupuestos trae su herramienta en porcentaje; el
    desglose los lista con la vivienda primero y en orden natural."""
    obra = crear_obra()
    de_los_cuatro_presupuestos(obra)
    # «Accesos» publica otra versión, con otra bolsa: la suma de los cuatro no es cuatro veces
    # la de uno.
    publicar_sintetico(obra, modificado_en_opus(respaldo=respaldo_de_los_cuatro("Accesos")))
    compras = crear_usuario("compras")
    asignar(compras, "compras", obra)
    client.force_login(compras)

    html = client.get(reverse("compras:bolsa", args=[obra.pk])).text

    del_presupuesto = [texto(celda) for celda in elementos(html, "[data-del-presupuesto]")]
    assert list(dict.fromkeys(del_presupuesto)) == [
        "Prototipo 2 · Vivienda",
        "Prototipo 10 · Vivienda",
        "Accesos · Urbanización",
        "Banquetas · Urbanización",
    ]
    # Control: el total es el de los cuatro, tres con la bolsa del sintético y «Accesos» con
    # la suya.
    total = (3 * HERRAMIENTA + HERRAMIENTA_MODIFICADA).quantize(D("0.01"))
    assert muestra_monto(elemento(html, "[data-total-de-la-bolsa]"), total)


# La nota del redondeo (#168; #128, punto 1): la pantalla la decide con lo que pinta, el importe
# de cada insumo al centavo en «De dónde sale el total», contra el total. No por presupuesto, que
# es lo que pinta el reporte de la bolsa.
NOTA_DEL_REDONDEO = (
    "Cada importe se redondea al centavo por separado y el total se redondea una sola vez, por "
    "eso pueden diferir por unos centavos."
)


def _importes_del_desglose(html) -> list[str]:
    importes = elementos(elemento(html, "[data-desglose]"), "[data-etiqueta=Importe]")
    return [texto(importe) for importe in importes]


def _nota_del_desglose(html) -> str:
    return texto(elemento(elemento(html, "[data-desglose]"), "[data-nota-del-redondeo]"))


def _de_compras(obra):
    compras = crear_usuario("compras")
    asignar(compras, "compras", obra)
    return compras


def test_si_los_importes_no_suman_el_total_lo_explica(client):
    g = con_dos_presupuestos()
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert _nota_del_desglose(html) == NOTA_DEL_REDONDEO
    # Ninguna cifra cambia: 374.40 y 374.40 contra 748.81.
    assert _importes_del_desglose(html) == ["374.40", "374.40"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$748.81"


def test_si_los_importes_de_un_solo_presupuesto_no_suman_el_total_lo_explica(client):
    """Un presupuesto con dos insumos: 624.00 + 249.60 = 873.60 contra «Total $873.61» (de
    873.60672). Por presupuesto cuadraría: con uno solo, su subtotal es el total."""
    obra = crear_obra("Cumbres")
    publicar_sintetico(obra, urbanizacion_con_equipo_de_seguridad())
    client.force_login(_de_compras(obra))

    html = client.get(reverse("compras:bolsa", args=[obra.pk])).text

    assert _nota_del_desglose(html) == NOTA_DEL_REDONDEO
    assert _importes_del_desglose(html) == ["624.00", "249.60"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$873.61"


def test_se_juzgan_los_importes_que_se_ven_no_los_presupuestos(client):
    """Dos presupuestos, uno con dos insumos: 374.40 + 624.00 + 249.60 = 1,248.00 contra
    «Total $1,248.01» (de 1,248.0096). Por presupuesto cuadraría: 374.40 + 873.61."""
    g = arboleda(obra="Cumbres")
    publicar_sintetico(g.obra, urbanizacion_con_equipo_de_seguridad())
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert _nota_del_desglose(html) == NOTA_DEL_REDONDEO
    assert _importes_del_desglose(html) == ["374.40", "624.00", "249.60"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$1,248.01"


def test_si_los_importes_suman_el_total_no_sale_la_nota_aunque_por_presupuesto_no(
    client, monkeypatch
):
    """0.01 + 0.01 + 0.00 = 0.02, el total (de 0.016). Por presupuesto no cuadraría: el primero
    (0.006 + 0.006 = 0.012) se pintaría 0.01, y el segundo (0.004), 0.00."""
    g = con_dos_presupuestos()
    real = bolsa.de(g.obra)
    del_primero, del_segundo = real.herramientas
    herramientas = [
        replace(del_primero, importe=D("0.006")),
        replace(del_primero, importe=D("0.006")),
        replace(del_segundo, importe=D("0.004")),
    ]
    monkeypatch.setattr(bolsa, "de", lambda obra: replace(real, herramientas=herramientas))
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert "data-nota-del-redondeo" not in html
    assert NOTA_DEL_REDONDEO not in html
    # Control: el desglose y el total salen.
    assert _importes_del_desglose(html) == ["0.01", "0.01", "0.00"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$0.02"


def test_si_los_importes_suman_de_mas_que_el_total_tambien_lo_explica(client, monkeypatch):
    """El dato del ticket #168, dos presupuestos de 374.405. La mitad sube: cada uno se pinta
    374.41 (no 374.40) y suman 748.82, un centavo de más que el total, que es 748.81 justo."""
    g = con_dos_presupuestos()
    real = bolsa.de(g.obra)
    de_374_405 = [replace(h, importe=D("374.405")) for h in real.herramientas]
    monkeypatch.setattr(bolsa, "de", lambda obra: replace(real, herramientas=de_374_405))
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert _nota_del_desglose(html) == NOTA_DEL_REDONDEO
    assert _importes_del_desglose(html) == ["374.41", "374.41"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$748.81"


def test_si_los_importes_suman_el_total_no_sale_la_nota_del_redondeo(client):
    g = con_dos_presupuestos_que_suman()
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert "data-nota-del-redondeo" not in html
    assert NOTA_DEL_REDONDEO not in html
    # Control: el desglose trae los dos presupuestos, un insumo de cada uno, y sus importes suman
    # el total: 249.60 + 374.40 = 624.00 (de 624.0048).
    del_presupuesto = [texto(celda) for celda in elementos(html, "[data-del-presupuesto]")]
    assert del_presupuesto == [
        "Arboleda sintético · Vivienda",
        "Urbanización sintética · Urbanización",
    ]
    assert _importes_del_desglose(html) == ["249.60", "374.40"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$624.00"


def test_con_un_solo_presupuesto_cuyo_importe_es_el_total_no_sale_la_nota(client, g):
    client.force_login(g.compras)

    html = client.get(_bolsa(g)).text

    assert "data-nota-del-redondeo" not in html
    assert NOTA_DEL_REDONDEO not in html
    # Control: el desglose sí sale, y su importe es el total.
    assert "HE-MEN" in elemento(html, "[data-desglose]")
    assert _importes_del_desglose(html) == ["374.40"]
    assert texto(elemento(html, "[data-total-de-la-bolsa]")) == "$374.40"


def test_quien_no_ve_los_montos_no_ve_la_nota_del_redondeo(client):
    g = con_dos_presupuestos()
    client.force_login(g.residente)

    pantalla = client.get(_bolsa(g))

    # Control: la página sí salió; con compras, la misma obra trae la nota (la primera prueba).
    assert pantalla.status_code == 200
    assert "Lo pedido" in elemento(pantalla.text, "#contenido")
    assert "data-nota-del-redondeo" not in pantalla.text
    assert NOTA_DEL_REDONDEO not in pantalla.text
