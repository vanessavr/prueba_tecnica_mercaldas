"""
Generador de PDF ejecutivo para el Copiloto Operativo Mercaldas.

Produce un documento visualmente estructurado con:
  - Portada con título, fecha y resumen de alertas
  - Resumen para gerencia
  - Las 6 preguntas de negocio respondidas
  - Tabla de estadísticas de alertas

Requiere: reportlab
"""

from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.logging_config import get_logger

logger = get_logger(__name__)

# ── Paleta de colores Mercaldas ──────────────────────────────────────────────
AZUL_OSCURO  = colors.HexColor("#003366")
AZUL_MEDIO   = colors.HexColor("#0066CC")
NARANJA      = colors.HexColor("#E65100")
GRIS_CLARO   = colors.HexColor("#F5F5F5")
GRIS_BORDE   = colors.HexColor("#CCCCCC")
VERDE        = colors.HexColor("#1B5E20")
ROJO         = colors.HexColor("#B71C1C")
AMARILLO_OSC = colors.HexColor("#F57F17")
BLANCO       = colors.white

W, H = A4

# ── Estilos de párrafo ───────────────────────────────────────────────────────
S = {
    "rec_id": ParagraphStyle(
        "rec_id",
        fontName="Helvetica",
        fontSize=7,
        textColor=colors.HexColor("#888888"),
        spaceAfter=1,
    ),
    "rec_producto": ParagraphStyle(
        "rec_producto",
        fontName="Helvetica-Bold",
        fontSize=9,
        textColor=colors.HexColor("#111111"),
        spaceAfter=2,
    ),
    "rec_accion": ParagraphStyle(
        "rec_accion",
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#333333"),
        alignment=TA_JUSTIFY,
        leading=13,
    ),
    "rec_escalar": ParagraphStyle(
        "rec_escalar",
        fontName="Helvetica-Oblique",
        fontSize=9,
        textColor=colors.HexColor("#7B4F00"),
        alignment=TA_JUSTIFY,
        leading=13,
    ),
    "empresa": ParagraphStyle(
        "empresa",
        fontName="Helvetica-Bold",
        fontSize=22,
        textColor=BLANCO,
        alignment=TA_CENTER,
        spaceAfter=2,
    ),
    "subtitulo_portada": ParagraphStyle(
        "subtitulo_portada",
        fontName="Helvetica",
        fontSize=13,
        textColor=BLANCO,
        alignment=TA_CENTER,
        spaceAfter=4,
    ),
    "fecha_portada": ParagraphStyle(
        "fecha_portada",
        fontName="Helvetica",
        fontSize=10,
        textColor=colors.HexColor("#B0C4DE"),
        alignment=TA_CENTER,
    ),
    "seccion": ParagraphStyle(
        "seccion",
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=BLANCO,
        alignment=TA_LEFT,
        leftIndent=6,
        spaceBefore=4,
        spaceAfter=4,
    ),
    "pregunta": ParagraphStyle(
        "pregunta",
        fontName="Helvetica-Bold",
        fontSize=9,
        textColor=AZUL_OSCURO,
        spaceBefore=6,
        spaceAfter=2,
    ),
    "respuesta": ParagraphStyle(
        "respuesta",
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#222222"),
        alignment=TA_JUSTIFY,
        leftIndent=10,
        spaceAfter=4,
        leading=13,
    ),
    "resumen_cuerpo": ParagraphStyle(
        "resumen_cuerpo",
        fontName="Helvetica",
        fontSize=10,
        textColor=colors.HexColor("#111111"),
        alignment=TA_JUSTIFY,
        leading=15,
        spaceAfter=6,
    ),
    "pie": ParagraphStyle(
        "pie",
        fontName="Helvetica",
        fontSize=7,
        textColor=colors.HexColor("#888888"),
        alignment=TA_CENTER,
    ),
    "stat_label": ParagraphStyle(
        "stat_label",
        fontName="Helvetica-Bold",
        fontSize=8,
        textColor=BLANCO,
        alignment=TA_CENTER,
    ),
    "stat_valor": ParagraphStyle(
        "stat_valor",
        fontName="Helvetica-Bold",
        fontSize=20,
        textColor=BLANCO,
        alignment=TA_CENTER,
    ),
}

