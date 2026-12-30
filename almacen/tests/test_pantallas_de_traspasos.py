"""Pantallas de traspasos: enviar desde el almacén de origen, ver lo que está en tránsito desde
las dos obras y recibir en el destino con lo que llegó."""

import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import almacenes, libro, traspasos, unidades
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.capturas import botones_de_maximo, capturas, topes
from tests.elementos import elemento
from tests.enviados import IDS, NO_SE_LEEN
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def obras():
    return crear_obra(), crear_obra("Alameda")


@pytest.fixture
def de_arboleda(obras):
    """El almacenista de Arboleda, sin ningún rol en Alameda."""
    usuario = crear_usuario("almacenista-arboleda")
    asignar(usuario, "almacenista", obras[0])
    return usuario


@pytest.fixture
def de_alameda(obras):
    """El almacenista de Alameda, sin ningún rol en Arboleda."""
    usuario = crear_usuario("almacenista-alameda")
    asignar(usuario, "almacenista", obras[1])
    return usuario


def _texto(respuesta) -> str:
    return _texto_de(respuesta.content.decode())


def _texto_de(html: str) -> str:
    return " ".join(html.split())


def _cemento(obra, quien, toneladas="3", costo="4000"):
    cemento = _insumo(obra)
    libro.registrar_entrada(
        cemento, Cantidad(D(toneladas)), costo_unitario=D(costo), origen=obra, quien=quien
    )
    return cemento


def _enviado(obras, quien, toneladas="2", costo="4000"):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, quien, costo=costo)
    return traspasos.enviar(quien, arboleda, alameda, [traspasos.PorEnviar(cemento, D(toneladas))])


def _consultas(client, url) -> tuple[int, str]:
    """Cuántas consultas hace la página de `url` y su HTML. La caché de tipos de contenido arranca
    vacía en cada lectura, para que las dos paguen lo mismo."""
    ContentType.objects.clear_cache()
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    return len(consultas.captured_queries), respuesta.content.decode()


def test_enviar_a_otro_almacen_consulta_lo_mismo_con_mas_insumos_y_unidades(
    client, obras, de_arboleda
):
    """Lo que acepta el almacén en cada unidad (el tope del aviso) es una cuenta, sin consultas:
    con uno y con cinco insumos, de dos unidades cada uno, la página consulta lo mismo (revisión de
    #781, S7)."""
    arboleda, _ = obras
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])

    def con_dos_unidades(clave: str) -> None:
        insumo = _insumo(arboleda, clave=clave)
        libro.registrar_entrada(
            insumo, Cantidad(D("3")), costo_unitario=D("4000"), origen=arboleda, quien=de_arboleda
        )
        unidades.definir(de_arboleda, insumo, "saco", D("0.05"))
        unidades.definir(de_arboleda, insumo, "kilo", D("0.001"))

    con_dos_unidades("MAT-1")
    con_uno, _ = _consultas(client, url)
    for clave in ("MAT-2", "MAT-3", "MAT-4", "MAT-5"):
        con_dos_unidades(clave)
    con_cinco, html = _consultas(client, url)

    assert con_cinco == con_uno
    # Control: la página sí trae los cinco insumos, cada uno en la de Opus y en sus dos unidades.
    assert [[u["nombre"] for u in captura] for captura in capturas(html)] == [
        ["ton", "kilo", "saco"]
    ] * 5


def test_el_almacenista_de_origen_envia_a_una_obra_en_la_que_no_tiene_rol(
    client, obras, de_arboleda
):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    saco = unidades.definir(de_arboleda, cemento, "saco", D("0.05"))
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])
    assert "Alameda" in client.get(url).content.decode()

    respuesta = client.post(
        url,
        {
            **envio_al_abrir(client, url),
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{cemento.pk}": "20",
            f"unidad-{cemento.pk}": saco.pk,
            "nota": "Para la losa",
        },
        follow=True,
    )

    assert respuesta.status_code == 200
    assert libro.existencia(cemento) == D("2")
    (traspaso,) = traspasos.en_transito(arboleda)
    assert traspaso.destino == alameda
    assert "En tránsito" in _texto(respuesta)
    assert "20 saco" in _texto(respuesta)


