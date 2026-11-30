import uuid
from django.db import models
from django.db.models import Q, F
from django.core.validators import MinValueValidator, RegexValidator
from django.core.exceptions import ValidationError
from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)


# ==============================================================================
# UTILIDADES PARA ALMACENAMIENTO PRIVADO (SEG-07 / SEG-08)
# ==============================================================================
def ruta_archivo_privado(instance, filename):
    """
    Genera la ruta exacta exigida por el diccionario de datos (Tabla 8):
    trabajos/{id_trabajo}/{uuid}.{extension}
    Nunca usa el nombre original del archivo como ruta física.
    """
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'bin'
    return f"trabajos/{instance.trabajo_id}/{instance.id_archivo}.{ext}"


# ==============================================================================
# 1. TABLA: rol (Tabla 1 del Diccionario de Datos)
# ==============================================================================
class Rol(models.Model):
    id_rol = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(
        max_length=30,
        unique=True,
        help_text="Uno de: Administrador, Encargada de producción, Vendedor, Operario.",
    )

    class Meta:
        db_table = "rol"
        verbose_name = "Rol"
        verbose_name_plural = "Roles"

    def __str__(self):
        return self.nombre


# ==============================================================================
# 2. TABLA: area (Tabla 2 del Diccionario de Datos)
# ==============================================================================
class Area(models.Model):
    id_area = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(
        max_length=40,
        unique=True,
        help_text="Ej.: Diseño, Bordado, Sublimación, Terminaciones, Despacho.",
    )

    class Meta:
        db_table = "area"
        verbose_name = "Área"
        verbose_name_plural = "Áreas"

    def __str__(self):
        return self.nombre


# ==============================================================================
# 3. TABLA: usuario (Tabla 3 del Diccionario de Datos)
# ==============================================================================
class UsuarioManager(BaseUserManager):
    def create_user(self, usuario, nombre, rol, password=None, area=None, **extra_fields):
        if not usuario:
            raise ValueError("El nombre de usuario es obligatorio.")
        if not nombre:
            raise ValueError("El nombre de la persona es obligatorio.")

        usuario_normalizado = usuario.strip().lower()
        user = self.model(
            usuario=usuario_normalizado,
            nombre=nombre.strip(),
            rol=rol,
            area=area,
            **extra_fields,
        )
        user.set_password(password)  # Usa Argon2PasswordHasher configurado en settings.py
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_superuser(self, usuario, nombre, password=None, **extra_fields):
        """
        Crea cuenta técnica de desarrollador/mantenimiento para /admin de Django.
        El dueño de Kotoduo usa una cuenta normal con rol='Administrador' e is_staff=False.
        """
        rol_admin, _ = Rol.objects.get_or_create(nombre="Administrador")
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("activo", True)
        return self.create_user(
            usuario=usuario,
            nombre=nombre,
            rol=rol_admin,
            password=password,
            area=None,
            **extra_fields,
        )


validador_username = RegexValidator(
    regex=r"^[a-z0-9._]+$",
    message="El usuario debe contener solo minúsculas, números, puntos o guiones bajos.",
)


class Usuario(AbstractBaseUser, PermissionsMixin):
    id_usuario = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=80)
    usuario = models.CharField(
        max_length=30,
        unique=True,
        validators=[validador_username],
    )
    password = models.CharField(
        max_length=255,
        db_column="hash_contrasena",
    )
    rol = models.ForeignKey(
        Rol,
        on_delete=models.RESTRICT,
        db_column="id_rol",
        related_name="usuarios",
    )
    area = models.ForeignKey(
        Area,
        on_delete=models.RESTRICT,
        db_column="id_area",
        null=True,
        blank=True,
        related_name="usuarios",
        help_text="Obligatorio para operarios; nulo para el administrador.",
    )
    activo = models.BooleanField(default=True)
    intentos_fallidos = models.SmallIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    # Distingue soporte técnico (/admin) del usuario administrador de negocio (UI-07)
    is_staff = models.BooleanField(default=False)

    objects = UsuarioManager()

    USERNAME_FIELD = "usuario"
    REQUIRED_FIELDS = ["nombre"]

    class Meta:
        db_table = "usuario"
        verbose_name = "Usuario"
        verbose_name_plural = "Usuarios"

    @property
    def is_active(self):
        return self.activo

    @is_active.setter
    def is_active(self, value):
        self.activo = value

    def clean(self):
        super().clean()
        if self.rol_id and self.rol.nombre == "Operario" and not self.area_id:
            raise ValidationError({"area": "El área es obligatoria para el rol Operario."})

    def __str__(self):
        return f"{self.nombre} ({self.usuario})"


