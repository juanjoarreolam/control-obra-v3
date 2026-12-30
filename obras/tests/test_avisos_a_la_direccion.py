"""Los avisos a dirección (ADR 0002): nada se impide, pero estos hechos dejan un aviso, sin montos y
sin enlace, a los usuarios activos con el rol Dirección, y nunca a quien lo hizo.

1. Dar Dirección, a otro o a sí mismo: a quienes ya la tenían en esa obra o en todas (si se da en
   todas, a quienes la tenían en cualquiera). Solo si la asignación es nueva.
2. Restablecer la contraseña de alguien con algún rol: a quienes tienen Dirección en alguna obra
   donde esa persona tiene rol (en todas, si ella tiene uno en todas), también a ella si la tiene.
3. Cambiar la cifra del umbral de una obra: a quienes tienen Dirección en esa obra o en todas.
4. Dar otro rol que autoriza algo (pedidos, ajustes o contratos con contratistas): como dar
   Dirección, con el nombre del rol. Un rol que solo ve no avisa.
5. Agregarle una autorización a un rol que alguien ya tiene: a quienes tienen Dirección en las
   obras donde está asignado (en todas, si está asignado en todas).
6. Quitarle Dirección a alguien, o dar de baja a quien la tiene: a quienes la tenían antes del
   cambio en esas obras (también a quien la pierde, que lo ve si le queda otro rol).
7. Reactivar a quien conserva Dirección u otro rol que autoriza algo: a quienes tienen Dirección
   en las obras donde los conserva (en todas, si conserva alguno en todas), con el nombre de esos
   roles y sin avisarle a quien vuelve.

El caso base: Iván es administrador sin rol; Marta tiene Dirección en todas las obras; Luis,
Dirección solo en Torre Norte; Pablo, Residente solo en Lomas; Ana no tiene roles. Empieza sin
avisos."""

from decimal import Decimal

import pytest
from django.urls import reverse

from cuentas import roles, usuarios
from cuentas.acciones import AUTORIZACIONES, Accion
from cuentas.models import Cambio, Rol
from obras import avisos, parametros
from obras.asignaciones import asignar_rol, quitar_rol
from obras.models import Asignacion, Aviso, AvisoRecibido
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

TEMPORAL = "temporal-de-obra-41"


class Mundo:
    pass


@pytest.fixture
def m():
    m = Mundo()
    crear_administrador("soporte")  # quien arma el caso base, para que Iván no lo haga
    m.torre_norte = crear_obra("Torre Norte", umbral_de_autorizacion=Decimal("50000.00"))
    m.lomas = crear_obra("Lomas", umbral_de_autorizacion=Decimal("30000.00"))
    m.marta, m.luis, m.pablo, m.ana = (crear_usuario(n) for n in ("marta", "luis", "pablo", "ana"))
    asignar(m.marta, "direccion")
    asignar(m.luis, "direccion", m.torre_norte)
    asignar(m.pablo, "residente", m.lomas)
    m.ivan = crear_administrador("ivan")
    m.direccion = Rol.objects.get(clave="direccion")
    borrar_avisos()
    return m


def borrar_avisos() -> None:
    """Para que lo que arma un caso no cuente entre los avisos que afirma."""
    AvisoRecibido.objects.all().delete()
    Aviso.objects.all().delete()


def de_baja(usuario) -> None:
    """Lo deja dado de baja sin pasar por `usuarios.cambiar`: sin su aviso ni su renglón."""
    type(usuario).objects.filter(pk=usuario.pk).update(is_active=False)


def textos(usuario) -> list[str]:
    return [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]


def recibidos_por(usuario) -> list[str]:
    """Lo que le llegó, lo vea o no en su bandeja."""
    recibidos = AvisoRecibido.objects.filter(usuario=usuario)
    return list(recibidos.values_list("aviso__texto", flat=True))


def renglones() -> int:
    return Cambio.objects.count()


