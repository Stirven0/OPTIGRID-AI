# OPTIGRID-AI

Plataforma de optimización energética para una planta industrial: calcula con programación lineal la mezcla de red, solar, eólica y cogeneración a gas de mínimo costo, respetando un límite de emisiones de CO₂ y una cuota mínima renovable, y explica en lenguaje natural qué hacer para mejorar, con un modelo de IA en la nube que redacta a partir de las cifras del optimizador.

Proyecto de la asignatura Investigación de Operaciones + Desarrollo Tecnológico + IA, Universidad de La Guajira.

## Contenido

| Carpeta o archivo | Qué es |
|---|---|
| [`OPTIGRID-AI-paquete/`](OPTIGRID-AI-paquete/) | La aplicación: cómo ejecutarla y configurar la IA en su [LEEME](OPTIGRID-AI-paquete/LEEME.md) |
| [`informe/`](informe/) | Informe en LaTeX: asesor de IA en la nube y propuestas de mejora económica, social y académica |
| `investigacion (2).pdf`, `proyecto OptiGrid-AI.pptx` | Informe y presentación de la primera entrega |
| `OptiGrid-AI · Dashboard.html` | Tablero estático de la primera entrega |

## Inicio rápido

```powershell
cd OPTIGRID-AI-paquete
python -m pip install -r requirements.txt
copy .env.example .env     # opcional: activa la IA en la nube
python web_app.py
```

## Informe

```powershell
cd informe
pdflatex informe_optigrid_mejoras.tex
pdflatex informe_optigrid_mejoras.tex
```

La copia del informe entregada al docente incluye una clave de prueba para la IA. Esa clave vive en `informe/clave_ia.tex`, que está en `.gitignore`. Sin ese archivo, el informe compila igual y muestra un aviso en lugar de la clave.
