"""Pantalla de maistros mayores (#233): la lista de la constructora con sus obras, alta, edición,
baja lógica y obras, con «mantener los maistros» (`nomina.maistros`) en alguna obra. Quien la
abre solo pone y quita maistros en sus obras (ADR 0004)."""

import pytest
from django.urls import reverse
from django.utils import timezone

from obras import maistros
from obras.models import Maistro
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario, nombrar
from tests.elementos import elemento, elementos, etiqueta, mensajes_con_su_nivel, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def valle():
    return crear_obra("Real del Valle")


@pytest.fixture
def rh(obra):
    usuario = crear_usuario("recursos-humanos")
    asignar(usuario, "recursos-humanos", obra)
    return usuario


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def test_la_lista_muestra_los_maistros_con_su_categoria_sus_obras_y_los_dados_de_baja(
    client, obra, valle, rh
):
    crear_maistro(obra, valle, nombre="Chuy Ibarra", categoria="Albañil")
    baja = crear_maistro(obra, nombre="Abel Ruiz")  # por nombre iría antes que Chuy
    maistros.cambiar(rh, baja, nombre="Abel Ruiz", activo=False, obras=[obra], entre=[obra])
    asignar(rh, "recursos-humanos", valle)  # los mantiene en las dos: las ve las dos
    client.force_login(rh)

    html = client.get(reverse("nomina:maistros")).text

    chuy, abel = elementos(html, "[data-maistro]")  # los activos primero
    assert "Chuy Ibarra" in chuy and "Albañil" in chuy
    assert "Bosques Arboleda, Real del Valle" in chuy
    assert "Abel Ruiz" in abel and "Dado de baja" in abel
    assert "<script>" not in html  # CSP: nada en línea


def _obras_en_la_lista(html: str, maistro) -> str:
    """Lo que dice la columna «Obras» del renglón de `maistro` en el catálogo."""
    renglon = elemento(html, f"[data-maistro={maistro.pk}]")
    return texto(elemento(renglon, "[data-obras-del-maistro]"))


def test_el_catalogo_solo_nombra_las_obras_donde_quien_lo_abre_mantiene_los_maistros(
    client, obra, lomas
):
    """Chuy Ibarra está en Lomas del Sur y en Bosques Arboleda. Luis mantiene los maistros solo en
    Lomas del Sur: de Chuy ve «Lomas del Sur», no «Bosques Arboleda». Marta, en las dos, las ve las
    dos. La ficha conserva su aviso: a Luis le dice que también está en Bosques Arboleda."""
    chuy = crear_maistro(obra, lomas, nombre="Chuy Ibarra", categoria="Albañil")
    luis = crear_usuario("luis")
    asignar(luis, "recursos-humanos", lomas)
    marta = crear_usuario("marta")
    asignar(marta, "recursos-humanos", obra)
    asignar(marta, "recursos-humanos", lomas)

    client.force_login(luis)
    de_luis = client.get(reverse("nomina:maistros")).text
    ficha_de_luis = client.get(_url(chuy)).text
    client.force_login(marta)
    de_marta = client.get(reverse("nomina:maistros")).text

    assert _obras_en_la_lista(de_luis, chuy) == "Lomas del Sur"
    assert "Bosques Arboleda" not in de_luis
    assert _obras_en_la_lista(de_marta, chuy) == "Bosques Arboleda, Lomas del Sur"
    assert texto(elemento(ficha_de_luis, "[data-otras-obras]")).startswith(
        "También está en Bosques Arboleda: aquí solo lo pones o lo quitas en tus obras."
    )


