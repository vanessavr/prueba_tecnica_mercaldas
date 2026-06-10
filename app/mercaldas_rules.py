"""
Reglas de negocio — Copiloto Operativo Mercaldas (R1–R11).

Todas las reglas que requieren cálculo se ejecutan aquí en Python puro.
El resultado es texto estructurado listo para inyectarse en el prompt del agente LLM,
que solo se encarga de la redacción final (R12–R17).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import pandas as pd

from app.logging_config import get_logger

logger = get_logger(__name__)

# ── Constantes ───────────────────────────────────────────────────────────────
GRUPOS_PERECEDEROS = {"FRUVER", "CARNES"}
DIAS_BAJA_ROTACION = 20          # R5: días con ventas bajas para marcar baja rotación
UMBRAL_BAJA_ROTACION = 0.20      # R5: < 20 % de la media histórica
DIAS_SIN_VENTA_IMPRODUCTIVO = 15 # R7
FACTOR_IMPRODUCTIVO = 3          # R7: stock_actual > 3 × stock_minimo
WMAPE_BAJA_CONFIANZA = 0.70      # R8
WMAPE_FRUVER_REAL = 0.60         # R9
DIAS_COBERTURA_CRITICO = 3       # R2: cobertura FRUVER < 3 días → CRÍTICO
MAX_POR_TIPO = 10                # R11: si hay más de esto, recortar a top 5
TOP_N = 5                        # R11
ESCALAR = {"BAJO": "CRITICO", "CRITICO": "CRITICO"}  # R4


# ─────────────────────────────────────────────────────────────────────────────
# API pública
# ─────────────────────────────────────────────────────────────────────────────

def calcular_alertas(
    saldos_df: pd.DataFrame,
    forecast_df: pd.DataFrame | None,
    ventas_df: pd.DataFrame | None,
    comentarios_df: pd.DataFrame | None,
    fecha_hoy: datetime | None = None,
) -> dict:
    """
    Aplica R1–R11 y devuelve un dict con:
      alertas_quiebre      — lista de dicts por riesgo de agotamiento
      alertas_sobrestock   — lista de dicts por sobrestock / baja rotación / improductivo
      advertencias_forecast — lista de dicts por WMAPE alto
      texto_alertas        — texto formateado listo para inyectar en el prompt del agente
      resumen              — dict con conteos
    """
    if fecha_hoy is None:
        fecha_hoy = datetime.now()

    saldos    = _norm(saldos_df.copy())
    forecast  = _norm(forecast_df.copy())  if forecast_df  is not None else pd.DataFrame()
    ventas    = _norm(ventas_df.copy())    if ventas_df    is not None else pd.DataFrame()
    comments  = _norm(comentarios_df.copy()) if comentarios_df is not None else pd.DataFrame()

    # ── Filtrar saldos a la fecha más reciente (snapshot actual) ─────────────
    fecha_col_s = next((c for c in ["fecha", "date"] if c in saldos.columns), None)
    if fecha_col_s:
        saldos[fecha_col_s] = pd.to_datetime(saldos[fecha_col_s], errors="coerce")
        fecha_max_s = saldos[fecha_col_s].max()
        saldos = saldos[saldos[fecha_col_s] == fecha_max_s].copy()
        logger.info("Saldos filtrados a fecha más reciente: %s (%d filas)", fecha_max_s.date(), len(saldos))

    # ── Merge forecast sobre saldos ──────────────────────────────────────────
    if not forecast.empty:
        keys = [k for k in ["pdv", "plu"] if k in saldos.columns and k in forecast.columns]
        cols_fc = keys + [c for c in ["demanda_forecast_7d", "wmape_modelo", "confianza"]
                          if c in forecast.columns]
        if keys:
            saldos = saldos.merge(forecast[cols_fc].drop_duplicates(keys), on=keys, how="left")

    # ── Calcular métricas de ventas ──────────────────────────────────────────
    ventas_agg = pd.DataFrame()
    if not ventas.empty:
        ventas_agg = _agregar_ventas(ventas)
        if not ventas_agg.empty:
            keys = [k for k in ["pdv", "plu"] if k in saldos.columns and k in ventas_agg.columns]
            if keys:
                saldos = saldos.merge(ventas_agg, on=keys, how="left")

    alertas_quiebre:    list[dict] = []
    alertas_sobrestock: list[dict] = []
    advertencias:       list[dict] = []

    for _, row in saldos.iterrows():
        info = _info_base(row)
        grupo        = info["grupo"]
        stock_actual = info["stock_actual"]
        stock_minimo = info["stock_minimo"]
        estado       = info["estado"]
        wmape        = _f(row, "wmape_modelo")
        demanda_7d   = _f(row, "demanda_forecast_7d")
        vb_14d       = _f(row, "venta_bruta_14d", 0.0)
        v_prom_diario = _f(row, "ventas_promedio_diarias", 0.0)
        media_hist   = _f(row, "media_historica", 0.0)
        dias_sin_v   = _f(row, "dias_sin_venta")

        plu  = info["plu"]
        pdv  = info["pdv"]

        # R8 / R9 — advertencias de forecast
        if wmape is not None and wmape > WMAPE_BAJA_CONFIANZA:
            advertencias.append({
                **info,
                "id_alerta":  f"FORECAST_{pdv}_{plu}",
                "wmape": round(wmape, 3),
                "tipo":  "BAJA_CONFIANZA_FORECAST",
                "usar_venta_real": grupo in GRUPOS_PERECEDEROS,
            })

        # R1 — riesgo de quiebre
        if stock_actual is not None and stock_minimo is not None and stock_actual < stock_minimo:
            nivel = "CRITICO" if estado in ("CRITICO",) else "BAJO"

            # R2 — FRUVER: cobertura < 3 días
            dias_cobertura = None
            if grupo in GRUPOS_PERECEDEROS and demanda_7d and demanda_7d > 0:
                demanda_diaria = demanda_7d / 7
                dias_cobertura = round(stock_actual / demanda_diaria, 1) if demanda_diaria else None
                if dias_cobertura is not None and dias_cobertura < DIAS_COBERTURA_CRITICO:
                    nivel = "CRITICO"

            # R4 — escalar por problema de proveedor
            nivel = _escalar_por_proveedor(row, comments, nivel)

            # R3 — ALERTA_STOCK reciente → prioridad MÁXIMA
            prioridad = "MAXIMA" if (
                nivel in ("CRITICO", "BAJO")
                and _tiene_alerta_stock_reciente(row, comments, fecha_hoy)
            ) else "NORMAL"

            alertas_quiebre.append({
                **info,
                "id_alerta":      f"QUIEBRE_{pdv}_{plu}",
                "tipo":           "RIESGO_QUIEBRE",
                "nivel_riesgo":   nivel,
                "prioridad":      prioridad,
                "dias_cobertura": dias_cobertura,
                "demanda_7d":     demanda_7d,
                "wmape":          wmape,
                "usar_venta_real": grupo in GRUPOS_PERECEDEROS and wmape and wmape > WMAPE_FRUVER_REAL,
                "venta_bruta_14d": vb_14d,
                "area":           "COMPRAS",
            })

        # R6 — sobrestock perecedero
        if estado == "SOBRESTOCK" and grupo in GRUPOS_PERECEDEROS:
            alertas_sobrestock.append({
                **info,
                "id_alerta": f"SOBRESTOCK_{pdv}_{plu}",
                "tipo":    "SOBRESTOCK_PERECEDERO",
                "urgencia": "URGENTE",
                "area":    "OPERACIONES",
                "venta_bruta_14d": vb_14d,
            })

        # R5 — baja rotación
        if (
            dias_sin_v is not None and dias_sin_v > DIAS_BAJA_ROTACION
            and media_hist and media_hist > 0
            and v_prom_diario is not None
            and v_prom_diario < media_hist * UMBRAL_BAJA_ROTACION
        ):
            alertas_sobrestock.append({
                **info,
                "id_alerta":         f"BAJA_ROTACION_{pdv}_{plu}",
                "tipo":              "BAJA_ROTACION",
                "dias_sin_venta":    int(dias_sin_v),
                "ventas_prom_diario": round(v_prom_diario, 1),
                "media_historica":   round(media_hist, 1),
                "area":              "INVENTARIOS",
                "venta_bruta_14d":   vb_14d,
            })

        # R7 — inventario improductivo
        if (
            dias_sin_v is not None and dias_sin_v > DIAS_SIN_VENTA_IMPRODUCTIVO
            and stock_actual is not None and stock_minimo is not None and stock_minimo > 0
            and stock_actual > stock_minimo * FACTOR_IMPRODUCTIVO
        ):
            alertas_sobrestock.append({
                **info,
                "id_alerta":      f"IMPRODUCTIVO_{pdv}_{plu}",
                "tipo":           "INVENTARIO_IMPRODUCTIVO",
                "dias_sin_venta": int(dias_sin_v),
                "area":           "INVENTARIOS",
                "venta_bruta_14d": vb_14d,
            })

    # R10 / R11 — priorización y límite
    alertas_quiebre    = _priorizar_quiebre(alertas_quiebre)
    alertas_sobrestock = _priorizar_sobrestock(alertas_sobrestock)
    # R11 también aplica a advertencias de forecast
    if len(advertencias) > MAX_POR_TIPO:
        advertencias = sorted(advertencias, key=lambda x: x.get("venta_bruta_14d") or 0, reverse=True)[:TOP_N]
        logger.info("R11: advertencias forecast recortadas a top %d por venta_bruta.", TOP_N)

    resumen = {
        "quiebre":          len(alertas_quiebre),
        "sobrestock":       len(alertas_sobrestock),
        "forecast_warning": len(advertencias),
        "fecha_calculo":    fecha_hoy.strftime("%Y-%m-%d %H:%M"),
    }

    texto = _formatear_texto(alertas_quiebre, alertas_sobrestock, advertencias, resumen)

    logger.info(
        "Alertas calculadas → quiebre: %d | sobrestock: %d | forecast_warn: %d",
        resumen["quiebre"], resumen["sobrestock"], resumen["forecast_warning"],
    )

    return {
        "alertas_quiebre":        alertas_quiebre,
        "alertas_sobrestock":     alertas_sobrestock,
        "advertencias_forecast":  advertencias,
        "texto_alertas":          texto,
        "resumen":                resumen,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Helpers internos
# ─────────────────────────────────────────────────────────────────────────────

def _norm(df: pd.DataFrame) -> pd.DataFrame:
    """Normaliza nombres de columna a snake_case minúsculas sin tildes."""
    replacements = str.maketrans("áéíóúàèìòùäëïöüñÁÉÍÓÚÑ", "aeiouaeiouaeiounAEIOUN")
    df.columns = [
        re.sub(r"\s+", "_", c.strip().lower().translate(replacements))
        for c in df.columns
    ]
    return df


def _f(row: pd.Series, *keys: str, default=None):
    """Extrae el primer valor float no nulo del row."""
    for k in keys:
        if k in row.index:
            try:
                v = float(row[k])
                if not pd.isna(v):
                    return v
            except (ValueError, TypeError):
                pass
    return default


def _s(row: pd.Series, *keys: str, default: str = "") -> str:
    """Extrae el primer valor string no nulo del row."""
    for k in keys:
        if k in row.index:
            v = row[k]
            if pd.notna(v):
                return str(v).strip()
    return default


def _info_base(row: pd.Series) -> dict:
    stock_actual = _f(row, "stock_actual")
    stock_minimo = _f(row, "stock_minimo")
    fecha_raw = _s(row, "fecha")
    # Mostrar solo la parte de fecha (sin hora)
    try:
        fecha = str(pd.to_datetime(fecha_raw).date())
    except Exception:
        fecha = fecha_raw
    return {
        "plu":          _s(row, "plu"),
        "pdv":          _s(row, "pdv"),
        "nombre_pdv":   _s(row, "nombre_pdv", "pdv"),
        "producto":     _s(row, "producto", "descripcion"),
        "grupo":        _s(row, "grupo", "categoria").upper(),
        "stock_actual": stock_actual,
        "stock_minimo": stock_minimo,
        "estado":       _s(row, "estado_producto", "estado").upper(),
        "proveedor":    _s(row, "proveedor"),
        "fecha":        fecha,
    }


def _agregar_ventas(ventas: pd.DataFrame) -> pd.DataFrame:
    """Calcula métricas de ventas por (pdv, plu)."""
    fecha_col = next((c for c in ["fecha", "date", "fecha_venta"] if c in ventas.columns), None)
    venta_col = next((c for c in ["venta_bruta", "ventas", "importe"] if c in ventas.columns), None)
    units_col = next((c for c in ["venta_unidades", "unidades", "qty"] if c in ventas.columns), None)

    if not fecha_col or not venta_col:
        return pd.DataFrame()

    ventas = ventas.copy()
    ventas[fecha_col] = pd.to_datetime(ventas[fecha_col], errors="coerce")
    ventas = ventas.dropna(subset=[fecha_col])

    fecha_max = ventas[fecha_col].max()
    fecha_14d = fecha_max - timedelta(days=14)
    fecha_7d  = fecha_max - timedelta(days=7)

    keys = [k for k in ["pdv", "plu"] if k in ventas.columns]
    if not keys:
        return pd.DataFrame()

    # Ventas últimos 14 días (para venta_bruta_14d y R10/R11)
    vb_14d = (
        ventas[ventas[fecha_col] >= fecha_14d]
        .groupby(keys)[venta_col].sum()
        .reset_index().rename(columns={venta_col: "venta_bruta_14d"})
    )

    # Promedio diario últimos 7 días (R9: referencia real para FRUVER)
    v_prom_7d = (
        ventas[ventas[fecha_col] >= fecha_7d]
        .groupby(keys)[venta_col]
        .apply(lambda x: x.sum() / 7)
        .reset_index().rename(columns={venta_col: "ventas_promedio_diarias"})
    )

    # Media histórica diaria (base para R5)
    v_media = (
        ventas.groupby(keys)[venta_col]
        .apply(lambda x: x.sum() / max((ventas[fecha_col].max() - ventas[fecha_col].min()).days, 1))
        .reset_index().rename(columns={venta_col: "media_historica"})
    )

    # Última fecha con venta > 0 → días sin venta
    col_units = units_col or venta_col
    ventas_con_venta = ventas[ventas[col_units] > 0] if col_units in ventas.columns else ventas
    ultima = (
        ventas_con_venta.groupby(keys)[fecha_col]
        .max()
        .reset_index().rename(columns={fecha_col: "ultima_venta_fecha"})
    )

    result = vb_14d
    for df_extra in [v_prom_7d, v_media, ultima]:
        result = result.merge(df_extra, on=keys, how="left")

    if "ultima_venta_fecha" in result.columns:
        result["dias_sin_venta"] = (fecha_max - result["ultima_venta_fecha"]).dt.days

    # Añadir nombre del PDV (primer valor encontrado por pdv+plu)
    nombre_col = next((c for c in ["nombre_pdv"] if c in ventas.columns), None)
    if nombre_col and "pdv" in keys:
        nombre_map = (
            ventas.drop_duplicates("pdv")[["pdv", nombre_col]]
            .rename(columns={nombre_col: "nombre_pdv"})
        )
        result = result.merge(nombre_map, on="pdv", how="left")

    return result


def _escalar_por_proveedor(row: pd.Series, comments: pd.DataFrame, nivel: str) -> str:
    """R4: si el proveedor del producto reporta problema, escala el nivel de riesgo."""
    if comments.empty:
        return nivel

    plu_col  = next((c for c in ["plu"] if c in comments.columns), None)
    cat_col  = next((c for c in ["categoria_comentario", "categoria", "category"] if c in comments.columns), None)
    text_col = next((c for c in ["comentario", "comentarios"] if c in comments.columns), None)

    if not cat_col or not text_col:
        return nivel

    plu = _s(row, "plu")
    filtro = comments[plu_col].astype(str) == plu if plu_col else pd.Series([True] * len(comments))
    # Priorizar categoría PROVEEDOR en lugar de buscar keywords en texto libre
    subset = comments[filtro & (comments[cat_col].str.upper() == "PROVEEDOR")]

    palabras_problema = {"no entrega", "no puede entregar", "problema log"}
    for _, c in subset.iterrows():
        texto = str(c[text_col]).lower()
        if any(p in texto for p in palabras_problema):
            nuevo = ESCALAR.get(nivel, nivel)
            if nuevo != nivel:
                logger.info("R4: PLU %s escalado de %s a %s por problema proveedor.", plu, nivel, nuevo)
            return nuevo
    return nivel


def _tiene_alerta_stock_reciente(row: pd.Series, comments: pd.DataFrame, fecha_hoy: datetime) -> bool:
    """R3: True si hay comentario ALERTA_STOCK en los últimos 3 días para este PLU."""
    if comments.empty:
        return False

    plu_col  = next((c for c in ["plu"] if c in comments.columns), None)
    cat_col  = next((c for c in ["categoria_comentario", "categoria"] if c in comments.columns), None)
    date_col = next((c for c in ["fecha"] if c in comments.columns), None)

    if not cat_col or not date_col:
        return False

    fecha_3d = fecha_hoy - timedelta(days=3)
    plu = _s(row, "plu")
    subset = comments.copy()

    if plu_col:
        subset = subset[subset[plu_col].astype(str) == plu]
    subset[date_col] = pd.to_datetime(subset[date_col], errors="coerce")
    recientes = subset[subset[date_col] >= fecha_3d]
    return any(str(r[cat_col]).upper() == "ALERTA_STOCK" for _, r in recientes.iterrows())


def _priorizar_quiebre(alertas: list[dict]) -> list[dict]:
    """R10/R11 para alertas de quiebre."""
    # R10: FRUVER/CARNES primero, luego por venta_bruta desc (R11)
    perecederos = [a for a in alertas if a.get("grupo") in GRUPOS_PERECEDEROS]
    otros       = [a for a in alertas if a.get("grupo") not in GRUPOS_PERECEDEROS]

    key = lambda x: x.get("venta_bruta_14d") or 0
    combined = (
        sorted(perecederos, key=key, reverse=True)
        + sorted(otros, key=key, reverse=True)
    )
    if len(combined) > MAX_POR_TIPO:
        combined = sorted(combined, key=key, reverse=True)[:TOP_N]
        logger.info("R11: alertas quiebre recortadas a top %d por venta_bruta.", TOP_N)
    return combined


def _priorizar_sobrestock(alertas: list[dict]) -> list[dict]:
    """R10/R11 para alertas de sobrestock."""
    urgentes     = [a for a in alertas if a.get("urgencia") == "URGENTE"]
    improductivo = [a for a in alertas if a.get("tipo") == "INVENTARIO_IMPRODUCTIVO"]
    baja_rot     = [a for a in alertas if a.get("tipo") == "BAJA_ROTACION"]
    resto        = [a for a in alertas
                    if a not in urgentes and a not in improductivo and a not in baja_rot]

    key = lambda x: x.get("venta_bruta_14d") or 0
    combined = (
        sorted(urgentes, key=key, reverse=True)
        + sorted(improductivo, key=key, reverse=True)
        + sorted(baja_rot, key=key, reverse=True)
        + sorted(resto, key=key, reverse=True)
    )
    if len(combined) > MAX_POR_TIPO:
        combined = sorted(combined, key=key, reverse=True)[:TOP_N]
        logger.info("R11: alertas sobrestock recortadas a top %d por venta_bruta.", TOP_N)
    return combined


# ─────────────────────────────────────────────────────────────────────────────
# Formateo de texto para el agente LLM
# ─────────────────────────────────────────────────────────────────────────────

def _formatear_texto(
    quiebre: list[dict],
    sobrestock: list[dict],
    advertencias: list[dict],
    resumen: dict,
) -> str:
    """
    Convierte las alertas calculadas en texto estructurado para inyectar en
    el prompt del agente. El LLM solo redacta; los números son exactos.

    Estructura:
      SECCIÓN A — Alertas individuales de quiebre
      SECCIÓN B — Alertas individuales de sobrestock / baja rotación
      SECCIÓN C — Advertencias de pronóstico
      SECCIÓN D — Datos pre-agrupados por pregunta de negocio (P1–P6)
                  → Esto es lo principal que el agente debe usar para responder.
    """
    lineas: list[str] = []

    lineas.append(f"FECHA DE CÁLCULO: {resumen['fecha_calculo']}")
    lineas.append(
        f"RESUMEN: {resumen['quiebre']} alertas de quiebre | "
        f"{resumen['sobrestock']} alertas de sobrestock/baja rotación | "
        f"{resumen['forecast_warning']} advertencias de pronóstico"
    )
    lineas.append("")

    # ── SECCIÓN A: Alertas de quiebre ────────────────────────────────────────
    if quiebre:
        lineas.append("═" * 60)
        lineas.append(f"SECCIÓN A: RIESGO DE QUIEBRE ({len(quiebre)} alertas) — Área: COMPRAS")
        lineas.append("═" * 60)
        for i, a in enumerate(quiebre, 1):
            nivel  = a.get("nivel_riesgo", "BAJO")
            prior  = a.get("prioridad", "NORMAL")
            cobert = a.get("dias_cobertura")
            usar_r = a.get("usar_venta_real", False)

            lineas.append(f"\n[QUIEBRE-{i}] ID={a.get('id_alerta','')} | Nivel: {nivel} | Prioridad: {prior}")
            lineas.append(f"  Producto : {a['producto']} (PLU {a['plu']})")
            lineas.append(f"  PDV      : {a['pdv']} — {a['nombre_pdv']}")
            lineas.append(f"  Grupo    : {a['grupo']}")
            lineas.append(f"  Stock    : actual={_fmt(a['stock_actual'])} | mínimo={_fmt(a['stock_minimo'])}")
            if cobert is not None:
                lineas.append(f"  Cobertura estimada: {cobert} días de demanda")
            if a.get("demanda_7d"):
                lineas.append(f"  Demanda forecast 7d: {_fmt(a['demanda_7d'])} uds")
            if usar_r:
                lineas.append(f"  ⚠ WMAPE={a.get('wmape', 'N/A'):.2f} > 0.60: usar venta real últimos 7 días como referencia")
            if prior == "MAXIMA":
                lineas.append("  ⚠ PRIORIDAD MÁXIMA: hay comentario ALERTA_STOCK en los últimos 3 días")
            if a.get("proveedor"):
                lineas.append(f"  Proveedor: {a['proveedor']}")
            if a.get("venta_bruta_14d"):
                lineas.append(f"  Venta bruta últimos 14 días: ${_fmt(a['venta_bruta_14d'])}")
            lineas.append(f"  Fecha referencia: {a.get('fecha', 'N/D')}")
    else:
        lineas.append("SECCIÓN A: Sin alertas de quiebre registradas.")

    # ── SECCIÓN B: Alertas de sobrestock / baja rotación ────────────────────
    lineas.append("")
    if sobrestock:
        lineas.append("═" * 60)
        lineas.append(f"SECCIÓN B: SOBRESTOCK / BAJA ROTACIÓN ({len(sobrestock)} alertas) — Áreas: INVENTARIOS / OPERACIONES")
        lineas.append("═" * 60)
        for i, a in enumerate(sobrestock, 1):
            tipo     = a.get("tipo", "")
            urgencia = a.get("urgencia", "")
            etiqueta = "SOBRESTOCK URGENTE (perecedero)" if urgencia == "URGENTE" else (
                       "BAJA ROTACIÓN" if tipo == "BAJA_ROTACION" else
                       "INVENTARIO IMPRODUCTIVO" if tipo == "INVENTARIO_IMPRODUCTIVO" else tipo)

            lineas.append(f"\n[SOBRESTOCK-{i}] ID={a.get('id_alerta','')} | Tipo: {etiqueta} | Área: {a.get('area','')}")
            lineas.append(f"  Producto: {a['producto']} (PLU {a['plu']})")
            lineas.append(f"  PDV     : {a['pdv']} — {a['nombre_pdv']}")
            lineas.append(f"  Grupo   : {a['grupo']}")
            lineas.append(f"  Stock   : actual={_fmt(a['stock_actual'])} | mínimo={_fmt(a['stock_minimo'])}")
            if tipo == "BAJA_ROTACION":
                lineas.append(f"  Días sin ventas significativas: {a.get('dias_sin_venta', 'N/D')}")
                lineas.append(f"  Venta prom. diaria reciente: {_fmt(a.get('ventas_prom_diario', 0))} | Media histórica: {_fmt(a.get('media_historica', 0))}")
            elif tipo == "INVENTARIO_IMPRODUCTIVO":
                lineas.append(f"  Días sin venta: {a.get('dias_sin_venta', 'N/D')}")
                if a.get("stock_minimo") and a.get("stock_actual"):
                    lineas.append(f"  Stock actual es {round(a['stock_actual']/a['stock_minimo'],1)}× el stock mínimo")
            if a.get("venta_bruta_14d"):
                lineas.append(f"  Venta bruta últimos 14 días: ${_fmt(a['venta_bruta_14d'])}")
            lineas.append(f"  Fecha referencia: {a.get('fecha', 'N/D')}")
    else:
        lineas.append("SECCIÓN B: Sin alertas de sobrestock o baja rotación.")

    # ── SECCIÓN C: Advertencias de pronóstico ─────────────────────────────────
    lineas.append("")
    if advertencias:
        lineas.append("═" * 60)
        lineas.append(f"SECCIÓN C: ADVERTENCIAS DE PRONÓSTICO ({len(advertencias)} productos)")
        lineas.append("═" * 60)
        for i, a in enumerate(advertencias, 1):
            lineas.append(f"\n[FORECAST-{i}] ID={a.get('id_alerta','')} | Producto: {a['producto']} (PLU {a['plu']}) | PDV: {a['pdv']}")
            lineas.append(f"  WMAPE del modelo: {a['wmape']:.3f} (supera 0.70 — baja confianza)")
            if a.get("usar_venta_real"):
                lineas.append("  Grupo FRUVER con WMAPE > 0.60: usar venta real últimos 7 días como referencia.")
    else:
        lineas.append("SECCIÓN C: Sin advertencias de pronóstico.")

    # ── SECCIÓN D: Datos pre-agrupados por pregunta de negocio ───────────────
    lineas.append("")
    lineas.append("═" * 60)
    lineas.append("SECCIÓN D: ANÁLISIS PRE-AGRUPADO POR PREGUNTA DE NEGOCIO")
    lineas.append("(Usa esta sección como base principal para responder P1–P6)")
    lineas.append("═" * 60)

    # P1 — Quiebre por PDV
    lineas.append("\n── P1: QUIEBRE POR PUNTO DE VENTA ──")
    if quiebre:
        from collections import defaultdict
        por_pdv: dict = defaultdict(list)
        for a in quiebre:
            por_pdv[f"{a['pdv']} — {a['nombre_pdv']}"].append(a)
        for pdv_label, items in sorted(por_pdv.items()):
            lineas.append(f"  {pdv_label}: {len(items)} producto(s) en riesgo")
            for a in items:
                cobert_str = f", cobertura={a['dias_cobertura']}d" if a.get("dias_cobertura") is not None else ""
                prior_str  = " [PRIORIDAD MÁXIMA]" if a.get("prioridad") == "MAXIMA" else ""
                nivel_str  = a.get("nivel_riesgo", "BAJO")
                lineas.append(
                    f"    • {a['producto']} (PLU {a['plu']}) | "
                    f"stock={_fmt(a['stock_actual'])}/mín={_fmt(a['stock_minimo'])}"
                    f"{cobert_str} | {nivel_str}{prior_str}"
                )
    else:
        lineas.append("  Sin productos en riesgo de quiebre esta semana.")

    # P2 — Sobrestock con baja rotación
    lineas.append("\n── P2: SOBRESTOCK Y BAJA ROTACIÓN POR PLU ──")
    urgentes    = [a for a in sobrestock if a.get("urgencia") == "URGENTE"]
    baja_rot    = [a for a in sobrestock if a.get("tipo") == "BAJA_ROTACION"]
    improductiv = [a for a in sobrestock if a.get("tipo") == "INVENTARIO_IMPRODUCTIVO"]

    if urgentes:
        lineas.append(f"  SOBRESTOCK URGENTE (perecederos): {len(urgentes)} producto(s)")
        for a in urgentes:
            lineas.append(
                f"    • {a['producto']} (PLU {a['plu']}, {a['pdv']}): "
                f"stock={_fmt(a['stock_actual'])} uds (mín={_fmt(a['stock_minimo'])})"
            )
    if baja_rot:
        lineas.append(f"  BAJA ROTACIÓN (>14 días sin venta significativa): {len(baja_rot)} producto(s)")
        for a in sorted(baja_rot, key=lambda x: x.get("dias_sin_venta", 0), reverse=True):
            lineas.append(
                f"    • {a['producto']} (PLU {a['plu']}, {a['pdv']}): "
                f"{a.get('dias_sin_venta','N/D')} días sin venta | "
                f"stock={_fmt(a['stock_actual'])}"
            )
    if improductiv:
        lineas.append(f"  INVENTARIO IMPRODUCTIVO (>30 días sin venta): {len(improductiv)} producto(s)")
        for a in sorted(improductiv, key=lambda x: x.get("dias_sin_venta", 0), reverse=True):
            ratio = round(a["stock_actual"] / a["stock_minimo"], 1) if a.get("stock_minimo") else "N/D"
            lineas.append(
                f"    • {a['producto']} (PLU {a['plu']}, {a['pdv']}): "
                f"{a.get('dias_sin_venta','N/D')} días sin venta | "
                f"stock={_fmt(a['stock_actual'])} ({ratio}× mínimo)"
            )
    if not (urgentes or baja_rot or improductiv):
        lineas.append("  Sin PLUs con sobrestock o baja rotación.")

    # P3 — Prioridad compras (quiebres ordenados por impacto económico)
    lineas.append("\n── P3: PRIORIDAD COMPRAS (por impacto económico — venta bruta 14 días) ──")
    if quiebre:
        top_compras = sorted(quiebre, key=lambda x: x.get("venta_bruta_14d") or 0, reverse=True)
        for rank, a in enumerate(top_compras, 1):
            vb  = a.get("venta_bruta_14d") or 0
            cob = f"{a['dias_cobertura']}d" if a.get("dias_cobertura") is not None else "N/D"
            dem = f"{_fmt(a['demanda_7d'])} uds/7d" if a.get("demanda_7d") else "N/D"
            lineas.append(
                f"  {rank}. {a['producto']} (PLU {a['plu']}, {a['pdv']}): "
                f"VB14d=${_fmt(vb)} | cobertura={cob} | demanda={dem} | "
                f"déficit={_fmt(max(0,(a.get('stock_minimo') or 0)-(a.get('stock_actual') or 0)))} uds"
            )
    else:
        lineas.append("  No hay compras urgentes identificadas.")

    # P4 — Alertas automáticas: qué reglas se activaron
    lineas.append("\n── P4: REGLAS DE NEGOCIO ACTIVADAS HOY ──")
    n_r1 = len(quiebre)
    n_r2 = sum(1 for a in quiebre if a.get("grupo") in ("FRUVER", "CARNES"))
    n_r3 = sum(1 for a in quiebre if a.get("prioridad") == "MAXIMA")
    n_r5 = len(baja_rot)
    n_r6 = len(urgentes)
    n_r7 = len(improductiv)
    n_r89 = len(advertencias)

    if n_r1:
        lineas.append(f"  R1  (stock bajo mínimo)          → {n_r1} productos")
    if n_r2:
        lineas.append(f"  R2  (perecederos baja cobertura) → {n_r2} productos de FRUVER/CARNES")
    if n_r3:
        lineas.append(f"  R3  (alerta confirmada comentario) → {n_r3} productos con prioridad MÁXIMA")
    if n_r5:
        lineas.append(f"  R5  (baja rotación)              → {n_r5} productos")
    if n_r6:
        lineas.append(f"  R6  (sobrestock perecedero)      → {n_r6} productos urgentes")
    if n_r7:
        lineas.append(f"  R7  (inventario improductivo)    → {n_r7} productos")
    if n_r89:
        lineas.append(f"  R8/R9 (WMAPE > 0.70)             → {n_r89} productos con pronóstico de baja confianza")
    if not any([n_r1, n_r2, n_r3, n_r5, n_r6, n_r7, n_r89]):
        lineas.append("  Ninguna regla activada — inventario en condiciones normales.")

    # P5 — Cifras para gerencia
    total_alertas = resumen["quiebre"] + resumen["sobrestock"] + resumen["forecast_warning"]
    perecederos_riesgo = sum(1 for a in quiebre if a.get("grupo") in ("FRUVER", "CARNES"))
    venta_en_riesgo    = sum(a.get("venta_bruta_14d") or 0 for a in quiebre)
    lineas.append("\n── P5: CIFRAS EJECUTIVAS PARA GERENCIA ──")
    lineas.append(f"  Total de alertas activas     : {total_alertas}")
    lineas.append(f"  Quiebres críticos            : {resumen['quiebre']} ({perecederos_riesgo} en perecederos)")
    lineas.append(f"  Sobrestock / baja rotación   : {resumen['sobrestock']}")
    lineas.append(f"  Pronósticos poco confiables  : {resumen['forecast_warning']}")
    lineas.append(f"  Venta en riesgo (quiebres)   : ${_fmt(venta_en_riesgo)} (acumulado 14 días)")
    lineas.append(f"  Fecha del análisis           : {resumen['fecha_calculo']}")

    # P6 — Contexto para automatización (datos que apoyan las oportunidades)
    lineas.append("\n── P6: CONTEXTO PARA AUTOMATIZACIÓN IA ──")
    lineas.append(f"  Reglas de negocio ejecutadas automáticamente hoy : 8 (R1–R9)")
    lineas.append(f"  Alertas generadas sin intervención humana         : {total_alertas}")
    lineas.append(f"  Productos con pronóstico de baja confianza        : {n_r89}")
    lineas.append(f"  PDVs monitoreados                                 : {len(set(a['pdv'] for a in quiebre + sobrestock))}")
    lineas.append(f"  Próximos candidatos a automatizar : reorden automático, notificaciones por PDV,")
    lineas.append(f"    ajuste de stock mínimos con ML, descuentos preventivos en perecederos.")

    return "\n".join(lineas)


def _fmt(v) -> str:
    """Formatea un número con separadores de miles."""
    if v is None:
        return "N/D"
    try:
        return f"{float(v):,.1f}"
    except (ValueError, TypeError):
        return str(v)
