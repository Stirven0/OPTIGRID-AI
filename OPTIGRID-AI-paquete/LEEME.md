# OPTIGRID-AI · Aplicación web local

Optimizador de la mezcla energética de mínimo costo para una planta industrial (programación lineal con PuLP), con recomendaciones de mejora redactadas por un modelo de IA en la nube.

## Ejecutar

Requiere Python 3.10 o superior.

```powershell
python -m pip install -r requirements.txt
python web_app.py
```

Se abre el navegador en `http://127.0.0.1:8765`. Deja abierta la ventana de la consola mientras usas la aplicación y ciérrala para detenerla. El servidor solo escucha en tu propio equipo.

## Activar la IA en la nube

1. Copia la plantilla: `copy .env.example .env`
2. Abre `.env` y reemplaza `PEGA_AQUI_LA_CLAVE_API_DEL_INFORME` por tu clave de API. Para la evaluación del curso, la clave está en el anexo «Cómo probar el asesor de IA» del informe.
3. Vuelve a ejecutar `python web_app.py`.

Funciona con cualquier servicio compatible con la API de OpenAI (OpenRouter o Groq); proveedor, URL y modelo se cambian en el mismo `.env`. La IA solo redacta: todas las cifras las calcula el optimizador, y cualquier monto que la IA escriba sin respaldo del modelo se marca como «Cifras sin verificar». Sin clave o sin internet, la aplicación usa las recomendaciones del motor local.

El archivo `.env` está en `.gitignore`: tu clave nunca se sube a GitHub.

## Uso

Cambia la demanda por bloque, los costos y capacidades de cada fuente, las emisiones por MWh, el límite de emisiones o el mínimo renovable, y pulsa **Calcular solución**. **Restaurar datos del ejercicio** devuelve los valores originales.

Con los datos del ejercicio, el plan óptimo cuesta $267.000 al mes, con 3.100 MWh renovables (62 %) y 850 t de CO₂, 350 t por debajo del límite. Eso es un ahorro de $155.500 (36,8 %) frente al costo sin optimizar de $422.500.

## Crear el ejecutable de Windows

Ejecuta `crear_exe.bat`; el archivo aparecerá en `dist/OPTIGRID-AI.exe`. Para usar la IA con el ejecutable, coloca el `.env` en la misma carpeta que el `.exe`.

## Archivos

| Archivo | Contenido |
|---|---|
| `web_app.py` | Modelo de programación lineal, motor de recomendaciones y servidor web |
| `asesor_ia.py` | Conexión con el modelo de IA en la nube y verificación de cifras |
| `prompts_ia.py` | System prompt del asesor y mensaje de contexto de cada escenario |
| `web/` | Interfaz: `index.html`, `styles.css`, `app.js` |
| `.env.example` | Plantilla de configuración de la IA |
| `crear_exe.bat` | Empaquetado con PyInstaller |
