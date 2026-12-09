"""Заполнение оригинальных бланков заявок (.docx).

Бланки лежат в zayavki/docx_templates/:
  access.docx — доступ к информационным ресурсам,
  exat.docx   — ключ ЭЦП для E-Xat,
  revoke.docx — прекращение доступа (удаление полномочий).
Форматирование строк берётся из самих бланков, поэтому если бланк поменяется — достаточно заменить файл
(порядок и состав таблиц должен остаться тем же).
"""
import copy
import io
import os
import re

from docx import Document
from docx.oxml.ns import qn

from ..config import PKG_DIR
from ..text import fmt_date, short_fio

TPL_DIR = os.path.join(PKG_DIR, "docx_templates")


# ---------- низкоуровневые помощники ----------

def _tcs(tr):
    return tr.findall(qn("w:tc"))


def _rows(tbl):
    return tbl._tbl.findall(qn("w:tr"))


def _set_tc(tc, text, bold=None):
    """Записать текст в ячейку, сохранив оформление первого фрагмента текста."""
    text = "" if text is None else str(text)
    paras = tc.findall(qn("w:p"))
    p = paras[0]
    for extra in paras[1:]:
        tc.remove(extra)

    rpr = None
    for r in p.findall(qn("w:r")):
        if r.find(qn("w:t")) is not None and r.find(qn("w:rPr")) is not None:
            rpr = copy.deepcopy(r.find(qn("w:rPr")))
            break
    if rpr is None:
        ppr = p.find(qn("w:pPr"))
        mark = ppr.find(qn("w:rPr")) if ppr is not None else None
        rpr = copy.deepcopy(mark) if mark is not None else p.makeelement(qn("w:rPr"), {})

    for child in list(p):
        if child.tag != qn("w:pPr"):
            p.remove(child)

    if bold is not None:
        for b in rpr.findall(qn("w:b")) + rpr.findall(qn("w:bCs")):
            rpr.remove(b)
        if bold:
            rpr.insert(0, rpr.makeelement(qn("w:b"), {}))

    if not text:
        return
    r = p.makeelement(qn("w:r"), {})
    r.append(rpr)
    for i, line in enumerate(text.split("\n")):
        if i:
            r.append(r.makeelement(qn("w:br"), {}))
        t = r.makeelement(qn("w:t"), {})
        t.text = line
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t)
    p.append(r)


def _fill_row(tr, values, bold=None):
    for tc, v in zip(_tcs(tr), values):
        if v is not None:
            _set_tc(tc, v, bold)


def _drop_after(tbl, index):
    for extra in _rows(tbl)[index + 1:]:
        extra.getparent().remove(extra)


def _expand(tbl, proto_index, rows_values, keep_one_empty=True):
    """Размножить строку-образец под список значений."""
    proto = _rows(tbl)[proto_index]
    anchor = proto
    if not rows_values and keep_one_empty:
        rows_values = [[""] * len(_tcs(proto))]
    for vals in rows_values:
        new = copy.deepcopy(proto)
        _fill_row(new, vals)
        anchor.addnext(new)
        anchor = new
    proto.getparent().remove(proto)


def _date_number(tbl, req):
    tcs = _tcs(_rows(tbl)[0])
    _set_tc(tcs[1], fmt_date(req["doc_date"]))
    _set_tc(tcs[2], f"№ {req['number']}".strip() if req.get("number") else "№")


def _signers(tbl, req, approvers_proto=3):
    rows = _rows(tbl)
    _fill_row(rows[1], [req.get("head_position", ""), req.get("head_name", ""), "", ""])
    _drop_after(tbl, approvers_proto)
    _expand(tbl, approvers_proto,
            [[a.get("position", ""), a.get("name", ""), "", ""] for a in req.get("approvers", [])],
            keep_one_empty=False)


def _ack(tbl, req):
    vals = [[e.get("short_fio") or short_fio(e.get("fio")), "", ""] for e in req.get("employees", [])]
    _expand(tbl, 1, vals)


