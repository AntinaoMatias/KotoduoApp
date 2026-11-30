"""
Pruebas automáticas de Kotoduo según el plan de pruebas del Informe 2 (CP-01 a CP-26).

Cómo ejecutarlas (con el venv activado, en la carpeta de manage.py):
    python manage.py test kotoduoapp -v 2

Django crea una base aparte (test_kotoduo), carga datos_prueba.json y la borra al terminar,
así que nunca toca los datos reales. El usuario de la base necesita permiso para crear
test_kotoduo (GRANT ALL ON test_kotoduo.* ...).

Cada prueba revisa el RESULTADO ESPERADO del plan. Si una falla, es un defecto de la app
que hay que corregir (o justificar en el Informe 3), no un error de la prueba.
Los casos que no se pueden automatizar (CP-19 a CP-22) se marcan como "skipped" con el motivo.
"""
import hashlib
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    AlertaInsumo,
    AprobacionDiseno,
    Archivo,
    Area,
    EstadoTrabajo,
    EtapaFlujo,
    EventoAuditoria,
    RegistroEtapa,
    Rol,
    TipoArchivo,
    TipoTrabajo,
    Trabajo,
    Usuario,
)

CLAVE = "Kotoduo.Prueba.2026"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
MEDIA_PRUEBAS = tempfile.mkdtemp(prefix="kotoduo_media_")

# Trabajos del fixture datos_prueba.json
OT_BORDADO = "OT-2026-0104"     # EN_PROCESO, etapa Bordado (área 2), versión 3
OT_DISENO = "OT-2026-0108"      # DISENO_PENDIENTE, etapa Diseño, versión 1
OT_TERMINAC = "OT-2026-0099"    # DETENIDO, etapa Terminaciones (área 4), versión 2


def mensajes(respuesta):
    return " | ".join(str(m) for m in get_messages(respuesta.wsgi_request))


def hoy():
    return timezone.localdate()


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class BaseKotoduo(TestCase):
    fixtures = ["datos_prueba"]

    @classmethod
    def setUpTestData(cls):
        # Las claves del fixture no son hashes reales: se fija una clave conocida para todos
        for u in Usuario.objects.all():
            u.set_password(CLAVE)
            u.save()
        cls.admin = Usuario.objects.get(usuario="admin.kotoduo")
        cls.encargada = Usuario.objects.get(usuario="berny")
        cls.vendedor = Usuario.objects.get(usuario="koto")
        cls.operario = Usuario.objects.get(usuario="bianca.bordado")  # área Bordado
        cls.operario_otra_area = Usuario.objects.create_user(       # área Terminaciones
            usuario="luis.terminaciones", nombre="Luis", rol=Rol.objects.get(nombre="Operario"),
            password=CLAVE, area=Area.objects.get(nombre="Terminaciones"),
        )

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_PRUEBAS, ignore_errors=True)

    def entrar(self, usuario, clave=CLAVE, cliente=None):
        cliente = cliente or self.client
        return cliente.post(reverse("login"), {"username": usuario, "password": clave})

    def trabajo(self, codigo):
        return Trabajo.objects.get(codigo=codigo)

    def datos_orden(self, **cambios):
        datos = {
            "id_tipo": 1,
            "descripcion": "Poleras de prueba",
            "cantidad": 10,
            "fecha_compromiso": (hoy() + timedelta(days=3)).isoformat(),
            "archivo_diseno": SimpleUploadedFile("diseno.pdf", PDF, content_type="application/pdf"),
        }
        datos.update(cambios)
        return {k: v for k, v in datos.items() if v is not None}

    def adjuntar_diseno(self, trabajo, nombre="diseno.pdf"):
        return Archivo.objects.create(
            trabajo=trabajo, tipo=TipoArchivo.DISENO, nombre_original=nombre,
            clave_objeto=SimpleUploadedFile(nombre, PDF), mime="application/pdf",
            tamano_bytes=len(PDF), hash_sha256=hashlib.sha256(PDF).hexdigest(), subido_por=self.vendedor,
        )


