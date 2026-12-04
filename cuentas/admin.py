"""Admin de Django: solo para emergencias técnicas (ADR 0004)."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from cuentas.models import Usuario

admin.site.register(Usuario, UserAdmin)
