"""Свой бланк заявки — для категорий типа form. Два способа (mode):
  docx  — готовый файл Word с подстановками {…}: администратор загружает его, программа сама находит в нём поля
          и строки таблиц, которые повторяются (сотрудники, объекты, согласующие), а печатает, заполняя этот файл;
  build — бланк собирается в конструкторе.
Конструктор («Бланк» в меню категории):
поля, которые заполняют в заявке, и сам бланк — абзацы текста и таблицы, как на листе Word. В тексте и ячейках —
подстановки в фигурных скобках: {Дата}, {Ф.И.О.}, {Объекты}, {Название поля}…  Таблица бывает своей (ячейки как
в Excel) или с источником строк: по строке на каждого сотрудника, объект или согласующего заявки.

Описание бланка (categories.blank):
  page:   orientation portrait|landscape, font, size (пт), margins [верх, право, низ, лево] (мм)
  fields: [{id: "f1", name, type: text|textarea|date|number|select, options: [...], required}]
  blocks: [{type: text, text, align, bold, italic, size, after}
           {type: table, source: none|employees|objects|approvers, border, header, size,
            cols: [{title, width, align, value}], cells: [[текст ячейки, …], …] (своя таблица)}
           {type: break}]
Значения полей у заявки — requests.data {id поля: значение}.
"""
import copy
import io
import re
import zipfile
from datetime import date

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

from ..constants import STORE_ACTIONS
from ..text import fmt_date, norm, parse_date, short_fio

FIELD_TYPES = {"text": "Строка", "textarea": "Несколько строк", "date": "Дата", "number": "Число",
               "select": "Выбор из списка"}
SOURCES = {"none": "Своя таблица", "employees": "Сотрудники", "objects": "Объекты", "approvers": "Согласующие"}
FONTS = ["Times New Roman", "Arial", "Calibri", "Courier New"]
ALIGNS = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT,
          "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}

# подстановки: общие — везде; «сотрудник» — в строках таблицы сотрудников (вне её — первый сотрудник заявки)
GENERAL = ["Дата", "Дата словами", "Номер", "Тип заявки", "Учреждение", "Сотрудники", "Объекты", "Примечание",
           "Руководитель: должность", "Руководитель: Ф.И.О."]
EMPLOYEE = ["Ф.И.О.", "Фамилия И.О.", "Должность", "Подразделение", "Отдел", "Телефон", "Паспорт"]
# согласующий: в строке таблицы согласующих — каждый, в тексте — первый; {Должность} и {Ф.И.О.} в строке таблицы
# согласующих конструктора — то же самое
APPROVER = ["Согласующий: должность", "Согласующий: Ф.И.О."]
ROW = {"employees": ["№"] + EMPLOYEE, "objects": ["№", "Название"],
       "approvers": ["№", "Должность", "Ф.И.О."] + APPROVER, "none": []}
HEAD = ("Руководитель: должность", "Руководитель: Ф.И.О.")
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября",
          "декабря"]
PH = re.compile(r"\{([^{}\n]{1,60})\}")
LIMITS = dict(fields=60, blocks=200, cols=20, rows=100, text=5000, cell=1000, options=100)


class BlankError(ValueError):
    pass


def reserved():
    return {norm(n) for n in GENERAL + EMPLOYEE + APPROVER + ["№", "Название"]}


# ---------- описание бланка ----------

