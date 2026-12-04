from django.urls import path

from cuentas import views

app_name = "cuentas"

urlpatterns = [
    path("entrar/", views.entrar, name="entrar"),
    path("salir/", views.salir, name="salir"),
    path("contrasena/", views.cambiar_contrasena, name="cambiar_contrasena"),
    path("usuarios/", views.lista_de_usuarios, name="usuarios"),
    path("usuarios/nuevo/", views.usuario_nuevo, name="usuario_nuevo"),
    path("usuarios/<int:pk>/", views.usuario, name="usuario"),
    path("usuarios/<int:pk>/contrasena/", views.restablecer, name="restablecer"),
    path("roles/", views.lista_de_roles, name="roles"),
    path("roles/nuevo/", views.rol_nuevo, name="rol_nuevo"),
    path("roles/<int:pk>/", views.rol, name="rol"),
    path("contratistas/", views.contratistas, name="contratistas"),
    path("contratistas/<int:pk>/", views.contratista, name="contratista"),
    path("historial/", views.historial, name="historial"),
]
