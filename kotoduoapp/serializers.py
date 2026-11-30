"""
Serializers de la API REST de Kotoduo (Django REST Framework).

Organización por pantalla del Informe 2:
  UI-02 Lista de trabajos ........ TrabajoListaSerializer
  UI-03 Ficha del trabajo ........ TrabajoDetalleSerializer (+ registros, archivos, insumos, aprobaciones)
  UI-04 Crear / editar orden ..... TrabajoCrearSerializer / TrabajoEditarSerializer / ArchivoSubidaSerializer
  UI-05 Aprobación de diseño ..... AprobacionCrearSerializer
  UI-06 Alertas de insumos ....... AlertaInsumoSerializer / AlertaResolverSerializer
  UI-07 Administración ........... UsuarioAdminSerializer, TipoTrabajoSerializer, EtapaFlujoSerializer,
                                   InsumoSerializer, EventoAuditoriaSerializer
Acciones sobre la orden (UI-03) .. VersionSerializer, DetenerSerializer, ReasignarSerializer

Reglas de seguridad que se aplican aquí:
  - Campos desconocidos (precio, teléfono, etc.) se rechazan con 400 (RNF-04 / CP-09).
  - Texto con < o > se rechaza para evitar HTML/JS en descripciones (CP-11).
  - Archivos: máx. 25 MB, tipo verificado por su contenido real y SHA-256 (SEG-07 / CP-12).
  - La ruta física del archivo (clave_objeto) nunca se expone en la API (SEG-08).
  - Ediciones y aprobaciones exigen "version" (concurrencia optimista, 409 - SEG-13 / CP-18).
"""
import hashlib
import os
import re
from decimal import Decimal

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import APIException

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
    ResultadoRevision,
    Rol,
    TipoArchivo,
    TipoTrabajo,
    Trabajo,
    TrabajoInsumo,
    Usuario,
)

TAMANO_MAXIMO = 26_214_400  # 25 MB (SEG-07)
ESTADOS_CERRADOS = {EstadoTrabajo.TERMINADO, EstadoTrabajo.CANCELADO}
PATRON_HTML = re.compile(r"[<>]")


# ==============================================================================
# UTILIDADES
# ==============================================================================
class Conflicto(APIException):
    """HTTP 409: la orden cambió mientras el usuario la tenía abierta, o hay un duplicado."""
    status_code = status.HTTP_409_CONFLICT
    default_detail = "La orden fue modificada por otro usuario. Recarga la página e inténtalo de nuevo."
    default_code = "conflicto"


def registrar_auditoria(usuario, accion, entidad, id_entidad, valor_anterior=None, valor_nuevo=None):
    """Inserta un evento inmutable en evento_auditoria (RNF-05 / SEG-12)."""
    EventoAuditoria.objects.create(
        usuario=usuario,
        accion=accion,
        entidad=entidad,
        id_entidad=str(id_entidad),
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
    )


def sin_html(valor):
    if valor and PATRON_HTML.search(valor):
        raise serializers.ValidationError("No se permiten los caracteres < o >.")
    return valor.strip() if isinstance(valor, str) else valor


def usuario_actual(serializer):
    return serializer.context["request"].user


def esta_atrasado(trabajo):
    return trabajo.estado not in ESTADOS_CERRADOS and trabajo.fecha_compromiso < timezone.localdate()


def registro_abierto(trabajo):
    """Registro de la etapa en curso. Aprovecha prefetch_related('registros_etapa') si existe."""
    return next((r for r in trabajo.registros_etapa.all() if r.termino is None), None)


class EstrictoMixin:
    """
    Rechaza cualquier campo que no esté declarado como editable en el serializer.
    Así nadie puede colar 'precio', 'telefono_cliente', 'estado' o 'version' por la API (CP-09).
    """

    def to_internal_value(self, data):
        if hasattr(data, "keys"):
            permitidos = {nombre for nombre, campo in self.fields.items() if not campo.read_only}
            extra = sorted(set(data.keys()) - permitidos)
            if extra:
                raise serializers.ValidationError({c: "Campo no permitido." for c in extra})
        return super().to_internal_value(data)