def test_el_envio_trae_la_existencia_y_el_maximo_de_cada_insumo_en_cada_unidad(
    client, obras, de_arboleda
):
    arboleda, _ = obras
    cemento = _cemento(arboleda, de_arboleda)
    saco = unidades.definir(de_arboleda, cemento, "saco", D("0.05"))
    arena = _insumo(arboleda, clave="MAT-ARE", unidad="m3")
    libro.registrar_entrada(
        arena, Cantidad(D("1.5")), costo_unitario=D("300"), origen=arboleda, quien=de_arboleda
    )
    client.force_login(de_arboleda)

    pagina = client.get(reverse("almacen:enviar_traspaso", args=[arboleda.pk])).content.decode()

    assert [
        [(u["opcion"], u["tope"], u["cifra"], u["opus"]) for u in c] for c in capturas(pagina)
    ] == [
        [("", "1.5", "1.5", "")],  # por descripción: «Insumo MAT-ARE» primero
        [("", "3", "3", ""), (str(saco.pk), "60", "60", "= 3 ton de Opus")],
    ]
    assert botones_de_maximo(pagina) == 2


def test_el_envio_avisa_contra_lo_que_acepta_el_almacen_y_60_piezas_se_envian(
    client, obras, de_arboleda
):
    """10 M2 de piso con «1 PZA = 0.1666666667 M2»: 60 PZA son 10.000000002 M2 y se llevan la
    existencia. Lo que acepta el almacén en PZA es 60.000049988 (el máx, hacia abajo, es
    59.999999988), y el aviso dice «60 PZA»."""
    arboleda, alameda = obras
    piso = _insumo(arboleda, clave="MAT-PIS", unidad="M2")
    libro.registrar_entrada(
        piso, Cantidad(D("10")), costo_unitario=D("300"), origen=arboleda, quien=de_arboleda
    )
    pza = unidades.definir(de_arboleda, piso, "PZA", D("0.1666666667"))
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])

    (en_unidades,) = capturas(client.get(url).content.decode())
    respuesta = client.post(
        url,
        {
            **envio_al_abrir(client, url),
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{piso.pk}": "60",
            f"unidad-{piso.pk}": pza.pk,
        },
    )

    en_m2, en_piezas = en_unidades
    assert (en_m2["tope"], en_m2["acepta"]) == ("10", "10")
    assert en_piezas["tope"] == "59.999999988"
    assert en_piezas["acepta"] == "60.000049988"
    assert en_piezas["aviso"] == "Rebasa la existencia: 60 PZA = 10 M2 de Opus."
    assert respuesta.status_code == 302
    assert libro.existencia(piso) == 0


def test_con_un_factor_minimo_enviar_a_otro_almacen_abre(client, obras, de_arboleda):
    """«1 mg = 0.000000001 TON», un error de dedo, con 10 TON de varilla: «Enviar a otro almacén»
    abre, y en mg su máx son los 10,000,000,000 mg de la existencia, y lo que acepta el almacén, a
    los 10 decimales del campo, 0.0000499999 mg más."""
    arboleda, _ = obras
    varilla = _insumo(arboleda, clave="MAT-VAR", unidad="TON", descripcion="Varilla")
    libro.registrar_entrada(
        varilla, Cantidad(D("10")), costo_unitario=D("20000"), origen=arboleda, quien=de_arboleda
    )
    unidades.definir(de_arboleda, varilla, "mg", D("0.000000001"))
    client.force_login(de_arboleda)

    respuesta = client.get(reverse("almacen:enviar_traspaso", args=[arboleda.pk]))

    assert respuesta.status_code == 200
    (en_unidades,) = capturas(respuesta.content.decode())
    assert [(u["nombre"], u["tope"], u["acepta"]) for u in en_unidades] == [
        ("TON", "10", "10"),
        ("mg", "10000000000", "10000000000.0000499999"),
    ]