# --- 1. Dar Dirección ---------------------------------------------------------------------------


def test_ivan_se_da_direccion_en_torre_norte_y_lo_saben_marta_y_luis(m):
    antes = renglones()

    asignar_rol(m.ivan, m.ivan, m.direccion, m.torre_norte)

    aviso = "ivan dio a ivan el rol Dirección en Torre Norte."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert recibidos_por(m.ivan) == []
    assert Aviso.objects.get().obra == m.torre_norte
    assert Aviso.objects.get().enlace == ""
    assert renglones() == antes + 1


def test_ivan_se_da_direccion_en_lomas_y_luis_no_lo_sabe(m):
    asignar_rol(m.ivan, m.ivan, m.direccion, m.lomas)

    assert textos(m.marta) == ["ivan dio a ivan el rol Dirección en Lomas."]
    assert recibidos_por(m.luis) == []


def test_ivan_se_da_direccion_en_todas_y_la_bandeja_dice_general(client, m):
    asignar_rol(m.ivan, m.ivan, m.direccion)

    aviso = "ivan dio a ivan el rol Dirección en todas las obras."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert Aviso.objects.get().obra is None
    client.force_login(m.luis)
    (renglon,) = elementos(client.get(reverse("obras:avisos")).text, "[data-aviso-recibido]")
    assert texto(elemento(renglon, "[data-obra-del-aviso]")) == "General"
    assert texto(elemento(renglon, "[data-texto-del-aviso]")) == aviso


def test_ivan_le_da_direccion_a_pablo_una_sola_vez(m):
    asignar_rol(m.ivan, m.pablo, m.direccion, m.lomas)

    assert textos(m.marta) == ["ivan dio a pablo el rol Dirección en Lomas."]
    assert recibidos_por(m.pablo) == []
    assert recibidos_por(m.luis) == []

    antes = (Aviso.objects.count(), renglones())
    asignar_rol(m.ivan, m.pablo, m.direccion, m.lomas)

    assert (Aviso.objects.count(), renglones()) == antes


def test_dar_otro_rol_no_avisa(m):
    antes = renglones()

    asignar_rol(m.ivan, m.pablo, Rol.objects.get(clave="almacenista"), m.lomas)

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1


# --- 2. Restablecer la contraseña ---------------------------------------------------------------


def test_restablecer_a_pablo_lo_saben_quienes_tienen_direccion_en_lomas(m):
    usuarios.restablecer_contrasena(m.ivan, m.pablo, TEMPORAL)

    aviso = "ivan restableció la contraseña de pablo."
    assert textos(m.marta) == [aviso]
    assert recibidos_por(m.luis) == []
    assert recibidos_por(m.pablo) == []
    assert Aviso.objects.get().obra is None


def test_restablecer_a_quien_tiene_rol_en_todas_lo_sabe_toda_la_direccion(m):
    asignar(m.pablo, "residente")
    AvisoRecibido.objects.all().delete()

    usuarios.restablecer_contrasena(m.ivan, m.pablo, TEMPORAL)

    aviso = "ivan restableció la contraseña de pablo."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]


def test_restablecer_a_marta_lo_sabe_ella_y_no_ivan(m):
    usuarios.restablecer_contrasena(m.ivan, m.marta, TEMPORAL)

    aviso = "ivan restableció la contraseña de marta."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert recibidos_por(m.ivan) == []


def test_restablecer_a_ana_sin_roles_no_avisa(m):
    antes = renglones()

    usuarios.restablecer_contrasena(m.ivan, m.ana, TEMPORAL)

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1  # control: sí se restableció


# --- 3. Cambiar el umbral -----------------------------------------------------------------------


def _cambiar(m, obra, *, nombre=None, umbral=None):
    parametros.cambiar(
        m.ivan,
        obra,
        nombre=nombre or obra.nombre,
        fecha_de_corte=obra.fecha_de_corte,
        umbral_de_autorizacion=umbral if umbral is not None else obra.umbral_de_autorizacion,
    )