def sample():
    """Образец для новой категории: шапка, сотрудники, объекты, основание, подписи."""
    sign = dict(type="table", source="none", border=False, header=False, size=None,
                cols=[dict(title="", width=45, align="left", value=""), dict(title="", width=25, align="center", value=""),
                      dict(title="", width=30, align="left", value="")],
                cells=[["{Руководитель: должность}", "____________", "{Руководитель: Ф.И.О.}"]])
    return dict(
        page=dict(orientation="portrait", font="Times New Roman", size=12, margins=[20, 15, 20, 25]),
        fields=[dict(id="f1", name="Основание", type="textarea", options=[], required=False)],
        blocks=[
            dict(type="text", text="ЗАЯВКА № {Номер}", align="center", bold=True, italic=False, size=14, after=0),
            dict(type="text", text="от {Дата словами}", align="center", bold=False, italic=False, size=None, after=12),
            dict(type="text", text="**{Тип заявки}** для сотрудников:", align="left", bold=False, italic=False,
                 size=None, after=6),
            dict(type="table", source="employees", border=True, header=True, size=None, cells=[],
                 cols=[dict(title="№", width=6, align="center", value="{№}"),
                       dict(title="Ф.И.О.", width=34, align="left", value="{Ф.И.О.}"),
                       dict(title="Должность", width=30, align="left", value="{Должность}"),
                       dict(title="Подразделение", width=30, align="left", value="{Подразделение}\n{Отдел}")]),
            dict(type="text", text="", align="left", bold=False, italic=False, size=None, after=0),
            dict(type="table", source="objects", border=True, header=True, size=None, cells=[],
                 cols=[dict(title="№", width=6, align="center", value="{№}"),
                       dict(title="Объект", width=94, align="left", value="{Название}")]),
            dict(type="text", text="\nОснование: {Основание}", align="justify", bold=False, italic=False, size=None,
                 after=18),
            sign,
        ])


def _s(v, n):
    return str(v if v is not None else "")[:n]


def _int(v, lo, hi, default):
    try:
        return min(hi, max(lo, int(v)))
    except (TypeError, ValueError):
        return default


def _col(c):
    c = c if isinstance(c, dict) else {}
    return dict(title=_s(c.get("title"), 200), width=_int(c.get("width"), 1, 100, 20),
                align=c.get("align") if c.get("align") in ALIGNS else "left", value=_s(c.get("value"), LIMITS["cell"]))


def _block(b):
    t = b.get("type") if isinstance(b, dict) else None
    size = _int(b.get("size"), 6, 36, None) if t in ("text", "table") and b.get("size") else None
    if t == "text":
        return dict(type="text", text=_s(b.get("text"), LIMITS["text"]), size=size,
                    align=b.get("align") if b.get("align") in ALIGNS else "left",
                    bold=bool(b.get("bold")), italic=bool(b.get("italic")), after=_int(b.get("after"), 0, 72, 6))
    if t == "table":
        cols = [_col(c) for c in (b.get("cols") or [])[:LIMITS["cols"]]] or [_col({})]
        source = b.get("source") if b.get("source") in SOURCES else "none"
        cells = []
        if source == "none":
            for row in (b.get("cells") or [])[:LIMITS["rows"]]:
                row = [_s(x, LIMITS["cell"]) for x in (row if isinstance(row, list) else [])][:len(cols)]
                cells.append(row + [""] * (len(cols) - len(row)))
            cells = cells or [[""] * len(cols)]
        return dict(type="table", source=source, border=bool(b.get("border")), header=bool(b.get("header")),
                    size=size, cols=cols, cells=cells)
    if t == "break":
        return dict(type="break")
    return None


