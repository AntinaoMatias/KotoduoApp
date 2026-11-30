"""
Auditoría inmutable a nivel de BASE DE DATOS (RNF-05 / SEG-12 / CP-17).

Crea dos triggers en MariaDB/MySQL que rechazan cualquier UPDATE o DELETE sobre
evento_auditoria, venga de Django, de phpMyAdmin o de SQL directo.
En otros motores (por ejemplo SQLite) no hace nada.
"""
from django.db import migrations

TRIGGERS = [
    ("trg_auditoria_no_update", "UPDATE"),
    ("trg_auditoria_no_delete", "DELETE"),
]


def crear_triggers(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":  # MariaDB también se reporta como "mysql"
        return
    for nombre, operacion in TRIGGERS:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {nombre}")
        schema_editor.execute(
            f"CREATE TRIGGER {nombre} BEFORE {operacion} ON evento_auditoria FOR EACH ROW "
            f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'evento_auditoria es inmutable: {operacion} no permitido'"
        )


def borrar_triggers(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    for nombre, _ in TRIGGERS:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {nombre}")


class Migration(migrations.Migration):
    # MariaDB/MySQL no permite DDL (CREATE TRIGGER) dentro de una transacción
    atomic = False

    dependencies = [
        ("kotoduoapp", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(crear_triggers, borrar_triggers),
    ]
