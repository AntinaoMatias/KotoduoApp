# KotoduoApp — Sistema de Gestión y Trazabilidad de Producción

Aplicación web desarrollada para Kotoduo (empresa de diseño gráfico y textil) con el objetivo de centralizar el flujo operativo de las órdenes de trabajo (`OT-AAAA-NNNN`), brindar visibilidad en tiempo real del avance por área y garantizar la trazabilidad mediante auditoría inmutable y validación formal de diseños antes de ingresar a taller.

---

## Tabla de Contenidos
1. [Características Principales](#características-principales)
2. [Stack Tecnológico y Arquitectura](#stack-tecnológico-y-arquitectura)
3. [Roles y Permisos](#roles-y-permisos)
4. [Controles de Seguridad Implementados](#controles-de-seguridad-implementados)
5. [Requisitos Previos](#requisitos-previos)
6. [Instalación y Puesta en Marcha](#instalación-y-puesta-en-marcha)
7. [Ejecución de Pruebas Automatizadas](#ejecución-de-pruebas-automatizadas)
8. [Estructura del Proyecto](#estructura-del-proyecto)
9. [Autores](#autores)

---

## Características Principales

* **Gestión de Órdenes de Trabajo (`UI-02`, `UI-04`):** Registro estandarizado con código correlativo anual (`OT-AAAA-NNNN`), fecha de compromiso, asociación de insumos y carga segura de archivos gráficos.
* **Control de Flujo y Etapas (`UI-03`):** Avance secuencial por áreas operativas, detención con motivo obligatorio, reanudación de trabajos y reasignación de responsables.
* **Aprobación Formal de Diseño (`UI-05`):** Bloqueo automático del avance a producción hasta que el arte cuente con visto bueno formal; rechazo con observación obligatoria.
* **Alertas de Insumos Críticos (`UI-06`):** Reporte rápido de quiebres de stock o niveles críticos asociados o no a una orden, con prevención de alertas activas duplicadas.
* **Tablero Global y Administración (`UI-07`):** Indicadores operativos (en curso, detenidas, atrasadas, terminadas), vista Kanban, gestión de usuarios y bitácora de auditoría.
* **Diseño Responsivo:** Adaptado desde resoluciones móviles de `360 px` hasta escritorio.

---

## Stack Tecnológico y Arquitectura

El sistema está construido bajo una arquitectura monolítica por capas siguiendo el patrón **MTV (Model-Template-View)** de Django:

* **Backend:** Python `3.13.2` + Django `6.1.3`
* **Frontend:** Django Templates + Tailwind CSS + JavaScript Vanilla
* **Base de Datos:** MariaDB `11.4.9` (Motor `InnoDB`, codificación `utf8mb4`)
* **Conector BD:** `PyMySQL` `1.2.4`
* **Seguridad y Configuración:** `argon2-cffi` `25.1.0`, `python-decouple` `3.8`
* **API / Serialización (preparado):** `djangorestframework` `3.18.3`

---

## Roles y Permisos

El acceso y las acciones están restringidos en el servidor según la matriz de perfil y área operativa:

1. **Administrador:** Control total del sistema, gestión de cuentas, flujos de trabajo y supervisión global.
2. **Encargada de Producción:** Aprobación/rechazo de diseños, reasignación de responsables, resolución de alertas de insumos y supervisión del tablero Kanban.
3. **Vendedor:** Creación de órdenes de trabajo y consulta de estado.
4. **Operario:** Visualización de órdenes, avance y detención/reanudación de etapas exclusivamente dentro de su área asignada, y reporte de insumos críticos.

---

## Controles de Seguridad Implementados

El desarrollo incorpora controles alineados con **OWASP ASVS** y **OWASP Top 10**:

* **Autenticación y Sesiones:** Contraseñas cifradas con **Argon2id** (mínimo 12 caracteres), bloqueo automático por 15 minutos tras 5 intentos fallidos, cookies `HttpOnly` + `SameSite` y expiración por inactividad a los 30 minutos.
* **Protección de Archivos:** Validación por extensión y firma binaria (*magic bytes*) para `.pdf`, `.png`, `.jpg`, `.jpeg`, `.svg` (sanitizado contra scripts) y `.ai` (máx. 25 MB). Almacenamiento privado con nombres `UUID`, verificación de integridad `SHA-256` y descarga mediante **enlaces firmados temporales de 5 minutos** ligados al usuario.
* **Integridad y Auditoría Inmutable:** Base de datos en Tercera Forma Normal (3FN) con claves foráneas `ON DELETE RESTRICT`, control de concurrencia optimista mediante versionamiento (`HTTP 409`) y *triggers* SQL en MariaDB que impiden operaciones `UPDATE` o `DELETE` sobre `evento_auditoria`.
* **Minimización de Datos:** Lista blanca estricta de campos permitidos (`HTTP 400` ante campos extra) que excluye montos financieros y datos de contacto de clientes.

---

## Requisitos Previos

* **Python 3.13+**
* **Git**
* **WampServer** (o servidor MariaDB 11.4+ / MySQL con soporte `InnoDB`)
* Conexión a internet en el navegador (para carga de Tailwind CSS e Inter Font vía CDN)

---

## Instalación y Puesta en Marcha

Sigue estos pasos para desplegar el entorno local de desarrollo:

### 1. Clonar el repositorio
```bash
git clone https://github.com/AntinaoMatias/KotoduoApp.git
cd KotoduoApp
```

### 2. Crear y activar el entorno virtual
En Windows:
```bash
python -m venv venv
venv\Scripts\activate
```
En Linux/macOS:
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Instalar dependencias
```bash
pip install -r requirements.txt
```

### 4. Configurar la base de datos en MariaDB
Iniciar WampServer (verificar puerto de MariaDB, por defecto `3307`), abrir **phpMyAdmin** como `root` y ejecutar:
```sql
CREATE DATABASE kotoduo CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'kotoduo_user'@'127.0.0.1' IDENTIFIED BY 'tu_clave_segura';
GRANT ALL PRIVILEGES ON kotoduo.* TO 'kotoduo_user'@'127.0.0.1';
GRANT ALL PRIVILEGES ON test_kotoduo.* TO 'kotoduo_user'@'127.0.0.1';
FLUSH PRIVILEGES;
```

### 5. Configurar variables de entorno
Copiar la plantilla `.env.example` a `.env` y completar los parámetros (sin comillas ni espacios alrededor del `=`):
```bash
copy .env.example .env
```
Ejemplo de contenido de `.env`:
```env
SECRET_KEY=cambia-esta-clave-por-una-cadena-aleatoria-larga
DEBUG=True
ALLOWED_HOSTS=127.0.0.1,localhost
DB_ENGINE=django.db.backends.mysql
DB_NAME=kotoduo
DB_USER=kotoduo_user
DB_PASSWORD=tu_clave_segura
DB_HOST=127.0.0.1
DB_PORT=3307
```

### 6. Aplicar migraciones y triggers de base de datos
```bash
python manage.py migrate
```

### 7. Cargar datos iniciales y configurar contraseñas
```bash
python manage.py loaddata datos_prueba
python manage.py createsuperuser
```
*(Opcional)* Asignar contraseñas válidas a los usuarios del fixture de prueba:
```bash
python manage.py changepassword admin.kotoduo
python manage.py changepassword berny
python manage.py changepassword koto
python manage.py changepassword bianca.bordado
```

### 8. Iniciar el servidor de desarrollo
```bash
python manage.py runserver
```
Acceder desde el navegador a: **`http://127.0.0.1:8000`**

---

## Ejecución de Pruebas Automatizadas

El proyecto cuenta con una batería de **47 pruebas automatizadas** (unitarias, integración, seguridad y concurrencia) que cubren 22 casos del plan de pruebas (`CP-01` a `CP-18` y `CP-23` a `CP-26`):

```bash
python manage.py test kotoduoapp -v 2
```
*(Nota: Las pruebas crean y destruyen automáticamente la base de datos temporal `test_kotoduo` en MariaDB).*

---

## Estructura del Proyecto

```text
KotoduoApp/
├── core/                  # Configuración global, settings, URLs raíz y WSGI/ASGI
├── kotoduoapp/            # Aplicación principal con lógica de negocio
│   ├── fixtures/          # Datos iniciales de prueba (datos_prueba.json)
│   ├── migrations/        # Migraciones de esquema y triggers SQL de auditoría
│   ├── static/            # Archivos estáticos (CSS, JS, logotipos)
│   ├── templates/         # Plantillas HTML (base.html y vistas UI-01 a UI-07)
│   ├── admin.py           # Configuración del panel técnico con auditoría
│   ├── models.py          # Modelos relacionales (13 entidades en 3FN)
│   ├── serializers.py     # Serializadores DRF preparados para API REST
│   ├── tests.py           # Suite de 47 pruebas automatizadas
│   ├── urls.py            # Rutas agrupadas por interfaz (UI-01 a UI-07)
│   └── views.py           # Controladores, validación de archivos y matriz RBAC
├── .env.example           # Plantilla de variables de entorno
├── manage.py              # Utilidad de línea de comandos de Django
├── README.md              # Documentación del repositorio
└── requirements.txt       # Dependencias del proyecto
```

---

## Autores

* **Matías Antinao** — Arquitectura inicial, modelado de base de datos (3FN), autenticación y desarrollo de interfaces/vistas (`UI-01` a `UI-07`).
* **Renato Álvarez** — Integración de panel administrativo, serializadores, configuración de entorno/MariaDB, automatización de pruebas y corrección de defectos.

---
*Proyecto Integrado — Carrera Técnico Analista Programador, INACAP Sede Temuco.*