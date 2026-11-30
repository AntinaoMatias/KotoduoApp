"""
Panel /admin de Django para Kotoduo (soporte técnico y mantenimiento).

El dueño del taller administra el sistema desde UI-07; este panel es para la cuenta técnica
(is_staff=True). Reglas aplicadas:
  - Las contraseñas se guardan con Argon2id y se validan con AUTH_PASSWORD_VALIDATORS.
  - Nada se borra: usuarios y órdenes se desactivan/cancelan (on_delete=RESTRICT en el modelo).
  - La auditoría es de solo lectura y cada cambio hecho aquí queda registrado en ella (SEG-12).
  - La ruta física de los archivos no se muestra ni se edita (SEG-08).
"""
from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import BaseUserCreationForm, UserChangeForm
from django.forms.models import model_to_dict
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    AlertaInsumo,
    AprobacionDiseno,
    Archivo,
    Area,
    EstadoAlerta,
    EstadoTrabajo,
    EtapaFlujo,
    EventoAuditoria,
    Insumo,
    RegistroEtapa,
    Rol,
    TipoTrabajo,
    Trabajo,
    TrabajoInsumo,
    Usuario,
)
from .serializers import registrar_auditoria

admin.site.site_header = "Kotoduo · Administración técnica"
admin.site.site_title = "Kotoduo admin"
admin.site.index_title = "Mantenimiento del sistema"


# ==============================================================================
# UTILIDADES
# ==============================================================================
def a_texto(valores):
    """Deja los valores en formato JSON simple para guardarlos en la auditoría."""
    return {k: (str(v) if v is not None else None) for k, v in valores.items() if not k.startswith("password")}


class AuditadoAdmin(admin.ModelAdmin):
    """Registra en evento_auditoria cada creación o edición hecha desde /admin."""

    def save_model(self, request, obj, form, change):
        antes = None
        if change and obj.pk:
            original = type(obj).objects.get(pk=obj.pk)
            antes = a_texto({c: model_to_dict(original).get(c) for c in form.changed_data})
        super().save_model(request, obj, form, change)
        despues = a_texto({c: model_to_dict(obj).get(c) for c in form.changed_data})
        registrar_auditoria(
            usuario=request.user,
            accion="ADMIN_EDICION" if change else "ADMIN_CREACION",
            entidad=obj._meta.db_table,
            id_entidad=obj.pk,
            valor_anterior=antes,
            valor_nuevo=despues,
        )


class SinBorrarMixin:
    """Los registros con historial no se eliminan; se desactivan o cancelan."""

    def has_delete_permission(self, request, obj=None):
        return False


class SoloLecturaInline(admin.TabularInline):
    extra = 0
    can_delete = False
    show_change_link = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ==============================================================================
# ROL Y ÁREA
# ==============================================================================
@admin.register(Rol)
class RolAdmin(SinBorrarMixin, AuditadoAdmin):
    list_display = ("id_rol", "nombre", "cantidad_usuarios")
    search_fields = ("nombre",)

    @admin.display(description="Usuarios")
    def cantidad_usuarios(self, obj):
        return obj.usuarios.count()


@admin.register(Area)
class AreaAdmin(SinBorrarMixin, AuditadoAdmin):
    list_display = ("id_area", "nombre", "cantidad_operarios")
    search_fields = ("nombre",)

    @admin.display(description="Operarios")
    def cantidad_operarios(self, obj):
        return obj.usuarios.filter(activo=True).count()


# ==============================================================================
# USUARIOS
# ==============================================================================
class UsuarioCreacionForm(BaseUserCreationForm):
    """Formulario de alta: pide la clave dos veces y la valida (mín. 12, no común, etc.)."""

    class Meta:
        model = Usuario
        fields = ("usuario", "nombre", "rol", "area")

    def clean_usuario(self):
        valor = self.cleaned_data["usuario"].strip().lower()
        if Usuario.objects.filter(usuario=valor).exists():
            raise forms.ValidationError("Ya existe un usuario con ese nombre.")
        return valor


class UsuarioEdicionForm(UserChangeForm):
    class Meta:
        model = Usuario
        fields = "__all__"

    def clean_usuario(self):
        return self.cleaned_data["usuario"].strip().lower()


