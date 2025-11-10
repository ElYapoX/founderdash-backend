# FounderDash API 🚀

[![Python](https://img.shields.io/badge/Python-3.11+-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-5.x-green?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Django REST Framework](https://img.shields.io/badge/DRF-3.x-red)](https://www.django-rest-framework.org/)
[![Celery](https://img.shields.io/badge/Celery-5.x-brightgreen?logo=celery)](https://docs.celeryq.dev/)
[![Vue.js](https://img.shields.io/badge/Frontend-Vue.js-brightgreen?logo=vue.js)](https://vuejs.org/)

Bienvenido al backend de **FounderDash**, una potente API RESTful construida con Django y Django Rest Framework. Este servicio actúa como el cerebro de la aplicación, manejando la lógica de negocio, el procesamiento de datos asíncrono y el análisis de métricas SaaS.

Este proyecto es la contraparte del [**FounderDash Frontend (Vue.js)**](https://github.com/ElYapoX/founderdash-frontend.git).

---

## ✨ Características Principales

*   **API RESTful Completa:** Endpoints para la gestión de usuarios, reportes, transacciones, categorías, reglas y más.
*   **Autenticación Segura:** Implementación de Tokens JWT (Access + Refresh) con rotación para una seguridad robusta.
*   **Procesamiento Asíncrono:** Uso de **Celery** y **Redis** para procesar archivos CSV pesados y sincronizaciones de API en segundo plano, sin bloquear al usuario.
*   **Motor de Métricas SaaS:** Lógica de negocio avanzada para calcular automáticamente métricas clave como:
    *   Ingreso Mensual Recurrente (MRR)
    *   Tasa de Abandono (Churn Rate)
    *   Movimiento de MRR (Nuevo, Expansión, Contracción, Abandono)
    *   Valor de Vida del Cliente (LTV)
*   **Integración con APIs Externas:** Flujo OAuth2 completo y seguro para conectar cuentas de **Stripe** y sincronizar datos.
*   **Sistema de Alertas Proactivo:** Tareas periódicas con **Celery Beat** para monitorear métricas y notificar a los usuarios por email sobre eventos importantes.
*   **Flexibilidad de Datos:** Sistema de mapeo de columnas para la ingesta de archivos CSV con diferentes formatos.

---

## 🛠️ Stack Tecnológico

*   **Framework:** Django, Django Rest Framework (DRF)
*   **Tareas Asíncronas:** Celery
*   **Broker de Mensajes:** Redis
*   **Análisis de Datos:** Pandas
*   **Base de Datos:** SQLite (para desarrollo)
*   **Autenticación:** DRF Simple JWT
*   **Filtrado:** `django-filter`
*   **Seguridad:** Encriptación de credenciales a nivel de aplicación con la librería `cryptography`.

---

## 🚀 Puesta en Marcha Local

Para ejecutar este backend en tu máquina local, sigue estos pasos:

### 1. Prerrequisitos
*   Python 3.9+
*   Redis Server

### 2. Configuración del Proyecto

1.  **Clona el Repositorio:**
    ```bash
    git clone https://github.com/TU_USUARIO/founderdash-backend.git
    cd founderdash-backend
    ```

2.  **Crea y Activa un Entorno Virtual:**
    ```bash
    python -m venv .venv
    # En Windows: .\.venv\Scripts\Activate
    # En macOS/Linux: source .venv/bin/activate
    ```

3.  **Instala las Dependencias:**
    ```bash
    pip install -r requirements.txt
    ```

4.  **Configura tus Claves Secretas:**
    En `FounderDash/settings.py`, reemplaza los valores de marcador de posición para `SECRET_KEY`, `FERNET_KEYS`, y las claves de `STRIPE`. En un entorno de producción, estas deben cargarse desde variables de entorno.

5.  **Ejecuta las Migraciones:**
    ```bash
    python manage.py migrate
    ```

6.  **Crea un Superusuario:**
    ```bash
    python manage.py createsuperuser
    ```

### 3. Ejecución de los Servicios

Necesitas tener **3 terminales abiertas** para correr la aplicación completa.

**1️⃣ Servidor de Django:**
```bash
python manage.py runserver
```
2️⃣ Worker de Celery:
```bash
# En Windows
celery -A FounderDash worker -l info --pool=solo

# En macOS/Linux
celery -A FounderDash worker -l info
```
3️⃣ Planificador de Celery Beat:
```bash
celery -A FounderDash beat -l info
```
## 🗺️ Endpoints Principales de la API
* **/api/register/ - POST:** Registro de nuevos usuarios.
* **/api/token/ - POST:** Obtener tokens de autenticación.
* **/api/token/refresh/ - POST:** Refrescar el token de acceso.
* **/api/reports/ - GET, POST:** Listar y crear reportes.
* **/api/reports/<id>/process/ - POST:** Iniciar el procesamiento de un reporte con un mapeo de columnas.
* **/api/reports/<id>/recategorize/ - POST:** Re-aplicar reglas a un reporte.
* **/api/categories/ - GET, POST, PATCH, DELETE:** CRUD para categorías.
* **/api/rules/ - GET, POST, DELETE:** CRUD para reglas de auto-categorización.
* **/api/customers/ - GET:** Listar clientes identificados.
* **/api/metrics/mrr-growth/ - GET:** Obtener historial de MRR para gráficos.
* **/api/metrics/latest/ - GET:** Obtener las últimas KPIs de SaaS.
