"""
Construye y guarda los reportes de salida del Copiloto Mercaldas.
Sin dependencias de ADK — puede usarse y probarse de forma independiente.

Salidas:
  outputs/reporte_mercaldas_TIMESTAMP.xlsx
    Hoja Panel_Alertas      → una fila por alerta, Power BI ready
    Hoja Respuestas_Negocio → resumen gerencia + 6 preguntas de negocio
  outputs/reporte_ejecutivo_mercaldas_TIMESTAMP.pdf
"""

import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from app.environment import OUTPUT_FOLDER
from app.logging_config import get_logger
from app.pdf_generator import generar_pdf_ejecutivo

logger = get_logger(__name__)

# ── Columnas del Panel_Alertas (Power BI) ────────────────────────────────────
_COLUMNAS_PANEL = [
    ("Fecha_Analisis",        "Fecha_Analisis"),
    ("id_alerta",             "ID_Alerta"),
    ("tipo_alerta",           "Tipo_Alerta"),
    ("nivel_prioridad_num",   "Prioridad_Num"),
    ("nivel_prioridad",       "Nivel_Prioridad"),
    ("area",                  "Area_Responsable"),
    ("regla_aplicada",        "Regla_Aplicada"),
    ("pdv",                   "PDV"),
    ("nombre_pdv",            "Nombre_PDV"),
    ("plu",                   "PLU"),
    ("producto",              "Producto"),
    ("grupo",                 "Grupo"),
    ("es_perecedero",         "Es_Perecedero"),
    ("stock_actual",          "Stock_Actual"),
    ("stock_minimo",          "Stock_Minimo"),
    ("deficit_stock",         "Deficit_Stock"),
    ("dias_cobertura",        "Dias_Cobertura"),
    ("demanda_7d",            "Demanda_Forecast_7d"),
    ("wmape",                 "WMAPE_Modelo"),
    ("usar_venta_real",       "Usar_Venta_Real"),
    ("dias_sin_venta",        "Dias_Sin_Venta"),
    ("venta_bruta_14d",       "Venta_Bruta_14d"),
    ("proveedor",             "Proveedor"),
    ("descripcion_alerta",    "Descripcion_Alerta"),
    ("recomendacion_ia",      "Recomendacion_IA"),
]

_PREGUNTAS_META = [
    ("P1", "Quiebre esta semana",          "COMPRAS",     "quiebre_semana",
     "¿Qué productos tienen riesgo de quiebre esta semana, por punto de venta?"),
    ("P2", "Sobrestock y baja rotación",   "INVENTARIOS", "sobrestock_baja_rotacion",
     "¿Qué PLUs tienen sobrestock con baja rotación?"),
    ("P3", "Prioridad compras",            "COMPRAS",     "prioridad_compras",
     "¿Qué productos hay que revisar con prioridad en el área de compras?"),
    ("P4", "Alertas automáticas activas",  "OPERACIONES", "alertas_automaticas",
     "¿Qué situaciones activan una alerta automática hoy?"),
    ("P5", "Explicación para gerencia",    "GERENCIA",    "explicacion_gerencia",
     "¿Cómo le explicamos el estado del inventario a gerencia hoy?"),
    ("P6", "Automatización con IA",        "TECNOLOGIA",  "automatizacion_ia",
     "¿Qué tareas operativas podría automatizar un agente de IA?"),
]

_ESCALAR = {
    "COMPRAS":     "Información insuficiente — escalar al equipo de COMPRAS para revisión manual.",
    "INVENTARIOS": "Información insuficiente — escalar al equipo de INVENTARIOS para revisión manual.",
    "OPERACIONES": "Información insuficiente — escalar al equipo de OPERACIONES para revisión manual.",
}
_ESCALAR_DEFAULT = "Información insuficiente — escalar al equipo responsable para revisión manual."


# ─────────────────────────────────────────────────────────────────────────────
# Función pública principal
# ─────────────────────────────────────────────────────────────────────────────