def _resources(tbl, req, protos, cols):
    """Таблица ресурсов. protos — строки-образцы (обычный ресурс, система, подпункт); cols(item) -> [инфо, полном.]"""
    rows = _rows(tbl)
    proto_top, proto_group, proto_child = (copy.deepcopy(rows[i]) for i in protos)
    for r in rows[1:]:
        r.getparent().remove(r)
    anchor = _rows(tbl)[0]

    def add(proto, values, bold=None):
        nonlocal anchor
        new = copy.deepcopy(proto)
        _fill_row(new, values, bold)
        anchor.addnext(new)
        anchor = new

    width = len(_tcs(proto_top))
    for n, node in enumerate(req.get("resources", []), start=1):
        if node.get("children"):
            add(proto_group, [f"{n}. {node.get('name', '')}"] + [""] * (len(_tcs(proto_group)) - 1), bold=True)
            for k, ch in enumerate(node["children"], start=1):
                add(proto_child, [f"  {n}.{k}. {ch.get('name', '')}"] + cols(ch), bold=False)
        else:
            add(proto_top, [f"{n}. {node.get('name', '')}"] + cols(node), bold=False)
    if not req.get("resources"):
        add(proto_top, [""] * width)


# ---------- бланки ----------

def _unit(e):
    """Ячейка «Подразделение» бланка: подразделение и отдел."""
    return ", ".join(x for x in (e.get("subdivision", ""), e.get("department", "")) if x)


def build_access(req):
    doc = Document(os.path.join(TPL_DIR, "access.docx"))
    t = doc.tables
    _date_number(t[0], req)
    _expand(t[1], 1, [[_unit(e), e.get("position", ""), e.get("phone", ""), e.get("fio", "")]
                      for e in req.get("employees", [])])
    # 3 образца строк ресурсов: обычная (1), система-заголовок (2), подпункт (3)
    _resources(t[2], req, (1, 2, 3), lambda x: [x.get("info", ""), x.get("perm", "")])
    _expand(t[3], 1, [[w.get("responsible", ""), w.get("specs", ""), w.get("inv", ""), w.get("location", "")]
                      for w in req.get("workstations", [])])
    _signers(t[4], req)
    _ack(t[5], req)
    return doc


def build_exat(req):
    doc = Document(os.path.join(TPL_DIR, "exat.docx"))
    t = doc.tables
    _date_number(t[0], req)
    _expand(t[1], 1, [[f"{i}.", e.get("fio", ""), e.get("passport", ""), e.get("position", ""),
                       _unit(e), e.get("phone", "")]
                      for i, e in enumerate(req.get("employees", []), start=1)])
    _signers(t[2], req)
    _ack(t[3], req)
    return doc


def build_revoke(req):
    """Бланк «на прекращение доступа»: сотрудники с примечанием, ресурсы с причиной, РС, подпись руководителя."""
    doc = Document(os.path.join(TPL_DIR, "revoke.docx"))
    t = doc.tables
    _date_number(t[0], req)
    _drop_after(t[1], 1)
    _expand(t[1], 1, [[_unit(e), e.get("position", ""), e.get("phone", ""), e.get("fio", ""),
                       e.get("note", "")] for e in req.get("employees", [])])
    # в бланке один образец строки — он же для системы и её подпунктов
    _resources(t[2], req, (1, 1, 1), lambda x: [x.get("info", ""), x.get("perm", "")])
    _drop_after(t[3], 1)
    _expand(t[3], 1, [[w.get("responsible", ""), w.get("specs", ""), w.get("inv", "")]
                      for w in req.get("workstations", [])])
    _drop_after(t[4], 1)
    _fill_row(_rows(t[4])[1], [req.get("head_position", ""), req.get("head_name", ""), "", ""])
    return doc


def build(req):
    if req.get("action") == "revoke":
        doc = build_revoke(req)
    elif req["kind"] == "exat":
        doc = build_exat(req)
    else:
        doc = build_access(req)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def auto_label(req):
    if req["kind"] == "exat":
        return "E-Xat"
    shorts = []
    for node in req.get("resources", []):
        s = (node.get("short") or "").strip()
        if s and s not in shorts:
            shorts.append(s)
    return ", ".join(shorts)


def filename(req, prefix="Филиал-1"):
    """Как в общей папке: «Филиал-1_заявка на Ахмедов А.А. ( лотус, инфопро ).docx»,
    для удаления — «Филиал-1 Заявка на удаление полномочий ( Юсупов Ю.Ю. Рахимов Р.Р. ).docx»."""
    names = [e.get("short_fio") or short_fio(e.get("fio")) for e in req.get("employees", [])]
    if req.get("action") == "revoke":
        name = f"{prefix} Заявка на удаление полномочий ( {' '.join(names) or '—'} )"
        if req.get("label"):
            name += f" {req['label']}"
    else:
        name = f"{prefix}_заявка на {'  '.join(names) or '—'}"
        label = (req.get("label") or auto_label(req)).strip()
        if label:
            name += f" ( {label} )"
    return re.sub(r'[\\/:*?"<>|]', "_", name) + ".docx"