def normalize(d):
    """Описание из конструктора -> (чистое описание, предупреждения). Ошибки в полях — BlankError."""
    d = d if isinstance(d, dict) else {}
    p = d.get("page") or {}
    m = p.get("margins") if isinstance(p.get("margins"), list) else []
    page = dict(orientation="landscape" if p.get("orientation") == "landscape" else "portrait",
                font=p.get("font") if p.get("font") in FONTS else FONTS[0], size=_int(p.get("size"), 8, 16, 12),
                margins=[_int(m[i] if i < len(m) else None, 5, 50, dv) for i, dv in enumerate([20, 15, 20, 25])])
    fields, names, ids = [], set(), set()
    for f in (d.get("fields") or [])[:LIMITS["fields"]]:
        if not isinstance(f, dict):
            continue
        name = " ".join(_s(f.get("name"), 60).replace("{", "").replace("}", "").split())
        if not name:
            raise BlankError("У поля нет названия")
        if norm(name) in reserved():
            raise BlankError(f"«{name}» — уже есть такая подстановка, назовите поле иначе")
        if norm(name) in names:
            raise BlankError(f"Поле «{name}» повторяется")
        names.add(norm(name))
        fid = f.get("id") if re.fullmatch(r"f\d{1,6}", str(f.get("id") or "")) and f.get("id") not in ids else None
        fid = fid or f"f{max([int(i[1:]) for i in ids] + [len(fields)]) + 1}"
        while fid in ids:
            fid = f"f{int(fid[1:]) + 1}"
        ids.add(fid)
        type_ = f.get("type") if f.get("type") in FIELD_TYPES else "text"
        opts = [" ".join(_s(o, 200).split()) for o in (f.get("options") or [])][:LIMITS["options"]]
        fields.append(dict(id=fid, name=name, type=type_, required=bool(f.get("required")),
                           options=[o for o in dict.fromkeys(opts) if o] if type_ == "select" else []))
    blocks = [b for b in (_block(b) for b in (d.get("blocks") or [])[:LIMITS["blocks"]]) if b]
    f = d.get("found") if isinstance(d.get("found"), dict) else {}
    rows = f.get("rows") if isinstance(f.get("rows"), dict) else {}
    found = dict(used=[_s(n, 60) for n in (f.get("used") or [])[:100] if isinstance(n, str)],
                 rows={k: _int(rows.get(k), 0, 999, 0) for k in ("employees", "objects", "approvers")})
    out = dict(mode="docx" if d.get("mode") == "docx" else "build", page=page, fields=fields, blocks=blocks, found=found)
    return out, unknown(out)


def _texts(d):
    """(текст, источник строк) всех мест бланка, где могут быть подстановки."""
    for b in d.get("blocks", []):
        if b["type"] == "text":
            yield b["text"], "none"
        elif b["type"] == "table":
            for c in b["cols"]:
                yield c["title"], "none"
                if b["source"] != "none":
                    yield c["value"], b["source"]
            for row in b["cells"]:
                for x in row:
                    yield x, "none"


def unknown(d):
    """Подстановки, которых программа не знает (опечатка или удалённое поле). У бланка из Word таких нет:
    всё незнакомое в нём — поля."""
    if d.get("mode") == "docx":
        return []
    known = {norm(n) for n in GENERAL + EMPLOYEE + APPROVER} | {norm(f["name"]) for f in d.get("fields", [])}
    out = []
    for text, src in _texts(d):
        for m in PH.finditer(text):
            n = m.group(1).strip()
            if norm(n) not in known | {norm(x) for x in ROW[src]} and n not in out:
                out.append(n)
    return out


def uses(d, *names):
    keys = {norm(n) for n in names}
    if d.get("mode") == "docx":
        return bool(keys & {norm(n) for n in d.get("found", {}).get("used", [])})
    return any(norm(m.group(1)) in keys for text, _ in _texts(d) for m in PH.finditer(text))


def needs_approvers(d):
    if d.get("mode") == "docx":
        return bool(d.get("found", {}).get("rows", {}).get("approvers")) or uses(d, *APPROVER)
    return any(b["type"] == "table" and b["source"] == "approvers" for b in d.get("blocks", []))


def get(cat):
    """Описание бланка категории; у новой — бланк из Word (файл ещё не загружен), конструктор — с образцом."""
    if cat.get("blank") and cat["blank"].get("blocks") is not None:
        return dict(dict(mode="build", found=dict(used=[], rows={})), **cat["blank"])
    return dict(sample(), mode="docx")


# ---------- значения заявки ----------

