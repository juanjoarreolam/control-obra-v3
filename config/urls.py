"""Rutas de la app. Cada app del dominio agrega las suyas con include()."""

from django.contrib import admin
from django.urls import include, path

from config import views
from cuentas.forms import FormularioDeCambioDeContrasena
from cuentas.views import salir

admin.site.site_header = "Control de Obra (emergencias)"
admin.site.password_change_form = FormularioDeCambioDeContrasena

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("salud/", views.salud, name="salud"),
    path("", include("cuentas.urls")),
    path("obras/", include("obras.urls")),
    path("presupuestos/", include("presupuesto.urls")),
    path("compras/", include("compras.urls")),
    path("almacen/", include("almacen.urls")),
    path("avance/", include("avance.urls")),
    path("cobro/", include("cobro.urls")),
    path("programa/", include("programa.urls")),
    path("subcontratos/", include("subcontratos.urls")),
    path("nomina/", include("nomina.urls")),
    path("pagos/", include("pagos.urls")),
    path("reportes/", include("reportes.urls")),
    # El admin de Django es solo para emergencias técnicas (ADR 0004). Su salida es la de la app,
    # que además pide al navegador olvidar las páginas que guardó.
    path("admin-emergencia/logout/", salir),
    path("admin-emergencia/", admin.site.urls),
]
