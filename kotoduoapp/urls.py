from django.urls import path
from . import views

urlpatterns = [
    path("", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),

    path("trabajos/", views.lista_trabajos, name="lista_trabajos"),

    path("trabajos/nueva/", views.nueva_orden, name="nueva_orden"),

    path("trabajos/<str:codigo>/", views.ficha_trabajo, name="ficha_trabajo"),
    path("trabajos/<str:codigo>/completar/", views.completar_etapa, name="completar_etapa"),
    path("trabajos/<str:codigo>/detener/", views.detener_trabajo, name="detener_trabajo"),
    path("trabajos/<str:codigo>/reanudar/", views.reanudar_trabajo, name="reanudar_trabajo"),
    path("trabajos/<str:codigo>/reasignar/", views.reasignar_responsable, name="reasignar_responsable"),

    path("aprobaciones/<str:codigo>/", views.aprobacion_diseno, name="aprobacion_diseno"),

    path("archivos/<uuid:id_archivo>/firmar/", views.descargar_archivo_firmado, name="descargar_archivo_firmado"),
    path("archivos/descargar/<str:token>/", views.servir_archivo_token, name="servir_archivo_token"),

    path("insumos/", views.insumos_view, name="insumos"),
    path("insumos/<int:id_alerta>/resolver/", views.resolver_alerta_insumo, name="resolver_alerta_insumo"),

    path("admin-panel/tablero/", views.tablero_admin, name="tablero_admin"),
    path("admin-panel/usuarios/crear/", views.crear_usuario_admin, name="crear_usuario_admin"),
    path("admin-panel/usuarios/<int:id_usuario>/toggle/", views.toggle_usuario_admin, name="toggle_usuario_admin"),
    path("admin-panel/usuarios/<int:id_usuario>/desbloquear/", views.desbloquear_usuario_admin, name="desbloquear_usuario_admin"),
]