def field_values(d, form):
    """Значения полей из формы заявки (name="fld_<id>") -> (data, ошибки)."""
    data, errors = {}, []
    for f in d["fields"]:
        v = str(form.get("fld_" + f["id"], "")).strip()
        if f["type"] == "date":
            v = parse_date(v).isoformat() if parse_date(v) else ""
        elif f["type"] != "textarea":
            v = " ".join(v.split())
        if v:
            data[f["id"]] = v[:LIMITS["text"]]
        elif f["required"]:
            errors.append(f"Заполните поле «{f['name']}»")
    return data, errors


def shown_values(d, data):
    """[(поле, значение для показа)] — для карточки заявки и API."""
    return [(f, fmt_date(data[f["id"]]) if f["type"] == "date" else data[f["id"]])
            for f in d["fields"] if data.get(f["id"])]


def _date_words(v):
    v = v if isinstance(v, date) else parse_date(str(v)[:10])
    return f"«{v.day:02d}» {MONTHS[v.month - 1]} {v.year} г." if v else ""


def _emp(e):
    e = e or {}
    return {"Ф.И.О.": e.get("fio", ""), "Фамилия И.О.": e.get("short_fio") or short_fio(e.get("fio")),
            "Должность": e.get("position", ""), "Подразделение": e.get("subdivision", ""),
            "Отдел": e.get("department", ""), "Телефон": e.get("phone", ""), "Паспорт": e.get("passport", "")}


def context(d, r, org_name):
    emps = r.get("employees") or []
    ctx = {"Дата": fmt_date(r.get("doc_date")), "Дата словами": _date_words(r.get("doc_date")),
           "Номер": r.get("number") or "", "Тип заявки": STORE_ACTIONS.get(r.get("action"), ""),
           "Учреждение": org_name or "", "Примечание": r.get("note") or "",
           "Сотрудники": ", ".join(e.get("short_fio") or short_fio(e.get("fio")) for e in emps),
           "Объекты": ", ".join(z["name"] for z in r.get("zones") or []),
           "Руководитель: должность": r.get("head_position") or "", "Руководитель: Ф.И.О.": r.get("head_name") or ""}
    ctx |= _emp(emps[0] if emps else None)
    ctx |= _appr((r.get("approvers") or [None])[0])
    ctx |= {f["name"]: v for f, v in shown_values(d, r.get("data") or {})}
    return {norm(k): v for k, v in ctx.items()}


def _appr(a):
    a = a or {}
    return {"Согласующий: должность": a.get("position", ""), "Согласующий: Ф.И.О.": a.get("name", "")}


def _rows(b, r, ctx):
    """Контексты строк таблицы: по строке на сотрудника / объект / согласующего (пусто — одна пустая строка)."""
    if b["source"] == "employees":
        items = [_emp(e) for e in r.get("employees") or []]
    elif b["source"] == "objects":
        items = [{"Название": z["name"]} for z in r.get("zones") or []]
    else:
        items = [{"Должность": a["position"], "Ф.И.О.": a["name"]} | _appr(a) for a in r.get("approvers") or []]
    rows = [ctx | {norm(k): v for k, v in (it | {"№": str(i)}).items()} for i, it in enumerate(items, 1)]
    return rows or [ctx | {norm(n): "" for n in ROW[b["source"]]}]


def preview_data(r, org_name):
    """Заявка-пример для живого предпросмотра в конструкторе: общие значения (без полей — их подставит страница)
    и строки таблиц по каждому источнику."""
    return dict(base=context(dict(fields=[]), r, org_name),
                rows={s: [{k: v for k, v in row.items() if k in {norm(n) for n in ROW[s]}}
                          for row in _rows(dict(source=s), r, {})] for s in ("employees", "objects", "approvers")})


def fill(text, ctx, keep=False):
    """Подставить значения; незнакомая подстановка — пусто (keep — оставить как есть, для проверки бланка)."""
    return PH.sub(lambda m: str(ctx.get(norm(m.group(1)), m.group(0) if keep else "")), text)


# ---------- Word ----------

def _font(style, name, size):
    style.font.name, style.font.size = name, Pt(size)
    rpr = style.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), name)