def test_de_un_maistro_solo_de_obras_ajenas_el_catalogo_no_nombra_ninguna(client, obra, lomas):
    """Toño Ruiz solo está en Bosques Arboleda: Luis, que mantiene los maistros solo en Lomas del
    Sur, lo ve «En otras obras», sin nombrarla y sin «En ninguna obra». Control: Pedro Soto, que no
    está en ninguna, sí dice «En ninguna obra»; Marta, que los mantiene en Arboleda, la ve."""
    tono = crear_maistro(obra, nombre="Toño Ruiz")
    pedro = crear_maistro(nombre="Pedro Soto")
    luis = crear_usuario("luis")
    asignar(luis, "recursos-humanos", lomas)
    marta = crear_usuario("marta")
    asignar(marta, "recursos-humanos", obra)

    client.force_login(luis)
    de_luis = client.get(reverse("nomina:maistros")).text
    client.force_login(marta)
    de_marta = client.get(reverse("nomina:maistros")).text

    assert _obras_en_la_lista(de_luis, tono) == "En otras obras"
    assert "Bosques Arboleda" not in de_luis
    assert _obras_en_la_lista(de_luis, pedro) == "En ninguna obra"
    assert _obras_en_la_lista(de_marta, tono) == "Bosques Arboleda"


def test_recursos_humanos_da_de_alta_un_maistro_en_sus_obras(client, obra, valle, rh):
    client.force_login(rh)

    formulario = client.get(reverse("nomina:maistro_nuevo")).text
    respuesta = client.post(
        reverse("nomina:maistro_nuevo"),
        {"nombre": "Chuy Ibarra", "categoria": "Albañil", "obras": [obra.pk]},
        follow=True,
    )

    assert f'name="obras" value="{obra.pk}"' in formulario
    assert f'name="obras" value="{valle.pk}"' not in formulario  # no es suya: no la ofrece
    assert "Chuy Ibarra dado de alta." in _mensajes(respuesta)
    (chuy,) = maistros.de_la_obra(obra)
    assert (chuy.nombre, chuy.categoria, chuy.creado_por) == ("Chuy Ibarra", "Albañil", rh)


def _dar_de_alta(client, quien, nombre: str, *obras) -> list[tuple[str, str]]:
    """Lo que dice la app tras el alta: cada mensaje con su nivel."""
    client.force_login(quien)
    datos = {"nombre": nombre, "categoria": "", "obras": [o.pk for o in obras]}
    respuesta = client.post(reverse("nomina:maistro_nuevo"), datos, follow=True)
    return mensajes_con_su_nivel(respuesta.text)


def test_el_alta_de_un_nombre_que_ya_existia_lo_dice_y_lo_da_de_alta_igual(client, obra, valle, rh):
    """Efraín Lozano Pérez, fierrero, está en Bosques Arboleda, donde Rh mantiene los maistros, y en
    Real del Valle, donde no: a Rh no se le nombra. Se parecen sin contar mayúsculas ni acentos."""
    crear_maistro(obra, valle, nombre="Efraín Lozano Pérez", categoria="Fierrero")

    dice = _dar_de_alta(client, rh, "EFRAIN  lozano Perez", obra)

    assert dice == [
        (
            "EFRAIN lozano Perez dado de alta. Ya había otro con ese nombre (Fierrero, en Bosques "
            "Arboleda): si es el mismo, da de baja uno de los dos.",
            "warning",
        )
    ]
    assert Maistro.objects.count() == 2
    # Control: otro nombre, aunque empiece igual, no avisa de nada.
    assert _dar_de_alta(client, rh, "Efraín Lozano", obra) == [
        ("Efraín Lozano dado de alta.", "success")
    ]


def test_del_que_solo_esta_en_obras_ajenas_no_nombra_ninguna(client, obra, valle, rh):
    crear_maistro(valle, nombre="Toño Ruiz", categoria="Albañil")

    ((dice, nivel),) = _dar_de_alta(client, rh, "Toño Ruiz", obra)

    assert "(Albañil): si es el mismo, da de baja uno de los dos." in dice
    assert (valle.nombre in dice, nivel) == (False, "warning")


def test_del_que_esta_de_baja_dice_que_se_reactive(client, obra, rh):
    abel = crear_maistro(obra, nombre="Abel Ruiz", categoria="")
    maistros.cambiar(rh, abel, activo=False, obras=[obra], entre=[obra])

    ((dice, _),) = _dar_de_alta(client, rh, "Abel Ruiz", obra)

    assert dice == (
        "Abel Ruiz dado de alta. Ya había otro con ese nombre (de baja, en Bosques Arboleda): si "
        "es el mismo, reactívalo y da de baja al nuevo."
    )