def exportar_excel_y_pdf(
    agente_json: dict,
    alertas_quiebre: list,
    alertas_sobrestock: list,
    advertencias: list,
    fecha_analisis: str,
    resumen_alertas: str,
) -> None:
    """
    Construye Panel_Alertas y Respuestas_Negocio, guarda el Excel y genera el PDF.
    """
    recomendaciones = {
        r["id_alerta"]: r.get("accion", "")
        for r in agente_json.get("recomendaciones", [])
        if "id_alerta" in r
    }
    respuestas       = agente_json.get("respuestas_negocio", {})
    resumen_gerencia = agente_json.get("resumen_gerencia", "")

    # ── Panel_Alertas ─────────────────────────────────────────────────────────
    filas = (
        _filas_quiebre(alertas_quiebre, fecha_analisis, recomendaciones)
        + _filas_sobrestock(alertas_sobrestock, fecha_analisis, recomendaciones)
        + _filas_forecast(advertencias, fecha_analisis, recomendaciones)
    )

    if filas:
        df_panel   = pd.DataFrame(filas)
        rename_map = {k: v for k, v in _COLUMNAS_PANEL if k in df_panel.columns}
        df_panel   = df_panel.rename(columns=rename_map)
        cols_ord   = [v for _, v in _COLUMNAS_PANEL if v in df_panel.columns]
        df_panel   = df_panel[cols_ord]
        if "Prioridad_Num" in df_panel.columns and "Venta_Bruta_14d" in df_panel.columns:
            df_panel = df_panel.sort_values(
                ["Prioridad_Num", "Venta_Bruta_14d"],
                ascending=[True, False],
            ).reset_index(drop=True)
    else:
        df_panel = pd.DataFrame(columns=[v for _, v in _COLUMNAS_PANEL])

    # ── Respuestas_Negocio ────────────────────────────────────────────────────
    filas_resp = [{
        "Codigo":         "RG",
        "Tema":           "Resumen Ejecutivo para Gerencia",
        "Area":           "GERENCIA",
        "Pregunta":       "¿Cuál es el estado general del inventario hoy?",
        "Respuesta_IA":   resumen_gerencia,
        "Fecha_Analisis": fecha_analisis,
    }]
    for cod, tema, area, clave, pregunta in _PREGUNTAS_META:
        filas_resp.append({
            "Codigo":         cod,
            "Tema":           tema,
            "Area":           area,
            "Pregunta":       pregunta,
            "Respuesta_IA":   respuestas.get(clave, "Sin respuesta disponible."),
            "Fecha_Analisis": fecha_analisis,
        })
    df_respuestas = pd.DataFrame(filas_resp)[
        ["Codigo", "Tema", "Area", "Pregunta", "Respuesta_IA", "Fecha_Analisis"]
    ]

    # ── Escribir Excel ────────────────────────────────────────────────────────
    output_dir  = Path(OUTPUT_FOLDER)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp   = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = output_dir / f"reporte_mercaldas_{timestamp}.xlsx"

    try:
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            df_panel.to_excel(writer,      sheet_name="Panel_Alertas",      index=False)
            df_respuestas.to_excel(writer, sheet_name="Respuestas_Negocio", index=False)
        logger.info(
            "Excel guardado: %s | Panel: %d filas | Respuestas: %d filas",
            output_path, len(df_panel), len(df_respuestas),
        )
        print(f"\n✅ Excel generado: {output_path}")
    except Exception as exc:
        logger.error("Error guardando Excel: %s", exc)
        raise

    # ── Generar PDF ───────────────────────────────────────────────────────────
    try:
        pdf_path = generar_pdf_ejecutivo(
            agente_json     = agente_json,
            fecha_analisis  = fecha_analisis,
            resumen_alertas = resumen_alertas,
            n_quiebres      = len(alertas_quiebre),
            n_sobrestock    = len(alertas_sobrestock),
            n_forecast      = len(advertencias),
            output_dir      = output_dir,
        )
        logger.info("PDF ejecutivo guardado: %s", pdf_path)
        print(f"✅ PDF generado:   {pdf_path}")
    except Exception as exc:
        logger.warning("PDF no generado: %s", exc)


# ─────────────────────────────────────────────────────────────────────────────
# Constructores de filas por tipo de alerta
# ─────────────────────────────────────────────────────────────────────────────

