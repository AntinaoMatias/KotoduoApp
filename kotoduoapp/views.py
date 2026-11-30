import hashlib
import json
import uuid
import os
import re
from pathlib import Path
from datetime import timedelta
from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .models import (
    Rol,
    Area,
    Usuario,
    TipoTrabajo,
    EtapaFlujo,
    Trabajo,
    EstadoTrabajo,
    RegistroEtapa,
    Archivo,
    TipoArchivo,
    AprobacionDiseno,
    ResultadoRevision,
    Insumo,
    TrabajoInsumo,
    AlertaInsumo,
    EstadoAlerta,
    NivelUrgencia,
    EventoAuditoria,
)

MAX_INTENTOS_FALLIDOS = 5
MINUTOS_BLOQUEO = 15
MAX_TAMANO_ARCHIVO = 26214400  # 25 MB (SEG-07)
EXTENSIONES_PERMITIDAS = {".pdf", ".png", ".jpg", ".jpeg", ".svg", ".ai"}

# Firma real ("magic bytes") de cada formato: evita un .exe renombrado a .pdf (SEG-07 / CP-12)
FIRMAS_ARCHIVO = {
    ".pdf": (b"%PDF-",),
    ".ai": (b"%PDF-", b"%!PS-Adobe"),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}
SVG_PELIGROSO = re.compile(rb"<script|javascript:|\son\w+\s*=|<foreignObject", re.IGNORECASE)

# Campos que acepta el formulario de UI-04. Cualquier otro (precio, teléfono...) se rechaza (RNF-04 / CP-09)
CAMPOS_ORDEN = {
    "csrfmiddlewaretoken", "id_tipo", "ref_venta", "fecha_compromiso", "descripcion",
    "medidas", "cantidad", "insumo_id[]", "insumo_cantidad[]",
}
ARCHIVOS_ORDEN = {"archivo_diseno"}


# ==============================================================================
# UTILIDADES DE AUDITORÍA Y SEGURIDAD (OWASP)
# ==============================================================================
def registrar_auditoria(usuario, accion, entidad, id_entidad, valor_anterior=None, valor_nuevo=None):
    EventoAuditoria.objects.create(
        usuario=usuario,
        accion=accion,
        entidad=entidad,
        id_entidad=str(id_entidad),
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
    )


def denegar_acceso(request, entidad, id_entidad="0", detalle="Acceso denegado por matriz de permisos"):
    """
    Registra intento no autorizado en evento_auditoria y retorna HTTP 403 (SEG-01 / CP-05).
    """
    registrar_auditoria(
        usuario=request.user,
        accion="ACCESO_DENEGADO",
        entidad=entidad,
        id_entidad=id_entidad,
        valor_nuevo={"detalle": detalle, "rol": request.user.rol.nombre},
    )
    return HttpResponseForbidden("Acceso Denegado (HTTP 403): No tienes permisos para esta acción.")


def contenido_archivo_valido(archivo, ext):
    """Revisa que el contenido real del archivo coincida con su extensión (SEG-07 / CP-12)."""
    archivo.seek(0)
    if ext == ".svg":
        contenido = archivo.read()
        archivo.seek(0)
        return b"<svg" in contenido[:4096].lower() and not SVG_PELIGROSO.search(contenido)
    cabecera = archivo.read(16)
    archivo.seek(0)
    return any(cabecera.startswith(firma) for firma in FIRMAS_ARCHIVO.get(ext, ()))


def leer_version(request):
    try:
        return int(request.POST.get("version", 0))
    except ValueError:
        return 0


def usuario_puede_operar_etapa(usuario, trabajo):
    """
    Verifica matriz RBAC + restricción por área (SEG-01).
    """
    rol = usuario.rol.nombre
    if rol in ("Administrador", "Encargada de producción"):
        return True
    if rol == "Operario" and usuario.area_id and usuario.area_id == trabajo.etapa_actual.area_id:
        return True
    return False


# ==============================================================================
# UI-01: INICIO Y CIERRE DE SESIÓN (INTACTO)
# ==============================================================================
@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect("lista_trabajos")

    context = {"username_previo": ""}

    if request.method == "POST":
        username = request.POST.get("username", "").strip().lower()
        password = request.POST.get("password", "")
        context["username_previo"] = username

        if not username or not password:
            context["error_msg"] = "Por favor, completa tu usuario y contraseña."
            return render(request, "index.html", context)

        usuario_obj = Usuario.objects.select_related("rol", "area").filter(usuario=username).first()
        ahora = timezone.now()

        if not usuario_obj or not usuario_obj.activo:
            context["error_msg"] = "Credenciales inválidas."
            return render(request, "index.html", context)

        if usuario_obj.bloqueado_hasta and usuario_obj.bloqueado_hasta > ahora:
            context["error_msg"] = (
                "Cuenta bloqueada temporalmente tras superar el límite de 5 intentos fallidos. "
                "Intente nuevamente en 15 minutos o comuníquese con un administrador."
            )
            context["cuenta_bloqueada"] = True
            return render(request, "index.html", context)

        if usuario_obj.bloqueado_hasta and usuario_obj.bloqueado_hasta <= ahora:
            usuario_obj.intentos_fallidos = 0
            usuario_obj.bloqueado_hasta = None
            usuario_obj.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])

        if usuario_obj.check_password(password):
            usuario_obj.intentos_fallidos = 0
            usuario_obj.bloqueado_hasta = None
            usuario_obj.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])

            login(request, usuario_obj, backend="django.contrib.auth.backends.ModelBackend")

            registrar_auditoria(
                usuario=usuario_obj,
                accion="LOGIN_OK",
                entidad="usuario",
                id_entidad=usuario_obj.id_usuario,
                valor_nuevo={"rol": usuario_obj.rol.nombre},
            )
            return redirect("lista_trabajos")

        usuario_obj.intentos_fallidos += 1
        datos_auditoria = {"intento": usuario_obj.intentos_fallidos}

        if usuario_obj.intentos_fallidos >= MAX_INTENTOS_FALLIDOS:
            usuario_obj.bloqueado_hasta = ahora + timedelta(minutes=MINUTOS_BLOQUEO)
            usuario_obj.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])
            datos_auditoria["bloqueado_hasta"] = usuario_obj.bloqueado_hasta.isoformat()

            registrar_auditoria(
                usuario=usuario_obj,
                accion="LOGIN_BLOQUEADO",
                entidad="usuario",
                id_entidad=usuario_obj.id_usuario,
                valor_nuevo=datos_auditoria,
            )

            context["error_msg"] = (
                "Cuenta bloqueada temporalmente tras superar el límite de 5 intentos fallidos. "
                "Intente nuevamente en 15 minutos o comuníquese con un administrador."
            )
            context["cuenta_bloqueada"] = True
            return render(request, "index.html", context)

        usuario_obj.save(update_fields=["intentos_fallidos"])
        registrar_auditoria(
            usuario=usuario_obj,
            accion="LOGIN_FALLIDO",
            entidad="usuario",
            id_entidad=usuario_obj.id_usuario,
            valor_nuevo=datos_auditoria,
        )

        context["error_msg"] = "Credenciales inválidas."
        return render(request, "index.html", context)

    return render(request, "index.html", context)


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        registrar_auditoria(
            usuario=request.user,
            accion="LOGOUT",
            entidad="usuario",
            id_entidad=request.user.id_usuario,
        )
    logout(request)
    return redirect("login")


