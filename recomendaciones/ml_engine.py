"""
Motor de recomendaciones híbrido.

Funciones principales:
    recomendar(presupuesto, tipo_uso, tipo_equipo, ubicacion) -> list[dict]
    recomendar_catalogo(tipo_uso, tipo_equipo)               -> list[dict]

Algoritmo (puntuación 0-100):
    1. Filtra equipos por presupuesto, tipo de equipo y ubicación.
    2. Puntúa cada componente (CPU, GPU, RAM, almacenamiento) con heurísticas
       de rendimiento y los pondera según el perfil de uso.
    3. Calcula la similitud semántica TF-IDF + coseno entre el perfil de uso
       y la ficha técnica del equipo.
    4. Añade un factor de valor (cuánto aprovecha el presupuesto).
    5. Combina todo en un score final y devuelve el desglose para que el
       frontend pueda explicar *por qué* se recomienda cada equipo.
"""
import logging
import re
from decimal import Decimal
from typing import Literal

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

logger = logging.getLogger(__name__)

# ── Perfiles de uso: palabras clave (TF-IDF) ─────────────────────────────────
PERFILES_USO = {
    'gaming': (
        'gaming juegos tarjeta gráfica GPU dedicada NVIDIA GeForce RTX GTX RX rendimiento '
        'alto fps 144hz procesador potente HX RAM 16GB 32GB SSD rápido'
    ),
    'diseño': (
        'diseño gráfico edición video color pantalla OLED IPS resolución alta '
        'RAM 16GB 32GB procesador rápido GPU dedicada RTX SSD creativo Adobe'
    ),
    'oficina': (
        'oficina trabajo productividad Word Excel ligero batería portátil '
        'empresarial ThinkPad ProBook económico procesador eficiente SSD'
    ),
    'estudiante': (
        'estudiante universidad portátil ligero económico batería '
        'videoconferencia Zoom Teams duradero SSD 8GB 16GB'
    ),
    'programacion': (
        'programación desarrollo software IDE compilar RAM 16GB 32GB '
        'procesador rápido núcleos SSD pantalla grande Linux Docker virtualización'
    ),
    'multimedia': (
        'multimedia entretenimiento streaming pantalla grande OLED sonido '
        'full HD 4K gráficos batería cámara web'
    ),
}

# ── Pesos de cada componente por perfil (suman 1.0) ──────────────────────────
PESOS = {
    'gaming':       {'gpu': 0.45, 'cpu': 0.25, 'ram': 0.18, 'almacenamiento': 0.12},
    'diseño':       {'gpu': 0.30, 'cpu': 0.30, 'ram': 0.27, 'almacenamiento': 0.13},
    'programacion': {'gpu': 0.08, 'cpu': 0.40, 'ram': 0.35, 'almacenamiento': 0.17},
    'oficina':      {'gpu': 0.05, 'cpu': 0.40, 'ram': 0.30, 'almacenamiento': 0.25},
    'estudiante':   {'gpu': 0.10, 'cpu': 0.35, 'ram': 0.30, 'almacenamiento': 0.25},
    'multimedia':   {'gpu': 0.25, 'cpu': 0.30, 'ram': 0.25, 'almacenamiento': 0.20},
}

# Cuánto pesa el precio en el score final por perfil (el resto es hardware + TF-IDF)
PESO_VALOR = {
    'gaming': 0.10, 'diseño': 0.10, 'programacion': 0.12,
    'oficina': 0.32, 'estudiante': 0.35, 'multimedia': 0.15,
}
PESO_TFIDF = 0.12


# ══════════════════════════════════════════════════════════════════════════════
# Puntuación de componentes (0-100)
# ══════════════════════════════════════════════════════════════════════════════
def puntuar_cpu(procesador: str) -> int:
    p = (procesador or '').lower()

    apple = re.search(r'\bm([1-4])\b', p)
    if 'apple' in p and apple:
        return {1: 68, 2: 76, 3: 85, 4: 92}[int(apple.group(1))]

    base = 50
    if re.search(r'i9|ryzen 9|ultra 9', p):
        base = 88
    elif re.search(r'i7|ryzen 7|ultra 7', p):
        base = 76
    elif re.search(r'i5|ryzen 5|ultra 5', p):
        base = 62
    elif re.search(r'i3|ryzen 3', p):
        base = 42

    modelo = re.search(r'(\d{4,5})([a-z]{0,2})\b', p)
    if modelo:
        numero, sufijo = modelo.group(1), modelo.group(2)
        if sufijo == 'hx' or sufijo == 'k':
            base += 10
        elif sufijo in ('h', 'hs'):
            base += 5
        elif sufijo == 'u':
            base -= 6
        elif sufijo in ('g', 'gt'):
            base -= 3
        # Generaciones Intel antiguas (4.ª–10.ª) rinden bastante menos
        if 'intel' in p and 'ultra' not in p:
            gen = int(numero[:2]) if len(numero) == 5 else int(numero[0])
            if gen <= 7:
                base -= 22
            elif gen <= 10:
                base -= 10
    if 'ultra' in p and re.search(r'-1\d\dh\b', p):
        base += 6
    return int(max(20, min(100, base)))