# El pk que manda el navegador (tarjeta 10 de la revisión del 9 dic 2026).


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_el_campo_de_un_insumo_que_no_es_un_pk_se_ignora_al_enviar(
    client, obras, de_arboleda, malo
):
    """`cantidad-<pk>` con un pk que no se lee no es un insumo que el formulario mostró: se
    ignora, como el de un insumo de otra obra (antes, error 500 con «²»)."""
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])
    datos = {
        **envio_al_abrir(client, url),
        "almacen": almacenes.de(alameda).pk,
        f"cantidad-{cemento.pk}": "2",
        f"cantidad-{malo}": "5",
    }

    # Codificado como lo manda el formulario (sin `enctype`): el multipart del cliente de pruebas
    # no deja pasar un nombre de campo de 4,301 cifras.
    respuesta = client.post(
        url,
        urlencode(datos, doseq=True),
        content_type="application/x-www-form-urlencoded",
    )

    assert respuesta.status_code == 302
    assert libro.existencia(cemento) == D("1")


def test_enviar_el_maximo_no_se_rechaza(client, obras, de_arboleda):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda, toneladas="3.1")
    bulto = unidades.definir(de_arboleda, cemento, "bulto", D("0.0166666667"))
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])

    (maximos,) = topes(client.get(url).content.decode())
    respuesta = client.post(
        url,
        {
            **envio_al_abrir(client, url),
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{cemento.pk}": maximos[str(bulto.pk)],
            f"unidad-{cemento.pk}": bulto.pk,
        },
    )

    assert respuesta.status_code == 302
    assert D(0) <= libro.existencia(cemento) < D("0.0166666667")


def test_enviar_mas_de_la_existencia_se_rechaza_en_la_pantalla(client, obras, de_arboleda):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])

    respuesta = client.post(
        url,
        {
            **envio_al_abrir(client, url),
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{cemento.pk}": "5",
        },
    )

    assert respuesta.status_code == 200
    assert "Sale más de la existencia" in _texto(respuesta)
    assert not traspasos.del_almacen_de(arboleda).exists()


def test_un_insumo_capturado_que_se_quedo_sin_existencia_rechaza_todo_el_envio(
    client, obras, de_arboleda
):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    varilla = _insumo(arboleda, clave="MAT-VAR")
    libro.registrar_entrada(
        varilla, Cantidad(D("10")), costo_unitario=D("20"), origen=arboleda, quien=de_arboleda
    )
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])
    formulario = envio_al_abrir(client, url)
    assert f"cantidad-{cemento.pk}" in formulario and f"cantidad-{varilla.pk}" in formulario
    # Entre abrir y enviar el formulario, el cemento se queda sin existencia.
    libro.registrar_salida(cemento, Cantidad(D("3")), origen=arboleda, quien=de_arboleda)

    respuesta = client.post(
        url,
        {
            **formulario,
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{cemento.pk}": "1",
            f"unidad-{cemento.pk}": "",
            f"cantidad-{varilla.pk}": "4",
            f"unidad-{varilla.pk}": "",
        },
    )

    assert respuesta.status_code == 200
    assert "Sale más de la existencia" in _texto(respuesta)
    assert not traspasos.del_almacen_de(arboleda).exists()
    assert libro.existencia(varilla) == D("10")
    assert libro.existencia(cemento) == 0