def test_cambiar_el_umbral_de_torre_norte_lo_saben_marta_y_luis_sin_cifras(m):
    _cambiar(m, m.torre_norte, umbral=Decimal("80000.00"))

    aviso = "ivan cambió el umbral de autorización de «Torre Norte»."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert "50" not in aviso and "80" not in aviso
    assert Aviso.objects.get().obra == m.torre_norte


def test_cambiar_el_umbral_de_lomas_no_lo_sabe_luis(m):
    _cambiar(m, m.lomas, umbral=Decimal("45000.00"))

    assert textos(m.marta) == ["ivan cambió el umbral de autorización de «Lomas»."]
    assert recibidos_por(m.luis) == []


def test_cambiar_solo_el_nombre_no_avisa(m):
    antes = renglones()

    _cambiar(m, m.torre_norte, nombre="Torre Norte II")

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 2  # el de la obra y el de su almacén, que la sigue


# --- La bandeja de los avisos sin obra ----------------------------------------------------------


def test_quien_pierde_todos_sus_roles_deja_de_ver_los_avisos_sin_obra(m):
    asignar(m.pablo, "residente")
    usuarios.restablecer_contrasena(m.ivan, m.pablo, TEMPORAL)
    aviso = "ivan restableció la contraseña de pablo."
    assert aviso in textos(m.luis)

    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.luis))

    assert textos(m.luis) == []
    assert aviso in textos(m.marta)  # control


# --- Si el aviso falla, nada cambia -------------------------------------------------------------


@pytest.fixture
def aviso_que_falla(monkeypatch):
    def falla(*args, **kwargs):
        raise RuntimeError("el aviso no se pudo guardar")

    monkeypatch.setattr(avisos, "avisar", falla)


def test_si_el_aviso_falla_no_queda_la_asignacion(m, aviso_que_falla):
    antes = renglones()

    with pytest.raises(RuntimeError):
        asignar_rol(m.ivan, m.ivan, m.direccion, m.torre_norte)

    assert not Asignacion.objects.filter(usuario=m.ivan).exists()
    assert renglones() == antes


def test_si_el_aviso_falla_no_queda_la_contrasena_nueva(m, aviso_que_falla):
    with pytest.raises(RuntimeError):
        usuarios.restablecer_contrasena(m.ivan, m.pablo, TEMPORAL)

    m.pablo.refresh_from_db()
    assert not m.pablo.check_password(TEMPORAL)
    assert not m.pablo.debe_cambiar_contrasena


def test_si_el_aviso_falla_no_queda_el_umbral(m, aviso_que_falla):
    with pytest.raises(RuntimeError):
        _cambiar(m, m.torre_norte, umbral=Decimal("80000.00"))

    m.torre_norte.refresh_from_db()
    assert m.torre_norte.umbral_de_autorizacion == Decimal("50000.00")


# --- Un aviso sin obra va solo a usuarios concretos ---------------------------------------------


def test_un_aviso_sin_obra_no_se_manda_a_quienes_puedan_ni_con_enlace(m):
    with pytest.raises(ValueError):
        avisos.avisar(None, "x", a_quienes_puedan=[Accion.VER_COSTOS])
    with pytest.raises(ValueError):
        avisos.avisar(None, "x", a=[m.marta], enlace="/x/", abre=lambda usuario, obra: True)
    assert Aviso.objects.count() == 0
    # Control: a usuarios concretos, sí.
    assert avisos.avisar(None, "x", a=[m.marta]) is not None
    assert textos(m.marta) == ["x"]


def test_los_usuarios_de_baja_no_reciben_el_aviso(m):
    m.luis.is_active = False
    m.luis.save()

    _cambiar(m, m.torre_norte, umbral=Decimal("80000.00"))

    assert recibidos_por(m.luis) == []
    assert len(textos(m.marta)) == 1  # control


# --- 4. Dar otro rol que autoriza algo ----------------------------------------------------------