GPU_TABLA = [
    (r'rtx\s*4090', 100), (r'rtx\s*4080', 95), (r'rtx\s*3080', 86), (r'rtx\s*4070', 88),
    (r'rtx\s*3070', 80), (r'rtx\s*4060', 80), (r'rtx\s*4050', 72), (r'rtx\s*3060', 72),
    (r'rtx\s*3050', 60), (r'rtx\s*2050', 48), (r'gtx\s*1660', 50), (r'gtx\s*1650', 42),
    (r'rx\s*7[6-9]00', 82), (r'rx\s*6[6-9]00', 72),
    (r'm4.*gpu', 66), (r'm3.*gpu', 58), (r'm2.*gpu', 50), (r'm1.*gpu', 42),
    (r'arc', 38), (r'iris xe', 28), (r'radeon.*(vega|graphics)|vega', 25),
    (r'uhd|hd graphics', 14),
]


def puntuar_gpu(gpu: str) -> int:
    g = (gpu or '').lower()
    for patron, puntos in GPU_TABLA:
        if re.search(patron, g):
            return puntos
    if any(k in g for k in ('rtx', 'geforce', 'radeon rx')):
        return 65
    return 18


def puntuar_ram(ram_gb: int) -> int:
    ram = int(ram_gb or 0)
    if ram >= 64:
        return 100
    if ram >= 32:
        return 94
    if ram >= 24:
        return 84
    if ram >= 16:
        return 72
    if ram >= 12:
        return 56
    if ram >= 8:
        return 40
    return 22


def puntuar_almacenamiento(texto: str) -> int:
    t = (texto or '').lower().replace(' ', '')
    tb = re.search(r'(\d+(?:\.\d+)?)tb', t)
    gb = re.search(r'(\d+)gb', t)
    capacidad = float(tb.group(1)) * 1024 if tb else float(gb.group(1)) if gb else 256
    if capacidad >= 2048:
        puntos = 100
    elif capacidad >= 1024:
        puntos = 88
    elif capacidad >= 512:
        puntos = 70
    elif capacidad >= 256:
        puntos = 48
    else:
        puntos = 30
    if 'ssd' not in t and 'nvme' not in t:
        puntos = int(puntos * 0.55)
    return puntos


PERFILES_ECONOMICOS = {'oficina', 'estudiante'}


def puntuar_valor(precio: float, presupuesto: float | None, tipo_uso: str = '') -> int:
    """
    Perfiles exigentes: premia aprovechar el presupuesto (más potencia).
    Perfiles económicos: premia ahorrar, porque pagar más rara vez aporta.
    """
    if not presupuesto:
        return 70
    ratio = precio / presupuesto
    if ratio > 1:
        return 0
    if tipo_uso in PERFILES_ECONOMICOS:
        return int(100 - ratio * 65)             # 0.3 → 80, 1.0 → 35
    if ratio >= 0.6:
        return int(100 - (ratio - 0.6) * 60)   # 0.6 → 100, 1.0 → 76
    return int(70 + ratio * 50)                # barato pero quizá corto


def etiqueta_para(score: int) -> str:
    if score >= 85:
        return 'Coincidencia excelente'
    if score >= 72:
        return 'Muy recomendable'
    if score >= 60:
        return 'Buena opción'
    return 'Alternativa económica'


# ══════════════════════════════════════════════════════════════════════════════
# Motor
# ══════════════════════════════════════════════════════════════════════════════
def _texto_equipo(equipo) -> str:
    partes = [
        equipo.marca, equipo.modelo, equipo.procesador, f'{equipo.memoria_ram}GB RAM',
        equipo.almacenamiento, equipo.tarjeta_grafica or '', equipo.tipo,
    ]
    if equipo.tamanio_pantalla:
        partes.append(f'{equipo.tamanio_pantalla} pulgadas')
    return ' '.join(str(p) for p in partes if p)


def _similitud_tfidf(equipos, tipo_uso: str) -> np.ndarray:
    query = PERFILES_USO.get(tipo_uso, tipo_uso)
    corpus = [query] + [_texto_equipo(e) for e in equipos]
    vectorizer = TfidfVectorizer(analyzer='word', ngram_range=(1, 2), sublinear_tf=True)
    matriz = vectorizer.fit_transform(corpus)
    scores = cosine_similarity(matriz[0], matriz[1:]).flatten()
    maximo = float(scores.max()) if len(scores) and scores.max() > 0 else 1.0
    return scores / maximo


