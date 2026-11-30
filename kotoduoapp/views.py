from datetime import timedelta
from django.shortcuts import render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from django.views.decorators.cache import never_cache
from .models import Usuario, EventoAuditoria, Trabajo

MAX_INTENTOS_FALLIDOS = 5
MINUTOS_BLOQUEO = 15


def registrar_auditoria(usuario, accion, entidad, id_entidad, valor_anterior=None, valor_nuevo=None):
    """
    Inserta un registro inmutable en evento_auditoria (RNF-05 / SEG-12).
    """
    EventoAuditoria.objects.create(
        usuario=usuario,
        accion=accion,
        entidad=entidad,
        id_entidad=str(id_entidad),
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
    )


@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request):
    # Si ya tiene sesión activa, redirige directo a UI-02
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

        # 1. Verificar si el usuario existe y está activo
        if not usuario_obj or not usuario_obj.activo:
            # Mensaje genérico para evitar enumeración de cuentas (SEG-02)
            context["error_msg"] = "Credenciales inválidas."
            return render(request, "index.html", context)

        # 2. Verificar si la cuenta está bloqueada temporalmente (SEG-02 / CP-02)
        if usuario_obj.bloqueado_hasta and usuario_obj.bloqueado_hasta > ahora:
            context["error_msg"] = (
                "Cuenta bloqueada temporalmente tras superar el límite de 5 intentos fallidos. "
                "Intente nuevamente en 15 minutos o comuníquese con un administrador."
            )
            context["cuenta_bloqueada"] = True
            return render(request, "index.html", context)

        # Si el tiempo de bloqueo ya expiró, reiniciamos el contador
        if usuario_obj.bloqueado_hasta and usuario_obj.bloqueado_hasta <= ahora:
            usuario_obj.intentos_fallidos = 0
            usuario_obj.bloqueado_hasta = None
            usuario_obj.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])

        # 3. Verificar contraseña usando Argon2id (check_password)
        if usuario_obj.check_password(password):
            usuario_obj.intentos_fallidos = 0
            usuario_obj.bloqueado_hasta = None
            usuario_obj.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])

            # Inicia sesión segura (Django rota automáticamente el ID de sesión)
            login(request, usuario_obj, backend="django.contrib.auth.backends.ModelBackend")

            registrar_auditoria(
                usuario=usuario_obj,
                accion="LOGIN_OK",
                entidad="usuario",
                id_entidad=usuario_obj.id_usuario,
                valor_nuevo={"rol": usuario_obj.rol.nombre},
            )
            return redirect("lista_trabajos")

        # 4. Contraseña incorrecta: incrementar intentos fallidos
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


@login_required
def lista_trabajos(request):
    """
    Vista inicial de UI-02 para verificar el inicio de sesión y los datos cargados.
    """
    trabajos = Trabajo.objects.select_related("tipo", "etapa_actual", "etapa_actual__area").all()
    return render(request, "trabajos.html", {"trabajos": trabajos})