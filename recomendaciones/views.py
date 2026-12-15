"""
Views de la app recomendaciones:
  - RecomendarView: POST /api/recomendar/  → motor híbrido + explicaciones Gemini
  - CatalogoView:   POST /api/catalogo/    → catálogo completo ordenado por afinidad
  - ChatView:       POST /api/chat/        → asistente conversacional con Gemini
  - StatsView:      GET  /api/stats/       → métricas del catálogo para la portada
"""
import logging

from django.db.models import Count, Max, Min
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .gemini_explainer import chat_gemini, gemini_disponible, generar_explicaciones
from .ml_engine import recomendar, recomendar_catalogo

logger = logging.getLogger(__name__)

TIPOS_USO_VALIDOS = ['gaming', 'diseño', 'oficina', 'estudiante', 'programacion', 'multimedia']
TIPOS_EQUIPO_VALIDOS = ['laptop', 'pc_escritorio', 'ambos']
MAX_EXPLICACIONES = 8


def _añadir_explicaciones(resultados: list[dict], tipo_uso: str, activar: bool = True) -> str:
    if not activar or not resultados:
        return 'ninguna'
    top = resultados[:MAX_EXPLICACIONES]
    textos, fuente = generar_explicaciones(top, tipo_uso)
    for item, texto in zip(top, textos):
        item['explicacion'] = texto
    return fuente


class RecomendarView(APIView):
    """POST /api/recomendar/ — {presupuesto, tipo_uso, tipo_equipo, con_explicacion?}"""

    def post(self, request):
        data = request.data
        presupuesto = data.get('presupuesto')
        tipo_uso = str(data.get('tipo_uso', '')).lower().strip()
        tipo_equipo = str(data.get('tipo_equipo', 'ambos')).lower().strip()
        ubicacion = data.get('ubicacion')
        con_explicacion = data.get('con_explicacion', True) is not False

        errores = {}
        try:
            presupuesto = float(presupuesto)
            if presupuesto <= 0:
                errores['presupuesto'] = 'El presupuesto debe ser mayor a 0.'
        except (TypeError, ValueError):
            errores['presupuesto'] = 'Debe ser un número válido.'
        if tipo_uso not in TIPOS_USO_VALIDOS:
            errores['tipo_uso'] = f"Opciones válidas: {', '.join(TIPOS_USO_VALIDOS)}"
        if tipo_equipo not in TIPOS_EQUIPO_VALIDOS:
            errores['tipo_equipo'] = f"Opciones válidas: {', '.join(TIPOS_EQUIPO_VALIDOS)}"
        if errores:
            return Response({'errores': errores}, status=status.HTTP_400_BAD_REQUEST)

        try:
            resultados = recomendar(presupuesto, tipo_uso, tipo_equipo, ubicacion)
        except Exception as exc:
            logger.exception('Error en el motor de recomendaciones: %s', exc)
            return Response({'error': 'Error interno al procesar la recomendación.'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        fuente = _añadir_explicaciones(resultados, tipo_uso, con_explicacion)
        return Response({
            'total': len(resultados),
            'presupuesto': presupuesto,
            'moneda': 'PEN',
            'tipo_uso': tipo_uso,
            'tipo_equipo': tipo_equipo,
            'fuente_ia': fuente,
            'recomendaciones': resultados,
        })


class CatalogoView(APIView):
    """POST /api/catalogo/ — todo el catálogo ordenado por afinidad."""

    def post(self, request):
        data = request.data
        tipo_uso = str(data.get('tipo_uso', 'oficina')).lower().strip()
        tipo_equipo = str(data.get('tipo_equipo', 'ambos')).lower().strip()
        if tipo_uso not in TIPOS_USO_VALIDOS:
            tipo_uso = 'oficina'
        if tipo_equipo not in TIPOS_EQUIPO_VALIDOS:
            tipo_equipo = 'ambos'

        try:
            resultados = recomendar_catalogo(tipo_uso, tipo_equipo)
        except Exception as exc:
            logger.exception('Error al obtener catálogo: %s', exc)
            return Response({'error': 'Error interno al obtener el catálogo.'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        fuente = _añadir_explicaciones(resultados, tipo_uso, data.get('con_explicacion', False) is True)
        return Response({
            'total': len(resultados),
            'moneda': 'PEN',
            'tipo_uso': tipo_uso,
            'tipo_equipo': tipo_equipo,
            'fuente_ia': fuente,
            'recomendaciones': resultados,
        })


class ChatView(APIView):
    """
    POST /api/chat/
    {
        "mensaje": "¿Qué laptop me recomiendas para programar?",
        "tipo_uso": "programacion",          // opcional
        "tipo_equipo": "laptop",             // opcional
        "historial": [{"rol": "user"|"bot", "texto": "..."}],  // opcional
        "equipos": [...]                     // opcional: si falta se usa el catálogo
    }
    """

    def post(self, request):
        data = request.data
        mensaje = str(data.get('mensaje', '')).strip()
        if not mensaje:
            return Response({'error': 'El campo "mensaje" es requerido.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(mensaje) > 1500:
            return Response({'error': 'El mensaje es demasiado largo.'}, status=status.HTTP_400_BAD_REQUEST)

        tipo_uso = str(data.get('tipo_uso') or 'general').strip()
        tipo_equipo = str(data.get('tipo_equipo') or 'ambos').strip()
        equipos = data.get('equipos') or []
        if not equipos:
            try:
                equipos = recomendar_catalogo(
                    tipo_uso if tipo_uso in TIPOS_USO_VALIDOS else 'oficina',
                    tipo_equipo if tipo_equipo in TIPOS_EQUIPO_VALIDOS else 'ambos',
                )
            except Exception as exc:
                logger.error('No se pudo cargar el catálogo para el chat: %s', exc)

        respuesta, fuente = chat_gemini(mensaje, tipo_uso, tipo_equipo, equipos, data.get('historial'))
        return Response({'respuesta': respuesta, 'fuente_ia': fuente})


class StatsView(APIView):
    """GET /api/stats/ — métricas del catálogo para la portada."""

    def get(self, request):
        from equipos.models import Equipo

        agregados = Equipo.objects.aggregate(minimo=Min('precio'), maximo=Max('precio'))
        por_tipo = dict(Equipo.objects.values_list('tipo').annotate(n=Count('id')))
        return Response({
            'total_equipos': sum(por_tipo.values()),
            'laptops': por_tipo.get('laptop', 0),
            'pcs': por_tipo.get('pc_escritorio', 0),
            'marcas': Equipo.objects.values('marca').distinct().count(),
            'precio_min': float(agregados['minimo'] or 0),
            'precio_max': float(agregados['maximo'] or 0),
            'moneda': 'PEN',
            'gemini': gemini_disponible(),
        })
