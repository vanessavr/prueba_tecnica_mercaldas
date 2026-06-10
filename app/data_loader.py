"""
Carga y procesa el Excel de inventario Mercaldas.
Aplica las reglas de negocio R1–R11 en Python puro (sin ADK).
"""

import pandas as pd

from app.logging_config import get_logger
from app.mercaldas_rules import calcular_alertas

logger = get_logger(__name__)

_SHEET_SALDOS      = ("saldos", "Saldos", "inventario", "Inventario", "stock", "Stock")
_SHEET_FORECAST    = ("forecast", "Forecast", "demanda", "Demanda", "pronostico", "Pronostico")
_SHEET_VENTAS      = ("ventas", "Ventas", "sales", "Sales", "historial_ventas")
_SHEET_COMENTARIOS = ("comentarios", "Comentarios", "comentarios_operacion", "Operacion")


def _leer_hoja(sheets: dict[str, pd.DataFrame], candidatos: tuple) -> pd.DataFrame | None:
    for nombre in candidatos:
        if nombre in sheets:
            return sheets[nombre]
    return None


def cargar_excel(ruta: str) -> dict:
    """
    Lee el Excel de entrada y aplica las reglas R1–R11.

    Retorna el dict de calcular_alertas:
      texto_alertas, resumen, alertas_quiebre,
      alertas_sobrestock, advertencias_forecast

    Lanza ValueError si falta la hoja de saldos,
    o cualquier excepción de pandas si el archivo no se puede leer.
    """
    xl     = pd.ExcelFile(ruta)
    sheets = {nombre: xl.parse(nombre) for nombre in xl.sheet_names}

    saldos_df      = _leer_hoja(sheets, _SHEET_SALDOS)
    forecast_df    = _leer_hoja(sheets, _SHEET_FORECAST)
    ventas_df      = _leer_hoja(sheets, _SHEET_VENTAS)
    comentarios_df = _leer_hoja(sheets, _SHEET_COMENTARIOS)

    if saldos_df is None:
        raise ValueError(
            f"No se encontró la hoja de saldos. "
            f"Hojas disponibles: {list(sheets.keys())}"
        )

    logger.info(
        "Hojas cargadas → saldos: %d filas | forecast: %s | ventas: %s | comentarios: %s",
        len(saldos_df),
        f"{len(forecast_df)} filas"    if forecast_df    is not None else "no encontrada",
        f"{len(ventas_df)} filas"      if ventas_df      is not None else "no encontrada",
        f"{len(comentarios_df)} filas" if comentarios_df is not None else "no encontrada",
    )

    return calcular_alertas(
        saldos_df=saldos_df,
        forecast_df=forecast_df,
        ventas_df=ventas_df,
        comentarios_df=comentarios_df,
    )