@admin.register(Usuario)
class UsuarioAdmin(SinBorrarMixin, AuditadoAdmin, BaseUserAdmin):
    form = UsuarioEdicionForm
    add_form = UsuarioCreacionForm

    list_display = ("usuario", "nombre", "rol", "area", "activo", "estado_bloqueo", "last_login")
    list_filter = ("rol", "area", "activo", "is_staff")
    search_fields = ("usuario", "nombre")
    ordering = ("nombre",)
    list_select_related = ("rol", "area")
    readonly_fields = ("last_login", "intentos_fallidos", "bloqueado_hasta")
    filter_horizontal = ("groups", "user_permissions")
    actions = ("desbloquear", "desactivar", "activar")

    fieldsets = (
        (None, {"fields": ("usuario", "password")}),
        ("Datos de la persona", {"fields": ("nombre", "rol", "area", "activo")}),
        ("Seguridad de acceso", {"fields": ("intentos_fallidos", "bloqueado_hasta", "last_login")}),
        ("Acceso técnico a /admin", {
            "classes": ("collapse",),
            "fields": ("is_staff", "is_superuser", "groups", "user_permissions"),
        }),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("usuario", "nombre", "rol", "area", "password1", "password2"),
        }),
    )

    @admin.display(description="Bloqueo")
    def estado_bloqueo(self, obj):
        if obj.bloqueado_hasta and obj.bloqueado_hasta > timezone.now():
            hasta = timezone.localtime(obj.bloqueado_hasta).strftime("%H:%M")
            return format_html('<span style="color:#b42318;font-weight:600">Bloqueado hasta {}</span>', hasta)
        if obj.intentos_fallidos:
            return f"{obj.intentos_fallidos} intento(s) fallido(s)"
        return "—"

    @admin.action(description="Desbloquear cuentas seleccionadas")
    def desbloquear(self, request, queryset):
        for u in queryset:
            u.intentos_fallidos = 0
            u.bloqueado_hasta = None
            u.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])
            registrar_auditoria(request.user, "ADMIN_DESBLOQUEO", "usuario", u.pk)
        self.message_user(request, f"{queryset.count()} cuenta(s) desbloqueada(s).", messages.SUCCESS)

    @admin.action(description="Desactivar usuarios seleccionados")
    def desactivar(self, request, queryset):
        queryset = queryset.exclude(pk=request.user.pk)  # nadie se desactiva a sí mismo
        for u in queryset:
            u.activo = False
            u.save(update_fields=["activo"])
            registrar_auditoria(request.user, "ADMIN_EDICION", "usuario", u.pk,
                                valor_anterior={"activo": "True"}, valor_nuevo={"activo": "False"})
        self.message_user(request, f"{queryset.count()} usuario(s) desactivado(s).", messages.SUCCESS)

    @admin.action(description="Activar usuarios seleccionados")
    def activar(self, request, queryset):
        for u in queryset:
            u.activo = True
            u.save(update_fields=["activo"])
            registrar_auditoria(request.user, "ADMIN_EDICION", "usuario", u.pk,
                                valor_anterior={"activo": "False"}, valor_nuevo={"activo": "True"})
        self.message_user(request, f"{queryset.count()} usuario(s) activado(s).", messages.SUCCESS)


# ==============================================================================
# FLUJOS: tipo de trabajo con sus etapas
# ==============================================================================
class EtapaFlujoInline(admin.TabularInline):
    model = EtapaFlujo
    extra = 0
    fields = ("orden", "nombre", "area", "requiere_aprobacion")
    ordering = ("orden",)
    can_delete = False


@admin.register(TipoTrabajo)
class TipoTrabajoAdmin(SinBorrarMixin, AuditadoAdmin):
    list_display = ("nombre", "activo", "cantidad_etapas")
    list_filter = ("activo",)
    search_fields = ("nombre",)
    inlines = (EtapaFlujoInline,)

    @admin.display(description="Etapas")
    def cantidad_etapas(self, obj):
        return obj.etapas.count()


@admin.register(EtapaFlujo)
class EtapaFlujoAdmin(SinBorrarMixin, AuditadoAdmin):
    list_display = ("tipo", "orden", "nombre", "area", "requiere_aprobacion")
    list_filter = ("tipo", "area", "requiere_aprobacion")
    search_fields = ("nombre", "tipo__nombre")
    list_select_related = ("tipo", "area")
    ordering = ("tipo", "orden")