def _rol(nombre, *permisos):
    return Rol.objects.create(nombre=nombre, permisos=[str(p) for p in permisos])


def test_dar_a_ivan_un_rol_que_autoriza_pedidos_lo_saben_marta_y_luis(m):
    apoyo = _rol("Apoyo", Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)
    antes = renglones()

    asignar_rol(m.ivan, m.ivan, apoyo, m.torre_norte)

    aviso = "ivan dio a ivan el rol Apoyo en Torre Norte."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert recibidos_por(m.ivan) == []
    assert Aviso.objects.get().obra == m.torre_norte
    assert renglones() == antes + 1


def test_dar_en_lomas_un_rol_que_autoriza_ajustes_no_lo_sabe_luis(m):
    apoyo = _rol("Apoyo", Accion.AUTORIZAR_AJUSTES)

    asignar_rol(m.ivan, m.pablo, apoyo, m.lomas)

    assert textos(m.marta) == ["ivan dio a pablo el rol Apoyo en Lomas."]
    assert recibidos_por(m.luis) == []
    assert recibidos_por(m.pablo) == []


def test_dar_en_todas_un_rol_que_autoriza_contratos_es_un_aviso_sin_obra(m):
    apoyo = _rol("Apoyo", Accion.AUTORIZAR_SUBCONTRATOS)

    asignar_rol(m.ivan, m.pablo, apoyo)

    aviso = "ivan dio a pablo el rol Apoyo en todas las obras."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert Aviso.objects.get().obra is None


def test_dar_un_rol_que_solo_ve_costos_no_avisa(m):
    antes = renglones()

    asignar_rol(m.ivan, m.ivan, _rol("Solo costos", Accion.VER_COSTOS), m.torre_norte)

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1  # control: sí se dio


# --- 5. Agregarle una autorización a un rol que alguien ya tiene --------------------------------


@pytest.fixture
def residente(m):
    """El Residente de serie, sin autorizaciones ni «ver almacén» para empezar."""
    rol = Rol.objects.get(clave="residente")
    rol.permisos = [p for p in rol.permisos if p not in AUTORIZACIONES and p != Accion.VER_ALMACEN]
    rol.save()
    return rol


def _agregar(m, rol, *permisos):
    roles.cambiar_rol(m.ivan, rol, nombre=rol.nombre, permisos=[*rol.permisos, *permisos])


def test_agregar_una_autorizacion_al_residente_lo_sabe_la_direccion_de_lomas(m, residente):
    antes = renglones()

    _agregar(m, residente, Accion.AUTORIZAR_AJUSTES)

    aviso = "ivan agregó al rol Residente: Autorizar ajustes de inventario y conteos físicos."
    assert textos(m.marta) == [aviso]
    assert recibidos_por(m.luis) == []
    assert recibidos_por(m.pablo) == []
    assert recibidos_por(m.ivan) == []
    assert Aviso.objects.get().obra is None
    assert renglones() == antes + 1


def test_agregarle_algo_que_no_autoriza_no_avisa(m, residente):
    antes = renglones()

    _agregar(m, residente, Accion.VER_ALMACEN)

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1  # control: sí cambió


def test_agregar_una_autorizacion_a_un_rol_asignado_en_todas_lo_sabe_toda_la_direccion(
    m, residente
):
    asignar(m.pablo, "residente")

    _agregar(m, residente, Accion.AUTORIZAR_PEDIDOS, Accion.VER_ALMACEN)

    aviso = "ivan agregó al rol Residente: Autorizar pedidos sobre el umbral de la obra."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]


def test_agregar_una_autorizacion_a_un_rol_que_nadie_activo_tiene_no_avisa(m, residente):
    m.pablo.is_active = False
    m.pablo.save()
    antes = renglones()

    _agregar(m, residente, Accion.AUTORIZAR_AJUSTES)

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1


