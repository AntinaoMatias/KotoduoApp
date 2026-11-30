from django.urls import path
from . import views

urlpatterns = [
    # UI-01: Autenticación
    path("", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),

    # UI-02: Lista y búsqueda de trabajos
    path("trabajos/", views.lista_trabajos, name="lista_trabajos"),

    # UI-04: Creación de orden
    path("trabajos/nueva/", views.nueva_orden, name="nueva_orden"),

    # UI-03: Ficha de trabajo y flujo de etapas
    path("trabajos/<str:codigo>/", views.ficha_trabajo, name="ficha_trabajo"),
    path("trabajos/<str:codigo>/completar/", views.completar_etapa, name="completar_etapa"),
    path("trabajos/<str:codigo>/detener/", views.detener_trabajo, name="detener_trabajo"),
    path("trabajos/<str:codigo>/reanudar/", views.reanudar_trabajo, name="reanudar_trabajo"),
    path("trabajos/<str:codigo>/reasignar/", views.reasignar_responsable, name="reasignar_responsable"),

    # UI-05: Aprobación formal de diseño
    path("aprobaciones/<str:codigo>/", views.aprobacion_diseno, name="aprobacion_diseno"),

    # Descarga segura con URL firmada temporal (5 minutos)
    path("archivos/<uuid:id_archivo>/firmar/", views.descargar_archivo_firmado, name="descargar_archivo_firmado"),
    path("archivos/descargar/<str:token>/", views.servir_archivo_token, name="servir_archivo_token"),

    # UI-06: Reporte rápido de insumos críticos
    path("insumos/", views.insumos_view, name="insumos"),
    path("insumos/<int:id_alerta>/resolver/", views.resolver_alerta_insumo, name="resolver_alerta_insumo"),

    # UI-07: Tablero global y administración
    path("admin-panel/tablero/", views.tablero_admin, name="tablero_admin"),
    path("admin-panel/usuarios/crear/", views.crear_usuario_admin, name="crear_usuario_admin"),
    path("admin-panel/usuarios/<int:id_usuario>/toggle/", views.toggle_usuario_admin, name="toggle_usuario_admin"),
    path("admin-panel/usuarios/<int:id_usuario>/desbloquear/", views.desbloquear_usuario_admin, name="desbloquear_usuario_admin"),
]