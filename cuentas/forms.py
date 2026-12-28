"""Formularios de cuentas."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.views.decorators.debug import sensitive_variables

from cuentas import acceso
from cuentas.acciones import agrupar_permisos, los_que_no_ofrece_el_editor, permisos_del_editor
from cuentas.lo_mostrado import ConLoMostrado
from cuentas.models import Contratista, Rol, Usuario


class FormularioDeEntrada(AuthenticationForm):
    """Login por usuario y contraseña que avisa cuando la entrada está bloqueada."""

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Usuario o contraseña incorrectos.",
        "bloqueado": acceso.MENSAJE_DE_BLOQUEO,
    }

    def get_invalid_login_error(self):
        # Lo dice el backend, que pregunta y anota en un solo paso: preguntarlo aquí otra vez
        # contaría el intento que acaba de fallar.
        if getattr(self.request, "entrada_bloqueada", False):
            return forms.ValidationError(self.error_messages["bloqueado"], code="bloqueado")
        return super().get_invalid_login_error()


class FormularioDeCambioDeContrasena(PasswordChangeForm):
    """El cambio de la contraseña propia: pide la actual, con su propio límite de intentos, y una
    nueva distinta de ella."""

    error_messages = {
        **PasswordChangeForm.error_messages,
        "bloqueado": acceso.MENSAJE_DE_BLOQUEO,
        "password_incorrect": "La contraseña actual no es esa. Escríbela otra vez.",
        "igual_a_la_temporal": "Elige una distinta de la temporal.",
        "igual_a_la_actual": "Elige una distinta de la actual.",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        actual, nueva, otra_vez = (
            self.fields[c] for c in ("old_password", "new_password1", "new_password2")
        )
        actual.label, nueva.label = "Contraseña actual", "Contraseña nueva"
        otra_vez.label = "Escríbela otra vez"
        # Django pone de ayuda los textos de error de sus validadores: «Su contraseña es muy corta»
        # con el campo vacío.
        nueva.help_text = "Al menos 8 caracteres, y que no sea una muy usada, como 12345678."
        otra_vez.help_text = ""

    @sensitive_variables("actual")
    def clean_old_password(self):
        usuario = self.user.get_username()
        intento = acceso.anotar_intento(usuario, pantalla=acceso.CAMBIO)
        if intento is None:
            raise forms.ValidationError(self.error_messages["bloqueado"], code="bloqueado")
        with acceso.revision(intento):
            actual = super().clean_old_password()
        acceso.registrar_exito(usuario, acceso.CAMBIO)
        return actual

    def validate_password_for_user(self, user, password_field_name="new_password1"):
        """Lo que falla de la nueva sale bajo la nueva; Django lo pone bajo la repetida."""
        super().validate_password_for_user(user, "new_password1")

    @sensitive_variables("actual", "datos")
    def clean(self):
        datos = super().clean()
        # Solo con la actual ya comprobada: si no, decir que son iguales la revelaría.
        actual = datos.get("old_password")
        if actual and datos.get("new_password1") == actual:
            temporal = self.user.debe_cambiar_contrasena
            codigo = "igual_a_la_temporal" if temporal else "igual_a_la_actual"
            self.add_error(
                "new_password1", forms.ValidationError(self.error_messages[codigo], code=codigo)
            )
        return datos

    def save(self, commit=True):
        """Guarda la contraseña, que ya no es temporal, y nada más del usuario: el administrador
        pudo cambiar lo demás (darlo de baja, quitarle la administración) mientras se revisaba."""
        usuario = super().save(commit=False)
        usuario.debe_cambiar_contrasena = False
        if commit:
            usuario.save(update_fields=["password", "debe_cambiar_contrasena"])
        return usuario


class FormularioDeAlta(forms.ModelForm):
    """Alta de un usuario."""

    contrasena = forms.CharField(
        label="Contraseña temporal",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="La deberá cambiar al entrar por primera vez.",
    )

    class Meta:
        model = Usuario
        fields = ["username", "first_name", "last_name", "email", "telefono", "es_administrador"]

    def clean_contrasena(self):
        contrasena = self.cleaned_data["contrasena"]
        validate_password(contrasena)
        return contrasena


class FormularioDeUsuario(ConLoMostrado, forms.ModelForm):
    class Meta:
        model = Usuario
        fields = ["first_name", "last_name", "email", "telefono", "is_active", "es_administrador"]
        labels = {"is_active": "Activo"}
        help_texts = {
            "is_active": "Desmárcalo para darlo de baja: ya no podrá entrar. Lo que capturó se "
            "queda."
        }


class FormularioDeRestablecimiento(forms.Form):
    contrasena = forms.CharField(
        label="Contraseña temporal",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="El usuario la deberá cambiar al entrar.",
    )

    def clean_contrasena(self):
        contrasena = self.cleaned_data["contrasena"]
        validate_password(contrasena)
        return contrasena


class FormularioDeRol(ConLoMostrado, forms.Form):
    nombre = forms.CharField(max_length=80)
    permisos = forms.MultipleChoiceField(
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    def __init__(self, *args, rol: Rol | None = None, **kwargs):
        self.rol = rol
        if rol is not None:
            kwargs.setdefault("initial", {"nombre": rol.nombre, "permisos": rol.permisos})
        super().__init__(*args, **kwargs)
        # Con el cobro al cliente apagado (#487), sus permisos no abren nada: el editor no los
        # ofrece ni los acepta (#488).
        self.fields["permisos"].choices = [
            (accion.value, accion.label) for accion in permisos_del_editor()
        ]

    @property
    def campo_de_permisos(self):
        # Existe porque la guarda de la pregunta única (tests/test_pregunta_unica.py) no deja
        # escribir `.permisos` en una plantilla fuera de cuentas: `form.permisos` cuenta como
        # leer el rol.
        return self["permisos"]

    @property
    def lo_marcado_al_abrir(self):
        """Las casillas se pintan una por una (`grupos`): lo que mostraban va aparte."""
        return self.oculto("permisos")

    @property
    def grupos(self):
        """Las casillas de `permisos` en los grupos del editor: `[(grupo, [casilla, ...]), ...]`."""
        casillas = {casilla.data["value"]: casilla for casilla in self["permisos"]}
        return [
            (grupo, [casillas[p.value] for p in permisos])
            for grupo, permisos in agrupar_permisos(casillas)
        ]

    def clean_permisos(self):
        """El rol conserva los permisos que ya tenía y el editor no ofrece hoy (los del cobro al
        cliente, apagado): no los muestra, pero guardar no se los quita."""
        permisos = self.cleaned_data["permisos"]
        if self.rol is None:
            return permisos
        return [*permisos, *los_que_no_ofrece_el_editor(self.rol.permisos)]

    def clean_nombre(self):
        nombre = self.cleaned_data["nombre"].strip()
        otros = Rol.objects.filter(nombre__iexact=nombre)
        if self.rol is not None:
            otros = otros.exclude(pk=self.rol.pk)
        if otros.exists():
            raise forms.ValidationError("Ya hay un rol con ese nombre.")
        return nombre


class FormularioDeContratista(forms.ModelForm):
    class Meta:
        model = Contratista
        fields = ["nombre", "rfc", "contacto", "telefono", "notas"]
        labels = {"rfc": "RFC (opcional)", "contacto": "Contacto", "telefono": "Teléfono"}
        widgets = {"notas": forms.Textarea(attrs={"rows": 3})}