def test_el_alta_sin_obra_dice_que_no_sale_en_la_nomina(client, obra, rh):
    crear_maistro(obra, nombre="Chuy Ibarra", categoria="Albañil")
    sin_obra = "sin obra: no sale en la nómina ni en el avance hasta que lo pongas en una."

    assert _dar_de_alta(client, rh, "Pedro Soto") == [
        (f"Pedro Soto dado de alta {sin_obra}", "warning")
    ]
    # Las dos cosas a la vez, en un solo mensaje.
    assert _dar_de_alta(client, rh, "Chuy Ibarra") == [
        (
            f"Chuy Ibarra dado de alta {sin_obra} Ya había otro con ese nombre (Albañil, en "
            "Bosques Arboleda): si es el mismo, da de baja uno de los dos.",
            "warning",
        )
    ]


def test_sin_nombre_vuelve_al_formulario(client, rh):
    client.force_login(rh)

    respuesta = client.post(reverse("nomina:maistro_nuevo"), {"nombre": "  ", "categoria": ""})

    assert respuesta.status_code == 200
    assert "errorlist" in respuesta.text


# Un maistro que está en varias obras: su nombre, su categoría y su baja son de todas ellas y los
# cambia quien mantiene los maistros en todas; quien los mantiene solo en parte, solo lo pone o lo
# quita en las suyas. Chuy Ibarra, «Albañil», activo, está en Bosques Arboleda y Real del Valle;
# Control mantiene los maistros en Bosques Arboleda y Lomas del Sur.

TAMBIEN_EN_EL_VALLE = (
    "También está en Real del Valle: su nombre, su categoría y su baja los cambia quien mantiene "
    "los maistros en todas sus obras."
)


@pytest.fixture
def lomas():
    return crear_obra("Lomas del Sur")


@pytest.fixture
def chuy(obra, valle):
    return crear_maistro(obra, valle, nombre="Chuy Ibarra", categoria="Albañil")


@pytest.fixture
def control(obra, lomas):
    usuario = nombrar(crear_usuario("control"), "Carla", "Núñez")
    asignar(usuario, "control-de-obra", obra)
    asignar(usuario, "control-de-obra", lomas)
    return usuario


def _url(maistro) -> str:
    return reverse("nomina:maistro", args=[maistro.pk])


def _deshabilitado(html: str, campo: str) -> bool:
    return "disabled" in etiqueta(html, f"#id_{campo}")


def _como_esta(maistro):
    """Sus datos, sus obras por nombre y quién lo cambió al último, como están en la base."""
    maistro = Maistro.objects.get(pk=maistro.pk)
    return (
        maistro.nombre,
        maistro.categoria,
        maistro.activo,
        sorted(o.nombre for o in maistro.obras.all()),
        maistro.cambiado_por,
    )


def _error_general(respuesta) -> list[str]:
    assert respuesta.status_code == 200
    form = respuesta.context["form"]
    assert "nombre" not in form.errors  # el rechazo no va en el campo del nombre
    return list(form.non_field_errors())


def test_con_permiso_en_parte_de_sus_obras_la_ficha_solo_deja_cambiar_sus_obras(
    client, obra, valle, lomas, chuy, control
):
    client.force_login(control)

    html = client.get(_url(chuy)).text

    for campo in ("nombre", "categoria", "activo"):
        assert _deshabilitado(html, campo), campo
    assert texto(elemento(html, "[data-otras-obras]")) == (
        "También está en Real del Valle: aquí solo lo pones o lo quitas en tus obras. Su nombre, "
        "su categoría y su baja los cambia quien mantiene los maistros en todas sus obras."
    )
    assert f'name="obras" value="{obra.pk}"' in html
    assert f'name="obras" value="{lomas.pk}"' in html
    assert f'name="obras" value="{valle.pk}"' not in html  # no es suya: no la ofrece
    assert not _deshabilitado(html, "obras_0")  # control: sus obras sí las cambia


