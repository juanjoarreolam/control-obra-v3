"""Pantallas del inventario inicial: el almacenista lo abre desde las existencias, lo captura en
el celular como un conteo físico y lo envía a autorizar; lo autoriza quien autoriza ajustes.
Abrir, capturar y enviar piden `EDITAR_ALMACEN`; lo ve quien ve el almacén o los ajustes; los
importes, solo con `VER_COSTOS`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import conteos, libro
from almacen.models import Conteo, EstadoDeConteo
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

MONTO = D("987654.32")


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def direccion(arboleda):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", arboleda)
    return usuario


@pytest.fixture
def compras(arboleda):
    usuario = crear_usuario("compras")
    asignar(usuario, "compras", arboleda)
    return usuario


def _texto(respuesta) -> str:
    return " ".join(respuesta.content.decode().split())


def _existencias(arboleda) -> str:
    return reverse("almacen:existencias", args=[arboleda.pk])


def _abrir(arboleda) -> str:
    return reverse("almacen:inventario_inicial", args=[arboleda.pk])


def test_el_almacenista_lo_abre_desde_las_existencias_lo_captura_y_lo_autoriza_direccion(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "50", clave="MAT-CEM")
    arena = _insumo(arboleda, "MAT-ARE", "m3")
    client.force_login(almacenista)

    antes = client.get(_existencias(arboleda)).content.decode()
    abierto = client.post(_abrir(arboleda))
    conteo = conteos.inventario_inicial(arboleda)
    client.post(reverse("almacen:agregar_al_conteo", args=[conteo.pk]), {"insumo": arena.pk})
    captura = client.get(abierto.url).content.decode()
    renglones = {r.insumo_id: r.pk for r in conteo.renglones.all()}
    enviado = client.post(
        abierto.url,
        {f"c-{renglones[cemento.pk]}": "30", f"c-{renglones[arena.pk]}": "4", "accion": "terminar"},
        follow=True,
    )
    client.force_login(direccion)
    client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]))
    client.force_login(almacenista)
    despues = client.get(_existencias(arboleda)).content.decode()

    assert "Hacer el inventario inicial" in elemento(antes, "[data-abrir-inventario]")
    assert abierto.url == reverse("almacen:conteo", args=[conteo.pk])
    assert "Enviar a autorizar" in elemento(captura, "[data-terminar]")
    assert "Cerrar el inventario inicial" not in captura
    pantalla = enviado.content.decode()
    assert mensajes(pantalla) == ["Se envió el inventario inicial. Falta que lo autoricen."]
    assert "Consumo previo 20 ton" in texto(elemento(pantalla, f"#insumo-{cemento.pk}"))
    assert "Sobrante 4 m3" in texto(elemento(pantalla, f"#insumo-{arena.pk}"))
    assert libro.existencias(arboleda) == {cemento.pk: D("30"), arena.pk: D("4")}
    assert "Inventario inicial del" in texto(elemento(despues, "[data-inventario-hecho]"))
    # Ya autorizado, no se ofrece seguirlo: el formulario es el único que lleva a abrirlo.
    assert "Seguir el inventario inicial" not in despues and _abrir(arboleda) not in despues


def test_no_se_envia_con_renglones_vacios(client, arboleda, almacenista):
    _con_existencia(arboleda, almacenista, "50")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]), {"accion": "terminar"}, follow=True
    )

    assert "Falta contar: Insumo MAT-CEM (0 si no hay)" in _texto(respuesta)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.CAPTURANDO


def test_abrir_otra_vez_lleva_al_que_se_captura(client, arboleda, almacenista):
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    client.force_login(almacenista)

    respuesta = client.post(_abrir(arboleda))

    assert respuesta.url == reverse("almacen:conteo", args=[conteo.pk])
    assert "Seguir el inventario inicial" in _texto(client.get(_existencias(arboleda)))


def test_una_vez_autorizado_no_se_abre_otro(client, arboleda, almacenista):
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.agregar(conteo.creado_por, conteo, _insumo(arboleda))
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("3"))
    hacer_inventario_inicial(almacenista, conteo)
    client.force_login(almacenista)

    respuesta = client.post(_abrir(arboleda), follow=True)

    assert "ya tiene su inventario inicial" in _texto(respuesta)
    assert list(Conteo.objects.filter(obra=arboleda, inicial=True)) == [conteo]


def test_quien_no_edita_el_almacen_no_lo_abre_ni_lo_captura_pero_lo_ve(
    client, arboleda, almacenista, direccion, compras
):
    _con_existencia(arboleda, almacenista, "50")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    url = reverse("almacen:conteo", args=[conteo.pk])

    for usuario in (direccion, compras):
        client.force_login(usuario)
        pantalla = _texto(client.get(_existencias(arboleda)))
        # Lo ve capturándose, pero no se le ofrece seguirlo: el formulario es el único que
        # lleva a abrirlo.
        assert "El inventario inicial se está capturando." in pantalla
        assert "Seguir el inventario inicial" not in pantalla and _abrir(arboleda) not in pantalla
        assert client.post(_abrir(arboleda)).status_code == 403
        assert client.post(url, {"accion": "terminar"}).status_code == 403
        agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])
        assert client.get(agregar).status_code == 403
        descartar = reverse("almacen:descartar_conteo", args=[conteo.pk])
        assert client.post(descartar).status_code == 403
        assert client.get(url).status_code == 200


def test_el_almacenista_lo_descarta_y_vuelve_a_las_existencias(client, arboleda, almacenista):
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    client.force_login(almacenista)

    respuesta = client.post(reverse("almacen:descartar_conteo", args=[conteo.pk]))

    assert respuesta.url == _existencias(arboleda)
    assert conteos.inventario_inicial(arboleda) is None


def test_quien_no_debe_ver_montos_no_los_ve_en_el_inventario_inicial(
    client, arboleda, almacenista, compras
):
    cemento = _con_existencia(arboleda, almacenista, "2", str(MONTO))
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=cemento), D("1"))
    conteos.terminar(almacenista, conteo)
    url = reverse("almacen:conteo", args=[conteo.pk])

    client.force_login(compras)
    assert muestra_monto(client.get(url), MONTO)
    client.force_login(almacenista)
    assert not muestra_monto(client.get(url), MONTO)


def test_si_al_autorizar_ya_no_alcanza_la_existencia_se_dice_y_sigue_por_autorizar(
    client, arboleda, almacenista, direccion
):
    """Lo que salió entre la captura y la autorización se descuenta aparte: si ya no alcanza
    para el consumo previo, el libro lo rechaza y la pantalla lo dice."""
    cemento = _con_existencia(arboleda, almacenista, "50")
    conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("10"))
    conteos.terminar(almacenista, conteo)
    libro.registrar_salida(cemento, Cantidad(D("45")), origen=arboleda, quien=almacenista)
    client.force_login(direccion)

    respuesta = client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]), follow=True)

    assert "Insumo MAT-CEM: Sale más de la existencia: hay 5 ton." in _texto(respuesta)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR


def test_el_inventario_inicial_dice_que_lo_que_sobra_de_las_compras_previas_era_de_ellas(
    client, arboleda, almacenista
):
    client.force_login(almacenista)

    inicial = client.get(client.post(_abrir(arboleda)).url).content.decode()
    conteos.descartar(conteos.inventario_inicial(arboleda))
    fisico = client.get(reverse("almacen:conteo", args=[conteos.crear(almacenista, arboleda).pk]))

    assert " ".join(elemento(inicial, "[data-instrucciones-del-conteo]").split()) == (
        '<p class="tenue" data-instrucciones-del-conteo>Cuenta lo que hay en el almacén y anótalo, '
        "0 si no hay. Al autorizarse, las existencias quedan como las cuentes: lo que falte contra "
        "lo registrado se toma como consumo previo al conteo y lo que sobre entra al precio de las "
        "compras previas. Si el insumo tiene compras previas, lo que sobre era de ellas: el "
        "reporte de costo se lo descuenta y lo cuenta cuando salga. Se hace una sola vez: desde "
        "entonces toda salida se registra.</p>"
    )
    # El conteo físico sigue con lo suyo.
    assert " ".join(
        elemento(fisico.content.decode(), "[data-instrucciones-del-conteo]").split()
    ) == (
        '<p class="tenue" data-instrucciones-del-conteo>Cuenta lo que hay y anótalo, 0 si no hay. '
        "Las diferencias contra lo registrado se calculan al enviarlo.</p>"
    )
