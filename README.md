# ⚙️ LaptopAI — Backend

API REST con **Django 5** y **Django REST Framework** que recomienda laptops y PCs con un motor híbrido de puntuación, explica cada recomendación con **Google Gemini** y ofrece un asistente conversacional (Panda) especializado en hardware.

---

## 🛠️ Tecnologías

- **Python 3.12**, Django 5, Django REST Framework
- **scikit-learn** — similitud TF-IDF entre las especificaciones y el perfil de uso
- **google-genai** — SDK oficial de Gemini (modelo por defecto `gemini-3.5-flash-lite`)
- **SQLite** (cargado en cada despliegue) o **PostgreSQL**
- **Gunicorn + WhiteNoise**, desplegado en **Render**

---

## 🤖 Motor de recomendación (`ml_engine.py`)

Puntuación híbrida, ponderada según el perfil (`gaming`, `diseño`, `programacion`, `oficina`, `estudiante`, `multimedia`):

1. **Componentes (0-100):** CPU, GPU (tabla de rendimiento), RAM y almacenamiento, con pesos distintos por perfil.
2. **Afinidad TF-IDF:** similitud coseno entre la ficha técnica y el perfil.
3. **Relación precio-valor:** en los perfiles económicos (oficina, estudiante) se premia gastar menos.

Cada resultado incluye `porcentaje_beneficio` y un `desglose` por componente para que el frontend explique la puntuación.

---

## 💬 Integración con Gemini (`gemini_explainer.py`)

Prácticas aplicadas al integrar el LLM:

- **Rol y alcance explícitos:** Panda es un analista tecnológico; rechaza con amabilidad los temas ajenos a hardware y los intentos de cambiar sus reglas.
- **Prompt estructurado con etiquetas XML** (`<alcance>`, `<como_responder>`, `<formato>`, `<ejemplos>`, `<catalogo>`): instrucciones fijas primero y datos variables al final.
- **Ejemplos (*few-shot*)** con casos límite (pregunta fuera de tema, intento de saltarse las reglas).
- **Lo determinista lo hace el código:** el presupuesto se detecta con expresiones regulares y el catálogo llega al modelo ya separado en *dentro* y *fuera* del presupuesto.
- **Historial multi-turno saneado:** empieza por el usuario, roles alternos y solo los últimos 10 turnos.
- **Salida estructurada** (JSON con esquema) para las explicaciones de las tarjetas, en una sola llamada para toda la lista.
- **Resiliencia:** reintento con modelos de respaldo ante errores 404/429/503 y respuestas locales si Gemini no está disponible.
- **Evaluación del prompt:** `python manage.py evaluar_chat [--juez] [--tipo …]` ejecuta 12 casos de prueba con un calificador por código y, opcionalmente, un modelo como juez.

---

## 🔌 Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/health/` | Estado del servicio |
| GET | `/api/stats/` | Métricas del catálogo (total, marcas, rango de precios) |
| POST | `/api/recomendar/` | `{tipo_uso, tipo_equipo, presupuesto}` → ranking con explicaciones |
| POST | `/api/catalogo/` | Catálogo puntuado para un perfil |
| POST | `/api/chat/` | `{mensaje, historial?, tipo_uso?, tipo_equipo?}` → respuesta de Panda |

---

## 🚀 Puesta en marcha

```bash
python -m venv .venv && .venv/Scripts/activate   # Windows
pip install -r requirements.txt
cp .env.example .env                               # añade GEMINI_API_KEY
python manage.py migrate
python manage.py cargar_catalogo                   # carga los 49 equipos reales
python manage.py runserver
```

### Variables de entorno

| Variable | Uso |
|---|---|
| `SECRET_KEY` | Clave de Django |
| `DEBUG` | `False` por defecto |
| `USE_SQLITE` | `True` para usar SQLite |
| `GEMINI_API_KEY` | Clave de Google AI Studio (sin ella el chat usa el modo básico) |
| `GEMINI_MODEL` | Modelo de Gemini (por defecto `gemini-3.5-flash-lite`) |
| `FRONTEND_URL` | Origen permitido por CORS |

---

## ☁️ Despliegue (Render)

`render.yaml` instala dependencias, recolecta estáticos, migra y ejecuta `cargar_catalogo` en cada build, de modo que el servicio no depende de una base de datos externa. Configura `GEMINI_API_KEY` en el panel de Render.
