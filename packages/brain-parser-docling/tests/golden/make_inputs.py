"""Writes the golden inputs. Run it only to add or change an input, then
regenerate the expected files with UPDATE_GOLDENS=1 (the PDF also needs fpdf2)."""

from datetime import UTC, datetime
from pathlib import Path

FIXED = datetime(2026, 12, 1, tzinfo=UTC)
HERE = Path(__file__).parent


def docx_input() -> None:
    import docx

    d = docx.Document()
    d.add_heading("Propuesta de mantenimiento ACME", 0)
    d.add_paragraph("Documento comercial de ejemplo, con datos inventados.")
    d.add_heading("Alcance", 1)
    d.add_paragraph("Mantenimiento preventivo de tres plantas solares, con visita trimestral.")
    d.add_heading("Plantas incluidas", 2)
    table = d.add_table(rows=3, cols=2)
    for r, row in enumerate([("Planta", "Potencia"), ("Norte", "12 MW"), ("Sur", "8 MW")]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    d.add_heading("Detalle por inversor", 3)
    d.add_paragraph("Por debajo del nivel de corte: se queda en su sección padre.")
    d.add_heading("Condiciones", 1)
    d.add_paragraph("Importe anual: 48.000 EUR. Vigencia: 3 años, renovable (cláusula_7).")
    d.add_heading("Alcance", 1)
    d.add_paragraph("Un segundo apartado con el mismo título recibe el sufijo -2.")
    d.core_properties.author = d.core_properties.last_modified_by = "The Company Brain authors"
    d.core_properties.created = d.core_properties.modified = FIXED
    d.save(HERE / "propuesta.docx")


def pptx_input() -> None:
    from pptx import Presentation

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[0])
    s.shapes.title.text = "Revisión trimestral"
    s.placeholders[1].text = "Equipo comercial, datos inventados"
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "Embudo"
    s.placeholders[1].text = "Tres oportunidades en negociación\nDos en propuesta"
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "Próximos pasos"
    s.placeholders[1].text = "Cerrar ACME antes de enero\nPreparar la oferta de Beta"
    p.core_properties.last_modified_by = "The Company Brain authors"
    p.core_properties.created = p.core_properties.modified = FIXED
    p.save(HERE / "revision.pptx")


def html_input() -> None:
    (HERE / "guia.html").write_text(
        """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>Guía</title></head><body>
<h1>Guía de soporte</h1>
<p>Cómo abrir un ticket, con datos inventados.</p>
<h2>Prioridades</h2>
<ul><li>Alta: <b>4 h</b></li><li>Baja: 3 días</li></ul>
<h2>Contacto</h2>
<p>Escribe con el <a href="https://example.com/form">formulario</a>.</p>
<script>document.title = "never in the output";</script>
</body></html>
""",
        encoding="utf-8",
        newline="\n",
    )


def pdf_input() -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_creation_date(FIXED)
    pdf.add_page()
    for size, style, text in [
        (18, "B", "Informe de visita"),
        (11, "", "Visita a la planta Norte el 12 de noviembre de 2026. Se revisaron los inversores."),
        (14, "B", "Hallazgos"),
        (11, "", "Dos inversores con alarmas de temperatura. El resto, sin incidencias."),
        (14, "B", "Conclusiones"),
        (11, "", "El cliente pide ampliar el contrato a la planta Sur."),
    ]:
        pdf.set_font("Helvetica", style, size)
        pdf.multi_cell(0, 8, text, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
    pdf.output(str(HERE / "informe.pdf"))


if __name__ == "__main__":
    docx_input()
    pptx_input()
    html_input()
    pdf_input()