_PREGUNTAS = [
    ("P1", "¿Qué productos tienen riesgo de quiebre esta semana por PDV?",       "quiebre_semana"),
    ("P2", "¿Qué PLUs tienen sobrestock con baja rotación?",                      "sobrestock_baja_rotacion"),
    ("P3", "¿Qué productos hay que revisar con prioridad en compras?",            "prioridad_compras"),
    ("P4", "¿Qué situaciones activan una alerta automática hoy?",                 "alertas_automaticas"),
    ("P5", "¿Cómo le explicamos el estado del inventario a gerencia hoy?",        "explicacion_gerencia"),
    ("P6", "¿Qué tareas operativas podría automatizar un agente de IA?",          "automatizacion_ia"),
]


def generar_pdf_ejecutivo(
    agente_json: dict,
    fecha_analisis: str,
    resumen_alertas: str,
    n_quiebres: int,
    n_sobrestock: int,
    n_forecast: int,
    output_dir: str | Path,
) -> Path:
    """
    Genera el PDF ejecutivo del Copiloto Mercaldas.

    Args:
        agente_json      : dict con resumen_gerencia, recomendaciones, respuestas_negocio
        fecha_analisis   : string de fecha/hora del análisis
        resumen_alertas  : una línea de resumen (total de alertas)
        n_quiebres       : cantidad de alertas de quiebre
        n_sobrestock     : cantidad de alertas de sobrestock
        n_forecast       : cantidad de advertencias de forecast
        output_dir       : carpeta de salida

    Returns:
        Path del PDF generado.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pdf_path  = output_dir / f"reporte_ejecutivo_mercaldas_{timestamp}.pdf"

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.5 * cm,
        bottomMargin=2 * cm,
        title="Reporte Ejecutivo Mercaldas",
        author="Copiloto Operativo IA",
    )

    story = []

    # ── PORTADA ──────────────────────────────────────────────────────────────
    story += _portada(fecha_analisis, resumen_alertas)

    # ── TARJETAS DE ESTADÍSTICAS ─────────────────────────────────────────────
    story += _tarjetas_stats(n_quiebres, n_sobrestock, n_forecast)
    story.append(Spacer(1, 0.4 * cm))

    # ── RESUMEN PARA GERENCIA ────────────────────────────────────────────────
    story += _seccion_resumen(agente_json.get("resumen_gerencia", "Sin información."))

    # ── RECOMENDACIONES INDIVIDUALES DE LA IA ───────────────────────────────
    story += _seccion_recomendaciones(agente_json.get("recomendaciones", []))

    # ── PREGUNTAS DE NEGOCIO ─────────────────────────────────────────────────
    story += _seccion_preguntas(agente_json.get("respuestas_negocio", {}))

    # ── PIE DE PÁGINA (estático en el flow, no en canvas) ───────────────────
    story.append(Spacer(1, 0.6 * cm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=GRIS_BORDE))
    story.append(Spacer(1, 0.2 * cm))
    story.append(Paragraph(
        f"Generado por Copiloto Operativo Mercaldas · {fecha_analisis} · "
        "Este documento es de uso interno. Información confidencial.",
        S["pie"],
    ))

    doc.build(story)
    logger.info("PDF ejecutivo generado: %s", pdf_path)
    return pdf_path


# ─────────────────────────────────────────────────────────────────────────────
# Bloques de contenido
# ─────────────────────────────────────────────────────────────────────────────

def _portada(fecha: str, resumen: str) -> list:
    """Bloque de portada con fondo azul oscuro."""
    ancho = W - 3.6 * cm

    datos = [
        [Paragraph("MERCALDAS", S["empresa"])],
        [Paragraph("Copiloto Operativo de Inventario", S["subtitulo_portada"])],
        [Paragraph(f"Reporte Ejecutivo  ·  {fecha}", S["fecha_portada"])],
        [Paragraph(resumen, S["fecha_portada"])],
    ]
    portada = Table(datos, colWidths=[ancho])
    portada.setStyle(TableStyle([
        ("BACKGROUND",   (0, 0), (-1, -1), AZUL_OSCURO),
        ("TOPPADDING",   (0, 0), (0, 0), 20),
        ("BOTTOMPADDING",(0, 3), (0, 3), 20),
        ("TOPPADDING",   (0, 1), (0, 3),  6),
        ("BOTTOMPADDING",(0, 0), (0, 2),  6),
        ("LEFTPADDING",  (0, 0), (-1, -1), 14),
        ("RIGHTPADDING", (0, 0), (-1, -1), 14),
    ]))
    return [portada, Spacer(1, 0.5 * cm)]


def _tarjetas_stats(quiebres: int, sobrestock: int, forecast: int) -> list:
    """Tres tarjetas de color con los conteos de alertas."""
    ancho_col = (W - 3.6 * cm) / 3

    def _celda(n: int, etiqueta: str, color_fondo):
        return Table(
            [
                [Paragraph(str(n), S["stat_valor"])],
                [Paragraph(etiqueta, S["stat_label"])],
            ],
            colWidths=[ancho_col - 0.3 * cm],
        ), color_fondo

    tarjetas = [
        _celda(quiebres,  "QUIEBRES",  ROJO),
        _celda(sobrestock,"SOBRESTOCK / BAJA ROTACIÓN", NARANJA),
        _celda(forecast,  "ALERTAS FORECAST", AZUL_MEDIO),
    ]

    celdas_tabla = []
    estilos      = [
        ("LEFTPADDING",  (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING",   (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 0),
        ("VALIGN",       (0, 0), (-1, -1), "MIDDLE"),
    ]

    for idx, (subtabla, color_fondo) in enumerate(tarjetas):
        subtabla.setStyle(TableStyle([
            ("BACKGROUND",   (0, 0), (-1, -1), color_fondo),
            ("TOPPADDING",   (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING",(0, 0), (-1, -1), 10),
            ("LEFTPADDING",  (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("ROUNDEDCORNERS", [4]),
        ]))
        celdas_tabla.append(subtabla)

    fila = Table([celdas_tabla], colWidths=[ancho_col] * 3)
    fila.setStyle(TableStyle([
        ("LEFTPADDING",  (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING",   (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 0),
    ]))
    return [fila]


def _encabezado_seccion(texto: str, color=AZUL_OSCURO) -> list:
    """Barra de color con texto blanco como encabezado de sección."""
    ancho = W - 3.6 * cm
    tabla = Table([[Paragraph(texto, S["seccion"])]], colWidths=[ancho])
    tabla.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), color),
        ("TOPPADDING",    (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 8),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 8),
    ]))
    return [Spacer(1, 0.3 * cm), tabla, Spacer(1, 0.2 * cm)]


def _seccion_resumen(resumen: str) -> list:
    elementos = _encabezado_seccion("RESUMEN PARA GERENCIA", AZUL_OSCURO)
    elementos.append(Paragraph(_limpiar(resumen), S["resumen_cuerpo"]))
    return elementos


def _seccion_recomendaciones(recomendaciones: list) -> list:
    """Tarjetas individuales de recomendación IA, una por alerta."""
    if not recomendaciones:
        return []

    _COLOR_AREA = {
        "COMPRAS":     ROJO,
        "INVENTARIOS": NARANJA,
        "OPERACIONES": AZUL_MEDIO,
    }
    _COLOR_AREA_DEFAULT = colors.HexColor("#546E7A")

    elementos = _encabezado_seccion(
        f"RECOMENDACIONES DE LA IA  ({len(recomendaciones)} alertas)", VERDE
    )

    ancho_total = W - 3.6 * cm
    ancho_badge = 2.2 * cm
    ancho_cuerpo = ancho_total - ancho_badge - 0.2 * cm

    for rec in recomendaciones:
        area    = str(rec.get("area", "")).upper()
        id_ale  = str(rec.get("id_alerta", ""))
        accion  = str(rec.get("accion", ""))
        es_escalar = "información insuficiente" in accion.lower() or "escalar" in accion.lower()

        color_area = _COLOR_AREA.get(area, _COLOR_AREA_DEFAULT)
        color_fondo = colors.HexColor("#FFF8E1") if es_escalar else GRIS_CLARO
        color_borde = colors.HexColor("#F9A825") if es_escalar else GRIS_BORDE

        # Badge lateral con el área
        badge = Table(
            [[Paragraph(area, ParagraphStyle(
                "badge_area",
                fontName="Helvetica-Bold",
                fontSize=7,
                textColor=BLANCO,
                alignment=TA_CENTER,
            ))]],
            colWidths=[ancho_badge],
        )
        badge.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), color_area),
            ("TOPPADDING",    (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING",   (0, 0), (-1, -1), 3),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 3),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ]))

        # Cuerpo: ID + acción
        estilo_accion = S["rec_escalar"] if es_escalar else S["rec_accion"]
        cuerpo = Table(
            [
                [Paragraph(_limpiar(id_ale), S["rec_id"])],
                [Paragraph(_limpiar(accion), estilo_accion)],
            ],
            colWidths=[ancho_cuerpo],
        )
        cuerpo.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), color_fondo),
            ("TOPPADDING",    (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
            ("LEFTPADDING",   (0, 0), (-1, -1), 8),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 8),
            ("BOX",           (0, 0), (-1, -1), 0.5, color_borde),
        ]))

        fila = Table(
            [[badge, cuerpo]],
            colWidths=[ancho_badge, ancho_cuerpo + 0.2 * cm],
        )
        fila.setStyle(TableStyle([
            ("TOPPADDING",    (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("LEFTPADDING",   (0, 0), (-1, -1), 0),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 0),
            ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ]))

        elementos.append(fila)
        elementos.append(Spacer(1, 0.15 * cm))

    return elementos


def _seccion_preguntas(respuestas: dict) -> list:
    elementos = _encabezado_seccion("PREGUNTAS DE NEGOCIO", AZUL_MEDIO)

    colores_num = [ROJO, NARANJA, NARANJA, AZUL_MEDIO, AZUL_OSCURO, VERDE]

    for (cod, pregunta, clave), color_num in zip(_PREGUNTAS, colores_num):
        respuesta = respuestas.get(clave, "Sin respuesta disponible.")
        ancho_total = W - 3.6 * cm

        # Número de pregunta con color
        num_tabla = Table(
            [[Paragraph(cod, ParagraphStyle(
                "num",
                fontName="Helvetica-Bold",
                fontSize=9,
                textColor=BLANCO,
                alignment=TA_CENTER,
            ))]],
            colWidths=[1 * cm],
            rowHeights=[0.5 * cm],
        )
        num_tabla.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), color_num),
            ("TOPPADDING",    (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING",   (0, 0), (-1, -1), 2),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 2),
        ]))

        fila_pregunta = Table(
            [[num_tabla, Paragraph(pregunta, S["pregunta"])]],
            colWidths=[1.1 * cm, ancho_total - 1.1 * cm],
        )
        fila_pregunta.setStyle(TableStyle([
            ("TOPPADDING",    (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("LEFTPADDING",   (0, 0), (-1, -1), 0),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 0),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ]))

        # Respuesta en recuadro gris claro
        respuesta_tabla = Table(
            [[Paragraph(_limpiar(respuesta), S["respuesta"])]],
            colWidths=[ancho_total],
        )
        respuesta_tabla.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), GRIS_CLARO),
            ("TOPPADDING",    (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LEFTPADDING",   (0, 0), (-1, -1), 10),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
            ("BOX",           (0, 0), (-1, -1), 0.5, GRIS_BORDE),
        ]))

        elementos.append(fila_pregunta)
        elementos.append(respuesta_tabla)
        elementos.append(Spacer(1, 0.25 * cm))

    return elementos


# ─────────────────────────────────────────────────────────────────────────────
# Utilidades
# ─────────────────────────────────────────────────────────────────────────────

def _limpiar(texto: str) -> str:
    """Escapa caracteres especiales de XML que reportlab no tolera."""
    return (
        str(texto)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