# ==============================================================================
# UI-02: LISTA Y BÚSQUEDA DE TRABAJOS (RF-03, RF-10)
# ==============================================================================
@login_required
def lista_trabajos(request):
    q = request.GET.get("q", "").strip()
    estado = request.GET.get("estado", "").strip()
    area_id = request.GET.get("area", "").strip()
    responsable_id = request.GET.get("responsable", "").strip()
    tipo_id = request.GET.get("tipo", "").strip()

    trabajos = Trabajo.objects.select_related(
        "tipo", "etapa_actual", "etapa_actual__area", "creado_por"
    ).all()

    if q:
        trabajos = trabajos.filter(
            Q(codigo__icontains=q)
            | Q(descripcion__icontains=q)
            | Q(ref_venta__icontains=q)
        )
    if estado:
        trabajos = trabajos.filter(estado=estado)
    if area_id.isdigit():
        trabajos = trabajos.filter(etapa_actual__area_id=int(area_id))
    if tipo_id.isdigit():
        trabajos = trabajos.filter(tipo_id=int(tipo_id))
    if responsable_id.isdigit():
        trabajos = trabajos.filter(
            registros_etapa__responsable_id=int(responsable_id),
            registros_etapa__termino__isnull=True,
        ).distinct()

    context = {
        "active_nav": "UI-02",
        "trabajos": trabajos,
        "areas": Area.objects.all(),
        "tipos": TipoTrabajo.objects.filter(activo=True),
        "responsables": Usuario.objects.filter(activo=True),
        "filtros": {
            "q": q,
            "estado": estado,
            "area": area_id,
            "responsable": responsable_id,
            "tipo": tipo_id,
        },
    }
    return render(request, "trabajos.html", context)


# ==============================================================================
# UI-03: FICHA DE TRABAJO Y AVANCE DE ETAPA (RF-04, RF-05, RF-06, SEG-13)
# ==============================================================================
@login_required
def ficha_trabajo(request, codigo):
    trabajo = get_object_or_404(
        Trabajo.objects.select_related("tipo", "etapa_actual", "etapa_actual__area", "creado_por"),
        codigo=codigo,
    )
    etapas = EtapaFlujo.objects.select_related("area").filter(tipo=trabajo.tipo).order_by("orden")
    historial_etapas = (
        RegistroEtapa.objects.select_related("etapa", "responsable")
        .filter(trabajo=trabajo)
        .order_by("inicio")
    )
    registro_actual = historial_etapas.filter(etapa=trabajo.etapa_actual, termino__isnull=True).last()
    insumos_trabajo = TrabajoInsumo.objects.select_related("insumo").filter(trabajo=trabajo)
    archivos = Archivo.objects.filter(trabajo=trabajo).order_by("-subido_en")
    operarios = Usuario.objects.select_related("area", "rol").filter(activo=True)
    ultima_revision = (
        AprobacionDiseno.objects.select_related("aprobado_por", "archivo")
        .filter(trabajo=trabajo)
        .order_by("-pk")
        .first()
    )

    context = {
        "active_nav": "UI-02",
        "trabajo": trabajo,
        "etapas": etapas,
        "historial_etapas": historial_etapas,
        "registro_actual": registro_actual,
        "insumos_trabajo": insumos_trabajo,
        "archivos": archivos,
        "operarios": operarios,
        "ultima_revision": ultima_revision,
        "puede_operar": usuario_puede_operar_etapa(request.user, trabajo),
    }
    return render(request, "ficha_trabajo.html", context)


