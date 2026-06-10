"""
Agente raíz del Copiloto Operativo Mercaldas.

Arquitectura simplificada: un solo LlmAgent que:
  1. Carga el Excel y calcula alertas R1-R11 (before_agent_callback).
  2. Genera el JSON con recomendaciones + 6 preguntas (LLM).
  3. Guarda el resultado en state["reporte_copiloto"] (output_key).
  4. execute.py lee el state y exporta Excel + PDF al terminar.
"""

import os

import google.auth
from google.adk.agents import LlmAgent
from google.adk.apps.app import App
from google.genai import types

from app.callbacks import AgentCallbacks
from app.environment import DEFAULT_MODEL
from app.prompt_generator.prompts import INSTRUCCION_COPILOTO

_, project_id = google.auth.default()
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "True")


root_agent = LlmAgent(
    name="copiloto_mercaldas",
    model=DEFAULT_MODEL,
    description="Copiloto Operativo de Inventario Mercaldas.",
    instruction=INSTRUCCION_COPILOTO,
    include_contents="none",
    before_agent_callback=[AgentCallbacks.load_excel_to_context],
    output_key="reporte_copiloto",
    generate_content_config=types.GenerateContentConfig(
        temperature=0.2,
        top_p=0.3,
        top_k=10,
    ),
)

app = App(root_agent=root_agent, name="copiloto_mercaldas")