# ==============================================================================
# 4. TABLA: tipo_trabajo (Tabla 4 del Diccionario de Datos)
# ==============================================================================
class TipoTrabajo(models.Model):
    id_tipo = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=50, unique=True)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "tipo_trabajo"
        verbose_name = "Tipo de trabajo"
        verbose_name_plural = "Tipos de trabajo"

    def __str__(self):
        return self.nombre


# ==============================================================================
# 5. TABLA: etapa_flujo (Tabla 5 del Diccionario de Datos)
# ==============================================================================
class EtapaFlujo(models.Model):
    id_etapa = models.AutoField(primary_key=True)
    tipo = models.ForeignKey(
        TipoTrabajo,
        on_delete=models.RESTRICT,
        db_column="id_tipo",
        related_name="etapas",
    )
    area = models.ForeignKey(
        Area,
        on_delete=models.RESTRICT,
        db_column="id_area",
        related_name="etapas",
    )
    orden = models.SmallIntegerField(validators=[MinValueValidator(1)])
    nombre = models.CharField(max_length=50)
    requiere_aprobacion = models.BooleanField(default=False)

    class Meta:
        db_table = "etapa_flujo"
        verbose_name = "Etapa de flujo"
        verbose_name_plural = "Etapas de flujo"
        ordering = ["tipo", "orden"]
        constraints = [
            models.UniqueConstraint(
                fields=["tipo", "orden"],
                name="uq_etapa_flujo_tipo_orden",
            ),
            models.CheckConstraint(
                condition=Q(orden__gt=0),
                name="chk_etapa_flujo_orden_positivo",
            ),
        ]

    def __str__(self):
        return f"{self.tipo.nombre} - {self.orden}. {self.nombre}"


# ==============================================================================
# 6. TABLA: trabajo (Tabla 6 del Diccionario de Datos)
# ==============================================================================
class EstadoTrabajo(models.TextChoices):
    DISENO_PENDIENTE = "DISENO_PENDIENTE", "Diseño pendiente"
    EN_PROCESO = "EN_PROCESO", "En proceso"
    DETENIDO = "DETENIDO", "Detenido"
    TERMINADO = "TERMINADO", "Terminado"
    CANCELADO = "CANCELADO", "Cancelado"


validador_codigo_ot = RegexValidator(
    regex=r"^OT-\d{4}-\d{4}$",
    message="El código debe respetar el formato OT-AAAA-NNNN (ej. OT-2026-0104).",
)


