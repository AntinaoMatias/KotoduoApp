
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('kotoduoapp', '0002_auditoria_inmutable'),
    ]

    operations = [
        migrations.AddField(
            model_name='alertainsumo',
            name='urgencia',
            field=models.CharField(choices=[('STOCK_BAJO', 'Stock bajo'), ('AGOTADO', 'Agotado')], default='AGOTADO', max_length=15),
        ),
    ]
