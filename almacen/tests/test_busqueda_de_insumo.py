"""La búsqueda de insumo de «¿Qué insumo se ajusta?» y de «Agregar al conteo»: ofrece hasta 30
de los que se pueden ofrecer, avisa cuando hay más y, en el conteo, dice lo que ya se está
contando en vez de dar el insumo por inexistente."""

import re

import pytest
from django.urls import reverse

from almacen import conteos
from almacen.tests.test_ajustes import _con_existencia
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

HAY_MAS = "Hay más: escribe más letras."


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


def _tubos(obra, cuantos: int) -> list[Insumo]:
    """Los tubos 01 a `cuantos`, en el orden de su descripción. Se crean del último al primero y
    con la clave al revés de la descripción: ordenar por pk o por clave da otro orden."""
    del_ultimo_al_primero = [
        Insumo.objects.create(
            obra=obra,
            clave=f"MAT-TUB-{100 - n:02}",
            descripcion=f"Tubo PVC {n:02}",
            unidad="pza",
            tipo=TipoRecurso.MATERIAL,
            costo=10,
        )
        for n in range(cuantos, 0, -1)
    ]
    return del_ultimo_al_primero[::-1]


def _tuberos(obra, cuantos: int) -> list[Insumo]:
    """Mano de obra que casa con «tub» y va antes que los tubos por descripción: no se almacena."""
    return [
        Insumo.objects.create(
            obra=obra,
            clave=f"A-MO-{n:02}",
            descripcion=f"Tubero {n:02}",
            unidad="jor",
            tipo=TipoRecurso.MANO_DE_OBRA,
            costo=500,
        )
        for n in range(1, cuantos + 1)
    ]


def _ofrecidos(html: str) -> list[int]:
    """Los pk de los insumos que ofrece la lista, en su orden."""
    return [int(pk) for pk in re.findall(r'data-insumo="(\d+)"', elemento(html, "[data-insumos]"))]


def _texto(html: str, selector: str) -> str:
    return texto(elemento(html, selector))


def _pagina(client, url, buscado: str | None = None) -> str:
    return client.get(url, {"q": buscado} if buscado is not None else {}).content.decode()


def test_el_ajuste_de_inventario_ofrece_30_tubos_sin_tuberos_y_avisa_que_hay_mas(
    client, arboleda, almacenista
):
    tubos = _tubos(arboleda, 35)
    _tuberos(arboleda, 10)
    client.force_login(almacenista)

    html = _pagina(client, reverse("almacen:nuevo_ajuste", args=[arboleda.pk]), "tub")

    assert _ofrecidos(html) == [t.pk for t in tubos[:30]]
    assert _texto(html, "[data-hay-mas]") == HAY_MAS


def test_el_ajuste_de_inventario_con_30_tubos_los_ofrece_todos_sin_avisar_que_hay_mas(
    client, arboleda, almacenista
):
    tubos = _tubos(arboleda, 30)
    _tuberos(arboleda, 10)
    client.force_login(almacenista)

    html = _pagina(client, reverse("almacen:nuevo_ajuste", args=[arboleda.pk]), "tub")

    assert _ofrecidos(html) == [t.pk for t in tubos]
    assert "Hay más" not in html


def _material(obra, clave: str, descripcion: str) -> Insumo:
    return Insumo.objects.create(
        obra=obra,
        clave=clave,
        descripcion=descripcion,
        unidad="pza",
        tipo=TipoRecurso.MATERIAL,
        costo=10,
    )


def test_los_de_igual_descripcion_se_ofrecen_por_clave(client, arboleda, almacenista):
    # Los de cobre se crean B, A, C: ni al derecho ni al revés de como se crearon salen por
    # clave. Y la descripción manda sobre la clave: el de acero, de clave Z, va primero.
    cobre_b = _material(arboleda, "MAT-B", "Tubo de cobre")
    cobre_a = _material(arboleda, "MAT-A", "Tubo de cobre")
    cobre_c = _material(arboleda, "MAT-C", "Tubo de cobre")
    acero = _material(arboleda, "MAT-Z", "Tubo de acero")
    client.force_login(almacenista)

    html = _pagina(client, reverse("almacen:nuevo_ajuste", args=[arboleda.pk]), "tubo")

    assert _ofrecidos(html) == [acero.pk, cobre_a.pk, cobre_b.pk, cobre_c.pk]


def test_la_busqueda_casa_tambien_por_clave(client, arboleda, almacenista):
    """«ferr» no está en ninguna descripción: solo en la clave de la varilla."""
    varilla = _material(arboleda, "FERR-77", "Varilla corrugada")
    alambre = _material(arboleda, "FERR-12", "Alambre recocido")
    _material(arboleda, "MAT-CEM", "Cemento gris")
    conteo = _conteo_con(almacenista, arboleda, [alambre])
    client.force_login(almacenista)

    del_ajuste = _pagina(client, reverse("almacen:nuevo_ajuste", args=[arboleda.pk]), "ferr")
    del_conteo = _pagina(client, reverse("almacen:agregar_al_conteo", args=[conteo.pk]), "ferr")

    assert _ofrecidos(del_ajuste) == [alambre.pk, varilla.pk]
    assert _ofrecidos(del_conteo) == [varilla.pk]
    assert _texto(del_conteo, "[data-ya-en-el-conteo]") == "1 que coincide ya está en el conteo."