# ==============================================================================
# CP-01 a CP-03 · Inicio de sesión y sesión
# ==============================================================================
class CP01a03Sesion(BaseKotoduo):

    def test_cp01_login_valido_abre_ui02(self):
        """CP-01 · Usuario y clave válidos crean la sesión y abren UI-02."""
        r = self.entrar("berny")
        self.assertRedirects(r, reverse("lista_trabajos"))
        self.assertEqual(self.client.get(reverse("lista_trabajos")).status_code, 200)
        self.assertTrue(EventoAuditoria.objects.filter(accion="LOGIN_OK", usuario=self.encargada).exists())

    def test_cp02_mensaje_generico_y_bloqueo_al_quinto_intento(self):
        """CP-02 · Siempre 'Credenciales inválidas'; al 5.º intento la cuenta queda bloqueada 15 min."""
        for intento in range(1, 5):
            r = self.entrar("koto", "clave-incorrecta")
            self.assertContains(r, "Credenciales inválidas", msg_prefix=f"intento {intento}")
        r = self.entrar("no.existe", "clave-incorrecta")
        self.assertContains(r, "Credenciales inválidas")
        r = self.entrar("koto", "clave-incorrecta")  # 5.º intento
        self.assertContains(r, "bloqueada temporalmente")
        u = Usuario.objects.get(usuario="koto")
        minutos = (u.bloqueado_hasta - timezone.now()).total_seconds() / 60
        self.assertTrue(14 <= minutos <= 15, f"bloqueo de {minutos:.1f} min")
        r = self.entrar("koto")  # clave correcta, pero sigue bloqueada
        self.assertContains(r, "bloqueada temporalmente")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_cp03_sesion_expira_por_inactividad_30_min(self):
        """CP-03 · Tras 31 min sin uso se pide ingresar de nuevo."""
        from django.conf import settings
        self.assertEqual(settings.SESSION_COOKIE_AGE, 1800)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.entrar("berny")
        Session.objects.update(expire_date=timezone.now() - timedelta(minutes=1))  # simula 31 min
        r = self.client.get(reverse("lista_trabajos"))
        self.assertRedirects(r, f"{reverse('login')}?next={reverse('lista_trabajos')}")

    def test_cp03_cookie_antigua_rechazada_tras_cerrar_sesion(self):
        """CP-03 · Después de cerrar sesión, la cookie anterior ya no sirve."""
        self.entrar("berny")
        cookie_vieja = self.client.cookies["sessionid"].value
        self.client.post(reverse("logout"))
        otro = self.client_class()
        otro.cookies["sessionid"] = cookie_vieja
        r = otro.get(reverse("lista_trabajos"))
        self.assertEqual(r.status_code, 302)  # la app redirige al login (equivale al 401 del plan)
        self.assertIn(reverse("login"), r["Location"])


# ==============================================================================
# CP-04 a CP-07 · Avance de etapas y aprobación de diseño
# ==============================================================================
class CP04a07Flujo(BaseKotoduo):

    def test_cp04_operario_completa_etapa_de_su_area(self):
        """CP-04 · Pasa a la siguiente etapa, cierra el registro, audita y la versión sube en 1."""
        self.client.force_login(self.operario)
        r = self.client.post(reverse("completar_etapa", args=[OT_BORDADO]), {"version": 3})
        self.assertEqual(r.status_code, 302)
        t = self.trabajo(OT_BORDADO)
        self.assertEqual(t.etapa_actual.nombre, "Terminaciones")
        self.assertEqual(t.version, 4)
        self.assertIsNotNone(RegistroEtapa.objects.get(pk=2).termino)
        self.assertTrue(RegistroEtapa.objects.filter(trabajo=t, etapa=t.etapa_actual, termino__isnull=True).exists())
        self.assertTrue(EventoAuditoria.objects.filter(accion="CAMBIO_ESTADO", id_entidad=str(t.pk)).exists())

    def test_cp05_operario_otra_area_recibe_403(self):
        """CP-05 · 403 al completar un trabajo de otra área y al abrir UI-07; queda auditado."""
        self.client.force_login(self.operario)
        r1 = self.client.post(reverse("completar_etapa", args=[OT_TERMINAC]), {"version": 2})
        r2 = self.client.get(reverse("tablero_admin"))
        self.assertEqual((r1.status_code, r2.status_code), (403, 403))
        self.assertEqual(self.trabajo(OT_TERMINAC).version, 2)
        self.assertEqual(EventoAuditoria.objects.filter(accion="ACCESO_DENEGADO", usuario=self.operario).count(), 2)

    def test_cp06_no_avanza_con_diseno_pendiente(self):
        """CP-06 · Operación bloqueada con el mensaje de diseño pendiente; sin cambios."""
        self.client.force_login(self.encargada)
        r = self.client.post(reverse("completar_etapa", args=[OT_DISENO]), {"version": 1})
        self.assertIn("Diseño pendiente de aprobación", mensajes(r))
        t = self.trabajo(OT_DISENO)
        self.assertEqual((t.estado, t.etapa_actual.nombre, t.version), ("DISENO_PENDIENTE", "Diseño", 1))

    def test_cp07_rechazo_exige_observacion_y_aprobacion_libera(self):
        """CP-07 · Rechazar sin observación se exige; con observación queda bloqueado; al aprobar pasa a EN_PROCESO."""
        t = self.trabajo(OT_DISENO)
        self.adjuntar_diseno(t)
        self.client.force_login(self.vendedor)
        url = reverse("aprobacion_diseno", args=[OT_DISENO])

        r = self.client.post(url, {"resultado": "RECHAZADO", "observacion": ""})
        self.assertIn("observación es obligatoria", mensajes(r))
        self.assertFalse(AprobacionDiseno.objects.exists())

        self.client.post(url, {"resultado": "RECHAZADO", "observacion": "Cambiar tono de azul"})
        self.assertEqual(AprobacionDiseno.objects.get().resultado, "RECHAZADO")
        self.assertEqual(self.trabajo(OT_DISENO).estado, "DISENO_PENDIENTE")
        self.client.force_login(self.encargada)
        r = self.client.post(reverse("completar_etapa", args=[OT_DISENO]), {"version": self.trabajo(OT_DISENO).version})
        self.assertIn("Diseño pendiente", mensajes(r))  # sigue bloqueado

        self.client.force_login(self.vendedor)
        self.client.post(url, {"resultado": "APROBADO", "observacion": "OK cliente"})
        t = self.trabajo(OT_DISENO)
        self.assertEqual((t.estado, t.etapa_actual.nombre), ("EN_PROCESO", "Sublimación"))

    def test_cp07_operario_no_entra_a_ui05(self):
        """CP-07 · Un operario no puede aprobar diseños (403)."""
        self.client.force_login(self.operario)
        self.assertEqual(self.client.get(reverse("aprobacion_diseno", args=[OT_DISENO])).status_code, 403)