# ==============================================================================
# CATÁLOGOS: rol, área, insumo
# ==============================================================================
class RolSerializer(serializers.ModelSerializer):
    class Meta:
        model = Rol
        fields = ["id_rol", "nombre"]


class AreaSerializer(EstrictoMixin, serializers.ModelSerializer):
    class Meta:
        model = Area
        fields = ["id_area", "nombre"]

    def validate_nombre(self, valor):
        return sin_html(valor)


class InsumoSerializer(EstrictoMixin, serializers.ModelSerializer):
    alerta_activa = serializers.SerializerMethodField()

    class Meta:
        model = Insumo
        fields = ["id_insumo", "nombre", "unidad", "alerta_activa"]

    def get_alerta_activa(self, obj):
        return any(a.estado == EstadoAlerta.ACTIVA for a in obj.alertas.all())

    def validate_nombre(self, valor):
        return sin_html(valor)

    def validate_unidad(self, valor):
        return sin_html(valor)


# ==============================================================================
# USUARIOS (UI-07 · CP-16)
# ==============================================================================
class UsuarioResumenSerializer(serializers.ModelSerializer):
    """Versión corta para mostrar responsables, autores, etc."""
    class Meta:
        model = Usuario
        fields = ["id_usuario", "nombre", "usuario"]


class UsuarioSesionSerializer(serializers.ModelSerializer):
    """Datos del usuario conectado (para el menú y los permisos de la interfaz)."""
    rol = serializers.CharField(source="rol.nombre", read_only=True)
    area = serializers.CharField(source="area.nombre", read_only=True, default=None)

    class Meta:
        model = Usuario
        fields = ["id_usuario", "nombre", "usuario", "rol", "area"]


class UsuarioAdminSerializer(EstrictoMixin, serializers.ModelSerializer):
    """Crear y editar usuarios desde UI-07. La contraseña nunca se devuelve."""
    rol_nombre = serializers.CharField(source="rol.nombre", read_only=True)
    area_nombre = serializers.CharField(source="area.nombre", read_only=True, default=None)
    contrasena = serializers.CharField(
        write_only=True, required=False, allow_blank=False, trim_whitespace=False,
        style={"input_type": "password"},
    )
    # Se declara aparte para pasarlo a minúsculas ANTES de validar el formato
    usuario = serializers.CharField(max_length=30)
    bloqueado = serializers.SerializerMethodField()

    class Meta:
        model = Usuario
        fields = [
            "id_usuario", "nombre", "usuario", "contrasena",
            "rol", "rol_nombre", "area", "area_nombre",
            "activo", "bloqueado", "last_login",
        ]
        read_only_fields = ["id_usuario", "last_login"]

    def get_bloqueado(self, obj):
        return bool(obj.bloqueado_hasta and obj.bloqueado_hasta > timezone.now())

    def validate_usuario(self, valor):
        valor = valor.strip().lower()
        if not re.fullmatch(r"[a-z0-9._]+", valor):
            raise serializers.ValidationError("Solo minúsculas, números, puntos o guiones bajos.")
        repetido = Usuario.objects.filter(usuario=valor)
        if self.instance:
            repetido = repetido.exclude(pk=self.instance.pk)
        if repetido.exists():
            raise serializers.ValidationError("Ya existe un usuario con ese nombre.")
        return valor

    def validate_nombre(self, valor):
        return sin_html(valor)

    def validate(self, datos):
        rol = datos.get("rol", getattr(self.instance, "rol", None))
        area = datos.get("area", getattr(self.instance, "area", None))
        if rol and rol.nombre == "Operario" and area is None:
            raise serializers.ValidationError({"area": "El área es obligatoria para el rol Operario."})
        if rol and rol.nombre != "Operario" and "area" not in datos:
            datos["area"] = None  # solo los operarios quedan amarrados a un área

        if self.instance is None and not datos.get("contrasena"):
            raise serializers.ValidationError({"contrasena": "La contraseña es obligatoria."})

        if datos.get("contrasena"):
            # Mín. 12 caracteres, no común, no solo números, no parecida al usuario (settings.py)
            candidato = self.instance or Usuario(
                usuario=datos.get("usuario", ""), nombre=datos.get("nombre", "")
            )
            try:
                validate_password(datos["contrasena"], user=candidato)
            except DjangoValidationError as error:
                raise serializers.ValidationError({"contrasena": list(error.messages)})

        if self.instance and self.instance == usuario_actual(self) and datos.get("activo") is False:
            raise serializers.ValidationError({"activo": "No puedes desactivar tu propia cuenta."})
        return datos

    def create(self, datos):
        contrasena = datos.pop("contrasena")
        usuario = Usuario.objects.create_user(password=contrasena, **datos)
        registrar_auditoria(usuario_actual(self), "USUARIO_CREADO", "usuario", usuario.pk,
                            valor_nuevo={"usuario": usuario.usuario, "rol": usuario.rol.nombre})
        return usuario

    def update(self, instancia, datos):
        antes = {"rol": instancia.rol.nombre, "activo": instancia.activo,
                 "area": instancia.area.nombre if instancia.area else None}
        contrasena = datos.pop("contrasena", None)
        for campo, valor in datos.items():
            setattr(instancia, campo, valor)
        if contrasena:
            # Al cambiar el hash, Django invalida las sesiones abiertas de ese usuario
            instancia.set_password(contrasena)
        if datos.get("activo") is True:
            instancia.intentos_fallidos = 0
            instancia.bloqueado_hasta = None
        instancia.full_clean()
        instancia.save()
        # Un usuario con activo=False ya no pasa la autenticación: sus sesiones dejan de servir
        despues = {"rol": instancia.rol.nombre, "activo": instancia.activo,
                   "area": instancia.area.nombre if instancia.area else None}
        if contrasena:
            despues["contrasena"] = "cambiada"
        registrar_auditoria(usuario_actual(self), "USUARIO_EDITADO", "usuario", instancia.pk,
                            valor_anterior=antes, valor_nuevo=despues)
        return instancia


