from django.db import migrations

TRIGGERS = [
    ("trg_auditoria_no_update", "UPDATE"),
    ("trg_auditoria_no_delete", "DELETE"),
]


def crear_triggers(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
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
    atomic = False

    dependencies = [
        ("kotoduoapp", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(crear_triggers, borrar_triggers),
    ]
