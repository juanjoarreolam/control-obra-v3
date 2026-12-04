"""Unidades de compra compartidas por clave (ADR 0019), paso 2 de 3: cada unidad que ya existe
pasa a la clave y la unidad de Opus de su insumo, con su nombre en el catálogo, la obra del
insumo y quien la dio de alta (el de su primer cambio); cada cambio, a la obra del insumo.

Si dos obras ya tenían la misma unidad para una clave (el mismo nombre normalizado y la misma
unidad de Opus), queda la más antigua y lo que apuntaba a la otra pasa a ella; cada documento
conserva el nombre y el factor con que se capturó. Sin datos de producción al escribirla: solo
reacomoda los de desarrollo y la demo de la guía.
"""

import unicodedata

from django.conf import settings
from django.db import migrations


def _normalizado(nombre):
    """Copia de `almacen.unidades.normalizado` al escribir la migración."""
    descompuesto = unicodedata.normalize("NFKD", nombre or "")
    sin_acentos = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return "".join(c for c in sin_acentos.upper() if not c.isspace() and c != ".")


def pasar_a_su_clave(apps, schema_editor):
    UnidadDeCompra = apps.get_model("almacen", "UnidadDeCompra")
    CambioDeUnidadDeCompra = apps.get_model("almacen", "CambioDeUnidadDeCompra")
    NombreDeUnidad = apps.get_model("almacen", "NombreDeUnidad")
    Insumo = apps.get_model("presupuesto", "Insumo")
    de_opus = {_normalizado(u) for u in Insumo.objects.values_list("unidad", flat=True)}
    nombres = {}
    conservadas = {}
    for unidad in UnidadDeCompra.objects.select_related("insumo").order_by("pk"):
        insumo = unidad.insumo
        cambios = CambioDeUnidadDeCompra.objects.filter(unidad=unidad)
        cambios.update(obra_id=insumo.obra_id)
        normalizado = _normalizado(unidad.nombre)
        if normalizado not in nombres:
            nombres[normalizado] = NombreDeUnidad.objects.create(
                nombre=unidad.nombre, normalizado=normalizado, revisado=normalizado in de_opus
            )
        llave = (insumo.clave, _normalizado(insumo.unidad), normalizado)
        if llave in conservadas:
            _juntar(UnidadDeCompra, unidad, conservadas[llave])
            continue
        alta = cambios.order_by("cuando", "pk").first()
        unidad.del_catalogo = nombres[normalizado]
        unidad.clave = insumo.clave
        unidad.unidad_de_opus = insumo.unidad
        unidad.unidad_de_opus_normalizada = llave[1]
        unidad.obra_id = insumo.obra_id
        unidad.dada_de_alta_por_id = alta.quien_id if alta else _alguien(apps)
        unidad.save()
        conservadas[llave] = unidad


def _juntar(UnidadDeCompra, repetida, conservada):
    """Lo que apuntaba a `repetida` (documentos e historial) pasa a `conservada`."""
    for relacion in UnidadDeCompra._meta.related_objects:
        campo = relacion.field.name
        relacion.related_model._base_manager.filter(**{campo: repetida}).update(
            **{campo: conservada}
        )
    repetida.delete()


def _alguien(apps):
    """Una unidad sin historial (no debería haber): queda a nombre del primer usuario."""
    Usuario = apps.get_model(settings.AUTH_USER_MODEL)
    return Usuario.objects.order_by("pk").values_list("pk", flat=True).first()


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0011_catalogo_de_unidades'),
        # Todo lo que apunta a una unidad de compra, para pasarlo a la que queda.
        ('compras', '0016_requisicion_propuesta'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Sin vuelta: la unidad ya no sabe de qué insumo era.
        migrations.RunPython(pasar_a_su_clave),
    ]