# ==============================================================================
# FLUJOS: tipo de trabajo y etapas (UI-07 · CP-24)
# ==============================================================================
class EtapaFlujoSerializer(EstrictoMixin, serializers.ModelSerializer):
    area_nombre = serializers.CharField(source="area.nombre", read_only=True)

    class Meta:
        model = EtapaFlujo
        fields = ["id_etapa", "tipo", "orden", "nombre", "area", "area_nombre", "requiere_aprobacion"]
        validators = []  # el choque de orden se valida abajo con un mensaje claro

    def validate_nombre(self, valor):
        return sin_html(valor)

    def validate(self, datos):
        tipo = datos.get("tipo", getattr(self.instance, "tipo", None))
        orden = datos.get("orden", getattr(self.instance, "orden", None))
        repetida = EtapaFlujo.objects.filter(tipo=tipo, orden=orden)
        if self.instance:
            repetida = repetida.exclude(pk=self.instance.pk)
        if repetida.exists():
            raise Conflicto(f"Ya existe una etapa con el orden {orden} en este tipo de trabajo.")
        if self.instance and "tipo" in datos and datos["tipo"] != self.instance.tipo:
            raise serializers.ValidationError({"tipo": "Una etapa no se puede mover a otro tipo de trabajo."})
        return datos


class TipoTrabajoSerializer(EstrictoMixin, serializers.ModelSerializer):
    etapas = EtapaFlujoSerializer(many=True, read_only=True)

    class Meta:
        model = TipoTrabajo
        fields = ["id_tipo", "nombre", "activo", "etapas"]

    def validate_nombre(self, valor):
        return sin_html(valor)


# ==============================================================================
# PIEZAS DE LA FICHA (UI-03)
# ==============================================================================
class RegistroEtapaSerializer(serializers.ModelSerializer):
    etapa = serializers.CharField(source="etapa.nombre", read_only=True)
    orden = serializers.IntegerField(source="etapa.orden", read_only=True)
    area = serializers.CharField(source="etapa.area.nombre", read_only=True)
    responsable = UsuarioResumenSerializer(read_only=True)

    class Meta:
        model = RegistroEtapa
        fields = ["id_registro", "etapa", "orden", "area", "responsable", "inicio", "termino", "motivo_detencion"]