class Trabajo(models.Model):
    id_trabajo = models.AutoField(primary_key=True)
    codigo = models.CharField(
        max_length=15,
        unique=True,
        validators=[validador_codigo_ot],
    )
    tipo = models.ForeignKey(
        TipoTrabajo,
        on_delete=models.RESTRICT,
        db_column="id_tipo",
        related_name="trabajos",
    )
    descripcion = models.CharField(max_length=200)
    cantidad = models.IntegerField(validators=[MinValueValidator(1)])
    medidas = models.CharField(max_length=200, null=True, blank=True)
    ref_venta = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        help_text="Solo el número interno de la venta; sin montos ni contactos (RNF-04).",
    )
    fecha_compromiso = models.DateField()
    estado = models.CharField(
        max_length=20,
        choices=EstadoTrabajo.choices,
        default=EstadoTrabajo.DISENO_PENDIENTE,
    )
    etapa_actual = models.ForeignKey(
        EtapaFlujo,
        on_delete=models.RESTRICT,
        db_column="id_etapa_actual",
        related_name="trabajos_actuales",
    )
    version = models.IntegerField(
        default=1,
        help_text="Control de concurrencia optimista (HTTP 409 - SEG-13).",
    )
    creado_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="creado_por",
        related_name="trabajos_creados",
    )
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "trabajo"
        verbose_name = "Trabajo"
        verbose_name_plural = "Trabajos"
        ordering = ["-creado_en"]
        constraints = [
            models.CheckConstraint(
                condition=Q(cantidad__gt=0),
                name="chk_trabajo_cantidad_positiva",
            ),
            models.CheckConstraint(
                condition=Q(
                    estado__in=[
                        "DISENO_PENDIENTE",
                        "EN_PROCESO",
                        "DETENIDO",
                        "TERMINADO",
                        "CANCELADO",
                    ]
                ),
                name="chk_trabajo_estado_valido",
            ),
        ]

    def clean(self):
        super().clean()
        if self.etapa_actual_id and self.tipo_id:
            if self.etapa_actual.tipo_id != self.tipo_id:
                raise ValidationError(
                    {"etapa_actual": "La etapa actual debe pertenecer al mismo tipo del trabajo."}
                )

    def __str__(self):
        return f"{self.codigo} ({self.get_estado_display()})"


# ==============================================================================
# 7. TABLA: registro_etapa (Tabla 7 del Diccionario de Datos)
# ==============================================================================
class RegistroEtapa(models.Model):
    id_registro = models.BigAutoField(primary_key=True)
    trabajo = models.ForeignKey(
        Trabajo,
        on_delete=models.RESTRICT,
        db_column="id_trabajo",
        related_name="registros_etapa",
    )
    etapa = models.ForeignKey(
        EtapaFlujo,
        on_delete=models.RESTRICT,
        db_column="id_etapa",
        related_name="registros",
    )
    responsable = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="id_responsable",
        null=True,
        blank=True,
        related_name="etapas_asignadas",
    )
    inicio = models.DateTimeField()
    termino = models.DateTimeField(null=True, blank=True)
    motivo_detencion = models.CharField(max_length=100, null=True, blank=True)

    class Meta:
        db_table = "registro_etapa"
        verbose_name = "Registro de etapa"
        verbose_name_plural = "Registros de etapa"
        ordering = ["inicio"]
        constraints = [
            models.CheckConstraint(
                condition=Q(termino__isnull=True) | Q(termino__gte=F("inicio")),
                name="chk_registro_etapa_termino_valido",
            ),
        ]

    def __str__(self):
        return f"{self.trabajo.codigo} - {self.etapa.nombre}"


# ==============================================================================
# 8. TABLA: archivo (Tabla 8 del Diccionario de Datos - Opción A FileField Privado)
# ==============================================================================
class TipoArchivo(models.TextChoices):
    DISENO = "DISENO", "Diseño"
    FOTO = "FOTO", "Foto de avance"
    DOCUMENTO = "DOCUMENTO", "Documento técnico"