def test_sin_cambios_de_existencia_se_envian_todos_los_insumos_capturados(
    client, obras, de_arboleda
):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    varilla = _insumo(arboleda, clave="MAT-VAR")
    libro.registrar_entrada(
        varilla, Cantidad(D("10")), costo_unitario=D("20"), origen=arboleda, quien=de_arboleda
    )
    client.force_login(de_arboleda)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])

    respuesta = client.post(
        url,
        {
            **envio_al_abrir(client, url),
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{cemento.pk}": "1",
            f"unidad-{cemento.pk}": "",
            f"cantidad-{varilla.pk}": "4",
            f"unidad-{varilla.pk}": "",
        },
    )

    (traspaso,) = traspasos.en_transito(arboleda)
    assert respuesta.status_code == 302
    assert {(r.insumo, r.enviada) for r in traspasos.renglones(traspaso)} == {
        (cemento, D("1")),
        (varilla, D("4")),
    }
    assert libro.existencia(cemento) == D("2")
    assert libro.existencia(varilla) == D("6")


def test_quien_no_edita_el_almacen_de_origen_no_envia(client, obras, de_arboleda):
    """El residente ve el almacén de Arboleda (y sus traspasos), pero no lo edita."""
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    residente = crear_usuario("residente-arboleda")
    asignar(residente, "residente", arboleda)
    client.force_login(residente)
    url = reverse("almacen:enviar_traspaso", args=[arboleda.pk])

    lista = client.get(reverse("almacen:traspasos", args=[arboleda.pk]))
    formulario = client.get(url)
    envio = client.post(
        url,
        {
            "almacen": almacenes.de(alameda).pk,
            f"cantidad-{cemento.pk}": "1",
            f"unidad-{cemento.pk}": "",
        },
    )

    assert lista.status_code == 200
    assert (formulario.status_code, envio.status_code) == (403, 403)
    assert libro.existencia(cemento) == D("3")
    assert not traspasos.del_almacen_de(arboleda).exists()


def test_quien_no_tiene_rol_en_la_obra_de_origen_no_envia(client, obras, de_alameda):
    arboleda, alameda = obras

    client.force_login(de_alameda)

    assert client.get(reverse("almacen:enviar_traspaso", args=[alameda.pk])).status_code == 200
    assert client.get(reverse("almacen:enviar_traspaso", args=[arboleda.pk])).status_code == 403


def test_lo_que_esta_en_transito_lo_ven_las_dos_obras(client, obras, de_arboleda, de_alameda):
    traspaso = _enviado(obras, de_arboleda)
    detalle = reverse("almacen:traspaso", args=[traspaso.pk])

    for usuario, obra in ((de_arboleda, obras[0]), (de_alameda, obras[1])):
        client.force_login(usuario)
        lista = client.get(reverse("almacen:traspasos", args=[obra.pk])).content.decode()
        renglon = _texto_de(elemento(lista, f"[data-traspaso={traspaso.pk}]"))
        assert "En tránsito" in renglon
        assert detalle in renglon
        assert "2 ton" in _texto(client.get(detalle))


def test_quien_no_tiene_rol_en_ninguna_de_las_dos_obras_no_ve_el_traspaso(
    client, obras, de_arboleda
):
    traspaso = _enviado(obras, de_arboleda)
    de_nogales = crear_usuario("almacenista-nogales")
    asignar(de_nogales, "almacenista", crear_obra("Nogales"))

    client.force_login(de_nogales)

    assert client.get(reverse("almacen:traspaso", args=[traspaso.pk])).status_code == 403


def test_el_destino_recibe_menos_y_el_faltante_lo_ven_las_dos_obras(
    client, obras, de_arboleda, de_alameda
):
    traspaso = _enviado(obras, de_arboleda)
    (renglon,) = traspasos.renglones(traspaso)
    client.force_login(de_alameda)

    respuesta = client.post(
        reverse("almacen:recibir_traspaso", args=[traspaso.pk]),
        {f"recibida-{renglon.pk}": "1.5", "nota": "Medio bulto roto"},
        follow=True,
    )

    assert libro.existencia(renglon.insumo_destino) == D("1.5")
    assert "Faltó 0.5 ton" in _texto(respuesta)
    client.force_login(de_arboleda)
    assert "Faltó 0.5 ton" in _texto(client.get(reverse("almacen:traspaso", args=[traspaso.pk])))
    lista = _texto(client.get(reverse("almacen:traspasos", args=[obras[0].pk])))
    assert "con faltante" in lista