class ArchivoSerializer(serializers.ModelSerializer):
    """Metadatos del archivo. No incluye la ruta física: se descarga por una vista protegida."""
    subido_por = UsuarioResumenSerializer(read_only=True)
    revision = serializers.SerializerMethodField()

    class Meta:
        model = Archivo
        fields = ["id_archivo", "tipo", "nombre_original", "mime", "tamano_bytes",
                  "hash_sha256", "subido_por", "subido_en", "revision"]

    def get_revision(self, obj):
        aprobacion = getattr(obj, "aprobacion", None)
        return aprobacion.resultado if aprobacion else None


class TrabajoInsumoSerializer(serializers.ModelSerializer):
    """Se usa para leer (con nombre) y para escribir (id_insumo + cantidad) al crear la orden."""
    nombre = serializers.CharField(source="insumo.nombre", read_only=True)
    unidad = serializers.CharField(source="insumo.unidad", read_only=True)
    cantidad = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = TrabajoInsumo
        fields = ["insumo", "nombre", "unidad", "cantidad"]


class AprobacionSerializer(serializers.ModelSerializer):
    aprobado_por = UsuarioResumenSerializer(read_only=True)
    archivo = serializers.CharField(source="archivo.nombre_original", read_only=True)

    class Meta:
        model = AprobacionDiseno
        fields = ["id_aprobacion", "archivo", "resultado", "observacion", "aprobado_por", "fecha"]


# ==============================================================================
# TRABAJOS: lista (UI-02) y ficha (UI-03)
# ==============================================================================
class TrabajoListaSerializer(serializers.ModelSerializer):
    """
    Para la lista usa en la vista:
    Trabajo.objects.select_related("tipo", "etapa_actual__area").prefetch_related("registros_etapa__responsable")
    """
    tipo = serializers.CharField(source="tipo.nombre", read_only=True)
    estado_texto = serializers.CharField(source="get_estado_display", read_only=True)
    etapa_actual = serializers.CharField(source="etapa_actual.nombre", read_only=True)
    area_actual = serializers.CharField(source="etapa_actual.area.nombre", read_only=True)
    responsable = serializers.SerializerMethodField()
    atrasado = serializers.SerializerMethodField()

    class Meta:
        model = Trabajo
        fields = ["id_trabajo", "codigo", "tipo", "descripcion", "cantidad", "fecha_compromiso",
                  "estado", "estado_texto", "etapa_actual", "area_actual", "responsable", "atrasado"]

    def get_responsable(self, obj):
        registro = registro_abierto(obj)
        return registro.responsable.nombre if registro and registro.responsable else None

    def get_atrasado(self, obj):
        return esta_atrasado(obj)


class TrabajoDetalleSerializer(TrabajoListaSerializer):
    id_tipo = serializers.IntegerField(source="tipo_id", read_only=True)
    creado_por = UsuarioResumenSerializer(read_only=True)
    etapas_flujo = serializers.SerializerMethodField()
    registros = RegistroEtapaSerializer(source="registros_etapa", many=True, read_only=True)
    archivos = ArchivoSerializer(many=True, read_only=True)
    insumos = TrabajoInsumoSerializer(source="insumos_requeridos", many=True, read_only=True)
    aprobaciones = AprobacionSerializer(many=True, read_only=True)
    motivo_detencion = serializers.SerializerMethodField()

    class Meta(TrabajoListaSerializer.Meta):
        fields = TrabajoListaSerializer.Meta.fields + [
            "id_tipo", "medidas", "ref_venta", "version", "creado_por", "creado_en",
            "motivo_detencion", "etapas_flujo", "registros", "archivos", "insumos", "aprobaciones",
        ]

    def get_motivo_detencion(self, obj):
        registro = registro_abierto(obj)
        return registro.motivo_detencion if registro and obj.estado == EstadoTrabajo.DETENIDO else None

    def get_etapas_flujo(self, obj):
        """Línea de etapas del flujo para pintar el avance (hecha / actual / pendiente)."""
        actual = obj.etapa_actual.orden
        cerrado = obj.estado == EstadoTrabajo.TERMINADO
        return [
            {
                "orden": e.orden,
                "nombre": e.nombre,
                "area": e.area.nombre,
                "situacion": "hecha" if cerrado or e.orden < actual else ("actual" if e.orden == actual else "pendiente"),
            }
            for e in obj.tipo.etapas.select_related("area").order_by("orden")
        ]