class Archivo(models.Model):
    id_archivo = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    trabajo = models.ForeignKey(
        Trabajo,
        on_delete=models.RESTRICT,
        db_column="id_trabajo",
        related_name="archivos",
    )
    tipo = models.CharField(
        max_length=10,
        choices=TipoArchivo.choices,
        default=TipoArchivo.DISENO,
    )
    nombre_original = models.CharField(max_length=150)
    clave_objeto = models.FileField(
        upload_to=ruta_archivo_privado,
        max_length=200,
        unique=True,
        db_column="clave_objeto",
    )
    mime = models.CharField(max_length=80)
    tamano_bytes = models.IntegerField(
        validators=[MinValueValidator(1)],
        help_text="Máximo 25 MB (26.214.400 bytes - SEG-07).",
    )
    hash_sha256 = models.CharField(max_length=64)
    subido_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="subido_por",
        related_name="archivos_subidos",
    )
    subido_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "archivo"
        verbose_name = "Archivo"
        verbose_name_plural = "Archivos"
        constraints = [
            models.CheckConstraint(
                condition=Q(tipo__in=["DISENO", "FOTO", "DOCUMENTO"]),
                name="chk_archivo_tipo_valido",
            ),
            models.CheckConstraint(
                condition=Q(tamano_bytes__gt=0) & Q(tamano_bytes__lte=26214400),
                name="chk_archivo_tamano_max_25mb",
            ),
        ]

    def __str__(self):
        return f"{self.nombre_original} ({self.trabajo.codigo})"


# ==============================================================================
# 9. TABLA: aprobacion_diseno (Tabla 9 del Diccionario de Datos)
# ==============================================================================
class ResultadoRevision(models.TextChoices):
    APROBADO = "APROBADO", "Aprobado"
    RECHAZADO = "RECHAZADO", "Rechazado"


class AprobacionDiseno(models.Model):
    id_aprobacion = models.AutoField(primary_key=True)
    trabajo = models.ForeignKey(
        Trabajo,
        on_delete=models.RESTRICT,
        db_column="id_trabajo",
        related_name="aprobaciones",
    )
    archivo = models.OneToOneField(
        Archivo,
        on_delete=models.RESTRICT,
        db_column="id_archivo",
        related_name="aprobacion",
    )
    aprobado_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="aprobado_por",
        related_name="aprobaciones_realizadas",
    )
    resultado = models.CharField(
        max_length=10,
        choices=ResultadoRevision.choices,
    )
    fecha = models.DateTimeField(auto_now_add=True)
    observacion = models.CharField(max_length=200, null=True, blank=True)

    class Meta:
        db_table = "aprobacion_diseno"
        verbose_name = "Aprobación de diseño"
        verbose_name_plural = "Aprobaciones de diseño"
        constraints = [
            models.CheckConstraint(
                condition=Q(resultado__in=["APROBADO", "RECHAZADO"]),
                name="chk_aprobacion_resultado_valido",
            ),
            models.CheckConstraint(
                condition=Q(resultado="APROBADO") | (Q(observacion__isnull=False) & ~Q(observacion="")),
                name="chk_aprobacion_observacion_en_rechazo",
            ),
        ]

    def __str__(self):
        return f"{self.trabajo.codigo} - {self.resultado}"


# ==============================================================================
# 10. TABLA: insumo (Tabla 10 del Diccionario de Datos)
# ==============================================================================
class Insumo(models.Model):
    id_insumo = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=60, unique=True)
    unidad = models.CharField(max_length=20)

    class Meta:
        db_table = "insumo"
        verbose_name = "Insumo"
        verbose_name_plural = "Insumos"

    def __str__(self):
        return f"{self.nombre} ({self.unidad})"


# ==============================================================================
# 11. TABLA: trabajo_insumo (Tabla 11 del Diccionario de Datos)
# ==============================================================================
class TrabajoInsumo(models.Model):
    trabajo = models.ForeignKey(
        Trabajo,
        on_delete=models.RESTRICT,
        db_column="id_trabajo",
        related_name="insumos_requeridos",
    )
    insumo = models.ForeignKey(
        Insumo,
        on_delete=models.RESTRICT,
        db_column="id_insumo",
        related_name="trabajos_asociados",
    )
    cantidad = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
    )

    class Meta:
        db_table = "trabajo_insumo"
        verbose_name = "Insumo por trabajo"
        verbose_name_plural = "Insumos por trabajo"
        constraints = [
            models.UniqueConstraint(
                fields=["trabajo", "insumo"],
                name="pk_trabajo_insumo",
            ),
            models.CheckConstraint(
                condition=Q(cantidad__gt=0),
                name="chk_trabajo_insumo_cantidad_positiva",
            ),
        ]

    def __str__(self):
        return f"{self.trabajo.codigo} - {self.insumo.nombre}: {self.cantidad}"


