"""
Callbacks del Copiloto Operativo Mercaldas.

AgentCallbacks.load_excel_to_context — BEFORE root_agent:
  Localiza el archivo Excel y delega la carga a data_loader.cargar_excel().
  Almacena el resultado en el state de sesión para el agente LLM.
"""

import json
import os

from google.adk.agents.callback_context import CallbackContext

from app.data_loader import cargar_excel
from app.environment import INPUT_FILE_PATH
from app.logging_config import get_logger

logger = get_logger(__name__)


class AgentCallbacks:

    @staticmethod
    def load_excel_to_context(callback_context: CallbackContext):
        state = callback_context.state

        if state.get("excel_loaded"):
            logger.info("Excel ya procesado en esta sesión, reutilizando.")
            return None

        # Localizar el archivo Excel
        ruta = INPUT_FILE_PATH
        if not ruta or not os.path.isfile(ruta):
            raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            for f in os.listdir(raiz):
                if f.endswith((".xlsx", ".xls")):
                    ruta = os.path.join(raiz, f)
                    break

        if not ruta or not os.path.isfile(ruta):
            msg = "No se encontró el archivo Excel. Configura INPUT_FILE_PATH en .env"
            logger.error(msg)
            state["error_carga"] = msg
            return None

        logger.info("Cargando Excel: %s", ruta)

        try:
            resultado = cargar_excel(ruta)
        except Exception as exc:
            logger.error("Error procesando Excel '%s': %s", ruta, exc)
            state["error_carga"] = str(exc)
            return None

        resumen = resultado["resumen"]

        state["alertas_texto"]   = resultado["texto_alertas"]
        state["resumen_alertas"] = (
            f"{resumen['quiebre']} alertas de quiebre | "
            f"{resumen['sobrestock']} de sobrestock/baja rotación | "
            f"{resumen['forecast_warning']} advertencias de pronóstico"
        )
        state["fecha_analisis"]             = resumen["fecha_calculo"]
        state["alertas_quiebre_json"]       = json.dumps(resultado["alertas_quiebre"],       default=str)
        state["alertas_sobrestock_json"]    = json.dumps(resultado["alertas_sobrestock"],    default=str)
        state["advertencias_forecast_json"] = json.dumps(resultado["advertencias_forecast"], default=str)
        state["excel_loaded"]               = True

        logger.info(
            "State cargado → quiebre: %d | sobrestock: %d | forecast_warn: %d",
            resumen["quiebre"], resumen["sobrestock"], resumen["forecast_warning"],
        )
        return None