def test_con_permiso_en_parte_le_quita_y_le_pone_sus_obras_y_el_ultimo_cambio_es_suyo(
    client, lomas, chuy, control
):
    client.force_login(control)

    respuesta = client.post(_url(chuy), {"obras": [lomas.pk]}, follow=True)

    assert "Chuy Ibarra guardado." in _mensajes(respuesta)
    assert _como_esta(chuy) == (
        "Chuy Ibarra",
        "Albañil",
        True,
        ["Lomas del Sur", "Real del Valle"],
        control,
    )
    hoy = timezone.localdate().strftime("%d/%m/%Y")
    ficha = client.get(_url(chuy)).text
    assert texto(elemento(ficha, "[data-ultimo-cambio]")) == f"Último cambio: Carla Núñez, {hoy}"


@pytest.mark.parametrize(
    "a_mano",
    [
        {"nombre": "Jesús Ibarra", "categoria": "Albañil", "activo": "on"},
        {"nombre": "Chuy Ibarra", "categoria": "Yesero", "activo": "on"},
        {"nombre": "Chuy Ibarra", "categoria": "Albañil"},  # sin «activo»: sería la baja
    ],
    ids=["renombrarlo", "cambiarle-la-categoria", "darlo-de-baja"],
)
def test_con_permiso_en_parte_lo_que_manda_a_mano_se_rechaza_sin_guardar_nada(
    client, lomas, chuy, control, a_mano
):
    client.force_login(control)

    respuesta = client.post(_url(chuy), {**a_mano, "obras": [lomas.pk]})

    assert _error_general(respuesta) == [TAMBIEN_EN_EL_VALLE]
    assert _como_esta(chuy) == (
        "Chuy Ibarra",
        "Albañil",
        True,
        ["Bosques Arboleda", "Real del Valle"],
        None,
    )
    assert Maistro.objects.get(pk=chuy.pk).cambiado_en is None


def test_con_permiso_en_parte_si_otro_lo_renombra_mientras_guarda_sus_obras_no_se_rechaza(
    client, monkeypatch, obra, valle, lomas, chuy, control
):
    """Carla abre la ficha de Chuy Ibarra y, mientras guarda sus obras, quien mantiene los maistros
    en todas lo renombra. A `cambiar` no le llegan el nombre, la categoría y «activo» que la ficha
    leyó antes del candado: no se rechaza en falso, quedan sus obras y el nombre nuevo."""
    rh = crear_usuario("rh-de-las-dos")
    asignar(rh, "recursos-humanos", obra)
    asignar(rh, "recursos-humanos", valle)
    cambiar = maistros.cambiar

    def renombrado_a_la_vez(quien, maistro, **datos):
        cambiar(
            rh,
            Maistro.objects.get(pk=maistro.pk),
            nombre="Jesús Ibarra",
            categoria="Albañil",
            activo=True,
            obras=[obra, valle],
            entre=[obra, valle],
        )
        return cambiar(quien, maistro, **datos)

    monkeypatch.setattr(maistros, "cambiar", renombrado_a_la_vez)
    client.force_login(control)

    respuesta = client.post(_url(chuy), {"obras": [lomas.pk]}, follow=True)

    assert "Jesús Ibarra guardado." in _mensajes(respuesta)
    assert _como_esta(chuy) == (
        "Jesús Ibarra",
        "Albañil",
        True,
        ["Lomas del Sur", "Real del Valle"],
        control,
    )


def test_con_permiso_en_parte_lo_mismo_mandado_a_mano_pasa_y_guarda_sus_obras(
    client, lomas, chuy, control
):
    """Control de la negativa de arriba: lo mismo que tiene, con espacios de más (se compara
    limpio, como lo guarda `obras.maistros`), no cambia nada de sus datos y sí sus obras."""
    client.force_login(control)
    igual = {"nombre": "  Chuy   Ibarra ", "categoria": " Albañil  ", "activo": "on"}

    respuesta = client.post(_url(chuy), {**igual, "obras": [lomas.pk]}, follow=True)

    assert "Chuy Ibarra guardado." in _mensajes(respuesta)
    assert _como_esta(chuy) == (
        "Chuy Ibarra",
        "Albañil",
        True,
        ["Lomas del Sur", "Real del Valle"],
        control,
    )


