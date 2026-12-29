"""Pantallas de ajustes de inventario y conteos físicos: el almacenista los captura en el
celular sin ver costos; quien autoriza los resuelve desde la bandeja de ajustes."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, almacenes, conteos, libro, unidades
from almacen.models import Ajuste, Conteo, EstadoDeAjuste, EstadoDeConteo
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db

MONTO = D("987654.32")
MENOS = "\N{MINUS SIGN}"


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


def _texto(respuesta) -> str:
    return " ".join(respuesta.content.decode().split())


def test_el_almacenista_solicita_un_ajuste_y_no_cambia_la_existencia(client, arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10")
    client.force_login(almacenista)
    url = reverse("almacen:solicitar_ajuste", args=[cemento.pk])

    formulario = _texto(client.get(url))
    respuesta = client.post(
        url, {"en_mas": "0", "cantidad": "2", "unidad": "", "motivo": "merma", "detalle": "Rotos"}
    )

    assert "Hay 10 ton" in formulario
    assert respuesta.status_code == 302
    ajuste = Ajuste.objects.get()
    assert (ajuste.en_mas, ajuste.cantidad, ajuste.detalle) == (False, D("2"), "Rotos")
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("10")
    bandeja = client.get(respuesta.url).content.decode()
    renglon = " ".join(elemento(bandeja, f"#ajuste-{ajuste.pk}").split())
    assert "2 ton en menos" in renglon and "Por autorizar" in renglon


def test_el_ajuste_rechazado_al_solicitar_vuelve_al_formulario_con_el_mensaje(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:solicitar_ajuste", args=[cemento.pk]),
        {"en_mas": "0", "cantidad": "12", "unidad": "", "motivo": "robo"},
    )

    assert respuesta.status_code == 200
    assert "no puede rebasar la existencia" in _texto(respuesta)
    assert not Ajuste.objects.exists()


def test_se_elige_el_insumo_a_ajustar_entre_las_existencias_o_buscandolo(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    malla = _insumo(arboleda, "MAT-MAL", "m2")
    client.force_login(almacenista)
    url = reverse("almacen:nuevo_ajuste", args=[arboleda.pk])

    sin_buscar = client.get(url).content.decode()
    buscando = client.get(url, {"q": "mal"}).content.decode()

    assert reverse("almacen:solicitar_ajuste", args=[cemento.pk]) in sin_buscar
    assert reverse("almacen:solicitar_ajuste", args=[malla.pk]) not in sin_buscar
    assert reverse("almacen:solicitar_ajuste", args=[malla.pk]) in buscando


@pytest.mark.parametrize("en_el_conteo", [False, True])
def test_el_buscador_dice_del_almacen_solo_si_surte_a_varias_obras(
    client, arboleda, almacenista, en_el_conteo
):
    """Al elegir qué se ajusta y al agregar al conteo: busca en todo el almacén, y quien no comparte
    el suyo lee «de la obra»."""
    _con_existencia(arboleda, almacenista, "10")
    client.force_login(almacenista)
    url = (
        reverse("almacen:agregar_al_conteo", args=[conteos.crear(almacenista, arboleda).pk])
        if en_el_conteo
        else reverse("almacen:nuevo_ajuste", args=[arboleda.pk])
    )

    def dice() -> tuple[str, str]:
        pagina = client.get(url, {"q": "cem"}).text
        buscador = re.search(r'aria-label="([^"]*)"', etiqueta(pagina, "#q"))[1]
        return texto(elemento(pagina, "[data-que-insumos]")), buscador

    assert dice() == (
        "Insumos de la obra que coinciden con «cem».",
        "Buscar en los insumos de la obra",
    )

    compartir(arboleda, crear_obra("Bosques Arboleda, Segunda Sección"))

    assert dice() == (
        "Insumos del almacén que coinciden con «cem».",
        "Buscar en los insumos del almacén",
    )


def test_quien_solo_ve_ajustes_no_los_solicita(client, arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10")
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    client.force_login(residente)

    assert client.get(reverse("almacen:ajustes", args=[arboleda.pk])).status_code == 200
    assert client.get(reverse("almacen:solicitar_ajuste", args=[cemento.pk])).status_code == 403
    assert client.post(reverse("almacen:nuevo_conteo", args=[arboleda.pk])).status_code == 403


def test_quien_no_tiene_rol_en_la_obra_no_ve_sus_ajustes(client, arboleda):
    otro = crear_usuario("almacenista-de-alameda")
    asignar(otro, "almacenista", crear_obra("Alameda"))
    client.force_login(otro)

    assert client.get(reverse("almacen:ajustes", args=[arboleda.pk])).status_code == 403


def test_direccion_autoriza_el_ajuste_desde_la_bandeja(client, arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10")
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    client.force_login(direccion)

    bandeja = client.get(reverse("almacen:ajustes", args=[arboleda.pk])).content.decode()
    respuesta = client.post(reverse("almacen:autorizar_ajuste", args=[ajuste.pk]))

    assert reverse("almacen:autorizar_ajuste", args=[ajuste.pk]) in bandeja
    assert respuesta.status_code == 302
    assert libro.existencia(cemento) == D("8")


def test_quien_solicito_no_ve_el_boton_de_autorizar_y_si_lo_intenta_no_puede(
    client, arboleda, almacenista
):
    """El jefe de almacén autoriza ajustes, pero no el que él solicitó: sí el del almacenista."""
    from cuentas.models import Rol

    Rol.objects.create(
        clave="jefe-de-almacen",
        nombre="Jefe de almacén",
        permisos=["ajustes.ver", "ajustes.solicitar", "ajustes.autorizar"],
    )
    jefe = crear_usuario("jefe-de-almacen")
    asignar(jefe, "jefe-de-almacen", arboleda)
    cemento = _con_existencia(arboleda, almacenista, "10")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    suyo = ajustes.solicitar(jefe, cemento, D("2"), en_mas=False, motivo="merma")
    ajeno = ajustes.solicitar(almacenista, arena, D("3"), en_mas=False, motivo="merma")
    client.force_login(jefe)

    bandeja = client.get(reverse("almacen:ajustes", args=[arboleda.pk])).content.decode()
    respuesta = client.post(reverse("almacen:autorizar_ajuste", args=[suyo.pk]))

    assert reverse("almacen:autorizar_ajuste", args=[ajeno.pk]) in elemento(
        bandeja, f"#ajuste-{ajeno.pk}"
    )
    assert "2 ton en menos" in " ".join(elemento(bandeja, f"#ajuste-{suyo.pk}").split())
    assert reverse("almacen:autorizar_ajuste", args=[suyo.pk]) not in bandeja
    assert respuesta.status_code == 403
    suyo.refresh_from_db()
    assert suyo.estado == EstadoDeAjuste.POR_AUTORIZAR
    assert libro.existencia(cemento) == D("10")


def test_quien_no_tiene_permiso_de_autorizar_ajustes_no_ve_el_boton_y_si_lo_intenta_no_puede(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    client.force_login(almacenista)

    bandeja = client.get(reverse("almacen:ajustes", args=[arboleda.pk])).content.decode()
    respuesta = client.post(reverse("almacen:autorizar_ajuste", args=[ajuste.pk]))

    assert "2 ton en menos" in " ".join(elemento(bandeja, f"#ajuste-{ajuste.pk}").split())
    assert reverse("almacen:autorizar_ajuste", args=[ajuste.pk]) not in bandeja
    assert respuesta.status_code == 403
    assert libro.existencia(cemento) == D("10")


def test_direccion_rechaza_el_ajuste_con_motivo(client, arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10")
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    client.force_login(direccion)

    sin_motivo = client.post(
        reverse("almacen:rechazar_ajuste", args=[ajuste.pk]), {"motivo": ""}, follow=True
    )
    client.post(reverse("almacen:rechazar_ajuste", args=[ajuste.pk]), {"motivo": "Recuenta"})

    assert "Escribe el motivo" in _texto(sin_motivo)
    ajuste.refresh_from_db()
    assert (ajuste.estado, ajuste.motivo_de_rechazo) == (EstadoDeAjuste.RECHAZADO, "Recuenta")


def test_quien_no_debe_ver_montos_no_los_ve_en_los_ajustes(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10", str(MONTO))
    ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
    url = reverse("almacen:ajustes", args=[arboleda.pk])

    client.force_login(direccion)
    assert muestra_monto(client.get(url), MONTO)
    client.force_login(almacenista)
    assert not muestra_monto(client.get(url), MONTO)


def test_el_conteo_se_captura_se_envia_y_direccion_lo_autoriza(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    client.force_login(almacenista)

    creado = client.post(reverse("almacen:nuevo_conteo", args=[arboleda.pk]), {"todos": "1"})
    conteo = conteos.abierto(arboleda)
    assert creado.url == reverse("almacen:conteo", args=[conteo.pk])
    renglones = {r.insumo_id: r.pk for r in conteo.renglones.all()}
    captura = _texto(client.get(creado.url))
    assert "Insumo MAT-CEM" in captura and "Insumo MAT-ARE" in captura
    client.post(
        creado.url,
        {f"c-{renglones[cemento.pk]}": "9", f"c-{renglones[arena.pk]}": "", "accion": "guardar"},
    )
    vacio = client.post(creado.url, {"accion": "terminar"}, follow=True)
    assert "Falta contar: Insumo MAT-ARE" in _texto(vacio)
    client.post(creado.url, {f"c-{renglones[arena.pk]}": "6", "accion": "terminar"})

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    client.force_login(direccion)
    detalle = _texto(client.get(creado.url))
    assert "Insumo MAT-CEM" in detalle and "En menos 1 ton" in detalle
    client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]))

    assert libro.existencias(arboleda) == {cemento.pk: D("9"), arena.pk: D("6")}


@pytest.mark.parametrize(
    ("inicial", "cemento_contado", "boton", "mensaje", "estado"),
    [
        (
            False,
            "7",
            "Enviar a autorizar",
            "Se envió el conteo. Falta que lo autoricen.",
            EstadoDeConteo.POR_AUTORIZAR,
        ),
        (
            False,
            "10",
            "Enviar a autorizar",
            "El conteo no tuvo diferencias: se cerró sin ajustes.",
            EstadoDeConteo.CERRADO,
        ),
        (
            True,
            "7",
            "Enviar a autorizar",
            "Se envió el inventario inicial. Falta que lo autoricen.",
            EstadoDeConteo.POR_AUTORIZAR,
        ),
        (
            True,
            "10",
            "Enviar a autorizar",
            "El inventario inicial no tuvo diferencias: se cerró sin ajustes.",
            EstadoDeConteo.CERRADO,
        ),
    ],
    ids=[
        "fisico-con-diferencias",
        "fisico-sin-diferencias",
        "inicial-con-diferencias",
        "inicial-sin-diferencias",
    ],
)
def test_el_boton_termina_el_conteo_y_el_mensaje_dice_como_quedo(
    client, arboleda, almacenista, inicial, cemento_contado, boton, mensaje, estado
):
    """Las dos clases mandan `accion=terminar` con el mismo botón; el mensaje nombra la clase y
    dice el estado en que queda."""
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    if inicial:
        conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    else:
        conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r.pk for r in conteo.renglones.all()}
    url = reverse("almacen:conteo", args=[conteo.pk])
    client.force_login(almacenista)

    envio = elemento(client.get(url).content.decode(), "[data-terminar]")
    respuesta = client.post(
        url,
        {
            f"c-{renglones[cemento.pk]}": cemento_contado,
            f"c-{renglones[arena.pk]}": "6",
            "accion": "terminar",
        },
        follow=True,
    )

    assert 'value="terminar"' in envio and boton in envio
    assert [str(m) for m in respuesta.context["messages"]] == [mensaje]
    conteo.refresh_from_db()
    assert conteo.estado == estado


def test_quien_consulta_un_conteo_en_captura_no_lee_si_hay_diferencia_hasta_que_se_envia(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "60", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r.pk for r in conteo.renglones.all()}
    url = reverse("almacen:conteo", args=[conteo.pk])
    contado = {f"c-{renglones[cemento.pk]}": "50", f"c-{renglones[arena.pk]}": "6"}
    client.force_login(almacenista)
    client.post(url, {**contado, "accion": "guardar"})
    client.force_login(direccion)

    en_captura = client.get(url).content.decode()

    del_cemento = elemento(en_captura, f"#insumo-{cemento.pk}")
    assert texto(elemento(del_cemento, "[data-etiqueta=Contado]")) == "50 ton"
    assert texto(elemento(del_cemento, "[data-etiqueta=Registrado]")) == "60 ton"
    assert "Sin diferencia" not in en_captura
    assert "renglon--apagado" not in en_captura
    # Control: enviado, el cemento dice la suya y la arena, que no tiene.
    client.force_login(almacenista)
    client.post(url, {**contado, "accion": "terminar"})
    client.force_login(direccion)
    enviado = client.get(url).content.decode()
    del_cemento = elemento(enviado, f"#insumo-{cemento.pk}")
    de_la_arena = elemento(enviado, f"#insumo-{arena.pk}")
    assert "En menos 10 ton" in texto(del_cemento) and "renglon--apagado" not in del_cemento
    assert "Sin diferencia" in texto(de_la_arena) and "renglon--apagado" in de_la_arena


def _recientes(client, obra) -> tuple[str, list[int]]:
    """«Ajustes recientes»: su encabezado y el pk del ajuste de cada renglón."""
    pagina = client.get(reverse("almacen:ajustes", args=[obra.pk])).content.decode()
    seccion = elemento(pagina, "[data-ajustes-recientes]")
    pks = re.findall(r'<tr id="ajuste-(\d+)"', seccion)
    return texto(elemento(seccion, "#recientes")), [int(pk) for pk in pks]


def test_los_ajustes_recientes_van_por_cuando_se_resolvieron_y_dicen_si_hay_mas_de_30(
    client, arboleda, almacenista, direccion
):
    """El aviso de un ajuste resuelto lleva a su renglón, aunque se haya solicitado antes que los
    demás."""
    cemento = _con_existencia(arboleda, almacenista, "10")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    el_mas_viejo = ajustes.solicitar(almacenista, arena, D("3"), en_mas=False, motivo="merma")
    otros = []
    for _ in range(30):
        otro = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
        ajustes.rechazar(direccion, otro, "Recuenta")
        otros.append(otro)
    client.force_login(direccion)
    assert _recientes(client, arboleda)[0] == "Ajustes recientes 30"  # justo 30: son todos

    ajustes.rechazar(direccion, el_mas_viejo, "Recuenta la arena")

    encabezado, renglones = _recientes(client, arboleda)
    assert encabezado == "Ajustes recientes los últimos 30"
    assert renglones == [a.pk for a in (el_mas_viejo, *reversed(otros[1:]))]


def test_los_conteos_anteriores_dicen_si_hay_mas_de_30(client, arboleda, almacenista):
    def anteriores() -> tuple[str, int]:
        pagina = client.get(reverse("almacen:ajustes", args=[arboleda.pk])).content.decode()
        seccion = elemento(pagina, "[data-conteos-anteriores]")
        renglones = elementos(seccion, "[data-conteo]")
        return texto(elemento(seccion, "#conteos-anteriores")), len(renglones)

    almacen = almacenes.de(arboleda)

    def cerrar(cuantos):
        for _ in range(cuantos):
            Conteo.objects.create(
                almacen=almacen,
                obra=arboleda,
                creado_por=almacenista,
                estado=EstadoDeConteo.CERRADO,
            )

    client.force_login(almacenista)
    cerrar(30)
    assert anteriores() == ("Conteos anteriores", 30)

    cerrar(1)

    assert anteriores() == ("Conteos anteriores los últimos 30", 30)


def test_guardar_otra_vez_lo_mismo_no_cambia_lo_registrado_al_contar(client, arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get()
    url = reverse("almacen:conteo", args=[conteo.pk])
    client.force_login(almacenista)
    client.post(url, {f"c-{renglon.pk}": "9", "accion": "guardar"})
    libro.registrar_salida(cemento, Cantidad(D("3")), origen=arboleda, quien=almacenista)

    client.post(url, {f"c-{renglon.pk}": "9", "accion": "guardar"})

    renglon.refresh_from_db()
    assert renglon.registrado == D("10")


def test_al_conteo_se_le_agregan_insumos_buscandolos(client, arboleda, almacenista):
    malla = _insumo(arboleda, "MAT-MAL", "m2")
    conteo = conteos.crear(almacenista, arboleda)
    client.force_login(almacenista)
    url = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    assert "Insumo MAT-MAL" in _texto(client.get(url, {"q": "MAL"}))
    respuesta = client.post(url, {"insumo": malla.pk})

    assert respuesta.status_code == 302
    assert list(conteo.renglones.values_list("insumo", flat=True)) == [malla.pk]


def test_un_renglon_se_quita_del_conteo(client, arboleda, almacenista):
    _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get()
    client.force_login(almacenista)

    client.post(reverse("almacen:conteo", args=[conteo.pk]), {"quitar": renglon.pk})

    assert not conteo.renglones.exists()


def test_el_conteo_que_se_captura_se_descarta(client, arboleda, almacenista):
    conteo = conteos.crear(almacenista, arboleda)
    client.force_login(almacenista)

    client.post(reverse("almacen:descartar_conteo", args=[conteo.pk]))

    assert conteos.abierto(arboleda) is None


def _enviado_en_cuanto_lo_ve(monkeypatch, quien):
    """Otro envía el conteo justo después de que la vista lo leyó y le preguntó a su familia
    quién lo captura (una sola vez: lo que sigue ya lo ve enviado)."""
    from almacen import acceso

    original = acceso.del_conteo
    enviados = set()

    def y_otro_lo_envia(conteo):
        familia = original(conteo)
        if conteo.pk not in enviados:
            enviados.add(conteo.pk)
            conteos.terminar(quien, Conteo.objects.get(pk=conteo.pk))
        return familia

    monkeypatch.setattr(acceso, "del_conteo", y_otro_lo_envia)


def test_descartar_un_conteo_que_otro_acaba_de_enviar_da_un_mensaje(
    client, monkeypatch, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(insumo=cemento), D("9"))
    client.force_login(almacenista)
    _enviado_en_cuanto_lo_ve(monkeypatch, almacenista)

    respuesta = client.post(reverse("almacen:descartar_conteo", args=[conteo.pk]), follow=True)

    assert respuesta.status_code == 200
    assert "ya no se captura" in _texto(respuesta)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert conteo.ajustes.count() == 1


def test_quitar_un_renglon_de_un_conteo_que_otro_acaba_de_enviar_da_un_mensaje(
    client, monkeypatch, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get(insumo=cemento)
    conteos.contar(renglon.conteo.creado_por, renglon, D("9"))
    client.force_login(almacenista)
    _enviado_en_cuanto_lo_ve(monkeypatch, almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]), {"quitar": renglon.pk}, follow=True
    )

    assert respuesta.status_code == 200
    assert "ya no se captura" in _texto(respuesta)
    assert conteo.renglones.filter(pk=renglon.pk).exists()


def test_direccion_rechaza_el_conteo(client, arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("9"))
    conteos.terminar(almacenista, conteo)
    client.force_login(direccion)

    client.post(reverse("almacen:rechazar_conteo", args=[conteo.pk]), {"motivo": "Recuenten"})

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.RECHAZADO
    assert libro.existencia(cemento) == D("10")


def test_quien_no_debe_ver_montos_no_los_ve_en_el_conteo(client, arboleda, almacenista, direccion):
    _con_existencia(arboleda, almacenista, "10", str(MONTO))
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("9"))
    conteos.terminar(almacenista, conteo)
    url = reverse("almacen:conteo", args=[conteo.pk])

    client.force_login(direccion)
    assert muestra_monto(client.get(url), MONTO)
    client.force_login(almacenista)
    assert not muestra_monto(client.get(url), MONTO)


def test_el_conteo_muestra_el_importe_de_cada_diferencia_y_el_neto_a_quien_ve_costos(
    client, arboleda, almacenista, direccion
):
    """Cemento: faltan 3 a $1,234.57 ($3,703.71). Arena: sobran 2 a $2,345.67 ($4,691.34).
    Neto: $987.63."""
    cemento = _con_existencia(arboleda, almacenista, "10", "1234.57", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", "2345.67", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    conteos.contar(renglones[cemento.pk].conteo.creado_por, renglones[cemento.pk], D("7"))
    conteos.contar(renglones[arena.pk].conteo.creado_por, renglones[arena.pk], D("8"))
    conteos.terminar(almacenista, conteo)
    url = reverse("almacen:conteo", args=[conteo.pk])

    client.force_login(direccion)
    pagina = client.get(url).content.decode()
    client.force_login(almacenista)
    sin_costos = client.get(url).content.decode()

    neto = elemento(pagina, "[data-importe-neto]")
    assert muestra_monto(neto, D("987.63"))
    assert "entra al almacén" in neto and MENOS not in neto
    assert muestra_monto(elemento(pagina, f"#insumo-{cemento.pk}"), D("3703.71"))
    assert muestra_monto(elemento(pagina, f"#insumo-{arena.pk}"), D("4691.34"))
    assert "data-importe-neto" not in sin_costos
    assert f'id="insumo-{cemento.pk}"' in sin_costos


def test_el_importe_neto_negativo_lleva_el_signo_y_sale_del_almacen(
    client, arboleda, almacenista, direccion
):
    """Cemento: faltan 3 a $1,234.57. Arena: sobra 1 a $2,345.67. Neto: $1,358.04 en menos."""
    cemento = _con_existencia(arboleda, almacenista, "10", "1234.57", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", "2345.67", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    conteos.contar(renglones[cemento.pk].conteo.creado_por, renglones[cemento.pk], D("7"))
    conteos.contar(renglones[arena.pk].conteo.creado_por, renglones[arena.pk], D("7"))
    conteos.terminar(almacenista, conteo)
    client.force_login(direccion)

    pagina = client.get(reverse("almacen:conteo", args=[conteo.pk])).content.decode()

    neto = elemento(pagina, "[data-importe-neto]")
    assert f"{MENOS}$1,358.04" in neto
    assert "sale del almacén" in neto and "entra al almacén" not in neto


def test_el_inicio_enlaza_los_ajustes_de_la_obra(client, arboleda, almacenista):
    client.force_login(almacenista)

    assert reverse("almacen:ajustes", args=[arboleda.pk]) in client.get("/").content.decode()


def test_al_capturar_un_insumo_con_ajuste_pendiente_se_avisa_y_se_guarda_lo_demas(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {f"c-{renglones[cemento.pk].pk}": "9", f"c-{renglones[arena.pk].pk}": "6"},
        follow=True,
    )

    assert "ya tiene un ajuste por autorizar" in _texto(respuesta)
    renglones[arena.pk].refresh_from_db()
    assert renglones[arena.pk].contado == D("6")


def test_guardar_otra_vez_lo_mismo_con_mas_de_cuatro_decimales_no_lo_cuenta_de_nuevo(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get()
    url = reverse("almacen:conteo", args=[conteo.pk])
    client.force_login(almacenista)
    client.post(url, {f"c-{renglon.pk}": "9.123456", "accion": "guardar"})
    libro.registrar_salida(cemento, Cantidad(D("3")), origen=arboleda, quien=almacenista)
    campo = re.search(rf'name="c-{renglon.pk}"[^>]*value="([^"]*)"', client.get(url).text)

    client.post(url, {f"c-{renglon.pk}": campo.group(1), "accion": "guardar"})

    renglon.refresh_from_db()
    assert (renglon.contado, renglon.registrado) == (D("9.123456"), D("10"))


@pytest.mark.parametrize("texto", ["NaN", "Infinity", "-inf", "1e40", "sNaN"])
def test_lo_contado_que_no_es_una_cantidad_se_rechaza_sin_error(
    client, arboleda, almacenista, texto
):
    _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get()
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {f"c-{renglon.pk}": texto, "accion": "guardar"},
        follow=True,
    )

    assert respuesta.status_code == 200
    assert "no es una cantidad" in _texto(respuesta)
    renglon.refresh_from_db()
    assert renglon.contado is None


@pytest.mark.parametrize(
    "cemento_contado, estado, mensaje",
    [
        ("9", EstadoDeConteo.POR_AUTORIZAR, "Se envió el conteo. Falta que lo autoricen."),
        ("nueve", EstadoDeConteo.CAPTURANDO, "Insumo MAT-CEM: «nueve» no es una cantidad."),
        ("12,5", EstadoDeConteo.CAPTURANDO, "Insumo MAT-CEM: «12,5» no es una cantidad."),
    ],
    ids=["sin-errores", "con-un-error", "con-una-coma-que-no-es-de-miles"],
)
def test_con_un_renglon_con_error_terminar_guarda_el_otro_y_no_termina(
    client, arboleda, almacenista, cemento_contado, estado, mensaje
):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {
            f"c-{renglones[cemento.pk].pk}": cemento_contado,
            f"c-{renglones[arena.pk].pk}": "1,234.5",
            "accion": "terminar",
        },
        follow=True,
    )

    assert [str(m) for m in respuesta.context["messages"]] == [mensaje]
    conteo.refresh_from_db()
    assert conteo.estado == estado
    renglones[arena.pk].refresh_from_db()
    assert (renglones[arena.pk].contado, renglones[arena.pk].registrado) == (D("1234.5"), D("6"))


# La coma en «Contado» se lee como en la requisición (`almacen.cifras.sin_coma_de_miles`): solo
# la de miles, en grupos de tres en toda la cifra. El caso base: el cemento MAT-CEM con 12.5 ton
# registradas y la arena MAT-ARE con 6.


def _conteo_del_caso_base(arboleda, almacenista, *, inicial=False):
    cemento = _con_existencia(arboleda, almacenista, "12.5", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    if inicial:
        conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    else:
        conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglones = {r.insumo_id: r for r in conteo.renglones.all()}
    return conteo, cemento, renglones[cemento.pk], renglones[arena.pk]


def _contar(client, conteo, del_cemento, de_la_arena, cemento_contado, accion):
    """Escribe lo contado del cemento y 6 en la arena, y oprime el botón de `accion`."""
    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {
            f"c-{del_cemento.pk}": cemento_contado,
            f"c-{de_la_arena.pk}": "6",
            "accion": accion,
        },
        follow=True,
    )
    for r in (conteo, del_cemento, de_la_arena):
        r.refresh_from_db()
    return [str(m) for m in respuesta.context["messages"]]


@pytest.mark.parametrize("escrito", ["12,5", "1,5", "1,20", "1.000,5"])
def test_en_contado_una_coma_que_no_es_de_miles_no_es_una_cantidad_y_ese_renglon_no_se_guarda(
    client, arboleda, almacenista, escrito
):
    conteo, _, del_cemento, de_la_arena = _conteo_del_caso_base(arboleda, almacenista)
    client.force_login(almacenista)

    mensajes = _contar(client, conteo, del_cemento, de_la_arena, escrito, "guardar")

    assert mensajes == [f"Insumo MAT-CEM: «{escrito}» no es una cantidad."]
    assert del_cemento.contado is None
    assert de_la_arena.contado == D("6")


@pytest.mark.parametrize(
    "escrito, contado",
    [("1,500", D("1500")), ("1,000.5", D("1000.5")), ("12.5", D("12.5"))],
)
def test_en_contado_la_coma_de_miles_se_lee_y_se_guarda(
    client, arboleda, almacenista, escrito, contado
):
    conteo, _, del_cemento, de_la_arena = _conteo_del_caso_base(arboleda, almacenista)
    client.force_login(almacenista)

    mensajes = _contar(client, conteo, del_cemento, de_la_arena, escrito, "guardar")

    assert mensajes == ["Se guardó lo contado."]
    assert (del_cemento.contado, de_la_arena.contado) == (contado, D("6"))


@pytest.mark.parametrize(
    "escrito, estado, mensaje",
    [
        ("12,5", EstadoDeConteo.CAPTURANDO, "Insumo MAT-CEM: «12,5» no es una cantidad."),
        ("12.5", EstadoDeConteo.CERRADO, "El conteo no tuvo diferencias: se cerró sin ajustes."),
    ],
    ids=["con-la-coma", "control"],
)
def test_con_una_coma_que_no_es_de_miles_el_conteo_fisico_no_se_envia(
    client, arboleda, almacenista, escrito, estado, mensaje
):
    conteo, _, del_cemento, de_la_arena = _conteo_del_caso_base(arboleda, almacenista)
    client.force_login(almacenista)

    mensajes = _contar(client, conteo, del_cemento, de_la_arena, escrito, "terminar")

    assert mensajes == [mensaje]
    assert conteo.estado == estado
    assert de_la_arena.contado == D("6")


@pytest.mark.parametrize(
    "escrito, estado, mensaje",
    [
        ("12,5", EstadoDeConteo.CAPTURANDO, "Insumo MAT-CEM: «12,5» no es una cantidad."),
        (
            "12.5",
            EstadoDeConteo.CERRADO,
            "El inventario inicial no tuvo diferencias: se cerró sin ajustes.",
        ),
    ],
    ids=["con-la-coma", "control"],
)
def test_con_una_coma_que_no_es_de_miles_el_inventario_inicial_no_se_envia(
    client, arboleda, almacenista, escrito, estado, mensaje
):
    conteo, cemento, del_cemento, de_la_arena = _conteo_del_caso_base(
        arboleda, almacenista, inicial=True
    )
    client.force_login(almacenista)

    mensajes = _contar(client, conteo, del_cemento, de_la_arena, escrito, "terminar")

    assert mensajes == [mensaje]
    assert conteo.estado == estado
    # Ni un sobrante de 112.5 ton: el cemento sigue en 12.5 y no hay ajustes.
    assert libro.existencia(cemento) == D("12.5")
    assert not Ajuste.objects.exists()


@pytest.mark.parametrize("vista", ["almacen:autorizar_conteo", "almacen:rechazar_conteo"])
def test_el_conteo_que_aun_se_captura_no_se_autoriza_ni_se_rechaza(
    client, arboleda, almacenista, direccion, vista
):
    _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    client.force_login(direccion)

    respuesta = client.post(reverse(vista, args=[conteo.pk]), {"motivo": "Recuenten"})

    assert respuesta.status_code == 403
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.CAPTURANDO


def _consultas(client, url) -> int:
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as consultas:
        assert client.get(url).status_code == 200
    return len(consultas)


def test_la_bandeja_no_valua_cada_ajuste_por_separado(client, arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "100")
    url = reverse("almacen:ajustes", args=[arboleda.pk])
    client.force_login(direccion)

    def autorizados(n):
        for _ in range(n):
            ajuste = ajustes.solicitar(almacenista, cemento, D("1"), en_mas=False, motivo="merma")
            ajustes.autorizar(direccion, ajuste)

    autorizados(1)
    con_uno = _consultas(client, url)
    autorizados(5)

    assert _consultas(client, url) == con_uno


def test_el_conteo_no_valua_cada_diferencia_por_separado(client, arboleda, almacenista, direccion):
    client.force_login(direccion)

    def enviado(n):
        for i in range(n):
            _con_existencia(arboleda, almacenista, "10", clave=f"MAT-{n}-{i}")
        conteo = conteos.crear(almacenista, arboleda, todos=True)
        for renglon in conteo.renglones.all():
            conteos.contar(renglon.conteo.creado_por, renglon, D("9"))
        conteos.terminar(almacenista, conteo)
        conteos.rechazar(direccion, conteo, "Recuenten")
        return reverse("almacen:conteo", args=[conteo.pk])

    url = enviado(1)
    # Sin medir: la primera vez se llenan las cachés del proceso (el tipo de contenido del
    # ajuste, que valúa la pantalla), que la segunda ya encuentra llenas.
    client.get(url)
    con_uno = _consultas(client, url)

    assert _consultas(client, enviado(5)) == con_uno


def test_si_al_autorizar_el_ajuste_ya_no_alcanza_la_existencia_se_dice_en_la_bandeja(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    ajuste = ajustes.solicitar(almacenista, cemento, D("8"), en_mas=False, motivo="merma")
    libro.registrar_salida(cemento, Cantidad(D("5")), origen=arboleda, quien=almacenista)
    client.force_login(direccion)

    respuesta = client.post(reverse("almacen:autorizar_ajuste", args=[ajuste.pk]), follow=True)

    assert "Insumo MAT-CEM: Sale más de la existencia: hay 5 ton." in _texto(respuesta)
    ajuste.refresh_from_db()
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR


def test_si_al_autorizar_el_conteo_ya_no_alcanza_la_existencia_se_dice_en_el_conteo(
    client, arboleda, almacenista, direccion
):
    cemento = _con_existencia(arboleda, almacenista, "10")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("2"))
    conteos.terminar(almacenista, conteo)
    libro.registrar_salida(cemento, Cantidad(D("5")), origen=arboleda, quien=almacenista)
    client.force_login(direccion)

    respuesta = client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]), follow=True)

    assert "Insumo MAT-CEM: Sale más de la existencia: hay 5 ton." in _texto(respuesta)
    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR


def test_el_conteo_rechaza_una_unidad_de_otra_clave_y_acepta_la_de_otra_obra_con_la_clave(
    client, arboleda, almacenista
):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    alameda = crear_obra("Alameda")
    kilo = unidades.definir(almacenista, _insumo(alameda, "MAT-CEM"), "kilo", D("0.001"))
    lata = unidades.definir(almacenista, _insumo(alameda, "MAT-ARE", "m3"), "lata", D("0.019"))
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get(insumo=cemento)
    url = reverse("almacen:conteo", args=[conteo.pk])
    client.force_login(almacenista)

    respuesta = client.post(
        url, {f"c-{renglon.pk}": "9500", f"u-{renglon.pk}": lata.pk, "accion": "guardar"}
    )
    assert "Insumo MAT-CEM: esa unidad no es del insumo." in elemento(
        client.get(respuesta.url).text, "#contenido"
    )
    renglon.refresh_from_db()
    assert renglon.contado is None

    client.post(url, {f"c-{renglon.pk}": "9500", f"u-{renglon.pk}": kilo.pk, "accion": "guardar"})
    renglon.refresh_from_db()
    assert (renglon.contado, renglon.unidad, renglon.contado_en_opus) == (
        D("9500"),
        "kilo",
        D("9.5"),
    )


# El equivalente con una unidad de factor 1 (spec #781, D9): el cemento en bulto con «saco»
# (1 saco = 1 bulto) y, de control, «kilo» (1 kilo = 0.02 bulto).


def _cemento_en_bulto(obra, quien):
    cemento = _insumo(obra, "MAT-CEM", "bulto")
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("190"), origen=obra, quien=quien
    )
    return cemento


def _renglon_del_ajuste(client, obra, ajuste) -> str:
    html = client.get(reverse("almacen:ajustes", args=[obra.pk])).text
    return " ".join(elemento(html, f"#ajuste-{ajuste.pk}").split())


def test_el_ajuste_en_una_unidad_de_factor_1_dice_su_equivalente_antes_y_despues_de_autorizarlo(
    client, arboleda, almacenista, direccion
):
    cemento = _cemento_en_bulto(arboleda, almacenista)
    saco = unidades.definir(almacenista, cemento, "saco", D("1"))
    ajuste = ajustes.solicitar(
        almacenista, cemento, D("5"), en_mas=True, motivo="error_de_captura", unidad=saco
    )
    client.force_login(direccion)

    por_autorizar = _renglon_del_ajuste(client, arboleda, ajuste)
    assert "Autorizar" in por_autorizar  # en «Por autorizar»
    assert '5 saco en más <br><span class="tenue">5 bulto</span>' in por_autorizar

    ajustes.autorizar(direccion, ajuste)
    reciente = _renglon_del_ajuste(client, arboleda, ajuste)
    assert "Autorizar" not in reciente  # ya en «Ajustes recientes»
    assert '5 saco en más <br><span class="tenue">5 bulto</span>' in reciente


def test_el_ajuste_en_una_unidad_de_otro_factor_dice_su_equivalente(
    client, arboleda, almacenista, direccion
):
    cemento = _cemento_en_bulto(arboleda, almacenista)
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.02"))
    ajuste = ajustes.solicitar(
        almacenista, cemento, D("50"), en_mas=True, motivo="error_de_captura", unidad=kilo
    )
    client.force_login(direccion)

    renglon = _renglon_del_ajuste(client, arboleda, ajuste)

    assert '50 kilo en más <br><span class="tenue">1 bulto</span>' in renglon


def test_el_ajuste_en_la_unidad_de_opus_no_repite_la_cantidad(
    client, arboleda, almacenista, direccion
):
    cemento = _cemento_en_bulto(arboleda, almacenista)
    unidades.definir(almacenista, cemento, "saco", D("1"))  # la tiene, pero no se usa
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    client.force_login(direccion)

    renglon = _renglon_del_ajuste(client, arboleda, ajuste)

    assert "2 bulto en menos" in renglon
    assert renglon.count("bulto") == 1


@pytest.mark.parametrize(
    ("unidad", "contado", "esperado"),
    [
        ("saco", "7", "7 saco (7 bulto)"),
        ("kilo", "350", "350 kilo (7 bulto)"),
        (None, "10", "10 bulto"),
    ],
    ids=["factor-1", "otro-factor", "de-opus"],
)
def test_lo_contado_dice_su_equivalente_si_se_conto_en_una_unidad_de_compra(
    client, arboleda, almacenista, unidad, contado, esperado
):
    cemento = _cemento_en_bulto(arboleda, almacenista)
    saco = unidades.definir(almacenista, cemento, "saco", D("1"))
    otras = {"saco": saco, "kilo": unidades.definir(almacenista, cemento, "kilo", D("0.02"))}
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    renglon = conteo.renglones.get(insumo=cemento)
    conteos.contar(renglon.conteo.creado_por, renglon, D(contado), unidad=otras.get(unidad))
    conteos.terminar(almacenista, conteo)
    client.force_login(almacenista)

    html = client.get(reverse("almacen:conteo", args=[conteo.pk])).text
    celda = elemento(elemento(html, f"#insumo-{cemento.pk}"), "[data-etiqueta=Contado]")

    assert texto(celda) == esperado


def _pantalla(client, quien, vista, pk) -> str:
    client.force_login(quien)
    return client.get(reverse(f"almacen:{vista}", args=[pk])).content.decode()


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
def test_un_ajuste_del_insumo_en_un_conteo_enviado_dice_cuando_se_podra(
    client, arboleda, almacenista, direccion, time_machine, inicial
):
    """El conteo enviado ya no se edita: ni al abrir el ajuste ni al solicitarlo se manda a
    corregirlo ahí."""
    # Las 23:30 del 17/10/2026 en Durango; en UTC ya es el 18.
    time_machine.move_to(datetime.datetime(2026, 10, 18, 5, 30, tzinfo=datetime.UTC), tick=False)
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    if inicial:
        conteo = conteos.crear_inventario_inicial(almacenista, arboleda)
    else:
        conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.quitar(almacenista, conteo.renglones.get(insumo=arena))
    renglon = conteo.renglones.get()
    en_captura = elemento(
        _pantalla(client, almacenista, "solicitar_ajuste", cemento.pk), "[data-en-un-conteo]"
    )
    conteos.contar(almacenista, renglon, D("7"))
    conteos.terminar(almacenista, conteo)

    al_abrirlo = elemento(
        _pantalla(client, almacenista, "solicitar_ajuste", cemento.pk), "[data-en-un-conteo]"
    )
    pedido = client.post(
        reverse("almacen:solicitar_ajuste", args=[cemento.pk]),
        {"en_mas": "0", "cantidad": "2", "unidad": "", "motivo": "merma", "detalle": ""},
    )

    esperado = (
        f"Insumo MAT-CEM está en el {'inventario inicial' if inicial else 'conteo físico'} del "
        "17/10/2026, que espera autorización. Podrás ajustarlo cuando se autorice o se rechace."
    )
    assert texto(al_abrirlo) == esperado
    assert esperado in _texto(pedido)
    assert not Ajuste.objects.filter(conteo=None).exists()
    # Mientras se captura sí se corrige en el conteo.
    assert "corrígelo en el conteo" in texto(en_captura)
    # Control: la arena no está en el conteo.
    assert "data-en-un-conteo" not in _pantalla(client, almacenista, "solicitar_ajuste", arena.pk)
    # Y resuelto el conteo, el cemento vuelve a ajustarse.
    conteos.rechazar(direccion, conteo, "Cuenta otra vez")
    assert "data-en-un-conteo" not in _pantalla(client, almacenista, "solicitar_ajuste", cemento.pk)


QUIEN_AUTORIZA = "dirección u otra persona con ese permiso"


def test_a_quien_espera_se_le_dice_quien_autoriza_su_ajuste(
    client, arboleda, almacenista, direccion
):
    otro = crear_usuario("otro-almacenista")
    asignar(otro, "almacenista", arboleda)
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    arena = _con_existencia(arboleda, almacenista, "6", clave="MAT-ARE")
    suyo = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    ajeno = ajustes.solicitar(otro, arena, D("1"), en_mas=False, motivo="merma")
    client.force_login(almacenista)

    assert f"Autoriza Pendiente {QUIEN_AUTORIZA}" in texto(
        _renglon_del_ajuste(client, arboleda, suyo)
    )
    del_ajeno = texto(_renglon_del_ajuste(client, arboleda, ajeno))
    assert "Autoriza Pendiente" in del_ajeno and QUIEN_AUTORIZA not in del_ajeno
    client.force_login(direccion)
    de_direccion = texto(_renglon_del_ajuste(client, arboleda, suyo))
    assert "Autoriza Pendiente" in de_direccion and QUIEN_AUTORIZA not in de_direccion


def test_a_quien_envio_el_conteo_se_le_dice_quien_lo_autoriza(
    client, arboleda, almacenista, direccion
):
    conteo, _ = _conteo_enviado(arboleda, almacenista)

    firmas = texto(elemento(_pantalla(client, almacenista, "conteo", conteo.pk), "[data-firmas]"))
    de_direccion = texto(
        elemento(_pantalla(client, direccion, "conteo", conteo.pk), "[data-firmas]")
    )

    assert f"Autoriza Pendiente {QUIEN_AUTORIZA}" in firmas
    assert "Autoriza Pendiente" in de_direccion and QUIEN_AUTORIZA not in de_direccion


def _conteo_enviado(arboleda, almacenista):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(almacenista, conteo.renglones.get(), D("7"))
    conteos.terminar(almacenista, conteo)
    return conteo, cemento


def test_autorizar_el_conteo_va_en_la_banda_como_en_los_demas(
    client, arboleda, almacenista, direccion
):
    """Primero «Autorizar» y después «Rechazar», en rojo, en la banda de lo que espera."""
    conteo, _ = _conteo_enviado(arboleda, almacenista)

    html = _pantalla(client, direccion, "conteo", conteo.pk)

    banda = elemento(html, "[data-autorizacion]")
    assert banda.startswith('<section class="espera"')
    rechazar = '<button type="button" class="boton boton--peligro" popovertarget="rechazar-conteo">'
    assert banda.index("Autorizar el conteo completo") < banda.index(rechazar)
    assert "cabecera__acciones" not in elemento(html, "#contenido")
    # Control: a quien lo envió no se le ofrece.
    assert "data-autorizacion" not in _pantalla(client, almacenista, "conteo", conteo.pk)


def test_rechazar_un_ajuste_pide_el_motivo_en_su_ventana(client, arboleda, almacenista, direccion):
    cemento = _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    client.force_login(direccion)

    renglon = _renglon_del_ajuste(client, arboleda, ajuste)

    assert f'popovertarget="rechazar-{ajuste.pk}">Rechazar<' in renglon
    ventana = elemento(renglon, f"#rechazar-{ajuste.pk}")
    assert texto(elemento(ventana, f"#rechazar-{ajuste.pk}-titulo")) == "Rechazar ajuste"
    assert texto(elemento(ventana, f"#rechazar-{ajuste.pk}-cual")) == "Insumo MAT-CEM"
    assert reverse("almacen:rechazar_ajuste", args=[ajuste.pk]) in ventana


def test_descartar_el_conteo_pregunta_antes(client, arboleda, almacenista):
    _con_existencia(arboleda, almacenista, "10", clave="MAT-CEM")
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    descartar = reverse("almacen:descartar_conteo", args=[conteo.pk])

    zona = elemento(_pantalla(client, almacenista, "conteo", conteo.pk), "[data-descartar]")

    ventana = elemento(zona, "#descartar-conteo")
    assert 'popovertarget="descartar-conteo">Descartar el conteo<' in zona
    assert "¿Descartar el conteo? Se borra lo contado y no se puede recuperar." in texto(ventana)
    assert descartar in ventana and zona.count("<form") == 1  # ninguno fuera de la ventana

    # Sin insumos no hay nada que perder: se descarta directo.
    conteos.quitar(almacenista, conteo.renglones.get())
    vacia = elemento(_pantalla(client, almacenista, "conteo", conteo.pk), "[data-descartar]")
    assert descartar in vacia and "popover" not in vacia