# ==============================================================================
# TRABAJOS: crear y editar (UI-04 · CP-08 / CP-09 / CP-11 / CP-18)
# ==============================================================================
class CamposOrdenMixin:
    """Validaciones compartidas entre crear y editar la orden."""

    def validate_descripcion(self, valor):
        valor = sin_html(valor)
        if not valor:
            raise serializers.ValidationError("La descripción es obligatoria.")
        return valor

    def validate_medidas(self, valor):
        return sin_html(valor) or None

    def validate_ref_venta(self, valor):
        if not valor:
            return None
        if not re.fullmatch(r"[A-Za-z0-9-]{1,20}", valor.strip()):
            raise serializers.ValidationError(
                "Solo el número interno de la venta (letras, números y guion), sin montos ni contactos."
            )
        return valor.strip()

    def validate_fecha_compromiso(self, valor):
        if valor < timezone.localdate():
            raise serializers.ValidationError("La fecha de compromiso no puede ser anterior a hoy.")
        return valor


class TrabajoCrearSerializer(EstrictoMixin, CamposOrdenMixin, serializers.ModelSerializer):
    tipo = serializers.PrimaryKeyRelatedField(queryset=TipoTrabajo.objects.filter(activo=True))
    insumos = TrabajoInsumoSerializer(many=True, required=False)

    class Meta:
        model = Trabajo
        fields = ["id_trabajo", "codigo", "estado", "version",
                  "tipo", "descripcion", "cantidad", "medidas", "ref_venta", "fecha_compromiso", "insumos"]
        read_only_fields = ["id_trabajo", "codigo", "estado", "version"]

    def validate_insumos(self, lista):
        ids = [item["insumo"].pk for item in lista]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Un insumo no puede repetirse en la misma orden.")
        return lista

    def validate_tipo(self, tipo):
        if not tipo.etapas.exists():
            raise serializers.ValidationError("Este tipo de trabajo no tiene etapas configuradas.")
        return tipo

    @staticmethod
    def siguiente_codigo():
        """OT-AAAA-NNNN correlativo por año. El select_for_update evita códigos repetidos."""
        anio = timezone.localdate().year
        ultimo = (
            Trabajo.objects.select_for_update()
            .filter(codigo__startswith=f"OT-{anio}-")
            .order_by("-codigo")
            .values_list("codigo", flat=True)
            .first()
        )
        numero = int(ultimo[-4:]) + 1 if ultimo else 1
        return f"OT-{anio}-{numero:04d}"

    @transaction.atomic
    def create(self, datos):
        insumos = datos.pop("insumos", [])
        usuario = usuario_actual(self)
        primera = datos["tipo"].etapas.order_by("orden").first()

        trabajo = Trabajo.objects.create(
            codigo=self.siguiente_codigo(),
            etapa_actual=primera,
            estado=EstadoTrabajo.DISENO_PENDIENTE if primera.requiere_aprobacion else EstadoTrabajo.EN_PROCESO,
            creado_por=usuario,
            **datos,
        )
        RegistroEtapa.objects.create(trabajo=trabajo, etapa=primera, inicio=timezone.now())
        TrabajoInsumo.objects.bulk_create(
            [TrabajoInsumo(trabajo=trabajo, insumo=i["insumo"], cantidad=i["cantidad"]) for i in insumos]
        )
        registrar_auditoria(usuario, "TRABAJO_CREADO", "trabajo", trabajo.codigo,
                            valor_nuevo={"estado": trabajo.estado, "etapa": primera.nombre})
        return trabajo