def _n(v, decimales: int = 1) -> str:
    if v is None:
        return "N/D"
    try:
        return f"{float(v):,.{decimales}f}"
    except (ValueError, TypeError):
        return str(v)


def _base(a: dict, fecha: str, tipo_alerta: str, prioridad_num: int,
          prioridad_label: str, regla: str, descripcion: str,
          recomendaciones: dict) -> dict:
    stock_a = a.get("stock_actual")
    stock_m = a.get("stock_minimo")
    area    = a.get("area", "")
    rec_ia  = recomendaciones.get(a.get("id_alerta", ""), "")
    if not rec_ia:
        rec_ia = _ESCALAR.get(area, _ESCALAR_DEFAULT)
    return {
        "Fecha_Analisis":      fecha,
        "id_alerta":           a.get("id_alerta", ""),
        "tipo_alerta":         tipo_alerta,
        "nivel_prioridad_num": prioridad_num,
        "nivel_prioridad":     prioridad_label,
        "area":                area,
        "regla_aplicada":      regla,
        "pdv":                 a.get("pdv", ""),
        "nombre_pdv":          a.get("nombre_pdv", ""),
        "plu":                 a.get("plu", ""),
        "producto":            a.get("producto", ""),
        "grupo":               a.get("grupo", ""),
        "es_perecedero":       "SI" if a.get("grupo", "") in ("FRUVER", "CARNES") else "NO",
        "stock_actual":        stock_a,
        "stock_minimo":        stock_m,
        "deficit_stock":       round((stock_m or 0) - (stock_a or 0), 2)
                               if stock_m is not None and stock_a is not None else None,
        "dias_cobertura":      a.get("dias_cobertura"),
        "demanda_7d":          a.get("demanda_7d"),
        "wmape":               a.get("wmape"),
        "usar_venta_real":     "SI" if a.get("usar_venta_real") else "NO",
        "dias_sin_venta":      a.get("dias_sin_venta"),
        "venta_bruta_14d":     a.get("venta_bruta_14d"),
        "proveedor":           a.get("proveedor", ""),
        "descripcion_alerta":  descripcion,
        "recomendacion_ia":    rec_ia,
    }


def _desc_quiebre(a: dict, nivel: str, prioridad: str) -> str:
    prod    = a.get("producto", "")
    plu     = a.get("plu", "")
    pdv     = a.get("nombre_pdv", a.get("pdv", ""))
    sa      = _n(a.get("stock_actual"), 0)
    sm      = _n(a.get("stock_minimo"), 0)
    deficit = (a.get("stock_minimo", 0) or 0) - (a.get("stock_actual", 0) or 0)
    cobert  = a.get("dias_cobertura")

    partes = [f"{prod} (PLU {plu}) en {pdv} tiene riesgo de quiebre {nivel.lower()}."]
    partes.append(f"Stock actual: {sa} uds | Mínimo requerido: {sm} uds")
    if deficit > 0:
        partes.append(f"| Déficit: {_n(deficit, 0)} uds.")
    if cobert is not None:
        partes.append(f"Cobertura estimada con demanda actual: {cobert} días.")
    if a.get("demanda_7d"):
        partes.append(f"Demanda proyectada 7 días: {_n(a['demanda_7d'], 0)} uds.")
    if prioridad == "MAXIMA":
        partes.append("ALERTA CONFIRMADA: existe comentario operativo de alerta de stock reciente.")
    if a.get("usar_venta_real"):
        partes.append("Nota: modelo con baja confianza (WMAPE alto), se recomienda usar venta real como referencia.")
    return " ".join(partes)