@login_required
@require_POST
def completar_etapa(request, codigo):
    trabajo = get_object_or_404(
        Trabajo.objects.select_related("tipo", "etapa_actual", "etapa_actual__area"),
        codigo=codigo,
    )

    # 1. Verificar permiso por rol y área (SEG-01 / CP-05)
    if not usuario_puede_operar_etapa(request.user, trabajo):
        return denegar_acceso(request, "trabajo", trabajo.id_trabajo, "Intento de completar etapa sin permiso de área/rol")

    # 1b. Una orden detenida debe reanudarse primero; una cerrada ya no avanza (RF-05)
    if trabajo.estado == EstadoTrabajo.DETENIDO:
        messages.error(request, "La orden está detenida. Reanúdala antes de completar la etapa.")
        return redirect("ficha_trabajo", codigo=codigo)
    if trabajo.estado in (EstadoTrabajo.TERMINADO, EstadoTrabajo.CANCELADO):
        messages.error(request, "La orden ya está cerrada y no tiene etapas pendientes.")
        return redirect("ficha_trabajo", codigo=codigo)

    # 2. Verificar bloqueo por diseño pendiente de aprobación (RF-12 / CP-06)
    if trabajo.estado == EstadoTrabajo.DISENO_PENDIENTE or trabajo.etapa_actual.requiere_aprobacion:
        tiene_aprobacion = AprobacionDiseno.objects.filter(
            trabajo=trabajo, resultado=ResultadoRevision.APROBADO
        ).exists()
        if not tiene_aprobacion:
            messages.error(request, "Operación bloqueada: Diseño pendiente de aprobación en UI-05.")
            return redirect("ficha_trabajo", codigo=codigo)

    # 3. Verificar control de concurrencia optimista (SEG-13 / CP-18)
    try:
        version_enviada = int(request.POST.get("version", 0))
    except ValueError:
        version_enviada = 0

    if version_enviada != trabajo.version:
        messages.error(request, "Conflicto de versión (HTTP 409): El trabajo ya fue actualizado por otro usuario.")
        return redirect("ficha_trabajo", codigo=codigo)

    ahora = timezone.now()
    siguiente_etapa = (
        EtapaFlujo.objects.filter(tipo=trabajo.tipo, orden__gt=trabajo.etapa_actual.orden)
        .order_by("orden")
        .first()
    )

    with transaction.atomic():
        # Cerrar registro de etapa actual
        reg_actual = RegistroEtapa.objects.filter(
            trabajo=trabajo, etapa=trabajo.etapa_actual, termino__isnull=True
        ).last()
        if reg_actual:
            reg_actual.termino = ahora
            reg_actual.responsable = reg_actual.responsable or request.user
            reg_actual.save(update_fields=["termino", "responsable"])

        estado_anterior = {"etapa": trabajo.etapa_actual.nombre, "estado": trabajo.estado}

        if siguiente_etapa:
            trabajo.etapa_actual = siguiente_etapa
            trabajo.estado = EstadoTrabajo.EN_PROCESO
            RegistroEtapa.objects.create(
                trabajo=trabajo,
                etapa=siguiente_etapa,
                inicio=ahora,
            )
            msg = f"Etapa completada y registrada en bitácora. Siguiente: {siguiente_etapa.nombre}."
        else:
            trabajo.estado = EstadoTrabajo.TERMINADO
            msg = "Última etapa completada. Orden marcada como TERMINADA."

        trabajo.version += 1
        trabajo.save(update_fields=["etapa_actual", "estado", "version"])

        registrar_auditoria(
            usuario=request.user,
            accion="CAMBIO_ESTADO",
            entidad="trabajo",
            id_entidad=trabajo.id_trabajo,
            valor_anterior=estado_anterior,
            valor_nuevo={"etapa": trabajo.etapa_actual.nombre, "estado": trabajo.estado},
        )

    messages.success(request, msg)
    return redirect("ficha_trabajo", codigo=codigo)


@login_required
@require_POST
def detener_trabajo(request, codigo):
    trabajo = get_object_or_404(Trabajo.objects.select_related("etapa_actual"), codigo=codigo)

    if not usuario_puede_operar_etapa(request.user, trabajo):
        return denegar_acceso(request, "trabajo", trabajo.id_trabajo, "Intento de detener trabajo sin permiso")

    if trabajo.estado in (EstadoTrabajo.DETENIDO, EstadoTrabajo.TERMINADO, EstadoTrabajo.CANCELADO):
        messages.error(request, "Solo se puede detener una orden que está en curso.")
        return redirect("ficha_trabajo", codigo=codigo)

    motivo = request.POST.get("motivo_detencion", "").strip()
    if not motivo:
        messages.error(request, "El motivo de detención es obligatorio.")
        return redirect("ficha_trabajo", codigo=codigo)

    try:
        version_enviada = int(request.POST.get("version", 0))
    except ValueError:
        version_enviada = 0

    if version_enviada != trabajo.version:
        messages.error(request, "Conflicto de versión (HTTP 409): El trabajo ya fue actualizado por otro usuario.")
        return redirect("ficha_trabajo", codigo=codigo)

    with transaction.atomic():
        reg_actual = RegistroEtapa.objects.filter(
            trabajo=trabajo, etapa=trabajo.etapa_actual, termino__isnull=True
        ).last()
        if reg_actual:
            reg_actual.motivo_detencion = motivo[:100]
            reg_actual.save(update_fields=["motivo_detencion"])

        estado_anterior = {"estado": trabajo.estado}
        trabajo.estado = EstadoTrabajo.DETENIDO
        trabajo.version += 1
        trabajo.save(update_fields=["estado", "version"])

        registrar_auditoria(
            usuario=request.user,
            accion="DETENCION_TRABAJO",
            entidad="trabajo",
            id_entidad=trabajo.id_trabajo,
            valor_anterior=estado_anterior,
            valor_nuevo={"estado": "DETENIDO", "motivo": motivo[:100]},
        )

    messages.warning(request, f"Orden {trabajo.codigo} detenida: {motivo}")
    return redirect("ficha_trabajo", codigo=codigo)


@login_required
@require_POST
def reanudar_trabajo(request, codigo):
    """Vuelve a poner en curso una orden DETENIDA (RF-05 / CP-14)."""
    trabajo = get_object_or_404(Trabajo.objects.select_related("etapa_actual"), codigo=codigo)

    if not usuario_puede_operar_etapa(request.user, trabajo):
        return denegar_acceso(request, "trabajo", trabajo.id_trabajo, "Intento de reanudar trabajo sin permiso")

    if trabajo.estado != EstadoTrabajo.DETENIDO:
        messages.error(request, "Solo se puede reanudar una orden detenida.")
        return redirect("ficha_trabajo", codigo=codigo)

    if leer_version(request) != trabajo.version:
        messages.error(request, "Conflicto de versión (HTTP 409): El trabajo ya fue actualizado por otro usuario.")
        return redirect("ficha_trabajo", codigo=codigo)

    diseno_pendiente = trabajo.etapa_actual.requiere_aprobacion and not AprobacionDiseno.objects.filter(
        trabajo=trabajo, resultado=ResultadoRevision.APROBADO
    ).exists()

    with transaction.atomic():
        trabajo.estado = EstadoTrabajo.DISENO_PENDIENTE if diseno_pendiente else EstadoTrabajo.EN_PROCESO
        trabajo.version += 1
        trabajo.save(update_fields=["estado", "version"])
        registrar_auditoria(
            usuario=request.user,
            accion="REANUDACION_TRABAJO",
            entidad="trabajo",
            id_entidad=trabajo.id_trabajo,
            valor_anterior={"estado": "DETENIDO"},
            valor_nuevo={"estado": trabajo.estado},
        )

    messages.success(request, f"Orden {trabajo.codigo} reanudada.")
    return redirect("ficha_trabajo", codigo=codigo)