def test_con_permiso_en_todas_sus_obras_lo_renombra_lo_da_de_baja_y_lo_reactiva(
    client, obra, valle, chuy
):
    rh = crear_usuario("rh-de-las-dos")
    asignar(rh, "recursos-humanos", obra)
    asignar(rh, "recursos-humanos", valle)
    client.force_login(rh)
    html = client.get(_url(chuy)).text
    assert not _deshabilitado(html, "nombre")
    assert "data-otras-obras" not in html
    dos = [obra.pk, valle.pk]

    respuesta = client.post(
        _url(chuy), {"nombre": "Jesús Ibarra", "categoria": "Yesero", "obras": dos}, follow=True
    )

    assert "Jesús Ibarra guardado." in _mensajes(respuesta)
    assert _como_esta(chuy) == (
        "Jesús Ibarra",
        "Yesero",
        False,
        ["Bosques Arboleda", "Real del Valle"],
        rh,
    )
    assert list(maistros.de_la_obra(obra)) == list(maistros.de_la_obra(valle)) == []
    client.post(
        _url(chuy), {"nombre": "Jesús Ibarra", "categoria": "Yesero", "activo": "on", "obras": dos}
    )
    assert list(maistros.de_la_obra(obra)) == list(maistros.de_la_obra(valle)) == [chuy]


def test_con_el_rol_en_todas_las_obras_lo_cambia_todo(client, chuy):
    rh = crear_usuario("rh-de-todas")
    asignar(rh, "recursos-humanos", None)
    client.force_login(rh)

    client.post(_url(chuy), {"nombre": "Jesús Ibarra", "categoria": "Yesero"})

    assert _como_esta(chuy) == ("Jesús Ibarra", "Yesero", False, [], rh)


def test_uno_sin_ninguna_obra_lo_renombra_quien_los_mantiene_en_alguna(client, lomas, control):
    pedro = crear_maistro(nombre="Pedro Soto", categoria="Yesero")
    client.force_login(control)
    assert not _deshabilitado(client.get(_url(pedro)).text, "nombre")

    client.post(_url(pedro), {"nombre": "Pedro Soto Ruiz", "categoria": "Yesero", "activo": "on"})

    assert _como_esta(pedro) == ("Pedro Soto Ruiz", "Yesero", True, [], control)


def test_si_lo_ponen_en_otra_obra_entre_abrir_y_enviar_el_nombre_nuevo_se_rechaza(
    client, obra, valle, lomas, chuy
):
    rh = crear_usuario("rh-de-las-dos")
    asignar(rh, "recursos-humanos", obra)
    asignar(rh, "recursos-humanos", valle)
    client.force_login(rh)
    assert not _deshabilitado(client.get(_url(chuy)).text, "nombre")
    de_lomas = crear_usuario("rh-de-lomas")
    maistros.cambiar(de_lomas, chuy, obras=[lomas], entre=[lomas])

    respuesta = client.post(
        _url(chuy),
        {"nombre": "Jesús Ibarra", "categoria": "Albañil", "activo": "on", "obras": [obra.pk]},
    )

    assert _error_general(respuesta) == [
        "También está en Lomas del Sur: su nombre, su categoría y su baja los cambia quien "
        "mantiene los maistros en todas sus obras."
    ]
    assert "guardado" not in texto(respuesta.text)
    assert Maistro.objects.get(pk=chuy.pk).nombre == "Chuy Ibarra"


def test_si_lo_ponen_en_otra_obra_mientras_se_guarda_el_rechazo_va_en_todo_el_formulario(
    monkeypatch, client, obra, valle, lomas, chuy
):
    """La ficha ya leyó sus obras, las dos de quien la edita, y antes de que `maistros.cambiar` lo
    tome otro lo pone en Lomas del Sur: el rechazo lo da `cambiar`, sin campo, y la pantalla lo
    pone en todo el formulario, no en el nombre."""
    rh = crear_usuario("rh-de-las-dos")
    asignar(rh, "recursos-humanos", obra)
    asignar(rh, "recursos-humanos", valle)
    de_lomas = crear_usuario("rh-de-lomas")
    client.force_login(rh)
    cambiar = maistros.cambiar

    def con_lomas_de_por_medio(*args, **kwargs):
        cambiar(de_lomas, chuy, obras=[lomas], entre=[lomas])
        return cambiar(*args, **kwargs)

    monkeypatch.setattr(maistros, "cambiar", con_lomas_de_por_medio)

    respuesta = client.post(
        _url(chuy),
        {"nombre": "Jesús Ibarra", "categoria": "Albañil", "activo": "on", "obras": [obra.pk]},
    )

    assert _error_general(respuesta) == [
        "También está en Lomas del Sur: su nombre, su categoría y su baja los cambia quien "
        "mantiene los maistros en todas sus obras."
    ]
    assert _como_esta(chuy) == (
        "Chuy Ibarra",
        "Albañil",
        True,
        ["Bosques Arboleda", "Lomas del Sur", "Real del Valle"],
        de_lomas,
    )