class TrabajoEditarSerializer(EstrictoMixin, CamposOrdenMixin, serializers.ModelSerializer):
    """Edita los datos de la orden. Exige la 'version' que el usuario tenía en pantalla."""
    version = serializers.IntegerField(min_value=1)

    class Meta:
        model = Trabajo
        fields = ["descripcion", "cantidad", "medidas", "ref_venta", "fecha_compromiso", "version"]

    def validate(self, datos):
        if self.instance.estado in ESTADOS_CERRADOS:
            raise serializers.ValidationError("No se puede editar una orden terminada o cancelada.")
        return datos

    @transaction.atomic
    def update(self, instancia, datos):
        version = datos.pop("version")
        antes = {c: str(getattr(instancia, c)) for c in datos}
        # UPDATE ... WHERE version = X: si otro usuario guardó antes, no se toca nada (CP-18)
        filas = Trabajo.objects.filter(pk=instancia.pk, version=version).update(version=F("version") + 1, **datos)
        if filas == 0:
            raise Conflicto()
        instancia.refresh_from_db()
        registrar_auditoria(usuario_actual(self), "TRABAJO_EDITADO", "trabajo", instancia.codigo,
                            valor_anterior=antes, valor_nuevo={c: str(getattr(instancia, c)) for c in datos})
        return instancia


# ==============================================================================
# ACCIONES DE LA FICHA (UI-03 · CP-04 / CP-14 / CP-25)
# La lógica de avanzar/detener va en la vista; estos serializers solo validan la entrada.
# ==============================================================================
class VersionSerializer(serializers.Serializer):
    """Completar etapa, reanudar o cancelar: solo necesitan la versión vista en pantalla."""
    version = serializers.IntegerField(min_value=1)


class DetenerSerializer(VersionSerializer):
    motivo = serializers.CharField(max_length=100, allow_blank=False, error_messages={
        "blank": "Indica el motivo de la detención.",
        "required": "Indica el motivo de la detención.",
    })

    def validate_motivo(self, valor):
        return sin_html(valor)


class ReasignarSerializer(VersionSerializer):
    responsable = serializers.PrimaryKeyRelatedField(queryset=Usuario.objects.filter(activo=True))

    def validate_responsable(self, usuario):
        trabajo = self.context["trabajo"]
        area_etapa = trabajo.etapa_actual.area_id
        if usuario.rol.nombre == "Operario" and usuario.area_id != area_etapa:
            raise serializers.ValidationError(
                f"El responsable debe ser del área {trabajo.etapa_actual.area.nombre}."
            )
        return usuario