def test_quitarle_una_autorizacion_a_un_rol_no_avisa(m):
    dir_ = m.direccion
    antes = renglones()

    roles.cambiar_rol(
        m.ivan,
        dir_,
        nombre=dir_.nombre,
        permisos=[p for p in dir_.permisos if p != Accion.AUTORIZAR_AJUSTES],
    )

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1


# --- 6. Quitar Dirección o dar de baja a quien la tiene -----------------------------------------


def test_quitarle_direccion_a_luis_en_torre_norte_lo_sabe_marta(m):
    antes = renglones()

    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.luis))

    aviso = "ivan quitó a luis el rol Dirección en Torre Norte."
    assert textos(m.marta) == [aviso]
    assert Aviso.objects.get().obra == m.torre_norte
    assert recibidos_por(m.ivan) == []
    # Le llega a Luis, pero sin otro rol no lo ve.
    assert recibidos_por(m.luis) == [aviso]
    assert textos(m.luis) == []
    assert renglones() == antes + 1


def test_quitarle_direccion_a_luis_si_le_queda_otro_rol_lo_ve(m):
    asignar(m.luis, "almacenista", m.torre_norte)

    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.luis, rol=m.direccion))

    assert textos(m.luis) == ["ivan quitó a luis el rol Dirección en Torre Norte."]


def test_quitarle_direccion_en_todas_a_marta_lo_sabe_luis(m):
    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.marta))

    aviso = "ivan quitó a marta el rol Dirección en todas las obras."
    assert textos(m.luis) == [aviso]
    assert Aviso.objects.get().obra is None


def test_quitarle_direccion_a_pablo_en_lomas_no_lo_sabe_luis(m):
    asignar(m.pablo, "direccion", m.lomas)
    borrar_avisos()

    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.pablo, rol=m.direccion))

    assert textos(m.marta) == ["ivan quitó a pablo el rol Dirección en Lomas."]  # control
    assert recibidos_por(m.luis) == []


def test_quitar_otro_rol_no_avisa(m):
    antes = renglones()

    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.pablo))

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1  # control: sí se quitó


def test_quitar_un_rol_que_autoriza_y_no_es_direccion_no_avisa(m):
    apoyo = _rol("Apoyo", Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)
    asignar_rol(m.ivan, m.pablo, apoyo, m.lomas)
    assert textos(m.marta) == ["ivan dio a pablo el rol Apoyo en Lomas."]  # control: autoriza
    borrar_avisos()
    antes = renglones()

    quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.pablo, rol=apoyo))

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 1  # control: sí se quitó


def test_dar_de_baja_a_luis_lo_sabe_marta(m):
    usuarios.cambiar(m.ivan, m.luis, is_active=False)

    aviso = "ivan dio de baja a luis, que tenía el rol Dirección."
    assert textos(m.marta) == [aviso]
    assert recibidos_por(m.ivan) == []
    assert Aviso.objects.get().obra is None


def test_dar_de_baja_a_marta_lo_sabe_luis(m):
    usuarios.cambiar(m.ivan, m.marta, is_active=False)

    assert textos(m.luis) == ["ivan dio de baja a marta, que tenía el rol Dirección."]


def test_dar_de_baja_a_quien_tiene_direccion_solo_en_lomas_no_lo_sabe_luis(m):
    asignar(m.pablo, "direccion", m.lomas)
    borrar_avisos()

    usuarios.cambiar(m.ivan, m.pablo, is_active=False)

    assert textos(m.marta) == ["ivan dio de baja a pablo, que tenía el rol Dirección."]  # control
    assert recibidos_por(m.luis) == []


def test_dar_de_baja_a_quien_no_tiene_direccion_o_cambiar_otro_dato_no_avisa(m):
    antes = renglones()

    usuarios.cambiar(m.ivan, m.pablo, is_active=False)
    usuarios.cambiar(m.ivan, m.luis, telefono="618 555 0101")

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 2  # control: los dos cambios quedaron