def _desc_sobrestock(a: dict) -> str:
    prod = a.get("producto", "")
    plu  = a.get("plu", "")
    pdv  = a.get("nombre_pdv", a.get("pdv", ""))
    tipo = a.get("tipo", "")
    sa   = _n(a.get("stock_actual"), 0)
    sm   = _n(a.get("stock_minimo"), 0)
    dsv  = a.get("dias_sin_venta")

    if tipo == "SOBRESTOCK_PERECEDERO":
        return (
            f"{prod} (PLU {plu}) en {pdv} tiene sobrestock urgente — es un perecedero. "
            f"Stock actual: {sa} uds vs mínimo {sm} uds. "
            "Requiere acción inmediata para evitar vencimiento y pérdida."
        )
    if tipo == "BAJA_ROTACION":
        vp = _n(a.get("ventas_prom_diario"), 1)
        mh = _n(a.get("media_historica"), 1)
        return (
            f"{prod} (PLU {plu}) en {pdv} presenta baja rotación: "
            f"{dsv if dsv is not None else 'N/D'} días sin ventas significativas. "
            f"Venta promedio reciente: {vp} uds/día vs media histórica: {mh} uds/día. "
            f"Stock acumulado: {sa} uds."
        )
    if tipo == "INVENTARIO_IMPRODUCTIVO":
        ratio = (
            round(float(a["stock_actual"]) / float(a["stock_minimo"]), 1)
            if a.get("stock_minimo") and a.get("stock_actual") else "N/D"
        )
        return (
            f"{prod} (PLU {plu}) en {pdv} tiene inventario improductivo: "
            f"{dsv if dsv is not None else 'N/D'} días sin venta y stock de {sa} uds "
            f"({ratio}× por encima del mínimo de {sm} uds). "
            "No genera rotación ni ingresos."
        )
    return f"{prod} (PLU {plu}) en {pdv} presenta alerta de sobrestock/baja rotación."


def _desc_forecast(a: dict) -> str:
    prod  = a.get("producto", "")
    plu   = a.get("plu", "")
    pdv   = a.get("pdv", "")
    wmape = a.get("wmape", 0)
    txt = (
        f"{prod} (PLU {plu}) en {pdv} tiene pronóstico de baja confianza: "
        f"WMAPE = {wmape:.2f} (umbral: 0.70). "
        "Los pedidos basados en este forecast pueden estar sobredimensionados o subdimensionados."
    )
    if a.get("usar_venta_real"):
        txt += " Recomendado: usar venta real de los últimos 7 días como referencia de demanda."
    return txt


def _filas_quiebre(alertas: list[dict], fecha: str, recs: dict) -> list[dict]:
    filas = []
    for a in alertas:
        nivel     = a.get("nivel_riesgo", "BAJO")
        prioridad = a.get("prioridad", "NORMAL")
        if prioridad == "MAXIMA":
            pnum, plabel = 1, "CRITICO MAXIMO"
        elif nivel == "CRITICO":
            pnum, plabel = 2, "CRITICO"
        else:
            pnum, plabel = 4, "BAJO"
        reglas = "R1"
        if a.get("grupo") in ("FRUVER", "CARNES"):
            reglas += ",R2"
        if prioridad == "MAXIMA":
            reglas += ",R3"
        desc = _desc_quiebre(a, nivel, prioridad)
        filas.append(_base(a, fecha, f"QUIEBRE_{nivel}", pnum, plabel, reglas, desc, recs))
    return filas


def _filas_sobrestock(alertas: list[dict], fecha: str, recs: dict) -> list[dict]:
    filas    = []
    tipo_map = {
        "SOBRESTOCK_PERECEDERO":   (3, "URGENTE",  "R6"),
        "BAJA_ROTACION":           (5, "ATENCION", "R5"),
        "INVENTARIO_IMPRODUCTIVO": (5, "ATENCION", "R7"),
    }
    for a in alertas:
        tipo             = a.get("tipo", "")
        pnum, plabel, rg = tipo_map.get(tipo, (5, "ATENCION", "R5"))
        desc             = _desc_sobrestock(a)
        filas.append(_base(a, fecha, tipo, pnum, plabel, rg, desc, recs))
    return filas


def _filas_forecast(alertas: list[dict], fecha: str, recs: dict) -> list[dict]:
    return [
        _base(a, fecha, "FORECAST_BAJA_CONFIANZA", 6, "INFORMATIVO", "R8,R9", _desc_forecast(a), recs)
        for a in alertas
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Parser JSON robusto
# ─────────────────────────────────────────────────────────────────────────────

def parsear_json_agente(raw) -> dict:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    m = re.search(r"\{.*\}", str(raw), re.DOTALL)
    if m:
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            pass
    logger.warning("No se pudo parsear el JSON del agente.")
    return {}