# ==============================================================================
# CP-08 a CP-12 · Creación de órdenes, validaciones y seguridad de entradas
# ==============================================================================
class CP08a12Ordenes(BaseKotoduo):

    def setUp(self):
        self.client.force_login(self.vendedor)
        self.total_inicial = Trabajo.objects.count()

    def crear(self, **cambios):
        return self.client.post(reverse("nueva_orden"), self.datos_orden(**cambios))

    def test_cp08_rechaza_cantidad_0_y_negativa(self):
        """CP-08 · Rechaza cantidad 0 y −1 con su mensaje."""
        for cantidad in (0, -1):
            r = self.crear(cantidad=cantidad)
            self.assertIn("campos obligatorios", mensajes(r), f"cantidad {cantidad}")
        self.assertEqual(Trabajo.objects.count(), self.total_inicial)

    def test_cp08_rechaza_campos_obligatorios_vacios(self):
        """CP-08 · Rechaza descripción, fecha y archivo vacíos."""
        for campo in ("descripcion", "fecha_compromiso", "archivo_diseno"):
            datos = self.datos_orden()
            datos.pop(campo)
            r = self.client.post(reverse("nueva_orden"), datos)
            self.assertIn("campos obligatorios", mensajes(r), campo)
        self.assertEqual(Trabajo.objects.count(), self.total_inicial)

    def test_cp08_rechaza_fecha_de_ayer(self):
        """CP-08 · La fecha de compromiso de ayer debe rechazarse."""
        self.crear(fecha_compromiso=(hoy() - timedelta(days=1)).isoformat())
        self.assertEqual(Trabajo.objects.count(), self.total_inicial, "Se creó una orden con fecha de ayer")

    def test_cp08_acepta_cantidad_1_y_fecha_de_hoy(self):
        """CP-08 · Acepta cantidad 1 y fecha de hoy; la orden parte en DISENO_PENDIENTE."""
        r = self.crear(cantidad=1, fecha_compromiso=hoy().isoformat())
        self.assertRedirects(r, reverse("lista_trabajos"))
        t = Trabajo.objects.order_by("-id_trabajo").first()
        self.assertRegex(t.codigo, r"^OT-\d{4}-\d{4}$")
        self.assertEqual((t.cantidad, t.estado), (1, "DISENO_PENDIENTE"))

    def test_cp09_precio_y_telefono_no_se_guardan(self):
        """CP-09 · Los campos precio y telefono_cliente no quedan guardados en ninguna parte."""
        self.crear(precio="50000", telefono_cliente="+56911111111")
        nuevos = Trabajo.objects.order_by("-id_trabajo")[: Trabajo.objects.count() - self.total_inicial]
        for t in nuevos:
            texto = " ".join(str(v) for v in Trabajo.objects.filter(pk=t.pk).values().first().values())
            self.assertNotIn("50000", texto)
            self.assertNotIn("+56911111111", texto)

    def test_cp09_precio_y_telefono_se_rechazan_con_400(self):
        """CP-09 · Enviar precio y telefono_cliente debe responder 400 y no crear la orden."""
        r = self.crear(precio="50000", telefono_cliente="+56911111111")
        self.assertEqual(r.status_code, 400, "La orden se aceptó aunque traía precio y teléfono")
        self.assertEqual(Trabajo.objects.count(), self.total_inicial)

    def test_cp10_inyeccion_sql_se_trata_como_texto(self):
        """CP-10 · Buscar ' OR 1=1 -- devuelve 0 resultados y sin error de base de datos."""
        r = self.client.get(reverse("lista_trabajos"), {"q": "' OR 1=1 --"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["trabajos"]), 0)

    def test_cp11_script_en_descripcion_se_muestra_como_texto(self):
        """CP-11 · <script>alert(1)</script> se guarda y se muestra escapado, sin ejecutarse."""
        self.crear(descripcion="<script>alert(1)</script>")
        t = Trabajo.objects.order_by("-id_trabajo").first()
        r = self.client.get(reverse("ficha_trabajo", args=[t.codigo]))
        self.assertContains(r, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(r, "<script>alert(1)</script>")

    def test_cp12_rechaza_exe_renombrado_a_pdf(self):
        """CP-12 · Un .exe renombrado a .pdf se rechaza (se revisa el contenido, no solo la extensión)."""
        exe = SimpleUploadedFile("diseno.pdf", b"MZ\x90\x00" + b"\x00" * 200, content_type="application/pdf")
        self.crear(archivo_diseno=exe)
        self.assertEqual(Trabajo.objects.count(), self.total_inicial, "Se aceptó un ejecutable renombrado a .pdf")

    def test_cp12_rechaza_archivo_sobre_25_mb(self):
        """CP-12 · Un archivo de más de 25 MB se rechaza con su mensaje."""
        grande = SimpleUploadedFile("grande.pdf", PDF + b"0" * (25 * 1024 * 1024), content_type="application/pdf")
        r = self.crear(archivo_diseno=grande)
        self.assertIn("tamaño de archivo no permitido", mensajes(r))
        self.assertEqual(Trabajo.objects.count(), self.total_inicial)

    def test_cp12_acepta_pdf_valido_con_hash(self):
        """CP-12 · Un PDF válido se acepta, se guarda en ruta privada con UUID y su SHA-256."""
        self.crear()
        a = Archivo.objects.order_by("-subido_en").first()
        self.assertEqual(a.hash_sha256, hashlib.sha256(PDF).hexdigest())
        self.assertRegex(a.clave_objeto.name, r"^trabajos/\d+/[0-9a-f-]{36}\.pdf$")

    def test_cp12_operario_no_puede_crear_ordenes(self):
        """UI-04 · Un operario recibe 403 al intentar crear una orden."""
        self.client.force_login(self.operario)
        self.assertEqual(self.client.get(reverse("nueva_orden")).status_code, 403)


# ==============================================================================
# CP-13 · Enlaces firmados de archivos
# ==============================================================================
class CP13Archivos(BaseKotoduo):

    def setUp(self):
        self.archivo = self.adjuntar_diseno(self.trabajo(OT_DISENO))
        self.url_firmar = reverse("descargar_archivo_firmado", args=[self.archivo.id_archivo])

    def test_cp13_sin_sesion_acceso_denegado(self):
        """CP-13 · Sin sesión no se puede abrir el diseño."""
        r = self.client.get(self.url_firmar)
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])

    def test_cp13_enlace_vence_a_los_5_minutos(self):
        """CP-13 · El enlace funciona dentro de 5 min y se deniega a los 6 min."""
        self.client.force_login(self.encargada)
        enlace = self.client.get(self.url_firmar)["Location"]
        self.assertEqual(self.client.get(enlace).status_code, 200)
        import time as reloj
        ahora = reloj.time()
        with mock.patch("django.core.signing.time.time", return_value=ahora + 6 * 60):
            self.assertEqual(self.client.get(enlace).status_code, 403)

    def test_cp13_enlace_de_otro_usuario_se_rechaza(self):
        """CP-13 · Un enlace generado para otra sesión no sirve."""
        self.client.force_login(self.encargada)
        enlace = self.client.get(self.url_firmar)["Location"]
        self.client.force_login(self.vendedor)
        self.assertEqual(self.client.get(enlace).status_code, 403)


