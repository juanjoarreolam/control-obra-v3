"""Cada obra nace con su almacén, con su nombre, y mientras no lo comparta el almacén se renombra
con ella: quien no comparte no nota que existe (ADR 0038)."""

import pytest
from django.urls import reverse

from almacen import almacenes
from almacen.models import Almacen, ObraDelAlmacen
from almacen.tests.almacen_comun import compartir
from obras import parametros
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra

pytestmark = pytest.mark.django_db

TORRE_NORTE = {
    "nombre": "Torre Norte",
    "fecha_de_corte": "2026-10-01",
    "umbral_de_autorizacion": "50000",
}


def _almacenes() -> list[str]:
    return list(Almacen.objects.values_list("nombre", flat=True))


@pytest.fixture
def administrador(client):
    usuario = crear_administrador()
    client.force_login(usuario)
    return usuario


@pytest.fixture
def renombrar(administrador, django_capture_on_commit_callbacks):
    def renombrar(obra, nombre: str) -> str:
        """Renombra la obra como el formulario y devuelve cómo se llama después su almacén."""
        with django_capture_on_commit_callbacks(execute=True):
            parametros.cambiar(
                administrador,
                obra,
                nombre=nombre,
                fecha_de_corte=obra.fecha_de_corte,
                umbral_de_autorizacion=obra.umbral_de_autorizacion,
            )
        return almacenes.de(obra).nombre

    return renombrar


def test_dar_de_alta_una_obra_crea_su_almacen_que_surte_solo_a_ella(client, administrador):
    crear_obra("Los Fresnos")

    client.post(reverse("obras:nueva"), TORRE_NORTE)

    torre_norte = Obra.objects.get(nombre="Torre Norte")
    suyo = almacenes.de(torre_norte)
    assert suyo.nombre == "Torre Norte"
    assert [liga.obra for liga in suyo.ligas.all()] == [torre_norte]
    assert _almacenes() == ["Los Fresnos", "Torre Norte"]


def test_un_alta_rechazada_no_deja_un_almacen_suelto(client, administrador):
    respuesta = client.post(reverse("obras:nueva"), TORRE_NORTE | {"fecha_de_corte": "hoy"})

    assert respuesta.status_code == 200  # el formulario, con su error
    assert (_almacenes(), Obra.objects.count()) == ([], 0)
    client.post(reverse("obras:nueva"), TORRE_NORTE)  # control: con la fecha bien, sí
    assert _almacenes() == ["Torre Norte"]


def test_si_su_almacen_no_se_puede_crear_la_obra_no_queda(client, administrador, monkeypatch):
    def falla(obra):
        assert Obra.objects.filter(nombre="Torre Norte").exists()  # ya estaba guardada
        raise RuntimeError("sin almacén")

    monkeypatch.setattr(almacenes, "nace_con", falla)

    with pytest.raises(RuntimeError, match="sin almacén"):
        client.post(reverse("obras:nueva"), TORRE_NORTE)

    assert not Obra.objects.exists()


def test_guardar_una_obra_que_ya_existe_no_le_crea_otro_almacen():
    obra = crear_obra("Torre Norte")

    obra.save()

    assert _almacenes() == ["Torre Norte"]


def test_si_el_nombre_ya_lo_lleva_otro_almacen_nace_con_el_siguiente_libre():
    Almacen.objects.create(nombre="Torre Norte")
    Almacen.objects.create(nombre="Torre Norte (2)")

    assert almacenes.de(crear_obra("Torre Norte")).nombre == "Torre Norte (3)"


def test_al_renombrar_la_obra_su_almacen_se_renombra_con_ella(renombrar):
    fresnos = crear_obra("Los Fresnos")

    assert renombrar(crear_obra("Torre Norte"), "Torre Sur") == "Torre Sur"
    assert almacenes.de(fresnos).nombre == "Los Fresnos"


def test_el_que_nacio_con_sufijo_tambien_se_renombra(renombrar):
    Almacen.objects.create(nombre="Torre Norte")
    torre = crear_obra("Torre Norte")
    assert almacenes.de(torre).nombre == "Torre Norte (2)"

    assert renombrar(torre, "Torre Sur") == "Torre Sur"