def _conteo_con(almacenista, obra, insumos):
    conteo = conteos.crear(almacenista, obra)
    for insumo in insumos:
        conteos.agregar(conteo.creado_por, conteo, insumo)
    return conteo


def test_agregar_al_conteo_quita_lo_ya_contado_antes_del_tope_y_lo_dice(
    client, arboleda, almacenista
):
    tubos = _tubos(arboleda, 35)
    conteo = _conteo_con(almacenista, arboleda, tubos[:10])
    client.force_login(almacenista)

    html = _pagina(client, reverse("almacen:agregar_al_conteo", args=[conteo.pk]), "tub")

    assert _ofrecidos(html) == [t.pk for t in tubos[10:]]
    assert "Hay más" not in html
    assert _texto(html, "[data-ya-en-el-conteo]") == "10 que coinciden ya están en el conteo."


def test_agregar_al_conteo_avisa_que_hay_mas_de_lo_que_aun_no_se_cuenta(
    client, arboleda, almacenista
):
    tubos = _tubos(arboleda, 45)
    conteo = _conteo_con(almacenista, arboleda, tubos[:10])
    client.force_login(almacenista)

    html = _pagina(client, reverse("almacen:agregar_al_conteo", args=[conteo.pk]), "tub")

    assert _ofrecidos(html) == [t.pk for t in tubos[10:40]]
    assert _texto(html, "[data-hay-mas]") == HAY_MAS


def test_lo_unico_que_coincide_ya_esta_en_el_conteo_y_no_se_dice_que_nada_coincide(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, clave="MAT-CEM")
    cemento.descripcion = "Cemento gris"
    cemento.save()
    conteo = _conteo_con(almacenista, arboleda, [cemento])
    client.force_login(almacenista)
    url = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    cemento_html = _pagina(client, url, "cemento")
    nada_html = _pagina(client, url, "zzz")

    assert "Ningún insumo coincide." not in cemento_html
    assert _texto(cemento_html, "[data-ya-en-el-conteo]") == "1 que coincide ya está en el conteo."
    assert _texto(nada_html, "[data-vacio]") == "Ningún insumo coincide."
    assert "data-ya-en-el-conteo" not in nada_html


def test_lo_que_ya_esta_en_el_conteo_se_cuenta_aunque_no_se_almacene(client, arboleda, almacenista):
    """El conteo de todo el almacén trae lo que tiene existencia sin mirar su tipo: el cemento
    que pasó a mano de obra ya no sale en la búsqueda, pero sí se dice que está en el conteo."""
    cemento = _con_existencia(arboleda, almacenista, clave="MAT-CEM")
    Insumo.objects.filter(pk=cemento.pk).update(tipo=TipoRecurso.MANO_DE_OBRA)
    arena = _con_existencia(arboleda, almacenista, clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    client.force_login(almacenista)
    url = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    html = _pagina(client, url, "mat-cem")
    conteos.quitar(conteo.creado_por, conteo.renglones.get(insumo=arena))
    de_la_arena = _pagina(client, url, "mat-are")

    assert "Ningún insumo coincide." not in html
    assert _texto(html, "[data-ya-en-el-conteo]") == "1 que coincide ya está en el conteo."
    # Control: la arena, que se almacena y ya no está en el conteo, sí se ofrece.
    assert _ofrecidos(de_la_arena) == [arena.pk]


def test_sin_buscar_el_conteo_de_todo_el_almacen_no_dice_que_el_almacen_esta_vacio(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    client.force_login(almacenista)
    url = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    todo = _pagina(client, url)
    conteos.quitar(conteo.creado_por, conteo.renglones.get(insumo=arena))
    sin_arena = _pagina(client, url)

    assert "El almacén está vacío" not in todo
    assert _texto(todo, "[data-ya-en-el-conteo]") == (
        "Todo lo que tiene existencia ya está en el conteo. Busca para agregar otro insumo."
    )
    assert _ofrecidos(sin_arena) == [arena.pk]
    assert cemento.pk not in _ofrecidos(sin_arena)


def test_en_una_obra_sin_existencias_las_dos_pantallas_dicen_que_el_almacen_esta_vacio(
    client, arboleda, almacenista
):
    conteo = conteos.crear(almacenista, arboleda)
    client.force_login(almacenista)

    del_conteo = _pagina(client, reverse("almacen:agregar_al_conteo", args=[conteo.pk]))
    del_ajuste = _pagina(client, reverse("almacen:nuevo_ajuste", args=[arboleda.pk]))

    assert _texto(del_conteo, "[data-vacio]") == "El almacén está vacío: busca el insumo."
    assert _texto(del_ajuste, "[data-vacio]") == "El almacén está vacío: busca el insumo."
