"""El catálogo de almacenes: quien administra obras ve qué obras surte cada uno, le cambia el nombre
y le conecta o le separa una obra que todavía no tiene movimientos (spec #210)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, almacenes, conteos, libro, traspasos
from almacen.models import Ajuste, Almacen, EstadoDeConteo, Existencia, MotivoDeAjuste
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, opciones, texto

pytestmark = pytest.mark.django_db

ETAPA_1, ETAPA_2, FRESNOS = "Cumbres Etapa 1", "Cumbres Etapa 2", "Los Fresnos"
YA_TIENE = "Cumbres Etapa 2 ya tiene movimientos de almacén: no puede cambiar de almacén."


@pytest.fixture
def ines():
    return crear_administrador("ines")


@pytest.fixture
def obras():
    return {nombre: crear_obra(nombre) for nombre in (ETAPA_1, ETAPA_2, FRESNOS)}


@pytest.fixture
def tomas(obras):
    usuario = crear_usuario("tomas")
    for obra in obras.values():
        asignar(usuario, "almacenista", obra)
    return usuario


@pytest.fixture
def direccion(obras):
    usuario = crear_usuario("direccion")
    for obra in obras.values():
        asignar(usuario, "direccion", obra)
    return usuario


@pytest.fixture
def pantalla(client, ines, obras):
    client.force_login(ines)
    return Pantalla(client, obras)


class Pantalla:
    """El catálogo como lo usa Inés: por el nombre de la obra, no por pk."""

    def __init__(self, client, obras):
        self.client, self.obras = client, obras

    def lista(self) -> dict[str, list[str]]:
        """Cada almacén de la lista con las obras que surte."""
        html = self.client.get(reverse("almacen:almacenes")).text
        tabla = elemento(html, "[data-almacenes]")
        return {
            texto(renglon.partition("</a>")[0]): [
                texto(o) for o in elementos(renglon, "[data-surte]")
            ]
            for renglon in elementos(tabla, "[data-almacen]")
        }

    def ver(self, de: str, **consulta) -> str:
        almacen = almacenes.de(self.obras[de])
        return self.client.get(reverse("almacen:almacen", args=[almacen.pk]), consulta).text

    def conectables(self, de: str) -> list[str]:
        """Las obras que se ofrece conectar al almacén de `de`."""
        seccion = elemento(self.ver(de), "[data-conectar]")
        return [nombre for valor, nombre in opciones(seccion) if valor]

    def no_conectables(self, de: str) -> list[str]:
        lista = elemento(self.ver(de), "[data-no-se-conectan]")
        return [texto(motivo) for motivo in elementos(lista, "[data-impedimento]")]

    def conectar(self, obra: str, al_de: str, **datos) -> str:
        """Conecta `obra` al almacén que hoy surte a `al_de` y da la pantalla que queda."""
        return self._envia("almacen:conectar_obra", obra, al_de, datos)

    def separar(self, obra: str, del_de: str | None = None) -> str:
        return self._envia("almacen:separar_obra", obra, del_de or obra, {})

    def _envia(self, ruta, obra, de, datos) -> str:
        almacen = almacenes.de(self.obras[de])
        respuesta = self.client.post(
            reverse(ruta, args=[almacen.pk]), {"obra": self.obras[obra].pk, **datos}, follow=True
        )
        assert respuesta.status_code == 200
        return respuesta.text

    def renombrar(self, de: str, nombre: str, mostrado: str | None = None):
        almacen = almacenes.de(self.obras[de])
        return self.client.post(
            reverse("almacen:almacen", args=[almacen.pk]),
            {"nombre": nombre, "initial-nombre": mostrado or almacen.nombre},
            follow=True,
        ).text


def _error(html: str) -> str:
    ((mensaje, nivel),) = mensajes_con_su_nivel(html)
    assert nivel == "error"
    return mensaje


def _entran(obra, quien, cantidad="100", clave="MAT-CEM") -> Insumo:
    insumo = Insumo.objects.filter(obra=obra, clave=clave).first() or _insumo(
        obra, clave=clave, unidad="bulto"
    )
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D("200"), origen=obra, quien=quien
    )
    return insumo


def _surtidas(obra) -> list[str]:
    return [o.nombre for o in almacenes.obras(almacenes.de(obra))]


# ───── Quién ─────


def test_ines_ve_los_tres_almacenes_con_una_obra_cada_uno(pantalla):
    assert pantalla.lista() == {ETAPA_1: [ETAPA_1], ETAPA_2: [ETAPA_2], FRESNOS: [FRESNOS]}

    menu = elemento(pantalla.client.get(reverse("almacen:almacenes")).text, "#menu")
    assert f'href="{reverse("almacen:almacenes")}"' in menu


def test_tomas_no_abre_el_catalogo_ni_lo_ve_en_su_menu(client, obras, tomas):
    client.force_login(tomas)
    suyo = almacenes.de(obras[ETAPA_1])
    otra = {"obra": obras[ETAPA_2].pk}

    assert client.get(reverse("almacen:almacenes")).status_code == 403
    assert client.get(reverse("almacen:almacen", args=[suyo.pk])).status_code == 403
    for ruta in ("almacen:almacen", "almacen:conectar_obra", "almacen:separar_obra"):
        respuesta = client.post(reverse(ruta, args=[suyo.pk]), {"nombre": "Cumbres", **otra})
        assert respuesta.status_code == 403, ruta
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1]
    assert almacenes.de(obras[ETAPA_1]).nombre == ETAPA_1

    existencias = client.get(reverse("almacen:existencias", args=[obras[ETAPA_1].pk]))
    assert existencias.status_code == 200
    menu = elemento(existencias.text, "#menu")
    assert reverse("almacen:almacenes") not in menu
    assert reverse("almacen:existencias", args=[obras[ETAPA_1].pk]) in menu


# ───── Conectar ─────


def test_conectar_etapa_2_deja_las_dos_en_el_almacen_de_etapa_1_con_sus_100_bultos(
    pantalla, obras, tomas
):
    cemento = _entran(obras[ETAPA_1], tomas)
    cemento_2 = _insumo(obras[ETAPA_2], unidad="bulto")
    assert ETAPA_2 in pantalla.conectables(ETAPA_1)

    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert mensajes_con_su_nivel(html) == [
        ("«Cumbres Etapa 1» ahora surte también a Cumbres Etapa 2.", "success")
    ]
    surte = elemento(html, "[data-obras-que-surte]")
    assert len(elementos(surte, "[data-surtida]")) == 2
    assert pantalla.lista() == {ETAPA_1: [ETAPA_1, ETAPA_2], FRESNOS: [FRESNOS]}
    assert libro.existencia(cemento) == libro.existencia(cemento_2) == D("100")


def test_al_conectar_se_borra_el_almacen_vacio_con_sus_existencias_sin_mover(pantalla, obras):
    cemento_2 = _insumo(obras[ETAPA_2], unidad="bulto")
    libro.preparar_existencias([cemento_2])  # una fila en ceros, sin movimientos
    assert Existencia.objects.filter(almacen=almacenes.de(obras[ETAPA_2])).exists()

    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert not Existencia.objects.exists()
    assert Almacen.objects.count() == 2


def test_mover_una_obra_de_un_almacen_comun_no_borra_el_que_deja(pantalla, obras):
    compartir(obras[ETAPA_1], obras[ETAPA_2])

    pantalla.conectar(ETAPA_2, al_de=FRESNOS)

    assert pantalla.lista() == {ETAPA_1: [ETAPA_1], ETAPA_2: [], FRESNOS: [ETAPA_2, FRESNOS]}


def test_conectar_dos_veces_no_cambia_nada_la_segunda(pantalla, obras):
    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)
    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert mensajes_con_su_nivel(html) == [
        ("«Cumbres Etapa 1» ya surte a Cumbres Etapa 2: no cambió nada.", "info")
    ]
    assert Cambio.objects.filter(descripcion__startswith="Conectó").count() == 1


@pytest.mark.parametrize("obra", ["", "abc", "999999", "9" * 40])
def test_sin_una_obra_que_exista_no_se_conecta_ni_se_separa_nada(pantalla, obras, obra):
    compartir(obras[ETAPA_1], obras[ETAPA_2])
    comun = almacenes.de(obras[ETAPA_1])

    for ruta, que in (("conectar_obra", "conecta"), ("separar_obra", "separa")):
        respuesta = pantalla.client.post(
            reverse(f"almacen:{ruta}", args=[comun.pk]), {"obra": obra}, follow=True
        )
        assert _error(respuesta.text) == f"Elige la obra que se {que}."
    pantalla_del_almacen = pantalla.ver(ETAPA_1, conectar=obra)
    assert elementos(pantalla_del_almacen, "[data-obras-que-surte]")
    assert not elementos(pantalla_del_almacen, "[data-por-confirmar]")
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]


# ───── El nombre ─────


def test_el_almacen_se_llama_cumbres_y_asi_sale_en_el_catalogo(pantalla, obras):
    compartir(obras[ETAPA_1], obras[ETAPA_2])

    html = pantalla.renombrar(ETAPA_1, "  Cumbres ")

    assert mensajes_con_su_nivel(html) == [("«Cumbres» guardado.", "success")]
    assert pantalla.lista()["Cumbres"] == [ETAPA_1, ETAPA_2]


@pytest.mark.parametrize("nombre", ["Los Fresnos", "los  FRESNOS "])
def test_un_nombre_que_ya_existe_se_rechaza(pantalla, obras, nombre):
    html = pantalla.renombrar(ETAPA_1, nombre)

    escrito = " ".join(nombre.split())
    formulario = elemento(html, "[data-nombre-del-almacen]")
    assert f"Ya existe un almacén que se llama «{escrito}»." in texto(formulario)
    assert almacenes.de(obras[ETAPA_1]).nombre == ETAPA_1
    assert not Cambio.objects.filter(descripcion__contains="almacén").exists()


def test_cambiarle_solo_las_mayusculas_a_su_propio_nombre_si_se_puede(pantalla, obras):
    pantalla.renombrar(ETAPA_1, "CUMBRES ETAPA 1")

    assert almacenes.de(obras[ETAPA_1]).nombre == "CUMBRES ETAPA 1"


def test_guardar_el_nombre_sin_cambiarlo_no_choca_con_otro_que_ya_se_llamaba_casi_igual(
    pantalla, obras
):
    Almacen.objects.create(nombre="CUMBRES ETAPA 1")

    html = pantalla.renombrar(ETAPA_1, ETAPA_1)

    assert mensajes_con_su_nivel(html) == [("«Cumbres Etapa 1» guardado.", "success")]


def test_no_pisa_el_nombre_que_otra_persona_le_puso_mientras_tanto(pantalla, obras):
    pantalla.renombrar(ETAPA_1, "Bodega norte")

    html = pantalla.renombrar(ETAPA_1, "Cumbres", mostrado=ETAPA_1)

    assert almacenes.de(obras[ETAPA_1]).nombre == "Bodega norte"
    assert "ahora dice «Bodega norte»" in texto(elemento(html, "[data-nombre-del-almacen]"))


def test_si_el_almacen_desaparece_mientras_le_cambian_el_nombre_lo_dice_en_la_lista(
    pantalla, obras, ines, monkeypatch
):
    renombrar = almacenes.renombrar

    def con_la_obra_ya_en_otro(*args, **opciones):
        assert almacenes.conectar(ines, obras[ETAPA_1], almacenes.de(obras[FRESNOS]))
        renombrar(*args, **opciones)

    monkeypatch.setattr(almacenes, "renombrar", con_la_obra_ya_en_otro)

    html = pantalla.renombrar(ETAPA_1, "Cumbres")

    assert "ya no existe" in _error(html)
    assert len(elementos(elemento(html, "[data-almacenes]"), "[data-almacen]")) == 2


# ───── La obra con historia ─────


def _con_un_traspaso_hacia_etapa_2(obras, tomas, direccion):
    cemento = _entran(obras[FRESNOS], tomas, "10")
    traspasos.enviar(tomas, obras[FRESNOS], obras[ETAPA_2], [traspasos.PorEnviar(cemento, D("3"))])


def _con_un_ajuste_por_autorizar(obras, tomas, direccion):
    cemento = _insumo(obras[ETAPA_2], unidad="bulto")
    ajustes.solicitar(tomas, cemento, D("2"), en_mas=True, motivo=MotivoDeAjuste.MERMA)


def _con_un_conteo_rechazado(obras, tomas, direccion):
    conteo = _por_autorizar(obras[ETAPA_2], tomas)
    conteos.rechazar(direccion, conteo, "Se contó mal.")
    # Sin los ajustes que armó, que también la detendrían: aquí la detiene el conteo.
    Ajuste.objects.filter(conteo=conteo).delete()


def _con_un_conteo_cerrado_sin_diferencias(obras, tomas, direccion):
    conteo = _por_autorizar(obras[ETAPA_2], tomas, D("0"))
    conteo.refresh_from_db()
    assert (conteo.estado, Ajuste.objects.count()) == (EstadoDeConteo.CERRADO, 0)


def _por_autorizar(obra, quien, contado=D("5")):
    """El inventario inicial de `obra` con 5 bultos de cemento contados, enviado."""
    cemento = Insumo.objects.filter(obra=obra, clave="MAT-CEM").first() or _insumo(
        obra, unidad="bulto"
    )
    conteo = conteos.crear_inventario_inicial(quien, obra)
    conteos.contar(quien, conteos.agregar(quien, conteo, cemento), contado)
    conteos.terminar(quien, conteo)
    return conteo


@pytest.mark.parametrize(
    "historia",
    [
        _con_un_traspaso_hacia_etapa_2,
        _con_un_ajuste_por_autorizar,
        _con_un_conteo_rechazado,
        _con_un_conteo_cerrado_sin_diferencias,
    ],
)
def test_etapa_2_con_historia_no_se_conecta(pantalla, obras, tomas, direccion, historia):
    historia(obras, tomas, direccion)

    assert ETAPA_2 not in pantalla.conectables(ETAPA_1)
    assert YA_TIENE in pantalla.no_conectables(ETAPA_1)
    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == YA_TIENE
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1]


def test_con_movimientos_en_las_dos_ninguna_se_conecta_a_la_otra(pantalla, obras, tomas):
    _entran(obras[ETAPA_1], tomas)
    _entran(obras[ETAPA_2], tomas, "7")

    assert pantalla.conectables(ETAPA_1) == pantalla.conectables(ETAPA_2) == [FRESNOS]
    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == YA_TIENE
    assert _error(pantalla.conectar(ETAPA_1, al_de=ETAPA_2)) == YA_TIENE.replace(ETAPA_2, ETAPA_1)
    assert len(pantalla.lista()) == 3


# ───── Con un conteo abierto ─────


def test_con_un_conteo_en_captura_en_cumbres_etapa_2_no_entra(pantalla, obras, tomas):
    _entran(obras[ETAPA_1], tomas)
    pantalla.renombrar(ETAPA_1, "Cumbres")
    conteos.crear(tomas, obras[ETAPA_1])
    detenido = (
        "«Cumbres» tiene un conteo físico en captura: ninguna obra entra ni sale de ese almacén "
        "hasta que se termine o se descarte; si tiene diferencias, hasta que se autorice o se "
        "rechace."
    )

    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == detenido
    html = pantalla.ver(ETAPA_1)
    assert texto(elemento(html, "[data-detenido]")) == detenido
    assert not elementos(html, "[data-conectar]")
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1]
    # Los Fresnos no tiene conteo: a ese sí se ofrece.
    assert ETAPA_2 in pantalla.conectables(FRESNOS)


def test_por_autorizar_tampoco_entra_y_ya_autorizado_si(pantalla, obras, tomas, direccion):
    conteo = _por_autorizar(obras[ETAPA_1], tomas)

    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == (
        "«Cumbres Etapa 1» tiene un inventario inicial por autorizar: ninguna obra entra ni sale "
        "de ese almacén hasta que se autorice o se rechace."
    )
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1]

    conteos.autorizar(direccion, conteo)
    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]


def test_el_conteo_del_almacen_que_deja_tambien_la_detiene(pantalla, obras, tomas):
    compartir(obras[ETAPA_1], obras[ETAPA_2])
    conteos.crear(tomas, obras[ETAPA_1])

    en_captura = "«Cumbres Etapa 1» tiene un conteo físico en captura"
    assert _error(pantalla.conectar(ETAPA_2, al_de=FRESNOS)).startswith(en_captura)
    assert _error(pantalla.separar(ETAPA_2)).startswith(en_captura)
    renglon = elemento(pantalla.ver(ETAPA_1), f"[data-surtida={ETAPA_2}]")
    assert not elementos(renglon, "[data-separar]")
    assert texto(elemento(renglon, "[data-impedimento]")).startswith(en_captura)
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]


# ───── Separar ─────


def test_etapa_2_sin_movimientos_se_separa_y_vuelve_a_su_almacen_vacio(pantalla, obras, tomas):
    cemento = _entran(obras[ETAPA_1], tomas)
    cemento_2 = _insumo(obras[ETAPA_2], unidad="bulto")
    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)
    pantalla.renombrar(ETAPA_1, "Cumbres")
    assert libro.existencia(cemento_2) == D("100")

    html = pantalla.separar(ETAPA_2)

    assert mensajes_con_su_nivel(html) == [
        (
            "Cumbres Etapa 2 se separó de «Cumbres»: ahora la surte «Cumbres Etapa 2».",
            "success",
        )
    ]
    assert pantalla.lista() == {"Cumbres": [ETAPA_1], ETAPA_2: [ETAPA_2], FRESNOS: [FRESNOS]}
    assert libro.existencia(cemento) == D("100")
    assert libro.existencia(cemento_2) == D("0")


def test_ni_la_que_saco_1_bulto_ni_la_que_compro_se_separan(pantalla, obras, tomas):
    _entran(obras[ETAPA_1], tomas)
    compartir(obras[ETAPA_1], obras[ETAPA_2], obras[FRESNOS])
    cemento_2 = _insumo(obras[ETAPA_2], unidad="bulto")
    libro.registrar_salida(cemento_2, Cantidad(D("1")), origen=obras[ETAPA_2], quien=tomas)

    html = pantalla.ver(ETAPA_1)
    for nombre in (ETAPA_1, ETAPA_2):
        motivo = YA_TIENE.replace(ETAPA_2, nombre)
        renglon = elemento(html, f"[data-surtida={nombre}]")
        assert not elementos(renglon, "[data-separar]")
        assert texto(elemento(renglon, "[data-impedimento]")) == motivo
        assert _error(pantalla.separar(nombre)) == motivo
    # Los Fresnos no ha movido nada: a ella sí se le ofrece.
    assert elementos(elemento(html, f"[data-surtida={FRESNOS}]"), "[data-separar]")
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2, FRESNOS]


def _abrio_un_conteo_del_insumo_de_etapa_1(obras, tomas):
    cemento = _insumo(obras[ETAPA_1], unidad="bulto")
    _cuenta_en_0(tomas, conteos.crear(tomas, obras[ETAPA_2]), cemento)


def _su_insumo_se_conto_en_0_en_el_conteo_de_etapa_1(obras, tomas):
    arena = _insumo(obras[ETAPA_2], clave="MAT-ARE", unidad="m3")
    _cuenta_en_0(tomas, conteos.crear(tomas, obras[ETAPA_1]), arena)


def _cuenta_en_0(quien, conteo, insumo):
    """Cuenta en 0 un insumo sin existencia y termina: se cierra sin ajustes que también detengan a
    la obra."""
    conteos.contar(quien, conteos.agregar(quien, conteo, insumo), D("0"))
    conteos.terminar(quien, conteo)
    conteo.refresh_from_db()
    assert (conteo.estado, Ajuste.objects.count()) == (EstadoDeConteo.CERRADO, 0)


@pytest.mark.parametrize(
    "historia",
    [_abrio_un_conteo_del_insumo_de_etapa_1, _su_insumo_se_conto_en_0_en_el_conteo_de_etapa_1],
)
def test_un_conteo_ya_cerrado_del_almacen_comun_tampoco_la_deja_salir(
    pantalla, obras, tomas, historia
):
    """En un almacén común el conteo cuenta como historia de la obra que lo abrió y de la del
    insumo que se contó, no de todas las que surte."""
    compartir(obras[ETAPA_1], obras[ETAPA_2], obras[FRESNOS])
    historia(obras, tomas)

    html = pantalla.ver(ETAPA_1)
    renglon = elemento(html, f"[data-surtida={ETAPA_2}]")
    assert not elementos(renglon, "[data-separar]")
    assert texto(elemento(renglon, "[data-impedimento]")) == YA_TIENE
    assert _error(pantalla.separar(ETAPA_2)) == YA_TIENE
    # Los Fresnos ni lo abrió ni tiene lo que se contó: a ella sí se le ofrece.
    assert elementos(elemento(html, f"[data-surtida={FRESNOS}]"), "[data-separar]")
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2, FRESNOS]


def test_no_sale_la_obra_de_quien_espera_un_ajuste_y_solo_tiene_rol_en_ella(
    pantalla, obras, tomas, direccion
):
    """Luis pidió, desde Etapa 2, un ajuste de una clave que Etapa 2 no tiene: va con el insumo de
    Etapa 1. Si su obra saliera, el aviso de la resolución no tendría dónde llegarle."""
    cemento = _entran(obras[ETAPA_1], tomas)
    compartir(obras[ETAPA_1], obras[ETAPA_2], obras[FRESNOS])
    luis = crear_usuario("luis")
    asignar(luis, "almacenista", obras[ETAPA_2])
    ajuste = ajustes.solicitar(luis, cemento, D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA)
    detenida = (
        "«Cumbres Etapa 1» tiene por autorizar un ajuste que pidió luis, que solo tiene rol en "
        "Cumbres Etapa 2: esa obra no cambia de almacén hasta que se autorice o se rechace."
    )

    html = pantalla.ver(ETAPA_1)
    renglon = elemento(html, f"[data-surtida={ETAPA_2}]")
    assert not elementos(renglon, "[data-separar]")
    assert texto(elemento(renglon, "[data-impedimento]")) == detenida
    assert _error(pantalla.separar(ETAPA_2)) == detenida
    # A Los Fresnos, donde Luis no está, no la detiene.
    assert elementos(elemento(html, f"[data-surtida={FRESNOS}]"), "[data-separar]")

    ajustes.rechazar(direccion, ajuste, "Recuenta")
    pantalla.separar(ETAPA_2)
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, FRESNOS]


def test_el_ajuste_de_quien_tiene_rol_en_otra_obra_del_almacen_no_la_detiene(
    pantalla, obras, tomas
):
    """Tomás tiene rol en las tres: su ajuste no detiene a ninguna, tampoco a la primera. La del
    insumo no sale por su propia historia."""
    compartir(obras[ETAPA_1], obras[ETAPA_2], obras[FRESNOS])
    cemento = _entran(obras[ETAPA_2], tomas)
    ajustes.solicitar(tomas, cemento, D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA)

    impiden = {
        movible.obra.nombre: movible.impedimentos
        for movible in almacenes.por_separar(almacenes.de(obras[ETAPA_1]))
    }
    assert impiden == {ETAPA_1: [], ETAPA_2: [YA_TIENE], FRESNOS: []}

    pantalla.separar(ETAPA_1)

    assert _surtidas(obras[ETAPA_2]) == [ETAPA_2, FRESNOS]


def test_un_almacen_que_surte_a_una_sola_obra_no_ofrece_separarla(pantalla, obras):
    renglon = elemento(pantalla.ver(ETAPA_1), f"[data-surtida={ETAPA_1}]")
    assert not elementos(renglon, "[data-separar]")
    assert "Es la única que surte" in texto(renglon)
    assert _error(pantalla.separar(ETAPA_1)) == (
        "«Cumbres Etapa 1» surte solo a Cumbres Etapa 1: no hay de qué separarla."
    )
    assert len(pantalla.lista()) == 3

    compartir(obras[ETAPA_1], obras[ETAPA_2])
    renglon = elemento(pantalla.ver(ETAPA_1), f"[data-surtida={ETAPA_1}]")
    assert elementos(renglon, "[data-separar]")


def test_separar_dos_veces_no_cambia_nada_la_segunda(pantalla, obras):
    compartir(obras[ETAPA_1], obras[ETAPA_2])
    pantalla.separar(ETAPA_2, del_de=ETAPA_1)
    suyo = almacenes.de(obras[ETAPA_2])

    html = pantalla.separar(ETAPA_2, del_de=ETAPA_1)

    assert mensajes_con_su_nivel(html) == [
        ("«Cumbres Etapa 1» ya no surte a Cumbres Etapa 2: no cambió nada.", "info")
    ]
    assert almacenes.de(obras[ETAPA_2]) == suyo
    assert Cambio.objects.filter(descripcion__startswith="Separó").count() == 1


def test_al_separarse_no_le_quita_su_nombre_a_otro_almacen(pantalla, obras):
    compartir(obras[ETAPA_1], obras[ETAPA_2])
    almacenes_sin_obras = Almacen.objects.filter(ligas=None)
    almacenes_sin_obras.delete()  # el que `compartir` dejó con ese nombre
    pantalla.renombrar(FRESNOS, ETAPA_2)

    pantalla.separar(ETAPA_2, del_de=ETAPA_1)

    assert pantalla.lista() == {
        ETAPA_1: [ETAPA_1],
        ETAPA_2: [FRESNOS],
        "Cumbres Etapa 2 (2)": [ETAPA_2],
    }


def test_al_separarse_tampoco_repite_un_nombre_que_solo_cambia_en_mayusculas(pantalla, obras):
    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)
    pantalla.renombrar(ETAPA_1, "CUMBRES ETAPA 2")

    pantalla.separar(ETAPA_2)

    assert pantalla.lista() == {
        "CUMBRES ETAPA 2": [ETAPA_1],
        "Cumbres Etapa 2 (2)": [ETAPA_2],
        FRESNOS: [FRESNOS],
    }


# ───── La misma clave, distinta ─────


def test_con_la_varilla_en_ton_y_en_kg_no_se_conecta_y_dice_en_que_unidad_esta(pantalla, obras):
    _insumo(obras[ETAPA_1], clave="MAT-VAR", unidad="TON")
    _insumo(obras[ETAPA_2], clave="MAT-VAR", unidad="KG")
    dice = "MAT-VAR está en TON en Cumbres Etapa 1 y en KG en Cumbres Etapa 2."

    assert ETAPA_2 not in pantalla.conectables(ETAPA_1)
    assert pantalla.no_conectables(ETAPA_1) == [dice]
    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == dice

    _insumo(obras[ETAPA_1], clave="MAT-CEM", unidad="bulto")
    _insumo(obras[ETAPA_2], clave="MAT-CEM", unidad="saco")
    _insumo(obras[ETAPA_1], clave="MAT-ARE", unidad="m3")
    _insumo(obras[ETAPA_2], clave="MAT-ARE", unidad="m3")
    las_dos = [
        "MAT-CEM está en bulto en Cumbres Etapa 1 y en saco en Cumbres Etapa 2.",
        dice,
    ]
    assert pantalla.no_conectables(ETAPA_1) == las_dos
    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == " ".join(las_dos)
    assert len(pantalla.lista()) == 3


def test_la_unidad_se_compara_con_todas_las_obras_del_almacen(pantalla, obras):
    """El almacén se pide desde Etapa 1; la que tiene la varilla es la otra que surte."""
    compartir(obras[ETAPA_1], obras[FRESNOS])
    _insumo(obras[FRESNOS], clave="MAT-VAR", unidad="TON")
    _insumo(obras[ETAPA_2], clave="MAT-VAR", unidad="KG")

    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == (
        "MAT-VAR está en TON en Los Fresnos y en KG en Cumbres Etapa 2."
    )


def test_la_clave_que_ya_se_movio_se_compara_aunque_ahora_sea_mano_de_obra(pantalla, obras, tomas):
    """Ninguna de las dos la compra ya: solo la detiene que se movió."""
    _insumo(obras[ETAPA_1], clave="MAT-VAR", unidad="TON")
    _entran(obras[ETAPA_1], tomas, clave="MAT-VAR")
    _insumo(obras[ETAPA_2], clave="MAT-VAR", unidad="KG")
    Insumo.objects.filter(clave="MAT-VAR").update(tipo=2, naturaleza="Mano de obra")

    assert _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1)) == (
        "MAT-VAR está en TON en Cumbres Etapa 1 y en KG en Cumbres Etapa 2."
    )


def test_ton_y_ton_con_punto_son_la_misma_unidad(pantalla, obras):
    _insumo(obras[ETAPA_1], clave="MAT-VAR", unidad="TON")
    _insumo(obras[ETAPA_2], clave="MAT-VAR", unidad="Ton.")

    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]


def test_un_oficial_en_jor_y_en_hr_no_detiene_ni_pregunta(pantalla, obras):
    for obra, unidad, descripcion in (
        (ETAPA_1, "JOR", "Oficial albañil"),
        (ETAPA_2, "HR", "Oficial de albañilería"),
    ):
        Insumo.objects.create(
            obra=obras[obra],
            clave="MO-OFI",
            descripcion=descripcion,
            unidad=unidad,
            tipo=2,
            naturaleza="Mano de obra",
            costo=D("700"),
        )

    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]


@pytest.fixture
def cemento_gris_y_blanco(obras):
    _insumo(obras[ETAPA_1], unidad="bulto", descripcion="Cemento gris")
    return _insumo(obras[ETAPA_2], unidad="bulto", descripcion="Cemento blanco")


def _campo(html: str, nombre: str) -> str:
    formulario = elemento(html, "[data-confirmar]")
    return formulario.split(f'name="{nombre}" value="')[1].split('"')[0]


def test_con_otra_descripcion_ensena_las_dos_y_no_conecta_hasta_confirmar(
    pantalla, obras, cemento_gris_y_blanco
):
    _insumo(obras[ETAPA_1], clave="MAT-ARE", descripcion="Arena")
    _insumo(obras[ETAPA_2], clave="MAT-ARE", descripcion="Arena")

    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    por_confirmar = elemento(html, "[data-por-confirmar]")
    (diferencia,) = elementos(por_confirmar, "[data-diferencia]")
    assert texto(diferencia) == "MAT-CEM Cemento gris (Cumbres Etapa 1) Cemento blanco"
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1]
    assert not Cambio.objects.filter(descripcion__startswith="Conectó").exists()

    assert _campo(html, "obra") == str(obras[ETAPA_2].pk)
    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1, confirmado=_campo(html, "confirmado"))
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]
    assert not elementos(html, "[data-por-confirmar]")


@pytest.mark.parametrize("la_que_cambia", [ETAPA_1, ETAPA_2])
def test_si_la_descripcion_cambio_despues_de_verla_lo_dice_y_vuelve_a_preguntar(
    pantalla, obras, cemento_gris_y_blanco, la_que_cambia
):
    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1)
    assert not elementos(html, "[data-mensajes]")  # la primera vez no hay nada que avisar
    confirmado = _campo(html, "confirmado")
    Insumo.objects.filter(obra=obras[la_que_cambia]).update(descripcion="Mortero")

    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1, confirmado=confirmado)

    assert mensajes_con_su_nivel(html) == [
        (
            "Las descripciones cambiaron desde que las viste: revísalas y confirma de nuevo.",
            "warning",
        )
    ]
    assert "Mortero" in texto(elemento(html, "[data-diferencia]"))
    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1]


def test_ensena_cada_descripcion_distinta_de_las_obras_del_almacen(
    pantalla, obras, cemento_gris_y_blanco
):
    compartir(obras[ETAPA_1], obras[FRESNOS])
    _insumo(obras[FRESNOS], unidad="bulto", descripcion="Cemento Portland")

    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert [texto(d) for d in elementos(html, "[data-diferencia]")] == [
        "MAT-CEM Cemento gris (Cumbres Etapa 1) Cemento blanco",
        "MAT-CEM Cemento Portland (Los Fresnos) Cemento blanco",
    ]


def test_la_misma_otra_descripcion_en_dos_obras_del_almacen_sale_una_sola_vez(
    pantalla, obras, cemento_gris_y_blanco
):
    compartir(obras[ETAPA_1], obras[FRESNOS])
    _insumo(obras[FRESNOS], unidad="bulto", descripcion="CEMENTO  gris")

    html = pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert [texto(d) for d in elementos(html, "[data-diferencia]")] == [
        "MAT-CEM Cemento gris (Cumbres Etapa 1) Cemento blanco"
    ]


@pytest.mark.parametrize("otra", ["Cemento gris", "CEMENTO  gris "])
def test_con_la_misma_descripcion_no_pregunta(pantalla, obras, otra):
    _insumo(obras[ETAPA_1], unidad="bulto", descripcion="Cemento gris")
    _insumo(obras[ETAPA_2], unidad="bulto", descripcion=otra)

    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)

    assert _surtidas(obras[ETAPA_1]) == [ETAPA_1, ETAPA_2]


# ───── El historial ─────


def test_conectar_separar_y_cambiar_el_nombre_dejan_cada_uno_su_renglon(pantalla, obras, ines):
    dejado = almacenes.de(obras[ETAPA_2]).pk
    pantalla.conectar(ETAPA_2, al_de=ETAPA_1)
    pantalla.renombrar(ETAPA_1, "Cumbres")
    pantalla.separar(ETAPA_2)

    comun, suyo = almacenes.de(obras[ETAPA_1]), almacenes.de(obras[ETAPA_2])
    cambios = list(Cambio.objects.order_by("pk"))
    assert {cambio.quien for cambio in cambios} == {ines}
    conecto, renombro, separo = cambios
    assert conecto.descripcion == (
        "Conectó la obra «Cumbres Etapa 2» al almacén «Cumbres Etapa 1»; antes la surtía "
        "«Cumbres Etapa 2»."
    )
    assert (conecto.detalle["obra"], conecto.detalle["almacen"]) == (obras[ETAPA_2].pk, comun.pk)
    assert conecto.detalle["anterior"] == dejado  # aunque ya se borró
    assert renombro.descripcion == (
        "Cambió el almacén «Cumbres Etapa 1», que surte a Cumbres Etapa 1 y Cumbres Etapa 2: "
        "nombre Cumbres Etapa 1 → Cumbres."
    )
    assert renombro.detalle["almacen"] == comun.pk
    assert separo.descripcion == (
        "Separó la obra «Cumbres Etapa 2» del almacén «Cumbres»: ahora la surte «Cumbres Etapa 2»."
    )
    assert (separo.detalle["obra"], separo.detalle["almacen"]) == (obras[ETAPA_2].pk, suyo.pk)


def test_un_intento_rechazado_no_deja_renglon(pantalla, obras, tomas):
    _entran(obras[ETAPA_1], tomas)
    _entran(obras[ETAPA_2], tomas)
    antes = Cambio.objects.count()

    _error(pantalla.conectar(ETAPA_2, al_de=ETAPA_1))
    _error(pantalla.separar(ETAPA_2))
    pantalla.renombrar(ETAPA_1, "Los Fresnos")
    pantalla.renombrar(ETAPA_1, ETAPA_1)  # el mismo: no es un cambio

    assert Cambio.objects.count() == antes
    pantalla.renombrar(ETAPA_1, "Cumbres")
    assert Cambio.objects.count() == antes + 1
