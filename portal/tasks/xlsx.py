"""Выгрузка в Excel (.xlsx) без сторонних библиотек: один лист, жирная шапка, закреплённая первая строка,
автофильтр, ширина столбцов по содержимому. Даты — настоящими датами Excel (сортируются и фильтруются).

    build(title, header, rows) -> bytes
        header — ["Номер", "Создана", …]; rows — списки значений: str, int, float, date, datetime, bool, None
"""
import io
import zipfile
from datetime import date, datetime
from xml.sax.saxutils import escape

EPOCH = datetime(1899, 12, 30)
_BAD = {c: None for c in range(32) if c not in (9, 10, 13)}  # управляющие символы XML не допускает


def _col(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _text(v):
    return escape(str(v).translate(_BAD))


def _cell(ref, v, header=False):
    if v is None or v == "":
        return ""
    if header:
        return f'<c r="{ref}" t="inlineStr" s="1"><is><t xml:space="preserve">{_text(v)}</t></is></c>'
    if isinstance(v, bool):
        return f'<c r="{ref}" t="inlineStr"><is><t>{"Да" if v else "Нет"}</t></is></c>'
    if isinstance(v, datetime):
        if v.tzinfo:
            v = v.astimezone().replace(tzinfo=None)
        return f'<c r="{ref}" s="3"><v>{(v - EPOCH).total_seconds() / 86400:.6f}</v></c>'
    if isinstance(v, date):
        return f'<c r="{ref}" s="2"><v>{(datetime(v.year, v.month, v.day) - EPOCH).days}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"><v>{v}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_text(v)}</t></is></c>'


def _width(v):
    if isinstance(v, datetime):
        return 16
    if isinstance(v, date):
        return 11
    return max((len(x) for x in str(v if v is not None else "").split("\n")), default=0)


def build(title, header, rows):
    title = "".join(ch for ch in str(title or "Лист") if ch not in '[]:*?/\\')[:31] or "Лист"
    widths = [min(60, max(8, _width(h) + 2)) for h in header]
    lines = []
    for r_i, row in enumerate([header] + [list(r) for r in rows]):
        cells = []
        for c_i, v in enumerate(row):
            cells.append(_cell(f"{_col(c_i)}{r_i + 1}", v, header=r_i == 0))
            if r_i and c_i < len(widths):
                widths[c_i] = min(60, max(widths[c_i], _width(v) + 2))
        lines.append(f'<row r="{r_i + 1}">{"".join(cells)}</row>')
    last = f"{_col(max(len(header), 1) - 1)}{len(rows) + 1}"
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
             'state="frozen"/></sheetView></sheetViews>'
             f'<cols>{cols}</cols><sheetData>{"".join(lines)}</sheetData>'
             f'<autoFilter ref="A1:{last}"/></worksheet>')
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="2"><numFmt numFmtId="164" formatCode="dd.mm.yyyy"/>'
              '<numFmt numFmtId="165" formatCode="dd.mm.yyyy hh:mm"/></numFmts>'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
              '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFEEF1F5"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
              '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
              '</styleSheet>')
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_text(title)}" sheetId="1" r:id="rId1"/></sheets>'
        '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
        f"'{_text(title)}'!$A$1:${last[:len(last) - len(str(len(rows) + 1))]}${len(rows) + 1}</definedName></definedNames>"
        '</workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/styles.xml": styles,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()