def _write(par, text, ctx, keep, bold=False, italic=False, size=None):
    """Текст с подстановками в абзац: **жирный** фрагмент, перенос строки — новая строка."""
    for k, seg in enumerate(text.split("**")):
        lines = fill(seg, ctx, keep).split("\n")
        for i, line in enumerate(lines):
            run = par.add_run(line)
            run.bold, run.italic = bold or k % 2 == 1 or None, italic or None
            if size:
                run.font.size = Pt(size)
            if i < len(lines) - 1:
                run.add_break()


def _cell(cell, text, ctx, keep, align, bold, size):
    par = cell.paragraphs[0]
    par.alignment = ALIGNS[align]
    par.paragraph_format.space_after = Pt(0)
    _write(par, text, ctx, keep, bold=bold, size=size)


def _table(doc, b, r, ctx, keep, usable, raw=False):
    cols = b["cols"]
    t = doc.add_table(rows=0, cols=len(cols))
    if b["border"]:
        t.style = doc.styles["Table Grid"]
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    total = sum(c["width"] for c in cols)
    widths = [int(usable * c["width"] / total) for c in cols]
    if b["header"]:
        row = t.add_row()
        for cell, c in zip(row.cells, cols):
            _cell(cell, c["title"], ctx, keep, "center", True, b["size"])
        hdr = OxmlElement("w:tblHeader")  # заголовок повторяется на каждой странице
        hdr.set(qn("w:val"), "true")
        row._tr.get_or_add_trPr().append(hdr)
    if b["source"] != "none":
        for rc in ([{}] if raw else _rows(b, r, ctx)):
            row = t.add_row()
            for cell, c in zip(row.cells, cols):
                v = c["value"]
                if raw and b["source"] == "approvers":  # в Word строку согласующих узнают по этим подстановкам
                    v = v.replace("{Должность}", "{" + APPROVER[0] + "}").replace("{Ф.И.О.}", "{" + APPROVER[1] + "}")
                _cell(cell, v, rc, keep, c["align"], False, b["size"])
    else:
        for vals in b["cells"]:
            row = t.add_row()
            for cell, c, v in zip(row.cells, cols, vals):
                _cell(cell, v, ctx, keep, c["align"], False, b["size"])
    for i, w in enumerate(widths):
        t.columns[i].width = w
        for cell in t.columns[i].cells:
            cell.width = w


def build(d, r, org_name, keep=False, raw=False):
    """Бланк из конструктора .docx (BytesIO). keep — незнакомые подстановки оставить видимыми;
    raw — не заполнять: заготовка для Word с подстановками как есть."""
    doc = Document()
    pg = d["page"]
    sec = doc.sections[0]
    w, h = Mm(210), Mm(297)
    if pg["orientation"] == "landscape":
        sec.orientation, w, h = WD_ORIENT.LANDSCAPE, h, w
    sec.page_width, sec.page_height = w, h
    sec.top_margin, sec.right_margin, sec.bottom_margin, sec.left_margin = (Mm(x) for x in pg["margins"])
    normal = doc.styles["Normal"]
    _font(normal, pg["font"], pg["size"])
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0
    usable = w - sec.left_margin - sec.right_margin
    ctx, keep = ({}, True) if raw else (context(d, r, org_name), keep)
    prev = None
    for b in d["blocks"]:
        if b["type"] == "table" and prev == "table":
            # таблицы подряд Word склеивает в одну — между ними незаметный пустой абзац
            gap = doc.add_paragraph()
            gap.paragraph_format.space_after = Pt(0)
            mark, sz = OxmlElement("w:rPr"), OxmlElement("w:sz")  # высота пустой строки — по знаку абзаца
            sz.set(qn("w:val"), "4")
            mark.append(sz)
            gap._p.get_or_add_pPr().append(mark)
        prev = b["type"]
        if b["type"] == "text":
            par = doc.add_paragraph()
            par.alignment = ALIGNS[b["align"]]
            par.paragraph_format.space_after = Pt(b["after"])
            _write(par, b["text"], ctx, keep, b["bold"], b["italic"], b["size"])
        elif b["type"] == "table":
            _table(doc, b, r, ctx, keep, usable, raw)
        else:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