def test_el_origen_no_recibe_su_propio_envio(client, obras, de_arboleda):
    traspaso = _enviado(obras, de_arboleda)
    client.force_login(de_arboleda)

    respuesta = client.get(reverse("almacen:recibir_traspaso", args=[traspaso.pk]))

    assert respuesta.status_code == 403


@pytest.mark.parametrize("enviado", ["100", "50", "1200", "12.5"])
def test_al_recibir_el_campo_propone_lo_enviado_como_se_escribe(
    client, obras, de_arboleda, de_alameda, enviado
):
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda, toneladas="2000")
    traspaso = traspasos.enviar(
        de_arboleda, arboleda, alameda, [traspasos.PorEnviar(cemento, D(enviado))]
    )
    (renglon,) = traspaso.renglones.all()
    client.force_login(de_alameda)

    html = client.get(reverse("almacen:recibir_traspaso", args=[traspaso.pk])).content.decode()

    (campo,) = re.findall(rf'<input[^>]*name="recibida-{renglon.pk}"[^>]*>', html)
    assert re.search(r'value="([^"]*)"', campo)[1] == enviado


def test_el_insumo_que_el_destino_no_presupuesta_se_senala(client, obras, de_arboleda, de_alameda):
    traspaso = _enviado(obras, de_arboleda)
    client.force_login(de_alameda)

    respuesta = client.get(reverse("almacen:recibir_traspaso", args=[traspaso.pk]))

    assert "No está en los presupuestos de Alameda" in _texto(respuesta)


def test_quien_ve_costos_ve_el_importe_del_traspaso_y_el_almacenista_no(client, obras, de_arboleda):
    """2 ton a $98,765.43: el importe es $197,530.86."""
    traspaso = _enviado(obras, de_arboleda, toneladas="2", costo="98765.43")
    compras = crear_usuario("compras")
    asignar(compras, "compras", obras[0])
    url = reverse("almacen:traspaso", args=[traspaso.pk])

    (renglon,) = traspasos.renglones(traspaso)
    client.force_login(compras)
    con_costos = client.get(url).content.decode()
    client.force_login(de_arboleda)
    sin_costos = client.get(url).content.decode()

    assert muestra_monto(elemento(con_costos, "[data-importe]"), D("197530.86"))
    assert muestra_monto(elemento(con_costos, "[data-costo-promedio]"), D("98765.43"))
    assert "2 ton" in _texto_de(elemento(sin_costos, f"[data-renglon={renglon.pk}]"))
    assert not muestra_monto(sin_costos, D("197530.86"))
    assert not muestra_monto(sin_costos, D("98765.43"))


def test_una_recepcion_que_el_almacen_rechaza_muestra_el_motivo_con_lo_capturado(
    client, obras, de_arboleda, de_alameda
):
    # Una diezmilmillonésima de kilo son 1E-13 toneladas: en el almacén no entra nada.
    arboleda, alameda = obras
    cemento = _cemento(arboleda, de_arboleda)
    kilo = unidades.definir(de_arboleda, cemento, "kilo", D("0.001"))
    traspaso = traspasos.enviar(
        de_arboleda, arboleda, alameda, [traspasos.PorEnviar(cemento, D("100"), kilo)]
    )
    (renglon,) = traspasos.renglones(traspaso)
    client.force_login(de_alameda)

    respuesta = client.post(
        reverse("almacen:recibir_traspaso", args=[traspaso.pk]),
        {f"recibida-{renglon.pk}": "0.0000000001", "nota": "Casi nada"},
    )

    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert f"{cemento.descripcion}: La cantidad que entra debe ser mayor que cero." in html
    assert 'value="0.0000000001"' in html and "Casi nada" in html
    traspaso.refresh_from_db()
    assert traspaso.en_transito