# ==============================================================================
# ARCHIVOS (UI-04 / UI-05 · SEG-07 / CP-12)
# ==============================================================================
FIRMAS = {
    "pdf": [b"%PDF-"],
    "ai": [b"%PDF-", b"%!PS-Adobe"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
}
MIMES = {"pdf": "application/pdf", "ai": "application/postscript", "png": "image/png",
         "jpg": "image/jpeg", "jpeg": "image/jpeg", "svg": "image/svg+xml"}
SVG_PELIGROSO = re.compile(rb"<script|javascript:|\son\w+\s*=|<foreignObject", re.IGNORECASE)


class ArchivoSubidaSerializer(serializers.Serializer):
    """Sube un archivo a una orden. La vista debe pasar context={'request': ..., 'trabajo': ...}."""
    archivo = serializers.FileField(allow_empty_file=False, use_url=False)
    tipo = serializers.ChoiceField(choices=TipoArchivo.choices, default=TipoArchivo.DISENO)

    def validate_archivo(self, archivo):
        if archivo.size == 0:
            raise serializers.ValidationError("El archivo está vacío.")
        if archivo.size > TAMANO_MAXIMO:
            raise serializers.ValidationError("El archivo supera el máximo de 25 MB.")

        nombre = os.path.basename(archivo.name)[:150]
        ext = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else ""
        if ext not in MIMES:
            raise serializers.ValidationError("Formato no permitido. Usa PDF, PNG, JPG, SVG o AI.")

        archivo.seek(0)
        cabecera = archivo.read(2048)
        archivo.seek(0)
        if ext == "svg":
            contenido = archivo.read()
            archivo.seek(0)
            if b"<svg" not in contenido[:4096].lower() or SVG_PELIGROSO.search(contenido):
                raise serializers.ValidationError("El SVG no es válido o contiene código ejecutable.")
        elif not any(cabecera.startswith(f) for f in FIRMAS[ext]):
            # Ej.: un .exe renombrado a .pdf empieza con "MZ" y se rechaza aquí
            raise serializers.ValidationError("El contenido del archivo no corresponde a su extensión.")

        archivo.nombre_limpio = nombre
        archivo.mime_real = MIMES[ext]
        return archivo

    def validate(self, datos):
        trabajo = self.context["trabajo"]
        if trabajo.estado in ESTADOS_CERRADOS:
            raise serializers.ValidationError("No se pueden subir archivos a una orden cerrada.")
        return datos

    @transaction.atomic
    def create(self, datos):
        subido = datos["archivo"]
        trabajo = self.context["trabajo"]
        sha = hashlib.sha256()
        for parte in subido.chunks():
            sha.update(parte)
        subido.seek(0)

        archivo = Archivo(
            trabajo=trabajo,
            tipo=datos["tipo"],
            nombre_original=subido.nombre_limpio,
            mime=subido.mime_real,
            tamano_bytes=subido.size,
            hash_sha256=sha.hexdigest(),
            subido_por=usuario_actual(self),
        )
        # upload_to=ruta_archivo_privado → trabajos/{id_trabajo}/{uuid}.{ext}
        archivo.clave_objeto.save(subido.nombre_limpio, subido, save=False)
        archivo.save()
        registrar_auditoria(usuario_actual(self), "ARCHIVO_SUBIDO", "archivo", archivo.pk,
                            valor_nuevo={"trabajo": trabajo.codigo, "sha256": archivo.hash_sha256})
        return archivo

    def to_representation(self, instancia):
        return ArchivoSerializer(instancia, context=self.context).data


# ==============================================================================
# APROBACIÓN DE DISEÑO (UI-05 · CP-06 / CP-07)
# ==============================================================================
class AprobacionCrearSerializer(EstrictoMixin, serializers.Serializer):
    """
    Revisa el último diseño de la orden. La vista pasa context={'request': ..., 'trabajo': ...}.
    - APROBADO: se cierra la etapa de Diseño y la orden pasa EN_PROCESO a la etapa siguiente.
    - RECHAZADO: exige observación; la orden queda en DISENO_PENDIENTE hasta que suban otro archivo.
    """
    resultado = serializers.ChoiceField(choices=ResultadoRevision.choices)
    observacion = serializers.CharField(max_length=200, required=False, allow_blank=True)
    version = serializers.IntegerField(min_value=1)

    def validate_observacion(self, valor):
        return sin_html(valor)

    def validate(self, datos):
        trabajo = self.context["trabajo"]
        if datos["resultado"] == ResultadoRevision.RECHAZADO and not datos.get("observacion"):
            raise serializers.ValidationError({"observacion": "Al rechazar debes indicar qué hay que corregir."})
        if trabajo.estado != EstadoTrabajo.DISENO_PENDIENTE or not trabajo.etapa_actual.requiere_aprobacion:
            raise Conflicto("Esta orden no tiene un diseño pendiente de aprobación.")
        if trabajo.version != datos["version"]:
            raise Conflicto()

        archivo = (trabajo.archivos.filter(tipo=TipoArchivo.DISENO).order_by("-subido_en").first())
        if archivo is None:
            raise serializers.ValidationError("La orden no tiene un archivo de diseño para revisar.")
        if AprobacionDiseno.objects.filter(archivo=archivo).exists():
            raise Conflicto("Este archivo ya fue revisado. Sube una nueva versión del diseño.")
        datos["archivo"] = archivo
        return datos

    @transaction.atomic
    def create(self, datos):
        trabajo = Trabajo.objects.select_for_update().get(pk=self.context["trabajo"].pk)
        if trabajo.version != datos["version"]:
            raise Conflicto()
        usuario = usuario_actual(self)
        ahora = timezone.now()

        aprobacion = AprobacionDiseno.objects.create(
            trabajo=trabajo, archivo=datos["archivo"], aprobado_por=usuario,
            resultado=datos["resultado"], observacion=datos.get("observacion") or None,
        )

        antes = {"estado": trabajo.estado, "etapa": trabajo.etapa_actual.nombre}
        if aprobacion.resultado == ResultadoRevision.APROBADO:
            siguiente = (trabajo.tipo.etapas.filter(orden__gt=trabajo.etapa_actual.orden).order_by("orden").first())
            RegistroEtapa.objects.filter(trabajo=trabajo, termino__isnull=True).update(termino=ahora)
            if siguiente:
                RegistroEtapa.objects.create(trabajo=trabajo, etapa=siguiente, inicio=ahora)
                trabajo.etapa_actual = siguiente
                trabajo.estado = EstadoTrabajo.EN_PROCESO
            else:
                trabajo.estado = EstadoTrabajo.TERMINADO
        trabajo.version = F("version") + 1
        trabajo.save(update_fields=["etapa_actual", "estado", "version"])
        trabajo.refresh_from_db()

        registrar_auditoria(usuario, "APROBACION", "trabajo", trabajo.codigo, valor_anterior=antes,
                            valor_nuevo={"resultado": aprobacion.resultado, "estado": trabajo.estado,
                                         "etapa": trabajo.etapa_actual.nombre})
        return aprobacion

    def to_representation(self, instancia):
        return AprobacionSerializer(instancia, context=self.context).data


# ==============================================================================
# ALERTAS DE INSUMOS (UI-06 · CP-15)
# ==============================================================================
class AlertaInsumoSerializer(EstrictoMixin, serializers.ModelSerializer):
    insumo_nombre = serializers.CharField(source="insumo.nombre", read_only=True)
    trabajo = serializers.SlugRelatedField(
        slug_field="codigo", queryset=Trabajo.objects.all(), required=False, allow_null=True
    )
    reportado_por = UsuarioResumenSerializer(read_only=True)
    resuelta_por = UsuarioResumenSerializer(read_only=True)

    class Meta:
        model = AlertaInsumo
        fields = ["id_alerta", "insumo", "insumo_nombre", "trabajo", "estado",
                  "reportado_por", "creada_en", "resuelta_por", "resuelta_en"]
        read_only_fields = ["id_alerta", "estado", "creada_en", "resuelta_en"]
        validators = []  # el duplicado se informa con 409 y un mensaje claro

    def validate_insumo(self, insumo):
        if AlertaInsumo.objects.filter(insumo=insumo, estado=EstadoAlerta.ACTIVA).exists():
            raise Conflicto("Ya existe una alerta activa para este insumo")
        return insumo

    def create(self, datos):
        usuario = usuario_actual(self)
        alerta = AlertaInsumo.objects.create(reportado_por=usuario, **datos)
        registrar_auditoria(usuario, "ALERTA_CREADA", "alerta_insumo", alerta.pk,
                            valor_nuevo={"insumo": alerta.insumo.nombre,
                                         "trabajo": alerta.trabajo.codigo if alerta.trabajo else None})
        return alerta


class AlertaResolverSerializer(serializers.Serializer):
    """Sin campos de entrada: la encargada solo confirma. Uso: AlertaResolverSerializer(alerta, data={}, context=...)."""

    def validate(self, datos):
        if self.instance.estado != EstadoAlerta.ACTIVA:
            raise Conflicto("La alerta ya estaba resuelta.")
        return datos

    def update(self, alerta, datos):
        alerta.estado = EstadoAlerta.RESUELTA
        alerta.resuelta_por = usuario_actual(self)
        alerta.resuelta_en = timezone.now()
        alerta.save(update_fields=["estado", "resuelta_por", "resuelta_en"])
        registrar_auditoria(alerta.resuelta_por, "ALERTA_RESUELTA", "alerta_insumo", alerta.pk,
                            valor_anterior={"estado": "ACTIVA"}, valor_nuevo={"estado": "RESUELTA"})
        return alerta

    def to_representation(self, instancia):
        return AlertaInsumoSerializer(instancia, context=self.context).data


# ==============================================================================
# AUDITORÍA (UI-07 · CP-17) — solo lectura
# ==============================================================================
class EventoAuditoriaSerializer(serializers.ModelSerializer):
    usuario = serializers.CharField(source="usuario.usuario", read_only=True)
    nombre_usuario = serializers.CharField(source="usuario.nombre", read_only=True)

    class Meta:
        model = EventoAuditoria
        fields = ["id_evento", "fecha", "usuario", "nombre_usuario", "accion",
                  "entidad", "id_entidad", "valor_anterior", "valor_nuevo"]
        read_only_fields = fields