def test_un_envio_identico_no_mueve_el_ultimo_cambio(client, obra, valle, chuy):
    rh = crear_usuario("rh-de-las-dos")
    asignar(rh, "recursos-humanos", obra)
    asignar(rh, "recursos-humanos", valle)
    client.force_login(rh)
    igual = {"nombre": "Chuy Ibarra", "categoria": "Albañil", "activo": "on"}

    client.post(_url(chuy), {**igual, "obras": [obra.pk, valle.pk]})

    assert _como_esta(chuy)[4] is None
    assert "data-ultimo-cambio" not in client.get(_url(chuy)).text  # sin dato, no sale
    # Control: un cambio de verdad sí lo sella.
    client.post(_url(chuy), {**igual, "obras": [obra.pk]})
    assert _como_esta(chuy)[4] == rh


def test_un_maistro_solo_de_obras_ajenas_no_se_abre_ni_se_envia(client, obra, valle, control):
    del_valle = crear_maistro(valle, nombre="Rafa Luna")
    de_arboleda = crear_maistro(obra, nombre="Toño Ruiz")
    client.force_login(control)

    assert client.get(_url(del_valle)).status_code == 403
    assert client.post(_url(del_valle), {"nombre": "Rafa Luna", "obras": []}).status_code == 403
    assert Maistro.objects.get(pk=del_valle.pk).activo
    assert client.get(_url(de_arboleda)).status_code == 200  # control: al suyo sí entra


def test_solo_edita_un_maistro_que_este_en_alguna_de_sus_obras_o_en_ninguna(
    client, obra, valle, rh
):
    ajeno = crear_maistro(valle, nombre="Chuy Ibarra")
    sin_obra = crear_maistro(nombre="Pedro Soto")
    de_las_dos = crear_maistro(obra, valle, nombre="Juan Pérez")
    client.force_login(rh)

    def url(maistro):
        return reverse("nomina:maistro", args=[maistro.pk])

    lista = client.get(reverse("nomina:maistros")).text
    assert "Chuy Ibarra" in lista and f'href="{url(ajeno)}"' not in lista  # lo ve, sin corregir
    assert f'href="{url(sin_obra)}"' in lista and f'href="{url(de_las_dos)}"' in lista
    assert client.get(url(ajeno)).status_code == 403
    baja = {"nombre": "Chuy Ibarra", "obras": []}
    assert client.post(url(ajeno), baja).status_code == 403
    ajeno.refresh_from_db()
    assert ajeno.activo
    assert client.get(url(sin_obra)).status_code == 200
    assert client.get(url(de_las_dos)).status_code == 200


def _pantallas(chuy) -> list[str]:
    return [
        reverse("nomina:maistros"),
        reverse("nomina:maistro_nuevo"),
        reverse("nomina:maistro", args=[chuy.pk]),
    ]


@pytest.mark.parametrize("clave", ["residente", "direccion", "contabilidad", None])
def test_sin_mantener_los_maistros_no_se_entra(client, obra, clave):
    usuario = crear_usuario("sin-maistros")
    if clave:
        asignar(usuario, clave, obra)
    chuy = crear_maistro(obra)
    client.force_login(usuario)

    for url in _pantallas(chuy):
        assert client.get(url).status_code == 403, url
    assert client.post(reverse("nomina:maistro_nuevo"), {"nombre": "X"}).status_code == 403