# ==============================================================================
# TRABAJOS (con su historial dentro de la ficha)
# ==============================================================================
class RegistroEtapaInline(SoloLecturaInline):
    model = RegistroEtapa
    fields = ("etapa", "responsable", "inicio", "termino", "motivo_detencion")
    readonly_fields = fields
    ordering = ("inicio",)


class ArchivoInline(SoloLecturaInline):
    model = Archivo
    fields = ("nombre_original", "tipo", "mime", "tamano_kb", "hash_sha256", "subido_por", "subido_en")
    readonly_fields = fields

    @admin.display(description="Tamaño")
    def tamano_kb(self, obj):
        return f"{obj.tamano_bytes / 1024:.0f} KB"


class AprobacionInline(SoloLecturaInline):
    model = AprobacionDiseno
    fields = ("archivo", "resultado", "observacion", "aprobado_por", "fecha")
    readonly_fields = fields


class TrabajoInsumoInline(admin.TabularInline):
    model = TrabajoInsumo
    extra = 0
    fields = ("insumo", "cantidad")
    autocomplete_fields = ("insumo",)


@admin.register(Trabajo)
class TrabajoAdmin(SinBorrarMixin, AuditadoAdmin):
    list_display = ("codigo", "tipo", "descripcion_corta", "cantidad", "estado_color",
                    "etapa_actual", "fecha_compromiso", "atrasado")
    list_filter = ("estado", "tipo", "etapa_actual__area", "fecha_compromiso")
    search_fields = ("codigo", "descripcion", "ref_venta")
    list_select_related = ("tipo", "etapa_actual", "etapa_actual__area")
    date_hierarchy = "fecha_compromiso"
    readonly_fields = ("codigo", "version", "creado_por", "creado_en")
    inlines = (TrabajoInsumoInline, RegistroEtapaInline, ArchivoInline, AprobacionInline)
    actions = ("cancelar",)
    fieldsets = (
        ("Orden", {"fields": ("codigo", "tipo", "descripcion", "cantidad", "medidas", "ref_venta")}),
        ("Avance", {"fields": ("estado", "etapa_actual", "fecha_compromiso")}),
        ("Control", {"fields": ("version", "creado_por", "creado_en")}),
    )

    COLORES = {
        EstadoTrabajo.DISENO_PENDIENTE: "#9a6700",
        EstadoTrabajo.EN_PROCESO: "#0c629a",
        EstadoTrabajo.DETENIDO: "#b42318",
        EstadoTrabajo.TERMINADO: "#1a7f37",
        EstadoTrabajo.CANCELADO: "#6e7781",
    }

    def has_add_permission(self, request):
        # Las órdenes se crean desde UI-04 (código correlativo, etapa inicial y auditoría)
        return False

    @admin.display(description="Descripción")
    def descripcion_corta(self, obj):
        return obj.descripcion if len(obj.descripcion) <= 40 else obj.descripcion[:40] + "…"

    @admin.display(description="Estado", ordering="estado")
    def estado_color(self, obj):
        return format_html('<b style="color:{}">{}</b>', self.COLORES.get(obj.estado, "#000"),
                           obj.get_estado_display())

    @admin.display(description="Atrasado", boolean=True)
    def atrasado(self, obj):
        return obj.estado not in (EstadoTrabajo.TERMINADO, EstadoTrabajo.CANCELADO) \
            and obj.fecha_compromiso < timezone.localdate()

    def save_model(self, request, obj, form, change):
        obj.version = (obj.version or 0) + 1  # mantiene la concurrencia optimista de la API
        super().save_model(request, obj, form, change)

    @admin.action(description="Cancelar órdenes seleccionadas")
    def cancelar(self, request, queryset):
        abiertas = queryset.exclude(estado__in=[EstadoTrabajo.TERMINADO, EstadoTrabajo.CANCELADO])
        total = 0
        for t in abiertas:
            anterior = t.estado
            t.estado = EstadoTrabajo.CANCELADO
            t.version += 1
            t.save(update_fields=["estado", "version"])
            t.registros_etapa.filter(termino__isnull=True).update(termino=timezone.now())
            registrar_auditoria(request.user, "CAMBIO_ESTADO", "trabajo", t.codigo,
                                valor_anterior={"estado": anterior}, valor_nuevo={"estado": "CANCELADO"})
            total += 1
        self.message_user(request, f"{total} orden(es) cancelada(s).", messages.SUCCESS)