def _enlace(equipo) -> str:
    enlace = equipo.enlace_compra or ''
    if enlace.startswith('http') and 'MPE-' not in enlace:
        return enlace
    marca = '' if equipo.marca.lower() in equipo.modelo.lower() or 'custom' in equipo.marca.lower() else equipo.marca
    slug = re.sub(r'[^a-z0-9]+', '-', f'{marca} {equipo.modelo}'.strip().lower()).strip('-')
    return f'https://listado.mercadolibre.com.pe/{slug}'


def _puntuar(equipos, tipo_uso: str, presupuesto: float | None) -> list[dict]:
    pesos = PESOS.get(tipo_uso, PESOS['oficina'])
    peso_valor = PESO_VALOR.get(tipo_uso, 0.15)
    peso_hw = 1 - peso_valor - PESO_TFIDF
    similitudes = _similitud_tfidf(equipos, tipo_uso)

    resultados = []
    for equipo, sim in zip(equipos, similitudes):
        precio = float(equipo.precio)
        desglose = {
            'cpu': puntuar_cpu(equipo.procesador),
            'gpu': puntuar_gpu(equipo.tarjeta_grafica),
            'ram': puntuar_ram(equipo.memoria_ram),
            'almacenamiento': puntuar_almacenamiento(equipo.almacenamiento),
        }
        hardware = sum(desglose[k] * w for k, w in pesos.items())
        valor = puntuar_valor(precio, presupuesto, tipo_uso)
        afinidad = float(sim) * 100
        score = int(round(hardware * peso_hw + afinidad * PESO_TFIDF + valor * peso_valor))
        score = max(0, min(99, score))

        resultados.append({
            'id': equipo.id,
            'tipo': equipo.tipo,
            'marca': equipo.marca,
            'modelo': equipo.modelo,
            'procesador': equipo.procesador,
            'memoria_ram': equipo.memoria_ram,
            'almacenamiento': equipo.almacenamiento,
            'tarjeta_grafica': equipo.tarjeta_grafica,
            'tamanio_pantalla': equipo.tamanio_pantalla,
            'precio': precio,
            'moneda': 'PEN',
            'tienda': equipo.tienda,
            'enlace_compra': _enlace(equipo),
            'imagen_url': equipo.imagen_url or None,
            'ciudad': equipo.ciudad,
            'departamento': equipo.departamento,
            'score_afinidad': round(float(sim), 4),
            'porcentaje_beneficio': score,
            'etiqueta_beneficio': etiqueta_para(score),
            'desglose': {**desglose, 'valor': valor, 'afinidad': int(round(afinidad))},
            'ahorro': round(max(0.0, (presupuesto or 0) - precio), 2) if presupuesto else 0,
            'explicacion': None,
        })

    resultados.sort(key=lambda r: (r['porcentaje_beneficio'], -r['precio']), reverse=True)
    return resultados


def recomendar(
    presupuesto: float,
    tipo_uso: str,
    tipo_equipo: Literal['laptop', 'pc_escritorio', 'ambos'] = 'ambos',
    ubicacion: dict | None = None,
    top_n: int = 12,
) -> list[dict]:
    """Recomienda equipos dentro del presupuesto (en soles, PEN)."""
    from equipos.models import Equipo

    qs = Equipo.objects.filter(precio__lte=Decimal(str(presupuesto)))
    if tipo_equipo != 'ambos':
        qs = qs.filter(tipo=tipo_equipo)
    if ubicacion:
        ciudad = (ubicacion.get('ciudad') or '').strip()
        departamento = (ubicacion.get('departamento') or '').strip()
        if ciudad:
            qs = qs.filter(ciudad__icontains=ciudad)
        elif departamento:
            qs = qs.filter(departamento__icontains=departamento)

    equipos = list(qs)
    if not equipos:
        logger.info('Sin equipos para presupuesto=%.0f tipo=%s', presupuesto, tipo_equipo)
        return []
    return _puntuar(equipos, tipo_uso, presupuesto)[:top_n]


def recomendar_catalogo(
    tipo_uso: str,
    tipo_equipo: Literal['laptop', 'pc_escritorio', 'ambos'] = 'ambos',
    top_n: int = 60,
) -> list[dict]:
    """Todo el catálogo ordenado por afinidad, sin filtro de presupuesto."""
    from equipos.models import Equipo

    qs = Equipo.objects.all()
    if tipo_equipo != 'ambos':
        qs = qs.filter(tipo=tipo_equipo)
    equipos = list(qs)
    if not equipos:
        return []
    return _puntuar(equipos, tipo_uso, None)[:top_n]