# ==============================================================================
# CP-14 a CP-18 · Detención, alertas, usuarios, auditoría y concurrencia
# ==============================================================================
class CP14a18(BaseKotoduo):

    def test_cp14_detener_exige_motivo(self):
        """CP-14 · Sin motivo se rechaza; con 'Falta de insumo' queda DETENIDO con el motivo guardado."""
        self.client.force_login(self.operario)
        url = reverse("detener_trabajo", args=[OT_BORDADO])
        r = self.client.post(url, {"version": 3, "motivo_detencion": ""})
        self.assertIn("motivo de detención es obligatorio", mensajes(r))
        self.assertEqual(self.trabajo(OT_BORDADO).estado, "EN_PROCESO")
        self.client.post(url, {"version": 3, "motivo_detencion": "Falta de insumo"})
        self.assertEqual(self.trabajo(OT_BORDADO).estado, "DETENIDO")
        self.assertEqual(RegistroEtapa.objects.get(pk=2).motivo_detencion, "Falta de insumo")

    def test_cp15_alerta_duplicada_y_resolucion(self):
        """CP-15 · Se crea la alerta, la repetida muestra advertencia y la encargada la deja RESUELTA."""
        self.client.force_login(self.operario)
        self.client.post(reverse("insumos"), {"id_insumo": 2})
        r = self.client.post(reverse("insumos"), {"id_insumo": 2})
        self.assertIn("Ya existe una alerta activa", mensajes(r))
        alertas = AlertaInsumo.objects.filter(insumo_id=2, estado="ACTIVA")
        self.assertEqual(alertas.count(), 1)
        alerta = alertas.get()
        self.assertEqual(self.client.post(reverse("resolver_alerta_insumo", args=[alerta.pk])).status_code, 403)
        self.client.force_login(self.encargada)
        self.client.post(reverse("resolver_alerta_insumo", args=[alerta.pk]))
        alerta.refresh_from_db()
        self.assertEqual((alerta.estado, alerta.resuelta_por), ("RESUELTA", self.encargada))

    def test_cp16_clave_debil_y_usuario_desactivado(self):
        """CP-16 · Rechaza la clave '123456'; con clave válida se crea; desactivado no puede ingresar."""
        self.client.force_login(self.admin)
        url = reverse("crear_usuario_admin")
        base = {"nombre": "Prueba QA", "usuario": "prueba.qa", "id_rol": 4, "id_area": 2}
        self.client.post(url, {**base, "password": "123456"})
        self.assertFalse(Usuario.objects.filter(usuario="prueba.qa").exists())
        self.client.post(url, {**base, "password": "Taller.Seguro.2026"})
        nuevo = Usuario.objects.get(usuario="prueba.qa")
        self.assertTrue(nuevo.password.startswith("argon2"))

        sesion_nuevo = self.client_class()
        self.assertEqual(self.entrar("prueba.qa", "Taller.Seguro.2026", sesion_nuevo).status_code, 302)
        self.client.post(reverse("toggle_usuario_admin", args=[nuevo.pk]))
        self.assertFalse(Usuario.objects.get(pk=nuevo.pk).activo)
        self.assertEqual(sesion_nuevo.get(reverse("lista_trabajos")).status_code, 302)  # su sesión abierta muere
        r = self.entrar("prueba.qa", "Taller.Seguro.2026", self.client_class())
        self.assertContains(r, "Credenciales inválidas")

    def test_cp17_auditoria_no_se_modifica_desde_la_app(self):
        """CP-17 · El modelo impide editar o borrar un evento de auditoría."""
        evento = EventoAuditoria.objects.create(usuario=self.admin, accion="PRUEBA", entidad="x", id_entidad="1")
        evento.accion = "CAMBIADO"
        with self.assertRaises(PermissionError):
            evento.save()
        with self.assertRaises(PermissionError):
            evento.delete()

    def test_cp17_base_de_datos_rechaza_update_y_delete(self):
        """CP-17 · La BASE DE DATOS rechaza UPDATE/DELETE en evento_auditoria (no solo el modelo)."""
        evento = EventoAuditoria.objects.create(usuario=self.admin, accion="PRUEBA", entidad="x", id_entidad="1")
        rechazos = 0
        for sql in ("UPDATE evento_auditoria SET accion = 'X' WHERE id_evento = %s",
                    "DELETE FROM evento_auditoria WHERE id_evento = %s"):
            try:
                with transaction.atomic(), connection.cursor() as c:
                    c.execute(sql, [evento.pk])
            except Exception:
                rechazos += 1
        self.assertEqual(rechazos, 2, "La base de datos permitió modificar o borrar la auditoría")

    def test_cp18_dos_usuarios_misma_etapa_solo_una_se_aplica(self):
        """CP-18 · Con la misma versión, solo la primera operación se aplica; la otra recibe conflicto (409)."""
        primero, segundo = self.client_class(), self.client_class()
        primero.force_login(self.encargada)
        segundo.force_login(self.admin)
        url = reverse("completar_etapa", args=[OT_BORDADO])
        primero.post(url, {"version": 3})
        r = segundo.post(url, {"version": 3})
        self.assertIn("409", mensajes(r))
        t = self.trabajo(OT_BORDADO)
        self.assertEqual((t.version, t.etapa_actual.nombre), (4, "Terminaciones"))


