from docx import Document
from pptx import Presentation
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas
import os, sys

os.chdir(sys.argv[1])
d = Document()
d.add_heading("Пример")
d.add_page_break()
d.add_paragraph("Проверка Word")
d.save("report.docx")
p = Presentation()
for title in ["Alpha", "Слайд два"]:
    p.slides.add_slide(p.slide_layouts[0]).shapes.title.text = title
p.save("slides.pptx")
x = Workbook()
x.active.append(["Фамилия", 123])
x.create_sheet("Итоги").append(["Всего", 42])
x.save("book.xlsx")
c = Canvas("paper.pdf")
c.drawString(40, 700, "Hello PDF")
c.save()
if os.environ.get("OFFICE_LONG_TEST"):
    c = Canvas("long.pdf")
    for i in range(60):
        c.drawString(40, 700, "Number" + str(i + 1))
        c.showPage()
    c.save()
    d = Document()
    for i in range(60):
        if i:
            d.add_page_break()
        d.add_heading("Лист" + str(i + 1))
        d.add_paragraph(
            "Один два три четыре пять шесть семь восемь девять десять. " * 29
        )
    d.save("sixty.docx")