def test_al_renombrar_si_el_nombre_nuevo_esta_tomado_lleva_sufijo(renombrar):
    Almacen.objects.create(nombre="Torre Sur")

    assert renombrar(crear_obra("Torre Norte"), "Torre Sur") == "Torre Sur (2)"


def test_un_nombre_que_solo_cambia_en_mayusculas_tambien_esta_tomado(renombrar):
    Almacen.objects.create(nombre="TORRE SUR")

    assert almacenes.de(crear_obra("Torre Sur")).nombre == "Torre Sur (2)"
    assert renombrar(crear_obra("Torre Norte"), "torre sur") == "torre sur (3)"


def test_cambiarle_solo_las_mayusculas_a_la_obra_se_las_cambia_a_su_almacen(renombrar):
    assert renombrar(crear_obra("Torre Norte"), "TORRE NORTE") == "TORRE NORTE"


def test_el_almacen_con_otro_nombre_no_se_renombra(renombrar):
    torre = crear_obra("Torre Norte")
    Almacen.objects.update(nombre="Torre Norte y anexos")

    assert renombrar(torre, "Torre Sur") == "Torre Norte y anexos"


def test_el_almacen_que_surte_a_otra_obra_no_se_renombra(renombrar):
    etapa_1, etapa_2 = crear_obra("Etapa 1"), crear_obra("Etapa 2")
    compartir(etapa_1, etapa_2)

    assert renombrar(etapa_1, "Etapa uno") == "Etapa 1"


def test_dos_cambios_de_nombre_dejan_el_ultimo_aunque_sus_avisos_lleguen_al_reves():
    torre = crear_obra("Torre A")
    Obra.objects.update(nombre="Torre C")  # se llamó Torre B entre los dos

    almacenes.renombrar_con_la_obra(torre.pk, "Torre B")
    almacenes.renombrar_con_la_obra(torre.pk, "Torre A")

    assert almacenes.de(torre).nombre == "Torre C"


def test_cambiar_otro_dato_de_la_obra_no_toca_su_almacen(administrador, monkeypatch):
    torre = crear_obra("Torre Norte")
    avisos = []
    monkeypatch.setattr(parametros.renombrada, "send", lambda **datos: avisos.append(datos))

    def cambiar(**datos):
        actual = {
            "nombre": torre.nombre,
            "fecha_de_corte": torre.fecha_de_corte,
            "umbral_de_autorizacion": torre.umbral_de_autorizacion,
        }
        parametros.cambiar(administrador, torre, **actual | datos)

    cambiar(umbral_de_autorizacion=torre.umbral_de_autorizacion + 1)
    assert avisos == []
    cambiar(nombre="Torre Sur")
    assert [(a["antes"], a["ahora"]) for a in avisos] == [("Torre Norte", "Torre Sur")]


def test_solo_de_da_el_almacen_que_no_se_comparte():
    etapa_1, etapa_2, sola = crear_obra("Etapa 1"), crear_obra("Etapa 2"), crear_obra("Sola")
    compartir(etapa_1, etapa_2)

    assert list(almacenes.solo_de(sola)) == [almacenes.de(sola)]
    assert list(almacenes.solo_de(etapa_1)) == list(almacenes.solo_de(etapa_2)) == []
    assert ObraDelAlmacen.objects.count() == 3


def test_es_comun_solo_el_almacen_que_surte_a_mas_de_una_obra():
    etapa_2, etapa_1 = crear_obra("Cumbres Etapa 2"), crear_obra("Cumbres Etapa 1")
    los_fresnos = crear_obra("Los Fresnos")
    cumbres = compartir(etapa_2, etapa_1)

    assert almacenes.comun(etapa_1) == cumbres
    assert almacenes.comun(etapa_2) == cumbres
    assert almacenes.comun(los_fresnos) is None


def test_las_obras_que_surte_un_almacen_van_por_nombre():
    etapa_2, etapa_1 = crear_obra("Cumbres Etapa 2"), crear_obra("Cumbres Etapa 1")
    los_fresnos = crear_obra("Los Fresnos")
    cumbres = compartir(etapa_2, etapa_1)

    assert almacenes.obras(cumbres) == [etapa_1, etapa_2]
    assert almacenes.obras(almacenes.de(los_fresnos)) == [los_fresnos]