# ==============================================================================
# CP-19 a CP-22 · No automatizables en pruebas unitarias
# ==============================================================================
class CP19a22Manuales(TestCase):

    def test_cp19_rendimiento(self):
        """CP-19 · Rendimiento con 30 usuarios y red 4G."""
        self.skipTest("Manual: se mide con una herramienta de carga (p. ej. Locust) y DevTools con red 4G.")

    def test_cp20_usabilidad_y_accesibilidad(self):
        """CP-20 · Usabilidad y accesibilidad a 360 y 1280 px."""
        self.skipTest("Manual: Lighthouse (accesibilidad ≥ 90) y prueba con 5 usuarios.")

    def test_cp21_recuperacion_de_respaldo(self):
        """CP-21 · Restaurar el respaldo del día anterior."""
        self.skipTest("Manual: mysqldump del día anterior y restauración en el ambiente de pruebas.")

    def test_cp22_https_hsts_csp(self):
        """CP-22 · Redirección a HTTPS, HSTS y CSP."""
        self.skipTest("Manual: requiere el ambiente desplegado con HTTPS y un escaneo con OWASP ZAP.")


# ==============================================================================
# CP-23 · Reglas de negocio y matriz de permisos
# ==============================================================================
class CP23Reglas(BaseKotoduo):

    def test_cp23_siguiente_etapa_intermedia_y_ultima(self):
        """CP-23 · Etapa intermedia → siguiente; última etapa → TERMINADO."""
        tipo = TipoTrabajo.objects.get(pk=2)  # Diseño → Sublimación → Despacho
        intermedia = EtapaFlujo.objects.get(tipo=tipo, orden=2)
        t = Trabajo.objects.create(codigo="OT-2026-0900", tipo=tipo, descripcion="Regla", cantidad=1,
                                   fecha_compromiso=hoy(), estado="EN_PROCESO", etapa_actual=intermedia,
                                   creado_por=self.vendedor)
        RegistroEtapa.objects.create(trabajo=t, etapa=intermedia, inicio=timezone.now())
        AprobacionDiseno.objects.create(trabajo=t, archivo=self.adjuntar_diseno(t), aprobado_por=self.vendedor,
                                        resultado="APROBADO")
        self.client.force_login(self.encargada)
        self.client.post(reverse("completar_etapa", args=[t.codigo]), {"version": 1})
        t.refresh_from_db()
        self.assertEqual((t.etapa_actual.nombre, t.estado), ("Despacho", "EN_PROCESO"))
        self.client.post(reverse("completar_etapa", args=[t.codigo]), {"version": 2})
        t.refresh_from_db()
        self.assertEqual(t.estado, "TERMINADO")

    def test_cp23_atrasado_ayer_hoy_manana(self):
        """CP-23 · Atrasado solo si el compromiso fue ayer (hoy y mañana no cuentan)."""
        self.client.force_login(self.encargada)
        base = self.client.get(reverse("tablero_admin")).context["kpis"]["atrasadas"]
        etapa = EtapaFlujo.objects.get(pk=2)
        for i, dias in enumerate((-1, 0, 1)):
            Trabajo.objects.create(codigo=f"OT-2026-09{i}1", tipo=etapa.tipo, descripcion="x", cantidad=1,
                                   fecha_compromiso=hoy() + timedelta(days=dias), estado="EN_PROCESO",
                                   etapa_actual=etapa, creado_por=self.vendedor)
        ahora = self.client.get(reverse("tablero_admin")).context["kpis"]["atrasadas"]
        self.assertEqual(ahora - base, 1)

    def test_cp23_matriz_de_permisos_4_perfiles(self):
        """CP-23 · Cada perfil entra solo a lo que le permite la matriz (200/302 permitido, 403 negado)."""
        pantallas = {
            "UI-04 crear orden": ("get", reverse("nueva_orden")),
            "UI-05 aprobar": ("get", reverse("aprobacion_diseno", args=[OT_DISENO])),
            "UI-06 insumos": ("get", reverse("insumos")),
            "UI-07 tablero": ("get", reverse("tablero_admin")),
            "UI-07 crear usuario": ("post", reverse("crear_usuario_admin")),
            "Reasignar": ("post", reverse("reasignar_responsable", args=[OT_BORDADO])),
        }
        matriz = {
            self.admin: {"UI-04 crear orden", "UI-05 aprobar", "UI-06 insumos", "UI-07 tablero",
                         "UI-07 crear usuario", "Reasignar"},
            self.encargada: {"UI-04 crear orden", "UI-05 aprobar", "UI-06 insumos", "UI-07 tablero", "Reasignar"},
            self.vendedor: {"UI-04 crear orden", "UI-05 aprobar"},
            self.operario: {"UI-06 insumos"},
        }
        errores = []
        for usuario, permitidas in matriz.items():
            self.client.force_login(usuario)
            for nombre, (metodo, url) in pantallas.items():
                datos = {"id_responsable": self.operario.pk, "id_rol": 4, "id_area": 2,
                         "usuario": "x", "nombre": "x", "password": "x"} if metodo == "post" else {}
                codigo = getattr(self.client, metodo)(url, datos).status_code
                esperado_permitido = nombre in permitidas
                if esperado_permitido == (codigo == 403):
                    errores.append(f"{usuario.rol.nombre} en {nombre}: {codigo}")
        self.assertEqual(errores, [])