# ==============================================================================
# 12. TABLA: alerta_insumo (Tabla 12 del Diccionario de Datos)
# ==============================================================================
class EstadoAlerta(models.TextChoices):
    ACTIVA = "ACTIVA", "Activa"
    RESUELTA = "RESUELTA", "Resuelta"


class NivelUrgencia(models.TextChoices):
    STOCK_BAJO = "STOCK_BAJO", "Stock bajo"
    AGOTADO = "AGOTADO", "Agotado"


class AlertaInsumo(models.Model):
    id_alerta = models.AutoField(primary_key=True)
    insumo = models.ForeignKey(
        Insumo,
        on_delete=models.RESTRICT,
        db_column="id_insumo",
        related_name="alertas",
    )
    trabajo = models.ForeignKey(
        Trabajo,
        on_delete=models.RESTRICT,
        db_column="id_trabajo",
        null=True,
        blank=True,
        related_name="alertas_insumo",
    )
    urgencia = models.CharField(
        max_length=15,
        choices=NivelUrgencia.choices,
        default=NivelUrgencia.AGOTADO,
    )
    reportado_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="reportado_por",
        related_name="alertas_reportadas",
    )
    estado = models.CharField(
        max_length=10,
        choices=EstadoAlerta.choices,
        default=EstadoAlerta.ACTIVA,
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    resuelta_por = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="resuelta_por",
        null=True,
        blank=True,
        related_name="alertas_resueltas",
    )
    resuelta_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "alerta_insumo"
        verbose_name = "Alerta de insumo"
        verbose_name_plural = "Alertas de insumo"
        ordering = ["-creada_en"]
        constraints = [
            models.CheckConstraint(
                condition=Q(estado__in=["ACTIVA", "RESUELTA"]),
                name="chk_alerta_insumo_estado_valido",
            ),
            models.CheckConstraint(
                condition=Q(estado="ACTIVA") | (Q(resuelta_por__isnull=False) & Q(resuelta_en__isnull=False)),
                name="chk_alerta_insumo_datos_resolucion",
            ),
            models.UniqueConstraint(
                fields=["insumo"],
                condition=Q(estado="ACTIVA"),
                name="uq_alerta_insumo_activa_unica",
            ),
        ]

    def __str__(self):
        return f"Alerta {self.insumo.nombre} ({self.estado})"


# ==============================================================================
# 13. TABLA: evento_auditoria (Tabla 13 del Diccionario de Datos - Inmutable)
# ==============================================================================
class EventoAuditoria(models.Model):
    id_evento = models.BigAutoField(primary_key=True)
    usuario = models.ForeignKey(
        Usuario,
        on_delete=models.RESTRICT,
        db_column="id_usuario",
        related_name="eventos_auditoria",
    )
    accion = models.CharField(
        max_length=40,
        help_text="Ej.: LOGIN_OK, LOGIN_FALLIDO, CAMBIO_ESTADO, APROBACION, ACCESO_DENEGADO.",
    )
    entidad = models.CharField(max_length=30)
    id_entidad = models.CharField(max_length=40)
    valor_anterior = models.JSONField(null=True, blank=True)
    valor_nuevo = models.JSONField(null=True, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "evento_auditoria"
        verbose_name = "Evento de auditoría"
        verbose_name_plural = "Eventos de auditoría"
        ordering = ["-fecha"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Los registros de auditoría son inmutables y no pueden modificarse.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Los registros de auditoría son inmutables y no pueden eliminarse.")

    def __str__(self):
        return f"[{self.fecha:%Y-%m-%d %H:%M}] {self.usuario.usuario} -> {self.accion}"