# --- 7. Reactivar a quien conserva Dirección u otro rol que autoriza ----------------------------


def test_dar_de_baja_y_reactivar_a_luis_son_dos_avisos_para_marta(m):
    usuarios.cambiar(m.ivan, m.luis, is_active=False)
    antes = renglones()

    usuarios.cambiar(m.ivan, m.luis, is_active=True)

    assert sorted(textos(m.marta)) == [
        "ivan dio de baja a luis, que tenía el rol Dirección.",
        "ivan reactivó a luis, que tiene el rol Dirección.",
    ]
    assert recibidos_por(m.luis) == []
    assert recibidos_por(m.ivan) == []
    assert {aviso.obra for aviso in Aviso.objects.all()} == {None}
    assert renglones() == antes + 1


def test_reactivar_a_quien_autoriza_solo_en_lomas_no_lo_sabe_luis(m):
    asignar_rol(m.ivan, m.pablo, _rol("Apoyo", Accion.AUTORIZAR_AJUSTES), m.lomas)
    de_baja(m.pablo)
    borrar_avisos()

    usuarios.cambiar(m.ivan, m.pablo, is_active=True)

    assert textos(m.marta) == ["ivan reactivó a pablo, que tiene el rol Apoyo."]
    assert recibidos_por(m.luis) == []
    assert recibidos_por(m.pablo) == []
    assert Aviso.objects.get().obra is None


def test_reactivar_a_marta_que_tiene_direccion_en_todas_lo_sabe_luis_y_no_ella(m):
    de_baja(m.marta)

    usuarios.cambiar(m.ivan, m.marta, is_active=True)

    assert textos(m.luis) == ["ivan reactivó a marta, que tiene el rol Dirección."]
    assert recibidos_por(m.marta) == []


def test_reactivar_a_quien_tiene_dos_roles_que_autorizan_los_nombra_y_avisa_en_sus_obras(
    m, residente
):
    """Pablo conserva el Residente de Lomas, que no autoriza nada: no se nombra."""
    asignar_rol(m.ivan, m.pablo, _rol("Apoyo", Accion.AUTORIZAR_SUBCONTRATOS), m.torre_norte)
    asignar(m.pablo, "direccion", m.lomas)
    de_baja(m.pablo)
    borrar_avisos()

    usuarios.cambiar(m.ivan, m.pablo, is_active=True)

    aviso = "ivan reactivó a pablo, que tiene los roles Apoyo y Dirección."
    assert textos(m.marta) == [aviso]
    assert textos(m.luis) == [aviso]
    assert recibidos_por(m.pablo) == []


def test_reactivar_a_quien_su_rol_gano_una_autorizacion_estando_de_baja_avisa(m, residente):
    usuarios.cambiar(m.ivan, m.pablo, is_active=False)
    _agregar(m, residente, Accion.AUTORIZAR_PEDIDOS)
    assert Aviso.objects.count() == 0  # ni la baja ni el rol avisaron: nadie activo lo tenía

    usuarios.cambiar(m.ivan, m.pablo, is_active=True)

    assert textos(m.marta) == ["ivan reactivó a pablo, que tiene el rol Residente."]
    assert recibidos_por(m.luis) == []


def test_reactivar_a_quien_no_autoriza_nada_no_avisa(m, residente):
    de_baja(m.pablo)  # Residente en Lomas, sin autorizaciones
    de_baja(m.ana)  # sin roles
    antes = renglones()

    usuarios.cambiar(m.ivan, m.pablo, is_active=True)
    usuarios.cambiar(m.ivan, m.ana, is_active=True)

    assert Aviso.objects.count() == 0
    assert renglones() == antes + 2  # control: los dos quedaron reactivados


# --- Si el aviso de la parte B falla, nada cambia -----------------------------------------------