# ---------- бланк из файла Word ----------

W_T, W_P, W_TR, W_TBL, W_BR, W_R = (qn(x) for x in ("w:t", "w:p", "w:tr", "w:tbl", "w:br", "w:r"))
MAX_DOCX = 10 * 1024 * 1024


def _parts(doc):
    """Где искать подстановки: текст документа и колонтитулы."""
    yield doc.element.body
    for rel in doc.part.rels.values():
        if rel.reltype.endswith(("/header", "/footer")) and not rel.is_external:
            yield rel.target_part.element


def _text(el):
    return "".join(t.text or "" for t in el.iter(W_T))


def _own(p):
    """Кусочки текста самого абзаца — без абзацев надписей (textbox) внутри него."""
    return [t for t in p.iter(W_T) if next(t.iterancestors(W_P), None) is p]


def _rows_xml(root):
    """Строки таблиц без вложенных таблиц (вложенные обрабатываются сами по себе)."""
    return [tr for tr in root.iter(W_TR) if next(tr.iter(W_TBL), None) is None]


def _row_source(text):
    """Какая строка таблицы повторяется: с согласующим — для каждого согласующего, с {Название} — для каждого
    объекта, с данными сотрудника или {№} — для каждого сотрудника."""
    names = {norm(m.group(1)) for m in PH.finditer(text)}
    if names & {norm(n) for n in APPROVER}:
        return "approvers"
    if norm("Название") in names:
        return "objects"
    if names & {norm(n) for n in ["№"] + EMPLOYEE}:
        return "employees"
    return None


def _fill_p(p, ctx, keep):
    """Подстановки в абзаце. Word режет текст на кусочки (правописание, форматирование), поэтому {…} ищется
    в тексте абзаца целиком; значение встаёт в кусочек с началом подстановки и получает его оформление."""
    ts = _own(p)
    full = "".join(t.text or "" for t in ts)
    if "{" not in full:
        return
    spans, pos = [], 0
    for t in ts:
        spans.append((pos, pos + len(t.text or "")))
        pos = spans[-1][1]

    def at(i):
        return next(k for k, (a, b) in enumerate(spans) if a <= i < b)

    touched = set()
    for m in reversed(list(PH.finditer(full))):
        val = ctx.get(norm(m.group(1)))
        if val is None:
            if keep:
                continue
            val = ""
        ka, kb = at(m.start()), at(m.end() - 1)
        oa, ob = m.start() - spans[ka][0], m.end() - spans[kb][0]
        if ka == kb:
            ts[ka].text = ts[ka].text[:oa] + str(val) + ts[ka].text[ob:]
        else:
            ts[ka].text = ts[ka].text[:oa] + str(val)
            for t in ts[ka + 1:kb]:
                t.text = ""
            ts[kb].text = ts[kb].text[ob:]
        touched.update(range(ka, kb + 1))
    for k in touched:
        t = ts[k]
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        lines = (t.text or "").split("\n")
        t.text = lines[0]
        for line in reversed(lines[1:]):  # несколько строк — перенос строки внутри того же кусочка
            nt = copy.deepcopy(t)
            nt.text = line
            t.addnext(nt)
            t.addnext(t.makeelement(W_BR, {}))


