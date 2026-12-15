"""
Carga (o actualiza) el catálogo real de equipos desde equipos/scraping/ml_real_data.json.

Es idempotente: puede ejecutarse en cada despliegue sin duplicar registros.

Uso:
    python manage.py cargar_catalogo
    python manage.py cargar_catalogo --limpiar   # borra el catálogo antes de cargar
"""
import json
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from equipos.models import Equipo

DATA_PATH = Path(__file__).resolve().parents[2] / 'scraping' / 'ml_real_data.json'

TIPOS = {
    'laptops': 'laptop',
    'pc_escritorio': 'pc_escritorio',
}


class Command(BaseCommand):
    help = 'Carga el catálogo real de laptops y PCs desde ml_real_data.json'

    def add_arguments(self, parser):
        parser.add_argument('--limpiar', action='store_true', help='Elimina los equipos existentes antes de cargar.')

    @transaction.atomic
    def handle(self, *args, **options):
        if not DATA_PATH.exists():
            self.stderr.write(self.style.ERROR(f'No se encontró {DATA_PATH}'))
            return

        data = json.loads(DATA_PATH.read_text(encoding='utf-8'))

        if options['limpiar']:
            borrados, _ = Equipo.objects.all().delete()
            self.stdout.write(f'Eliminados {borrados} registros previos.')

        creados = actualizados = 0
        for clave, tipo in TIPOS.items():
            for item in data.get(clave, []):
                marca = (item.get('marca') or 'Genérico').strip()
                modelo = (item.get('modelo') or item.get('title') or 'Equipo').strip()
                _, creado = Equipo.objects.update_or_create(
                    marca=marca,
                    modelo=modelo,
                    tienda='Mercado Libre',
                    defaults={
                        'tipo': tipo,
                        'procesador': item.get('procesador') or 'N/D',
                        'memoria_ram': int(item.get('memoria_ram') or 8),
                        'almacenamiento': item.get('almacenamiento') or 'N/D',
                        'tarjeta_grafica': item.get('tarjeta_grafica') or 'Integrada',
                        'tamanio_pantalla': item.get('tamanio_pantalla'),
                        'precio': Decimal(str(item.get('price') or 0)),
                        'enlace_compra': item.get('permalink') or 'https://www.mercadolibre.com.pe',
                        'imagen_url': item.get('thumbnail') or None,
                        'ciudad': item.get('seller_city') or 'Lima',
                        'departamento': item.get('seller_state') or 'Lima',
                    },
                )
                if creado:
                    creados += 1
                else:
                    actualizados += 1

        total = Equipo.objects.count()
        self.stdout.write(self.style.SUCCESS(
            f'Catálogo listo: {creados} creados, {actualizados} actualizados, {total} equipos en total.'
        ))
