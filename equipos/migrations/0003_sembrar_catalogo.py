"""
Siembra el catálogo real (ml_real_data.json) al migrar.

`migrate` corre en cada build de Render, así que la base nunca queda vacía
aunque el comando de build no incluya `cargar_catalogo`. Es idempotente.
"""
from django.core.management import call_command
from django.db import migrations


def sembrar(apps, schema_editor):
    call_command('cargar_catalogo', verbosity=0)


class Migration(migrations.Migration):

    dependencies = [
        ('equipos', '0002_equipo_imagen_url_alter_equipo_enlace_compra_and_more'),
    ]

    operations = [
        migrations.RunPython(sembrar, migrations.RunPython.noop),
    ]