@login_required
@require_POST
def reasignar_responsable(request, codigo):
    if request.user.rol.nombre not in ("Encargada de producción", "Administrador"):
        return denegar_acceso(request, "trabajo", codigo, "Reasignación restringida a Coordinación/Admin")

    trabajo = get_object_or_404(Trabajo, codigo=codigo)
    responsable_id = request.POST.get("id_responsable")
    nuevo_responsable = get_object_or_404(Usuario, id_usuario=responsable_id, activo=True)

    reg_actual = RegistroEtapa.objects.filter(
        trabajo=trabajo, etapa=trabajo.etapa_actual, termino__isnull=True
    ).last()
    if not reg_actual:
        reg_actual = RegistroEtapa.objects.create(
            trabajo=trabajo,
            etapa=trabajo.etapa_actual,
            inicio=timezone.now(),
        )

    anterior = reg_actual.responsable.usuario if reg_actual.responsable else None
    reg_actual.responsable = nuevo_responsable
    reg_actual.save(update_fields=["responsable"])

    registrar_auditoria(
        usuario=request.user,
        accion="REASIGNACION",
        entidad="trabajo",
        id_entidad=trabajo.id_trabajo,
        valor_anterior={"responsable": anterior},
        valor_nuevo={"responsable": nuevo_responsable.usuario},
    )

    messages.success(request, f"Responsable actualizado a {nuevo_responsable.nombre}.")
    return redirect("ficha_trabajo", codigo=codigo)


