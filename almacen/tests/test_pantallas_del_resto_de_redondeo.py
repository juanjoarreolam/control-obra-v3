"""Un residuo de redondeo no es existencia: las pantallas del almacén dejan de listar el insumo
del que solo queda un resto (menos de una milmillonésima de su unidad de Opus) y siguen
listando el que tiene existencia, aunque sea chica."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import conteos, libro
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests.capturas import botones_de_maximo
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda")


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


def _insumo(obra, clave, descripcion, unidad):
    return Insumo.objects.create(
        obra=obra,
        clave=clave,
        descripcion=descripcion,
        unidad=unidad,
        tipo=1,
        naturaleza="Material",
        costo=D("100"),
    )


def _cemento(obra, quien, saldo="0.0000000001"):
    """El cemento gris: entraron 3,000 bulto y salieron, en la de Opus, 3,000 menos `saldo`."""
    cemento = _insumo(obra, "MAT-CEM", "Cemento gris", "bulto")
    libro.registrar_entrada(
        cemento, Cantidad(D("3000")), costo_unitario=D("250"), origen=obra, quien=quien
    )
    libro.registrar_salida(cemento, Cantidad(D("3000") - D(saldo)), origen=obra, quien=quien)
    return cemento


def _arena(obra, quien):
    """La arena, con 1 m3."""
    arena = _insumo(obra, "MAT-ARE", "Arena", "m3")
    libro.registrar_entrada(
        arena, Cantidad(D("1")), costo_unitario=D("300"), origen=obra, quien=quien
    )
    return arena


def test_existencias_lista_la_arena_y_no_el_cemento_en_residuo(client, arboleda, almacenista):
    cemento = _cemento(arboleda, almacenista)
    arena = _arena(arboleda, almacenista)
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:existencias", args=[arboleda.pk])).content.decode()

    (renglon,) = elementos(pagina, "[data-existencia]")
    assert renglon == elemento(pagina, f"#insumo-{arena.pk}")
    assert texto(elemento(renglon, "[data-cantidades]")) == "1 m3"
    assert f'data-existencia="{cemento.pk}"' not in pagina
    assert "Cemento gris" not in pagina


def test_existencias_lista_el_cemento_con_una_milmillonesima(client, arboleda, almacenista):
    cemento = _cemento(arboleda, almacenista, saldo="0.000000001")
    _arena(arboleda, almacenista)
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:existencias", args=[arboleda.pk])).content.decode()

    assert len(elementos(pagina, "[data-existencia]")) == 2
    renglon = elemento(pagina, f"#insumo-{cemento.pk}")
    assert "Cemento gris" in texto(renglon)
    assert texto(elemento(renglon, "[data-cantidades]")) == "0 bulto"


def test_que_sale_ofrece_la_arena_y_no_el_cemento(client, arboleda, almacenista):
    cemento = _cemento(arboleda, almacenista)
    arena = _arena(arboleda, almacenista)
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:nueva_salida", args=[arboleda.pk])).content.decode()

    (opcion,) = elementos(pagina, "[data-insumo]")
    assert opcion == elemento(pagina, f'[data-insumo="{arena.pk}"]')
    assert "Hay 1 m3" in texto(opcion)
    assert f"?insumo={cemento.pk}" not in pagina
    assert "Cemento gris" not in pagina


def test_contar_todo_el_almacen_trae_un_renglon_la_arena(client, arboleda, almacenista):
    _cemento(arboleda, almacenista)
    arena = _arena(arboleda, almacenista)
    client.force_login(almacenista)

    creado = client.post(reverse("almacen:nuevo_conteo", args=[arboleda.pk]), {"todos": "1"})

    conteo = conteos.abierto(arboleda)
    assert [r.insumo for r in conteo.renglones.all()] == [arena]
    captura = client.get(creado.url).content.decode()
    (renglon,) = elementos(captura, "[data-captura]")
    assert renglon == elemento(captura, f"#insumo-{arena.pk}")
    assert "Cemento gris" not in captura


def test_que_insumo_se_ajusta_ofrece_la_arena_y_no_el_cemento(client, arboleda, almacenista):
    cemento = _cemento(arboleda, almacenista)
    arena = _arena(arboleda, almacenista)
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:nuevo_ajuste", args=[arboleda.pk])).content.decode()

    (opcion,) = elementos(elemento(pagina, "[data-insumos]"), "[data-insumo]")
    assert f'data-insumo="{arena.pk}"' in opcion and "Arena" in texto(opcion)
    assert reverse("almacen:solicitar_ajuste", args=[cemento.pk]) not in pagina


def test_enviar_a_otro_almacen_trae_la_arena_y_no_el_cemento_ni_su_maximo(
    client, arboleda, almacenista
):
    crear_obra("Alameda")
    cemento = _cemento(arboleda, almacenista)
    _arena(arboleda, almacenista)
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:enviar_traspaso", args=[arboleda.pk])).content.decode()

    (renglon,) = elementos(pagina, "[data-captura]")
    assert "Arena" in texto(renglon) and "Hay 1 m3" in texto(renglon)
    assert botones_de_maximo(pagina) == 1
    assert f"cantidad-{cemento.pk}" not in pagina
    assert "Cemento gris" not in pagina