def test_si_el_aviso_falla_no_queda_el_rol_que_autoriza(m, aviso_que_falla):
    with pytest.raises(RuntimeError):
        asignar_rol(m.ivan, m.ivan, _rol("Apoyo", Accion.AUTORIZAR_PEDIDOS), m.torre_norte)

    assert not Asignacion.objects.filter(usuario=m.ivan).exists()


def test_si_el_aviso_falla_el_rol_no_gana_la_autorizacion(m, residente, aviso_que_falla):
    with pytest.raises(RuntimeError):
        _agregar(m, residente, Accion.AUTORIZAR_AJUSTES)

    residente.refresh_from_db()
    assert Accion.AUTORIZAR_AJUSTES not in residente.permisos


def test_si_el_aviso_falla_luis_conserva_direccion(m, aviso_que_falla):
    with pytest.raises(RuntimeError):
        quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.luis))

    assert Asignacion.objects.filter(usuario=m.luis, rol=m.direccion).exists()


def test_si_el_aviso_falla_luis_sigue_activo(m, aviso_que_falla):
    with pytest.raises(RuntimeError):
        usuarios.cambiar(m.ivan, m.luis, is_active=False)

    m.luis.refresh_from_db()
    assert m.luis.is_active


def test_si_el_aviso_falla_luis_sigue_de_baja(m, aviso_que_falla):
    de_baja(m.luis)

    with pytest.raises(RuntimeError):
        usuarios.cambiar(m.ivan, m.luis, is_active=True)

    m.luis.refresh_from_db()
    assert not m.luis.is_active


# --- Quien lo hace también tiene Dirección ------------------------------------------------------
# Iván, además de administrador, tiene Dirección en Torre Norte y en Lomas: entre quienes reciben
# cada aviso estaría él, y no le llega el suyo. Marta, que la tiene en todas, es el control.


@pytest.fixture
def ivan_dirige(m):
    asignar(m.ivan, "direccion", m.torre_norte)
    asignar(m.ivan, "direccion", m.lomas)
    borrar_avisos()
    return m


@pytest.mark.parametrize(
    ("hacer", "aviso"),
    [
        (
            lambda m, _: asignar_rol(m.ivan, m.pablo, m.direccion, m.torre_norte),
            "ivan dio a pablo el rol Dirección en Torre Norte.",
        ),
        (
            lambda m, _: quitar_rol(m.ivan, Asignacion.objects.get(usuario=m.luis)),
            "ivan quitó a luis el rol Dirección en Torre Norte.",
        ),
        (
            lambda m, _: usuarios.restablecer_contrasena(m.ivan, m.pablo, TEMPORAL),
            "ivan restableció la contraseña de pablo.",
        ),
        (
            lambda m, _: _cambiar(m, m.torre_norte, umbral=Decimal("80000.00")),
            "ivan cambió el umbral de autorización de «Torre Norte».",
        ),
        (
            lambda m, residente: _agregar(m, residente, Accion.AUTORIZAR_AJUSTES),
            "ivan agregó al rol Residente: Autorizar ajustes de inventario y conteos físicos.",
        ),
        (
            lambda m, _: usuarios.cambiar(m.ivan, m.luis, is_active=False),
            "ivan dio de baja a luis, que tenía el rol Dirección.",
        ),
        (
            lambda m, _: (de_baja(m.luis), usuarios.cambiar(m.ivan, m.luis, is_active=True)),
            "ivan reactivó a luis, que tiene el rol Dirección.",
        ),
    ],
    ids=[
        "dar-direccion",
        "quitar-direccion",
        "restablecer-la-contrasena",
        "cambiar-el-umbral",
        "agregar-una-autorizacion",
        "dar-de-baja",
        "reactivar",
    ],
)
def test_a_quien_lo_hace_no_le_llega_su_aviso_aunque_tenga_direccion(
    ivan_dirige, residente, hacer, aviso
):
    m = ivan_dirige

    hacer(m, residente)

    assert recibidos_por(m.ivan) == []
    assert textos(m.marta) == [aviso]  # control
    assert Aviso.objects.get().de == m.ivan