# ==============================================================================
# DESCARGA PRIVADA CON URL FIRMADA TEMPORAL DE 5 MINUTOS (SEG-08 / CP-13)
# ==============================================================================
@login_required
def descargar_archivo_firmado(request, id_archivo):
    archivo = get_object_or_404(Archivo, id_archivo=id_archivo)
    base_dir = Path(settings.PRIVATE_MEDIA_ROOT)
    clave = (getattr(archivo.clave_objeto, "name", "") or str(archivo.clave_objeto or "")).lstrip("/")

    candidatos = []
    if clave:
        candidatos.append(base_dir / clave)
        candidatos.append(base_dir / "trabajos" / archivo.trabajo.codigo / Path(clave).name)

    carpeta_codigo = base_dir / "trabajos" / archivo.trabajo.codigo
    if carpeta_codigo.is_dir():
        candidatos.extend(
            sorted(
                [f for f in carpeta_codigo.iterdir() if f.is_file()],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        )

    ruta_encontrada = next((p for p in candidatos if p.is_file()), None)
    if not ruta_encontrada:
        messages.error(request, "El archivo físico aún no ha sido cargado en el almacenamiento privado.")
        return redirect("ficha_trabajo", codigo=archivo.trabajo.codigo)

    registrar_auditoria(
        usuario=request.user,
        accion="ARCHIVO_DESCARGADO",
        entidad="archivo",
        id_entidad=archivo.id_archivo,
        valor_nuevo={"trabajo": archivo.trabajo.codigo, "archivo": archivo.nombre_original},
    )

    return FileResponse(
        open(ruta_encontrada, "rb"),
        as_attachment=False,
        filename=archivo.nombre_original,
    )


@login_required
def servir_archivo_token(request, token):
    try:
        data = signing.loads(token, salt="kotoduo-archivo", max_age=300)  # 5 minutos exactos
    except signing.SignatureExpired:
        return HttpResponseForbidden("Enlace firmado expirado (máximo 5 minutos).")
    except signing.BadSignature:
        return HttpResponseForbidden("Enlace firmado inválido.")

    if data.get("user_id") != request.user.id_usuario:
        return HttpResponseForbidden("El enlace pertenece a otra sesión.")

    clave = (getattr(archivo.clave_objeto, "name", "") or str(archivo.clave_objeto or "")).lstrip("/")
    ruta_fisica = Path(settings.PRIVATE_MEDIA_ROOT) / clave
    if not clave or not ruta_fisica.is_file():
        messages.error(request, "El archivo físico aún no ha sido cargado en el almacenamiento privado.")
        return redirect("ficha_trabajo", codigo=archivo.trabajo.codigo)

    return FileResponse(
        open(ruta_fisica, "rb"),
        as_attachment=False,
        filename=archivo.nombre_original,
    )


# ==============================================================================
# UI-04: CREACIÓN DE ORDEN DE TRABAJO (RF-01, RNF-04, SEG-07)
# ==============================================================================
@login_required
@require_http_methods(["GET", "POST"])
def nueva_orden(request):
    if request.user.rol.nombre not in ("Vendedor", "Encargada de producción", "Administrador"):
        return denegar_acceso(request, "trabajo", "nueva", "Perfil sin permiso para crear órdenes")

    if request.method == "POST":
        # Campos de dinero o contacto (u otros desconocidos) no se aceptan (RNF-04 / SEG-09 / CP-09)
        no_permitidos = (set(request.POST.keys()) - CAMPOS_ORDEN) | (set(request.FILES.keys()) - ARCHIVOS_ORDEN)
        if no_permitidos:
            registrar_auditoria(
                usuario=request.user,
                accion="CAMPOS_RECHAZADOS",
                entidad="trabajo",
                id_entidad="nueva",
                valor_nuevo={"campos": sorted(no_permitidos)},
            )
            return HttpResponseBadRequest(
                "Solicitud rechazada (HTTP 400): campos no permitidos: " + ", ".join(sorted(no_permitidos))
            )

        id_tipo = request.POST.get("id_tipo")
        ref_venta = request.POST.get("ref_venta", "").strip() or None
        fecha_compromiso = request.POST.get("fecha_compromiso")
        descripcion = request.POST.get("descripcion", "").strip()
        medidas = request.POST.get("medidas", "").strip() or None
        archivo_subido = request.FILES.get("archivo_diseno")

        try:
            cantidad = int(request.POST.get("cantidad", 0))
        except ValueError:
            cantidad = 0

        if not id_tipo or not fecha_compromiso or not descripcion or cantidad <= 0 or not archivo_subido:
            messages.error(request, "Complete los campos obligatorios y adjunte el archivo de diseño.")
            return redirect("nueva_orden")

        # La fecha de compromiso debe ser válida y no anterior a hoy (RF-01 / CP-08)
        try:
            fecha_compromiso = parse_date(fecha_compromiso)
        except ValueError:
            fecha_compromiso = None
        if fecha_compromiso is None or fecha_compromiso < timezone.localdate():
            messages.error(request, "La fecha de compromiso no es válida o es anterior a hoy.")
            return redirect("nueva_orden")

        # Validar extensión y tamaño máximo 25 MB (SEG-07 / CP-12)
        ext = os.path.splitext(archivo_subido.name)[1].lower()
        if ext not in EXTENSIONES_PERMITIDAS or archivo_subido.size > MAX_TAMANO_ARCHIVO:
            messages.error(request, "Formato o tamaño de archivo no permitido (solo PDF, PNG, JPG, SVG, AI hasta 25 MB).")
            return redirect("nueva_orden")

        # Validar que el contenido real corresponda a la extensión (SEG-07 / CP-12)
        if archivo_subido.size == 0 or not contenido_archivo_valido(archivo_subido, ext):
            messages.error(request, "El contenido del archivo no corresponde a su formato o contiene código no permitido.")
            return redirect("nueva_orden")

        tipo = get_object_or_404(TipoTrabajo, id_tipo=id_tipo, activo=True)
        primera_etapa = EtapaFlujo.objects.filter(tipo=tipo).order_by("orden").first()
        if not primera_etapa:
            messages.error(request, "El tipo de trabajo seleccionado no tiene etapas configuradas.")
            return redirect("nueva_orden")

        # Calcular SHA-256 antes de guardar
        sha256 = hashlib.sha256()
        for chunk in archivo_subido.chunks():
            sha256.update(chunk)
        hash_hex = sha256.hexdigest()

        # Generar correlativo OT-AAAA-NNNN
        anio = timezone.now().year
        # Se toma el número MÁS ALTO del año (no la última fila creada) para no repetir códigos (RF-01)
        ultimo = Trabajo.objects.filter(codigo__startswith=f"OT-{anio}-").order_by("-codigo").first()
        siguiente_num = (int(ultimo.codigo.split("-")[-1]) + 1) if ultimo else 109
        codigo_ot = f"OT-{anio}-{siguiente_num:04d}"

        estado_inicial = (
            EstadoTrabajo.DISENO_PENDIENTE
            if primera_etapa.requiere_aprobacion
            else EstadoTrabajo.EN_PROCESO
        )

        with transaction.atomic():
            trabajo = Trabajo.objects.create(
                codigo=codigo_ot,
                tipo=tipo,
                descripcion=descripcion[:200],
                cantidad=cantidad,
                medidas=medidas,
                ref_venta=ref_venta,
                fecha_compromiso=fecha_compromiso,
                estado=estado_inicial,
                etapa_actual=primera_etapa,
                creado_por=request.user,
            )

            RegistroEtapa.objects.create(
                trabajo=trabajo,
                etapa=primera_etapa,
                responsable=request.user,
                inicio=timezone.now(),
            )

            # Guardar archivo físico en PRIVATE_MEDIA_ROOT
            rel_dir = os.path.join("trabajos", str(trabajo.id_trabajo))
            abs_dir = os.path.join(settings.PRIVATE_MEDIA_ROOT, rel_dir)
            os.makedirs(abs_dir, exist_ok=True)

            nombre_guardado = f"{uuid.uuid4().hex}{ext}"
            rel_path = os.path.join(rel_dir, nombre_guardado)
            abs_path = os.path.join(settings.PRIVATE_MEDIA_ROOT, rel_path)

            archivo_subido.seek(0)
            with open(abs_path, "wb+") as destino:
                for chunk in archivo_subido.chunks():
                    destino.write(chunk)

            # Guardar metadatos + ruta privada en BD
            Archivo.objects.create(
                trabajo=trabajo,
                tipo=TipoArchivo.DISENO,
                nombre_original=archivo_subido.name[:150],
                clave_objeto=rel_path,
                mime=archivo_subido.content_type or "application/octet-stream",
                tamano_bytes=archivo_subido.size,
                hash_sha256=hash_hex,
                subido_por=request.user,
            )

            # Guardar insumos requeridos (N:M)
            insumo_ids = request.POST.getlist("insumo_id[]")
            cantidades = request.POST.getlist("insumo_cantidad[]")
            for ins_id, cant in zip(insumo_ids, cantidades):
                if ins_id and cant:
                    try:
                        cant_val = float(cant)
                        if cant_val > 0:
                            TrabajoInsumo.objects.update_or_create(
                                trabajo=trabajo,
                                insumo_id=int(ins_id),
                                defaults={"cantidad": cant_val},
                            )
                    except ValueError:
                        continue

            registrar_auditoria(
                usuario=request.user,
                accion="CREACION_TRABAJO",
                entidad="trabajo",
                id_entidad=trabajo.id_trabajo,
                valor_nuevo={"codigo": trabajo.codigo, "estado": trabajo.estado},
            )

        messages.success(request, f"Orden {trabajo.codigo} creada en estado {trabajo.get_estado_display()}.")
        return redirect("lista_trabajos")

    context = {
        "active_nav": "UI-04",
        "tipos": TipoTrabajo.objects.filter(activo=True),
        "insumos": Insumo.objects.all().order_by("nombre"),
    }
    return render(request, "nueva_orden.html", context)


# ==============================================================================
# UI-05: APROBACIÓN FORMAL DE DISEÑO (RF-12 / CP-07)
# ==============================================================================

ROLES_APROBAR_DISENO = ("Encargada de producción", "Administrador", "Vendedor")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


@login_required
@require_http_methods(["GET", "POST"])
def aprobacion_diseno(request, codigo):
    if request.user.rol.nombre not in ROLES_APROBAR_DISENO:
        return denegar_acceso(
            request,
            "aprobacion_diseno",
            codigo,
            "El rol Operario no tiene permiso para adjuntar o validar diseños",
        )

    trabajo = get_object_or_404(
        Trabajo.objects.select_related("tipo", "etapa_actual"),
        codigo=codigo,
    )

    if request.method == "POST":
        accion_form = request.POST.get("accion_form", "validar_diseno")

        # ------------------------------------------------------------------
        # 1) SUBIR / REEMPLAZAR ARCHIVO DE DISEÑO (SIN DUPLICAR)
        # ------------------------------------------------------------------
        if accion_form == "subir_diseno":
            uploaded = request.FILES.get("archivo_arte")
            if not uploaded:
                messages.error(request, "Debes seleccionar un archivo válido.")
                return redirect("aprobacion_diseno", codigo=trabajo.codigo)

            if uploaded.size > MAX_UPLOAD_BYTES:
                messages.error(request, "El archivo supera el límite máximo permitido de 25 MB.")
                return redirect("aprobacion_diseno", codigo=trabajo.codigo)

            ext = os.path.splitext(uploaded.name)[1].lower()
            if ext not in EXTENSIONES_PERMITIDAS or uploaded.size == 0 or not contenido_archivo_valido(uploaded, ext):
                messages.error(request, "Formato o contenido no permitido (solo PDF, PNG, JPG, SVG, AI hasta 25 MB).")
                return redirect("aprobacion_diseno", codigo=trabajo.codigo)

            hasher = hashlib.sha256()
            for chunk in uploaded.chunks():
                hasher.update(chunk)
            sha256_hex = hasher.hexdigest()

            rel_dir = os.path.join("trabajos", str(trabajo.id_trabajo))
            abs_dir = os.path.join(settings.PRIVATE_MEDIA_ROOT, rel_dir)
            os.makedirs(abs_dir, exist_ok=True)

            stored_name = f"{uuid.uuid4().hex}{ext}"
            rel_path = os.path.join(rel_dir, stored_name)
            abs_path = os.path.join(settings.PRIVATE_MEDIA_ROOT, rel_path)

            uploaded.seek(0)
            with open(abs_path, "wb+") as destino:
                for chunk in uploaded.chunks():
                    destino.write(chunk)

            tipo_diseno = getattr(TipoArchivo, "DISENO", TipoArchivo.values[0])

            with transaction.atomic():
                # Eliminar archivos físicos y registros previos de diseño de esta orden
                archivos_previos = Archivo.objects.filter(trabajo=trabajo, tipo=tipo_diseno)
                for prev in archivos_previos:
                    clave_prev = (getattr(prev.clave_objeto, "name", "") or str(prev.clave_objeto or "")).lstrip("/")
                    if clave_prev:
                        ruta_prev = Path(settings.PRIVATE_MEDIA_ROOT) / clave_prev
                        if ruta_prev.is_file():
                            ruta_prev.unlink(missing_ok=True)
                    AprobacionDiseno.objects.filter(archivo=prev).delete()
                archivos_previos.delete()

                nuevo_archivo = Archivo.objects.create(
                    trabajo=trabajo,
                    tipo=tipo_diseno,
                    nombre_original=uploaded.name[:150],
                    clave_objeto=rel_path,
                    mime=uploaded.content_type or "application/octet-stream",
                    tamano_bytes=uploaded.size,
                    hash_sha256=sha256_hex,
                    subido_por=request.user,
                )

                registrar_auditoria(
                    usuario=request.user,
                    accion="ARCHIVO_DISENO_REEMPLAZADO",
                    entidad="archivo",
                    id_entidad=nuevo_archivo.id_archivo,
                    valor_nuevo={"trabajo": trabajo.codigo, "archivo": nuevo_archivo.nombre_original},
                )

            messages.success(request, f"Diseño actualizado con '{nuevo_archivo.nombre_original}'.")
            return redirect("aprobacion_diseno", codigo=trabajo.codigo)

        # ------------------------------------------------------------------
        # 2) APROBAR O RECHAZAR DISEÑO
        # ------------------------------------------------------------------
        id_archivo = request.POST.get("id_archivo")
        resultado = request.POST.get("resultado", "").strip().upper()
        observacion = request.POST.get("observacion", "").strip()

        archivo = get_object_or_404(Archivo, id_archivo=id_archivo, trabajo=trabajo)

        if resultado not in (ResultadoRevision.APROBADO, ResultadoRevision.RECHAZADO):
            messages.error(request, "Acción de validación no válida.")
            return redirect("aprobacion_diseno", codigo=trabajo.codigo)

        if resultado == ResultadoRevision.RECHAZADO and not observacion:
            messages.error(request, "Debes ingresar una observación obligatoria al rechazar el diseño.")
            return redirect("aprobacion_diseno", codigo=trabajo.codigo)

        AprobacionDiseno.objects.update_or_create(
            archivo=archivo,
            defaults={
                "trabajo": trabajo,
                "resultado": resultado,
                "observacion": observacion or None,
                "aprobado_por": request.user,
            },
        )
        estado_anterior = trabajo.estado
        if resultado == ResultadoRevision.APROBADO:
            primera_etapa = (
                EtapaFlujo.objects.filter(tipo=trabajo.tipo)
                .order_by("orden")
                .first()
            )
            trabajo.estado = EstadoTrabajo.EN_PROCESO
            if primera_etapa and not trabajo.etapa_actual:
                trabajo.etapa_actual = primera_etapa
            trabajo.version += 1
            trabajo.save(update_fields=["estado", "etapa_actual", "version"])

            if trabajo.etapa_actual and not RegistroEtapa.objects.filter(
                trabajo=trabajo, etapa=trabajo.etapa_actual, termino__isnull=True
            ).exists():
                RegistroEtapa.objects.create(
                    trabajo=trabajo,
                    etapa=trabajo.etapa_actual,
                    responsable=None,
                )

            registrar_auditoria(
                usuario=request.user,
                accion="DISENO_APROBADO",
                entidad="trabajo",
                id_entidad=trabajo.id_trabajo,
                valor_anterior={"estado": estado_anterior},
                valor_nuevo={"estado": trabajo.estado, "archivo": archivo.nombre_original},
            )
            messages.success(request, f"Diseño aprobado en nombre del cliente. Orden {trabajo.codigo} liberada a taller.")
            return redirect("ficha_trabajo", codigo=trabajo.codigo)

        # Caso RECHAZADO
        trabajo.estado = EstadoTrabajo.DISENO_PENDIENTE
        trabajo.version += 1
        trabajo.save(update_fields=["estado", "version"])

        registrar_auditoria(
            usuario=request.user,
            accion="DISENO_RECHAZADO",
            entidad="trabajo",
            id_entidad=trabajo.id_trabajo,
            valor_anterior={"estado": estado_anterior},
            valor_nuevo={"estado": trabajo.estado, "observacion": observacion},
        )
        messages.warning(request, f"Diseño rechazado. Se solicitó corrección: {observacion}")
        return redirect("ficha_trabajo", codigo=trabajo.codigo)

    archivo_diseno = (
        Archivo.objects.filter(trabajo=trabajo)
        .order_by("-subido_en")
        .first()
    )
    ultima_revision = (
        AprobacionDiseno.objects.select_related("aprobado_por", "archivo")
        .filter(trabajo=trabajo)
        .order_by("-pk")
        .first()
    )

    context = {
        "active_nav": "UI-03",
        "trabajo": trabajo,
        "archivo_diseno": archivo_diseno,
        "ultima_revision": ultima_revision,
    }
    return render(request, "aprobacion_diseno.html", context)


# ==============================================================================
# UI-06: REPORTE RÁPIDO DE INSUMOS CRÍTICOS (RF-14 / CP-15)
# ==============================================================================
ROLES_CREAR_ALERTA = ("Operario", "Vendedor", "Encargada de producción", "Administrador")
ROLES_RESOLVER_ALERTA = ("Encargada de producción", "Administrador")


@login_required
@require_http_methods(["GET", "POST"])
def insumos_view(request):
    if request.user.rol.nombre not in ROLES_CREAR_ALERTA:
        return denegar_acceso(request, "alerta_insumo", "0", "Perfil sin permiso en UI-06")

    if request.method == "POST":
        id_insumo = request.POST.get("id_insumo")
        id_trabajo = request.POST.get("id_trabajo") or None
        urgencia_raw = request.POST.get("urgencia", "Agotado").strip()

        urgencia_val = (
            NivelUrgencia.STOCK_BAJO
            if urgencia_raw == "Stock bajo"
            else NivelUrgencia.AGOTADO
        )

        if not id_insumo:
            messages.error(request, "Debes seleccionar un insumo válido.")
            return redirect("insumos")

        alerta_activa = AlertaInsumo.objects.filter(
            insumo_id=id_insumo, estado=EstadoAlerta.ACTIVA
        ).first()

        if alerta_activa:
            # Permitir escalar de "Stock bajo" a "Agotado"
            if (
                alerta_activa.urgencia == NivelUrgencia.STOCK_BAJO
                and urgencia_val == NivelUrgencia.AGOTADO
            ):
                alerta_activa.urgencia = NivelUrgencia.AGOTADO
                alerta_activa.reportado_por = request.user
                if id_trabajo:
                    alerta_activa.trabajo_id = int(id_trabajo)
                alerta_activa.save(update_fields=["urgencia", "reportado_por", "trabajo"])

                registrar_auditoria(
                    usuario=request.user,
                    accion="ALERTA_INSUMO_ESCALADA",
                    entidad="alerta_insumo",
                    id_entidad=alerta_activa.id_alerta,
                    valor_anterior={"urgencia": "STOCK_BAJO"},
                    valor_nuevo={"urgencia": "AGOTADO", "reportado_por": request.user.usuario},
                )
                messages.warning(request, f"Alerta de '{alerta_activa.insumo.nombre}' actualizada a AGOTADO.")
                return redirect("insumos")

            messages.warning(
                request,
                f"Ya existe una alerta activa ({alerta_activa.get_urgencia_display()}) para este insumo.",
            )
            return redirect("insumos")

        alerta = AlertaInsumo.objects.create(
            insumo_id=int(id_insumo),
            trabajo_id=int(id_trabajo) if id_trabajo else None,
            urgencia=urgencia_val,
            reportado_por=request.user,
            estado=EstadoAlerta.ACTIVA,
        )

        registrar_auditoria(
            usuario=request.user,
            accion="ALERTA_INSUMO_CREADA",
            entidad="alerta_insumo",
            id_entidad=alerta.id_alerta,
            valor_nuevo={
                "insumo_id": alerta.insumo_id,
                "urgencia": alerta.urgencia,
                "estado": "ACTIVA",
            },
        )

        messages.success(request, f"Alerta ({alerta.get_urgencia_display()}) enviada a Administración.")
        return redirect("insumos")

    context = {
        "active_nav": "UI-06",
        "insumos": Insumo.objects.all().order_by("nombre"),
        "trabajos_activos": Trabajo.objects.exclude(estado__in=["TERMINADO", "CANCELADO"]),
        "alertas": AlertaInsumo.objects.select_related("insumo", "trabajo", "reportado_por", "resuelta_por").all(),
    }
    return render(request, "insumos.html", context)


@login_required
@require_POST
def resolver_alerta_insumo(request, id_alerta):
    if request.user.rol.nombre not in ROLES_RESOLVER_ALERTA:
        return denegar_acceso(
            request,
            "alerta_insumo",
            id_alerta,
            "Solo Encargada de producción o Administrador pueden marcar insumos como repuestos",
        )

    alerta = get_object_or_404(AlertaInsumo, id_alerta=id_alerta)
    if alerta.estado == EstadoAlerta.RESUELTA:
        messages.info(request, "Esta alerta ya estaba marcada como resuelta.")
        return redirect("insumos")

    alerta.estado = EstadoAlerta.RESUELTA
    alerta.resuelta_por = request.user
    alerta.resuelta_en = timezone.now()
    alerta.save(update_fields=["estado", "resuelta_por", "resuelta_en"])

    registrar_auditoria(
        usuario=request.user,
        accion="ALERTA_INSUMO_RESUELTA",
        entidad="alerta_insumo",
        id_entidad=alerta.id_alerta,
        valor_anterior={"estado": "ACTIVA"},
        valor_nuevo={"estado": "RESUELTA", "resuelta_por": request.user.usuario},
    )

    messages.success(request, f"Insumo '{alerta.insumo.nombre}' marcado como repuesto por {request.user.nombre}.")
    return redirect("insumos")

# ==============================================================================
# UI-07: TABLERO GLOBAL Y ADMINISTRACIÓN (RF-02, RF-08, RF-09, RF-11)
# ==============================================================================
@login_required
def tablero_admin(request):
    if request.user.rol.nombre not in ("Encargada de producción", "Administrador"):
        return denegar_acceso(request, "tablero_admin", "0", "Acceso restringido a Coordinación/Administrador")

    hoy = timezone.localdate()
    trabajos = Trabajo.objects.select_related("tipo", "etapa_actual", "etapa_actual__area").all()

    kpis = {
        "en_curso": trabajos.filter(estado=EstadoTrabajo.EN_PROCESO).count(),
        "detenidas": trabajos.filter(estado=EstadoTrabajo.DETENIDO).count(),
        "atrasadas": trabajos.exclude(estado__in=[EstadoTrabajo.TERMINADO, EstadoTrabajo.CANCELADO])
        .filter(fecha_compromiso__lt=hoy)
        .count(),
        "terminadas": trabajos.filter(estado=EstadoTrabajo.TERMINADO).count(),
    }

    kanban = {
        "diseno_pendiente": trabajos.filter(estado=EstadoTrabajo.DISENO_PENDIENTE),
        "en_proceso": trabajos.filter(estado=EstadoTrabajo.EN_PROCESO),
        "detenido": trabajos.filter(estado=EstadoTrabajo.DETENIDO),
        "terminado": trabajos.filter(estado=EstadoTrabajo.TERMINADO),
    }

    context = {
        "active_nav": "UI-07",
        "ahora": timezone.now(),
        "kpis": kpis,
        "kanban": kanban,
        "roles": Rol.objects.all(),
        "areas": Area.objects.all(),
        "usuarios": Usuario.objects.select_related("rol", "area").all().order_by("id_usuario"),
        "tipos_trabajo": TipoTrabajo.objects.prefetch_related("etapas", "etapas__area").all(),
        "eventos_auditoria": EventoAuditoria.objects.select_related("usuario").all()[:100],
    }
    return render(request, "tablero_admin.html", context)


@login_required
@require_POST
def crear_usuario_admin(request):
    if request.user.rol.nombre != "Administrador":
        return denegar_acceso(request, "usuario", "0", "Solo el rol Administrador puede crear usuarios")

    nombre = request.POST.get("nombre", "").strip()
    usuario = request.POST.get("usuario", "").strip().lower()
    password = request.POST.get("password", "")
    id_rol = request.POST.get("id_rol")
    id_area = request.POST.get("id_area") or None

    rol = get_object_or_404(Rol, id_rol=id_rol)
    area = get_object_or_404(Area, id_area=id_area) if id_area else None

    try:
        validate_password(password)  # Exige mínimo 12 caracteres y rechaza claves débiles (SEG-03 / CP-16)
        nuevo_user = Usuario.objects.create_user(
            usuario=usuario,
            nombre=nombre,
            rol=rol,
            password=password,
            area=area,
            is_staff=False,
            is_superuser=False,
        )
        registrar_auditoria(
            usuario=request.user,
            accion="USUARIO_CREADO",
            entidad="usuario",
            id_entidad=nuevo_user.id_usuario,
            valor_nuevo={"usuario": nuevo_user.usuario, "rol": rol.nombre},
        )
        messages.success(request, f"Usuario {nuevo_user.usuario} guardado correctamente.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    except Exception as exc:
        messages.error(request, f"No se pudo crear el usuario: {exc}")

    return redirect("tablero_admin")


@login_required
@require_POST
def toggle_usuario_admin(request, id_usuario):
    if request.user.rol.nombre != "Administrador":
        return denegar_acceso(request, "usuario", id_usuario, "Solo el rol Administrador puede desactivar usuarios")

    objetivo = get_object_or_404(Usuario, id_usuario=id_usuario)
    if objetivo.id_usuario == request.user.id_usuario:
        messages.error(request, "No puedes desactivar tu propia cuenta activa.")
        return redirect("tablero_admin")

    estado_anterior = objetivo.activo
    objetivo.activo = not objetivo.activo
    if objetivo.activo:
        objetivo.intentos_fallidos = 0
        objetivo.bloqueado_hasta = None
    objetivo.save(update_fields=["activo", "intentos_fallidos", "bloqueado_hasta"])

    registrar_auditoria(
        usuario=request.user,
        accion="USUARIO_ESTADO",
        entidad="usuario",
        id_entidad=objetivo.id_usuario,
        valor_anterior={"activo": estado_anterior},
        valor_nuevo={"activo": objetivo.activo},
    )

    messages.success(request, f"Usuario {objetivo.usuario} actualizado.")
    return redirect("tablero_admin")


@login_required
@require_POST
def desbloquear_usuario_admin(request, id_usuario):
    if request.user.rol.nombre != "Administrador":
        return denegar_acceso(request, "usuario", id_usuario, "Solo el rol Administrador puede desbloquear usuarios")

    objetivo = get_object_or_404(Usuario, id_usuario=id_usuario)
    intentos_previos = objetivo.intentos_fallidos
    bloqueo_previo = objetivo.bloqueado_hasta.isoformat() if objetivo.bloqueado_hasta else None

    objetivo.intentos_fallidos = 0
    objetivo.bloqueado_hasta = None
    objetivo.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])

    registrar_auditoria(
        usuario=request.user,
        accion="USUARIO_DESBLOQUEADO",
        entidad="usuario",
        id_entidad=objetivo.id_usuario,
        valor_anterior={"intentos_fallidos": intentos_previos, "bloqueado_hasta": bloqueo_previo},
        valor_nuevo={"intentos_fallidos": 0, "bloqueado_hasta": None},
    )

    messages.success(request, f"Cuenta {objetivo.usuario} desbloqueada correctamente.")
    return redirect("tablero_admin")