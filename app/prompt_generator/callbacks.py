"""
guardar_reportes(state) — llamada desde execute.py después de que el runner termina.
Acepta Session.state, dict plano o cualquier objeto con .get().

Delega la construcción y escritura de archivos a report_exporter.
"""

import json
from datetime import datetime

from app.logging_config import get_logger
from app.report_exporter import exportar_excel_y_pdf, parsear_json_agente

logger = get_logger(__name__)


def guardar_reportes(state) -> None:
    claves = list(state.keys()) if hasattr(state, "keys") else []
    logger.info("Claves en state: %s", claves)

    reporte_raw = state.get("reporte_copiloto", "")
    logger.info(
        "reporte_copiloto → tipo=%s longitud=%s chars",
        type(reporte_raw).__name__,
        len(str(reporte_raw)) if reporte_raw else 0,
    )
    if not reporte_raw:
        logger.warning("reporte_copiloto vacío — el agente no generó salida JSON.")

    exportar_excel_y_pdf(
        agente_json        = parsear_json_agente(reporte_raw),
        alertas_quiebre    = json.loads(state.get("alertas_quiebre_json",       "[]")),
        alertas_sobrestock = json.loads(state.get("alertas_sobrestock_json",    "[]")),
        advertencias       = json.loads(state.get("advertencias_forecast_json", "[]")),
        fecha_analisis     = state.get("fecha_analisis", datetime.now().strftime("%Y-%m-%d %H:%M")),
        resumen_alertas    = state.get("resumen_alertas", ""),
    )