# ==============================================================================
# CP-24 a CP-26 · Flujos, reasignación y filtros
# ==============================================================================
class CP24a26(BaseKotoduo):

    def test_cp24_nuevo_flujo_y_orden_repetido(self):
        """CP-24 · Un tipo nuevo con sus etapas se usa en órdenes nuevas; el orden repetido se rechaza."""
        tipo = TipoTrabajo.objects.create(nombre="Tazones sublimados")
        for orden, (nombre, area) in enumerate([("Diseño", 1), ("Sublimación", 3), ("Despacho", 5)], start=1):
            EtapaFlujo.objects.create(tipo=tipo, orden=orden, nombre=nombre, area_id=area,
                                      requiere_aprobacion=(orden == 1))
        self.client.force_login(self.vendedor)
        self.client.post(reverse("nueva_orden"), self.datos_orden(id_tipo=tipo.pk))
        t = Trabajo.objects.order_by("-id_trabajo").first()
        self.assertEqual((t.tipo, t.etapa_actual.orden), (tipo, 1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            EtapaFlujo.objects.create(tipo=tipo, orden=2, nombre="Control calidad", area_id=4)

    def test_cp25_encargada_reasigna_y_operario_no(self):
        """CP-25 · La encargada reasigna el responsable; al operario se le niega (403)."""
        url = reverse("reasignar_responsable", args=[OT_TERMINAC])
        self.client.force_login(self.operario)
        self.assertEqual(self.client.post(url, {"id_responsable": self.operario.pk}).status_code, 403)
        self.client.force_login(self.encargada)
        self.client.post(url, {"id_responsable": self.operario_otra_area.pk})
        self.assertEqual(RegistroEtapa.objects.get(pk=3).responsable, self.operario_otra_area)

    def test_cp26_filtros_de_ui02(self):
        """CP-26 · Filtrar por estado, área, responsable y tipo muestra solo los que cumplen."""
        self.client.force_login(self.encargada)
        casos = {
            "estado": ({"estado": "TERMINADO"}, lambda t: t.estado == "TERMINADO"),
            "área": ({"area": 2}, lambda t: t.etapa_actual.area_id == 2),
            "tipo": ({"tipo": 1}, lambda t: t.tipo_id == 1),
            "responsable": ({"responsable": self.operario.pk},
                            lambda t: t.registros_etapa.filter(termino__isnull=True, responsable=self.operario).exists()),
        }
        for nombre, (filtro, cumple) in casos.items():
            lista = list(self.client.get(reverse("lista_trabajos"), filtro).context["trabajos"])
            self.assertTrue(lista, f"filtro {nombre} sin resultados")
            self.assertTrue(all(cumple(t) for t in lista), f"filtro {nombre}")

    def test_cp26_tablero_muestra_kpis(self):
        """CP-26 · El tablero de UI-07 muestra en curso, detenidos, atrasados y terminados."""
        self.client.force_login(self.encargada)
        kpis = self.client.get(reverse("tablero_admin")).context["kpis"]
        esperado = {
            "en_curso": Trabajo.objects.filter(estado="EN_PROCESO").count(),
            "detenidas": Trabajo.objects.filter(estado="DETENIDO").count(),
            "atrasadas": Trabajo.objects.exclude(estado__in=["TERMINADO", "CANCELADO"])
                                        .filter(fecha_compromiso__lt=hoy()).count(),
            "terminadas": Trabajo.objects.filter(estado="TERMINADO").count(),
        }
        self.assertEqual(kpis, esperado)


# ==============================================================================
# Defectos encontrados fuera del plan (corregidos) · RF-05 / RF-12 / SEG-07
# ==============================================================================
class DefectosCorregidos(BaseKotoduo):

    def test_no_se_aprueba_diseno_de_orden_ya_en_produccion(self):
        """RF-12 · Aprobar una orden que no está en DISENO_PENDIENTE no la hace saltar de etapa."""
        t = self.trabajo(OT_BORDADO)
        self.adjuntar_diseno(t)
        self.client.force_login(self.vendedor)
        r = self.client.post(reverse("aprobacion_diseno", args=[OT_BORDADO]), {"resultado": "APROBADO"})
        self.assertIn("no tiene un diseño pendiente", mensajes(r))
        t.refresh_from_db()
        self.assertEqual((t.etapa_actual.nombre, t.version), ("Bordado", 3))

    def test_orden_detenida_no_avanza_sin_reanudar(self):
        """RF-05 · Una orden DETENIDA no se puede completar; primero hay que reanudarla."""
        self.client.force_login(self.encargada)
        r = self.client.post(reverse("completar_etapa", args=[OT_TERMINAC]), {"version": 2})
        self.assertIn("Reanúdala", mensajes(r))
        t = self.trabajo(OT_TERMINAC)
        self.assertEqual((t.estado, t.etapa_actual.nombre, t.version), ("DETENIDO", "Terminaciones", 2))

    def test_reanudar_y_luego_completar(self):
        """RF-05 · Reanudar deja la orden EN_PROCESO (queda auditado) y después sí avanza."""
        self.client.force_login(self.operario_otra_area)  # operario de Terminaciones
        self.client.post(reverse("reanudar_trabajo", args=[OT_TERMINAC]), {"version": 2})
        t = self.trabajo(OT_TERMINAC)
        self.assertEqual((t.estado, t.version), ("EN_PROCESO", 3))
        self.assertTrue(EventoAuditoria.objects.filter(accion="REANUDACION_TRABAJO").exists())
        self.client.post(reverse("completar_etapa", args=[OT_TERMINAC]), {"version": 3})
        self.assertEqual(self.trabajo(OT_TERMINAC).etapa_actual.nombre, "Despacho")

    def test_operario_de_otra_area_no_puede_reanudar(self):
        """SEG-01 · Reanudar respeta el área del operario (403)."""
        self.client.force_login(self.operario)  # Bordado, la orden está en Terminaciones
        r = self.client.post(reverse("reanudar_trabajo", args=[OT_TERMINAC]), {"version": 2})
        self.assertEqual(r.status_code, 403)

    def test_svg_con_script_se_rechaza(self):
        """SEG-07 · Un SVG con código JavaScript se rechaza."""
        self.client.force_login(self.vendedor)
        total = Trabajo.objects.count()
        svg = SimpleUploadedFile("logo.svg", b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
                                 content_type="image/svg+xml")
        self.client.post(reverse("nueva_orden"), self.datos_orden(archivo_diseno=svg))
        self.assertEqual(Trabajo.objects.count(), total)

    def test_codigo_correlativo_no_se_repite(self):
        """RF-01 · El código OT-AAAA-NNNN sigue al número más alto del año y nunca choca con uno existente."""
        self.client.force_login(self.vendedor)
        existentes = set(Trabajo.objects.values_list("codigo", flat=True))
        for _ in range(4):
            r = self.client.post(reverse("nueva_orden"), self.datos_orden())
            self.assertEqual(r.status_code, 302)
        nuevos = set(Trabajo.objects.values_list("codigo", flat=True)) - existentes
        self.assertEqual(len(nuevos), 4)
        anio = timezone.now().year
        maximo = max(int(c[-4:]) for c in existentes if c.startswith(f"OT-{anio}-"))
        self.assertTrue(all(int(c[-4:]) > maximo for c in nuevos), sorted(nuevos))