def fill_docx(data, d, r, org_name, keep=False):
    """Заполнить загруженный бланк Word (bytes) данными заявки -> BytesIO."""
    doc = Document(io.BytesIO(data))
    ctx = context(d, r, org_name)
    for root in _parts(doc):
        for tr in _rows_xml(root):
            src = _row_source(_text(tr))
            if not src:
                continue
            for rc in _rows(dict(source=src), r, ctx):
                row = copy.deepcopy(tr)
                for p in row.iter(W_P):
                    _fill_p(p, rc, keep)
                tr.addprevious(row)
            tr.getparent().remove(tr)
        for p in list(root.iter(W_P)):
            _fill_p(p, ctx, keep)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _guess(name):
    n = norm(name)
    if re.search(r"дата|срок", n):
        return "date"
    if re.search(r"количеств|кол-во|сумма|число", n):
        return "number"
    if re.search(r"основани|примечани|описани|комментари|обосновани|цель", n):
        return "textarea"
    return "text"


def recognize(data, old_fields=()):
    """Подстановки в загруженном бланке Word -> (поля, найденное). Знакомые программе — её данные, остальные — поля
    (у поля с тем же названием, что было, сохраняются тип, варианты и «обязательное»)."""
    try:
        doc = Document(io.BytesIO(data))
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise BlankError("Это не документ Word (.docx)") from e
    known = {norm(n): n for n in GENERAL + EMPLOYEE + APPROVER + ["№", "Название"]}
    used, new, rows = {}, {}, dict(employees=0, objects=0, approvers=0)
    for root in _parts(doc):
        for tr in _rows_xml(root):
            src = _row_source(_text(tr))
            if src:
                rows[src] += 1
        for p in root.iter(W_P):
            for m in PH.finditer("".join(t.text or "" for t in _own(p))):
                name = " ".join(m.group(1).split())
                key = norm(name)
                if key in known:
                    used.setdefault(key, known[key])
                elif name:
                    new.setdefault(key, name)
    if len(new) > LIMITS["fields"]:
        raise BlankError(f"В бланке {len(new)} разных полей — больше {LIMITS['fields']}; проверьте фигурные скобки")
    old = {norm(f["name"]): f for f in old_fields}
    fields = [old.get(k) or dict(id="", name=n, type=_guess(n), options=[], required=False) for k, n in new.items()]
    return fields, dict(used=list(used.values()), rows=rows)


def render(d, r, org_name, docx=None, keep=False):
    """Заполненный бланк заявки: из загруженного файла Word или из конструктора."""
    if d.get("mode") == "docx" and docx:
        return fill_docx(docx, d, r, org_name, keep)
    return build(d, r, org_name, keep)


def filename(cat, r, prefix):
    names = " ".join(e.get("short_fio") or short_fio(e.get("fio")) for e in r.get("employees") or []) or "—"
    name = f"{prefix}_{cat['name']} ( {names} ) {fmt_date(r.get('doc_date'))}".strip()
    return re.sub(r'[\\/:*?"<>|]', "_", name) + ".docx"


# ---------- пример заявки для проверки бланка ----------

def sample_request(d, zones=(), approvers=()):
    """Заявка-пример: два сотрудника, объекты категории, согласующие из справочника, значения полей."""
    data = {}
    for f in d["fields"]:
        data[f["id"]] = (date.today().isoformat() if f["type"] == "date" else "1" if f["type"] == "number"
                         else (f["options"][0] if f["options"] else f"‹{f['name']}›"))
    emps = [dict(fio="Иванов Иван Иванович", short_fio="Иванов И.И.", position="Инженер", subdivision="Отдел ИТ",
                 department="Группа сетей", phone="12-34", passport="AA1234567"),
            dict(fio="Петрова Анна Сергеевна", short_fio="Петрова А.С.", position="Экономист",
                 subdivision="Планово-экономический отдел", department="", phone="12-35", passport="AB7654321")]
    return dict(doc_date=date.today().isoformat(), number="15", action="grant", note="Пример примечания",
                employees=emps, zones=[dict(name=z) for z in (list(zones)[:3] or ["Объект 1", "Объект 2"])],
                approvers=list(approvers) or [dict(position="Начальник службы безопасности", name="Сидоров С.С.")],
                head_position="Начальник отдела ИТ", head_name="Каримов К.К.", data=data)
