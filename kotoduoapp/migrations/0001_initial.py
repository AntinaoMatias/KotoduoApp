
import django.core.validators
import django.db.models.deletion
import kotoduoapp.models
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.CreateModel(
            name='Area',
            fields=[
                ('id_area', models.SmallAutoField(primary_key=True, serialize=False)),
                ('nombre', models.CharField(help_text='Ej.: Diseño, Bordado, Sublimación, Terminaciones, Despacho.', max_length=40, unique=True)),
            ],
            options={
                'verbose_name': 'Área',
                'verbose_name_plural': 'Áreas',
                'db_table': 'area',
            },
        ),
        migrations.CreateModel(
            name='Insumo',
            fields=[
                ('id_insumo', models.AutoField(primary_key=True, serialize=False)),
                ('nombre', models.CharField(max_length=60, unique=True)),
                ('unidad', models.CharField(max_length=20)),
            ],
            options={
                'verbose_name': 'Insumo',
                'verbose_name_plural': 'Insumos',
                'db_table': 'insumo',
            },
        ),
        migrations.CreateModel(
            name='Rol',
            fields=[
                ('id_rol', models.SmallAutoField(primary_key=True, serialize=False)),
                ('nombre', models.CharField(help_text='Uno de: Administrador, Encargada de producción, Vendedor, Operario.', max_length=30, unique=True)),
            ],
            options={
                'verbose_name': 'Rol',
                'verbose_name_plural': 'Roles',
                'db_table': 'rol',
            },
        ),
        migrations.CreateModel(
            name='TipoTrabajo',
            fields=[
                ('id_tipo', models.SmallAutoField(primary_key=True, serialize=False)),
                ('nombre', models.CharField(max_length=50, unique=True)),
                ('activo', models.BooleanField(default=True)),
            ],
            options={
                'verbose_name': 'Tipo de trabajo',
                'verbose_name_plural': 'Tipos de trabajo',
                'db_table': 'tipo_trabajo',
            },
        ),
        migrations.CreateModel(
            name='Usuario',
            fields=[
                ('last_login', models.DateTimeField(blank=True, null=True, verbose_name='last login')),
                ('is_superuser', models.BooleanField(default=False, help_text='Designates that this user has all permissions without explicitly assigning them.', verbose_name='superuser status')),
                ('id_usuario', models.AutoField(primary_key=True, serialize=False)),
                ('nombre', models.CharField(max_length=80)),
                ('usuario', models.CharField(max_length=30, unique=True, validators=[django.core.validators.RegexValidator(message='El usuario debe contener solo minúsculas, números, puntos o guiones bajos.', regex='^[a-z0-9._]+$')])),
                ('password', models.CharField(db_column='hash_contrasena', max_length=255)),
                ('activo', models.BooleanField(default=True)),
                ('intentos_fallidos', models.SmallIntegerField(default=0)),
                ('bloqueado_hasta', models.DateTimeField(blank=True, null=True)),
                ('is_staff', models.BooleanField(default=False)),
                ('groups', models.ManyToManyField(blank=True, help_text='The groups this user belongs to. A user will get all permissions granted to each of their groups.', related_name='user_set', related_query_name='user', to='auth.group', verbose_name='groups')),
                ('user_permissions', models.ManyToManyField(blank=True, help_text='Specific permissions for this user.', related_name='user_set', related_query_name='user', to='auth.permission', verbose_name='user permissions')),
                ('area', models.ForeignKey(blank=True, db_column='id_area', help_text='Obligatorio para operarios; nulo para el administrador.', null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='usuarios', to='kotoduoapp.area')),
                ('rol', models.ForeignKey(db_column='id_rol', on_delete=django.db.models.deletion.RESTRICT, related_name='usuarios', to='kotoduoapp.rol')),
            ],
            options={
                'verbose_name': 'Usuario',
                'verbose_name_plural': 'Usuarios',
                'db_table': 'usuario',
            },
        ),
        migrations.CreateModel(
            name='EtapaFlujo',
            fields=[
                ('id_etapa', models.AutoField(primary_key=True, serialize=False)),
                ('orden', models.SmallIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('nombre', models.CharField(max_length=50)),
                ('requiere_aprobacion', models.BooleanField(default=False)),
                ('area', models.ForeignKey(db_column='id_area', on_delete=django.db.models.deletion.RESTRICT, related_name='etapas', to='kotoduoapp.area')),
                ('tipo', models.ForeignKey(db_column='id_tipo', on_delete=django.db.models.deletion.RESTRICT, related_name='etapas', to='kotoduoapp.tipotrabajo')),
            ],
            options={
                'verbose_name': 'Etapa de flujo',
                'verbose_name_plural': 'Etapas de flujo',
                'db_table': 'etapa_flujo',
                'ordering': ['tipo', 'orden'],
            },
        ),
        migrations.CreateModel(
            name='EventoAuditoria',
            fields=[
                ('id_evento', models.BigAutoField(primary_key=True, serialize=False)),
                ('accion', models.CharField(help_text='Ej.: LOGIN_OK, LOGIN_FALLIDO, CAMBIO_ESTADO, APROBACION, ACCESO_DENEGADO.', max_length=40)),
                ('entidad', models.CharField(max_length=30)),
                ('id_entidad', models.CharField(max_length=40)),
                ('valor_anterior', models.JSONField(blank=True, null=True)),
                ('valor_nuevo', models.JSONField(blank=True, null=True)),
                ('fecha', models.DateTimeField(auto_now_add=True)),
                ('usuario', models.ForeignKey(db_column='id_usuario', on_delete=django.db.models.deletion.RESTRICT, related_name='eventos_auditoria', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Evento de auditoría',
                'verbose_name_plural': 'Eventos de auditoría',
                'db_table': 'evento_auditoria',
                'ordering': ['-fecha'],
            },
        ),
        migrations.CreateModel(
            name='Trabajo',
            fields=[
                ('id_trabajo', models.AutoField(primary_key=True, serialize=False)),
                ('codigo', models.CharField(max_length=15, unique=True, validators=[django.core.validators.RegexValidator(message='El código debe respetar el formato OT-AAAA-NNNN (ej. OT-2026-0104).', regex='^OT-\\d{4}-\\d{4}$')])),
                ('descripcion', models.CharField(max_length=200)),
                ('cantidad', models.IntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('medidas', models.CharField(blank=True, max_length=200, null=True)),
                ('ref_venta', models.CharField(blank=True, help_text='Solo el número interno de la venta; sin montos ni contactos (RNF-04).', max_length=20, null=True)),
                ('fecha_compromiso', models.DateField()),
                ('estado', models.CharField(choices=[('DISENO_PENDIENTE', 'Diseño pendiente'), ('EN_PROCESO', 'En proceso'), ('DETENIDO', 'Detenido'), ('TERMINADO', 'Terminado'), ('CANCELADO', 'Cancelado')], default='DISENO_PENDIENTE', max_length=20)),
                ('version', models.IntegerField(default=1, help_text='Control de concurrencia optimista (HTTP 409 - SEG-13).')),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('creado_por', models.ForeignKey(db_column='creado_por', on_delete=django.db.models.deletion.RESTRICT, related_name='trabajos_creados', to=settings.AUTH_USER_MODEL)),
                ('etapa_actual', models.ForeignKey(db_column='id_etapa_actual', on_delete=django.db.models.deletion.RESTRICT, related_name='trabajos_actuales', to='kotoduoapp.etapaflujo')),
                ('tipo', models.ForeignKey(db_column='id_tipo', on_delete=django.db.models.deletion.RESTRICT, related_name='trabajos', to='kotoduoapp.tipotrabajo')),
            ],
            options={
                'verbose_name': 'Trabajo',
                'verbose_name_plural': 'Trabajos',
                'db_table': 'trabajo',
                'ordering': ['-creado_en'],
            },
        ),
        migrations.CreateModel(
            name='RegistroEtapa',
            fields=[
                ('id_registro', models.BigAutoField(primary_key=True, serialize=False)),
                ('inicio', models.DateTimeField()),
                ('termino', models.DateTimeField(blank=True, null=True)),
                ('motivo_detencion', models.CharField(blank=True, max_length=100, null=True)),
                ('etapa', models.ForeignKey(db_column='id_etapa', on_delete=django.db.models.deletion.RESTRICT, related_name='registros', to='kotoduoapp.etapaflujo')),
                ('responsable', models.ForeignKey(blank=True, db_column='id_responsable', null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='etapas_asignadas', to=settings.AUTH_USER_MODEL)),
                ('trabajo', models.ForeignKey(db_column='id_trabajo', on_delete=django.db.models.deletion.RESTRICT, related_name='registros_etapa', to='kotoduoapp.trabajo')),
            ],
            options={
                'verbose_name': 'Registro de etapa',
                'verbose_name_plural': 'Registros de etapa',
                'db_table': 'registro_etapa',
                'ordering': ['inicio'],
            },
        ),
        migrations.CreateModel(
            name='Archivo',
            fields=[
                ('id_archivo', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('tipo', models.CharField(choices=[('DISENO', 'Diseño'), ('FOTO', 'Foto de avance'), ('DOCUMENTO', 'Documento técnico')], default='DISENO', max_length=10)),
                ('nombre_original', models.CharField(max_length=150)),
                ('clave_objeto', models.FileField(db_column='clave_objeto', max_length=200, unique=True, upload_to=kotoduoapp.models.ruta_archivo_privado)),
                ('mime', models.CharField(max_length=80)),
                ('tamano_bytes', models.IntegerField(help_text='Máximo 25 MB (26.214.400 bytes - SEG-07).', validators=[django.core.validators.MinValueValidator(1)])),
                ('hash_sha256', models.CharField(max_length=64)),
                ('subido_en', models.DateTimeField(auto_now_add=True)),
                ('subido_por', models.ForeignKey(db_column='subido_por', on_delete=django.db.models.deletion.RESTRICT, related_name='archivos_subidos', to=settings.AUTH_USER_MODEL)),
                ('trabajo', models.ForeignKey(db_column='id_trabajo', on_delete=django.db.models.deletion.RESTRICT, related_name='archivos', to='kotoduoapp.trabajo')),
            ],
            options={
                'verbose_name': 'Archivo',
                'verbose_name_plural': 'Archivos',
                'db_table': 'archivo',
            },
        ),
        migrations.CreateModel(
            name='AprobacionDiseno',
            fields=[
                ('id_aprobacion', models.AutoField(primary_key=True, serialize=False)),
                ('resultado', models.CharField(choices=[('APROBADO', 'Aprobado'), ('RECHAZADO', 'Rechazado')], max_length=10)),
                ('fecha', models.DateTimeField(auto_now_add=True)),
                ('observacion', models.CharField(blank=True, max_length=200, null=True)),
                ('aprobado_por', models.ForeignKey(db_column='aprobado_por', on_delete=django.db.models.deletion.RESTRICT, related_name='aprobaciones_realizadas', to=settings.AUTH_USER_MODEL)),
                ('archivo', models.OneToOneField(db_column='id_archivo', on_delete=django.db.models.deletion.RESTRICT, related_name='aprobacion', to='kotoduoapp.archivo')),
                ('trabajo', models.ForeignKey(db_column='id_trabajo', on_delete=django.db.models.deletion.RESTRICT, related_name='aprobaciones', to='kotoduoapp.trabajo')),
            ],
            options={
                'verbose_name': 'Aprobación de diseño',
                'verbose_name_plural': 'Aprobaciones de diseño',
                'db_table': 'aprobacion_diseno',
            },
        ),
        migrations.CreateModel(
            name='AlertaInsumo',
            fields=[
                ('id_alerta', models.AutoField(primary_key=True, serialize=False)),
                ('estado', models.CharField(choices=[('ACTIVA', 'Activa'), ('RESUELTA', 'Resuelta')], default='ACTIVA', max_length=10)),
                ('creada_en', models.DateTimeField(auto_now_add=True)),
                ('resuelta_en', models.DateTimeField(blank=True, null=True)),
                ('reportado_por', models.ForeignKey(db_column='reportado_por', on_delete=django.db.models.deletion.RESTRICT, related_name='alertas_reportadas', to=settings.AUTH_USER_MODEL)),
                ('resuelta_por', models.ForeignKey(blank=True, db_column='resuelta_por', null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='alertas_resueltas', to=settings.AUTH_USER_MODEL)),
                ('insumo', models.ForeignKey(db_column='id_insumo', on_delete=django.db.models.deletion.RESTRICT, related_name='alertas', to='kotoduoapp.insumo')),
                ('trabajo', models.ForeignKey(blank=True, db_column='id_trabajo', null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='alertas_insumo', to='kotoduoapp.trabajo')),
            ],
            options={
                'verbose_name': 'Alerta de insumo',
                'verbose_name_plural': 'Alertas de insumo',
                'db_table': 'alerta_insumo',
                'ordering': ['-creada_en'],
            },
        ),
        migrations.CreateModel(
            name='TrabajoInsumo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('cantidad', models.DecimalField(decimal_places=2, max_digits=10, validators=[django.core.validators.MinValueValidator(0.01)])),
                ('insumo', models.ForeignKey(db_column='id_insumo', on_delete=django.db.models.deletion.RESTRICT, related_name='trabajos_asociados', to='kotoduoapp.insumo')),
                ('trabajo', models.ForeignKey(db_column='id_trabajo', on_delete=django.db.models.deletion.RESTRICT, related_name='insumos_requeridos', to='kotoduoapp.trabajo')),
            ],
            options={
                'verbose_name': 'Insumo por trabajo',
                'verbose_name_plural': 'Insumos por trabajo',
                'db_table': 'trabajo_insumo',
            },
        ),
        migrations.AddConstraint(
            model_name='etapaflujo',
            constraint=models.UniqueConstraint(fields=('tipo', 'orden'), name='uq_etapa_flujo_tipo_orden'),
        ),
        migrations.AddConstraint(
            model_name='etapaflujo',
            constraint=models.CheckConstraint(condition=models.Q(('orden__gt', 0)), name='chk_etapa_flujo_orden_positivo'),
        ),
        migrations.AddConstraint(
            model_name='trabajo',
            constraint=models.CheckConstraint(condition=models.Q(('cantidad__gt', 0)), name='chk_trabajo_cantidad_positiva'),
        ),
        migrations.AddConstraint(
            model_name='trabajo',
            constraint=models.CheckConstraint(condition=models.Q(('estado__in', ['DISENO_PENDIENTE', 'EN_PROCESO', 'DETENIDO', 'TERMINADO', 'CANCELADO'])), name='chk_trabajo_estado_valido'),
        ),
        migrations.AddConstraint(
            model_name='registroetapa',
            constraint=models.CheckConstraint(condition=models.Q(('termino__isnull', True), ('termino__gte', models.F('inicio')), _connector='OR'), name='chk_registro_etapa_termino_valido'),
        ),
        migrations.AddConstraint(
            model_name='archivo',
            constraint=models.CheckConstraint(condition=models.Q(('tipo__in', ['DISENO', 'FOTO', 'DOCUMENTO'])), name='chk_archivo_tipo_valido'),
        ),
        migrations.AddConstraint(
            model_name='archivo',
            constraint=models.CheckConstraint(condition=models.Q(('tamano_bytes__gt', 0), ('tamano_bytes__lte', 26214400)), name='chk_archivo_tamano_max_25mb'),
        ),
        migrations.AddConstraint(
            model_name='aprobaciondiseno',
            constraint=models.CheckConstraint(condition=models.Q(('resultado__in', ['APROBADO', 'RECHAZADO'])), name='chk_aprobacion_resultado_valido'),
        ),
        migrations.AddConstraint(
            model_name='aprobaciondiseno',
            constraint=models.CheckConstraint(condition=models.Q(('resultado', 'APROBADO'), models.Q(('observacion__isnull', False), models.Q(('observacion', ''), _negated=True)), _connector='OR'), name='chk_aprobacion_observacion_en_rechazo'),
        ),
        migrations.AddConstraint(
            model_name='alertainsumo',
            constraint=models.CheckConstraint(condition=models.Q(('estado__in', ['ACTIVA', 'RESUELTA'])), name='chk_alerta_insumo_estado_valido'),
        ),
        migrations.AddConstraint(
            model_name='alertainsumo',
            constraint=models.CheckConstraint(condition=models.Q(('estado', 'ACTIVA'), models.Q(('resuelta_por__isnull', False), ('resuelta_en__isnull', False)), _connector='OR'), name='chk_alerta_insumo_datos_resolucion'),
        ),
        migrations.AddConstraint(
            model_name='alertainsumo',
            constraint=models.UniqueConstraint(condition=models.Q(('estado', 'ACTIVA')), fields=('insumo',), name='uq_alerta_insumo_activa_unica'),
        ),
        migrations.AddConstraint(
            model_name='trabajoinsumo',
            constraint=models.UniqueConstraint(fields=('trabajo', 'insumo'), name='pk_trabajo_insumo'),
        ),
        migrations.AddConstraint(
            model_name='trabajoinsumo',
            constraint=models.CheckConstraint(condition=models.Q(('cantidad__gt', 0)), name='chk_trabajo_insumo_cantidad_positiva'),
        ),
    ]