# ==============================================================================
# ARCHIVOS Y APROBACIONES (solo lectura: se generan desde la app)
# ==============================================================================
@admin.register(Archivo)
class ArchivoAdmin(SinBorrarMixin, admin.ModelAdmin):
    list_display = ("nombre_original", "trabajo", "tipo", "mime", "tamano_bytes", "subido_por", "subido_en")
    list_filter = ("tipo", "mime")
    search_fields = ("nombre_original", "trabajo__codigo", "hash_sha256")
    list_select_related = ("trabajo", "subido_por")
    exclude = ("clave_objeto",)  # la ruta privada no se expone (SEG-08)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AprobacionDiseno)
class AprobacionDisenoAdmin(SinBorrarMixin, admin.ModelAdmin):
    list_display = ("trabajo", "resultado", "aprobado_por", "fecha", "observacion")
    list_filter = ("resultado",)
    search_fields = ("trabajo__codigo", "observacion")
    list_select_related = ("trabajo", "aprobado_por")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(RegistroEtapa)
class RegistroEtapaAdmin(SinBorrarMixin, admin.ModelAdmin):
    list_display = ("trabajo", "etapa", "responsable", "inicio", "termino", "motivo_detencion")
    list_filter = ("etapa__area",)
    search_fields = ("trabajo__codigo",)
    list_select_related = ("trabajo", "etapa", "responsable")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ==============================================================================
# INSUMOS Y ALERTAS
# ==============================================================================
@admin.register(Insumo)
class InsumoAdmin(SinBorrarMixin, AuditadoAdmin):
    list_display = ("nombre", "unidad", "alerta_activa")
    search_fields = ("nombre",)

    @admin.display(description="Alerta activa", boolean=True)
    def alerta_activa(self, obj):
        return obj.alertas.filter(estado=EstadoAlerta.ACTIVA).exists()


@admin.register(AlertaInsumo)
class AlertaInsumoAdmin(SinBorrarMixin, admin.ModelAdmin):
    list_display = ("insumo", "trabajo", "estado", "reportado_por", "creada_en", "resuelta_por", "resuelta_en")
    list_filter = ("estado", "insumo")
    search_fields = ("insumo__nombre", "trabajo__codigo")
    list_select_related = ("insumo", "trabajo", "reportado_por", "resuelta_por")
    actions = ("resolver",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.action(description="Marcar como resueltas")
    def resolver(self, request, queryset):
        activas = queryset.filter(estado=EstadoAlerta.ACTIVA)
        total = activas.count()
        for a in activas:
            a.estado = EstadoAlerta.RESUELTA
            a.resuelta_por = request.user
            a.resuelta_en = timezone.now()
            a.save(update_fields=["estado", "resuelta_por", "resuelta_en"])
            registrar_auditoria(request.user, "ALERTA_RESUELTA", "alerta_insumo", a.pk,
                                valor_anterior={"estado": "ACTIVA"}, valor_nuevo={"estado": "RESUELTA"})
        self.message_user(request, f"{total} alerta(s) resuelta(s).", messages.SUCCESS)

    def get_actions(self, request):
        # La acción de resolver no depende del permiso de edición (que está apagado)
        acciones = super().get_actions(request)
        if "resolver" not in acciones:
            acciones["resolver"] = self.get_action("resolver")
        return acciones


# ==============================================================================
# AUDITORÍA (inmutable)
# ==============================================================================
@admin.register(EventoAuditoria)
class EventoAuditoriaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "usuario", "accion", "entidad", "id_entidad")
    list_filter = ("accion", "entidad", "fecha")
    search_fields = ("usuario__usuario", "accion", "id_entidad")
    list_select_related = ("usuario",)
    date_hierarchy = "fecha"
    readonly_fields = ("fecha", "usuario", "accion", "entidad", "id_entidad", "valor_anterior", "valor_nuevo")
    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # se puede ver el detalle, pero no modificar

    def has_delete_permission(self, request, obj=None):
        return False
