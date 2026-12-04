from django.urls import path

from obras import views

app_name = "obras"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("nueva/", views.nueva, name="nueva"),
    path("<int:pk>/", views.obra, name="obra"),
    path("<int:pk>/editar/", views.editar, name="editar"),
    path("<int:pk>/ficha/", views.ficha, name="ficha"),
    path("avisos/", views.bandeja, name="avisos"),
    path("avisos/leidos/", views.avisos_leidos, name="avisos_leidos"),
    path("avisos/<int:pk>/", views.abrir_aviso, name="aviso"),
    path("roles/", views.roles, name="roles"),
    path("roles/<int:pk>/", views.roles_de_usuario, name="roles_de_usuario"),
    path("roles/asignacion/<int:pk>/quitar/", views.quitar, name="quitar_rol"),
]
