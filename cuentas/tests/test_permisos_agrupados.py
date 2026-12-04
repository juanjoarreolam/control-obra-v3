"""El historial de cambios y la lista de roles muestran los permisos en los grupos del editor
de roles, en su orden (#333)."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.models import Cambio, Rol
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return get_user_model().objects.create_user("admin", password="x", es_administrador=True)


@pytest.fixture
def como_admin(client, admin):
    client.force_login(admin)
    return client


def _grupos(html: str) -> list[str]:
    """La clave de cada grupo de permisos dentro de `html`, en su orden."""
    return re.findall(r'data-grupo-de-permisos="([\w-]+)"', html)


def test_el_historial_agrupa_lo_que_se_dio_y_quito_a_un_rol_en_el_orden_del_editor(como_admin):
    """En orden alfabético de clave saldría costos, nomina, pedidos.autorizar, pedidos.ver; el
    editor pone Obra y montos, Pedidos (ver antes que autorizar) y al final Mano de obra."""
    rol = Rol.objects.create(nombre="Supervisor", permisos=["almacen.editar", "almacen.ver"])
    agregados = ["nomina.ver", "pedidos.autorizar", "costos.ver", "pedidos.ver"]

    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {"nombre": "Supervisor", "permisos": ["almacen.ver", *agregados]},
    )

    cambio = Cambio.objects.first()
    # Lo registrado no cambia: la frase y el detalle, como antes.
    assert cambio.detalle == {
        "rol": "Supervisor",
        "nombre": "Supervisor",
        "agrego": sorted(agregados),
        "quito": ["almacen.editar"],
    }
    assert cambio.descripcion.startswith(
        f"Cambió el rol Supervisor: agregó {Accion.VER_COSTOS.label}, "
    )
    texto = como_admin.get(reverse("cuentas:historial")).text
    renglon = elemento(texto, f"[data-cambio={cambio.pk}]")
    agrego = elemento(renglon, "[data-permisos-agrego]")
    quito = elemento(renglon, "[data-permisos-quito]")
    assert _grupos(agrego) == ["obra-y-montos", "pedidos", "nomina"]
    pedidos = elemento(agrego, "[data-grupo-de-permisos=pedidos]")
    assert "Pedidos, proveedores y cotizaciones" in pedidos
    assert pedidos.index(Accion.VER_PEDIDOS.label) < pedidos.index(Accion.AUTORIZAR_PEDIDOS.label)
    assert Accion.VER_COSTOS.label not in pedidos
    assert _grupos(quito) == ["almacen"]
    assert Accion.EDITAR_ALMACEN.label in quito
    assert Accion.VER_COSTOS.label not in quito


def test_el_historial_agrupa_los_permisos_con_que_se_creo_un_rol(como_admin):
    como_admin.post(
        reverse("cuentas:rol_nuevo"),
        {"nombre": "Pagador", "permisos": ["pagos.registrar", "costos.ver", "pagos.ver"]},
    )

    cambio = Cambio.objects.first()
    texto = como_admin.get(reverse("cuentas:historial")).text
    renglon = elemento(texto, f"[data-cambio={cambio.pk}]")
    assert "Creó el rol Pagador" in renglon
    con = elemento(renglon, "[data-permisos-con]")
    assert _grupos(con) == ["obra-y-montos", "pagos"]
    pagos = elemento(con, "[data-grupo-de-permisos=pagos]")
    assert pagos.index(Accion.VER_PAGOS.label) < pagos.index(Accion.REGISTRAR_PAGOS.label)


def test_un_cambio_viejo_con_un_permiso_que_ya_no_existe_se_lee_sin_el(como_admin, admin):
    """«Validar avance» salió del catálogo (ADR 0017); el renglón guardado se sigue leyendo."""
    viejo = Cambio.objects.create(
        quien=admin,
        descripcion="Cambió el rol Residente: agregó Validar avance, Ver costos e importes.",
        detalle={
            "rol": "Residente",
            "nombre": "Residente",
            "agrego": ["avance.validar", "costos.ver"],
            "quito": [],
        },
    )

    texto = como_admin.get(reverse("cuentas:historial")).text

    renglon = elemento(texto, f"[data-cambio={viejo.pk}]")
    agrego = elemento(renglon, "[data-permisos-agrego]")
    assert _grupos(agrego) == ["obra-y-montos"]
    assert Accion.VER_COSTOS.label in agrego
    assert "Validar avance" not in agrego
    assert "data-permisos-quito" not in renglon


def test_el_historial_de_otros_cambios_sigue_con_su_frase(como_admin, admin):
    """Dar un rol a un usuario no es un cambio de permisos: sale su frase, sin grupos."""
    cambio = Cambio.objects.create(
        quien=admin,
        descripcion="Dio a ana el rol Compras en Bosques Arboleda.",
        detalle={"rol": "Compras", "obra": "Bosques Arboleda"},
    )

    texto = como_admin.get(reverse("cuentas:historial")).text

    renglon = elemento(texto, f"[data-cambio={cambio.pk}]")
    assert "Dio a ana el rol Compras en Bosques Arboleda." in renglon
    assert "data-grupo-de-permisos" not in renglon


def test_la_lista_de_roles_resume_modulos_y_niveles_aparte_del_nombre(como_admin):
    rol = Rol.objects.create(
        nombre="Revisor",
        permisos=["pedidos.autorizar", "almacen.ver", "costos.ver", "pedidos.ver"],
    )

    texto = como_admin.get(reverse("cuentas:roles")).text

    renglon = elemento(texto, f"[data-rol={rol.pk}]")
    assert "Revisor" in elemento(renglon, "[data-nombre-del-rol]")
    resumen = elemento(renglon, "[data-modulos-del-rol]")
    assert _grupos(resumen) == ["obra-y-montos", "pedidos", "almacen"]
    pedidos = elemento(resumen, "[data-grupo-de-permisos=pedidos]")
    assert "Pedidos, proveedores y cotizaciones" in pedidos
    assert ">ver, autorizar<" in elemento(pedidos, "[data-niveles]")
    almacen = elemento(resumen, "[data-grupo-de-permisos=almacen]")
    assert ">ver<" in elemento(almacen, "[data-niveles]")
    assert "Pagos" not in resumen


def test_el_rol_compras_no_se_confunde_con_su_modulo(como_admin):
    """Hay un rol de serie «Compras»; su nombre va en su atributo y los módulos en otro."""
    compras = Rol.objects.get(clave="compras")
    otro = Rol.objects.create(nombre="Solo pagos", permisos=["pagos.ver"])

    texto = como_admin.get(reverse("cuentas:roles")).text

    nombres = elementos(texto, "[data-nombre-del-rol]")
    assert len(nombres) == Rol.objects.count()
    nombre = elemento(elemento(texto, f"[data-rol={compras.pk}]"), "[data-nombre-del-rol]")
    assert "Compras" in nombre
    assert "Pedidos" not in nombre
    resumen = elemento(elemento(texto, f"[data-rol={compras.pk}]"), "[data-modulos-del-rol]")
    assert "pedidos" in _grupos(resumen)
    assert "Compras" not in resumen
    otro_resumen = elemento(elemento(texto, f"[data-rol={otro.pk}]"), "[data-modulos-del-rol]")
    assert _grupos(otro_resumen) == ["pagos"]
