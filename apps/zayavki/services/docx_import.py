"""Разбор таблицы информационных ресурсов из старых заявок (.docx) для пополнения справочника."""
import io
import os
import re

from docx import Document
from docx.oxml.ns import qn

NUM_RE = re.compile(r"^\s*\d+(\.\d+)*\.?\s*")


def _cell_text(tc):
    return " ".join("".join(t.text or "" for t in p.iter(qn("w:t"))).strip()
                    for p in tc.findall(qn("w:p"))).strip()


def _is_bold(tc):
    runs = [r for r in tc.iter(qn("w:r")) if (r.findtext(qn("w:t")) or "").strip()]
    return bool(runs) and sum(1 for r in runs if r.find(f"{qn('w:rPr')}/{qn('w:b')}") is not None) > len(runs) / 2


def parse_resources(data):
    """bytes .docx -> [{name, info, perm, children: [...]}] или None, если таблицы ресурсов нет."""
    doc = Document(io.BytesIO(data))
    for tbl in doc.tables:
        rows = tbl._tbl.findall(qn("w:tr"))
        if not rows:
            continue
        head = " ".join(_cell_text(tc) for tc in rows[0].findall(qn("w:tc"))).lower()
        if "информационн" not in head or "полномоч" not in head:
            continue
        tree, group = [], None
        for tr in rows[1:]:
            tcs = tr.findall(qn("w:tc"))
            cells = [_cell_text(tc) for tc in tcs]
            if not any(cells):
                continue
            raw = cells[0]
            name = NUM_RE.sub("", raw).strip()
            m = re.match(r"^\s*(\d+)\.(\d+)", raw)
            if len(tcs) == 1 or (len(cells) > 1 and not any(cells[1:]) and not m and _is_bold(tcs[0])):
                group = dict(name=name, info="", perm="", children=[])
                tree.append(group)
            elif m and group is not None:
                group["children"].append(dict(name=name, info=cells[1] if len(cells) > 1 else "",
                                              perm=cells[2] if len(cells) > 2 else ""))
            else:
                group = None
                tree.append(dict(name=name, info=cells[1] if len(cells) > 1 else "",
                                 perm=cells[2] if len(cells) > 2 else "", children=[]))
        return tree
    return None


def label_from_filename(fn):
    m = re.search(r"\(([^)]*)\)", fn)
    return m.group(1).strip() if m else os.path.splitext(fn)[0]


def parse_upload(filename, data):
    item = dict(file=filename, label=label_from_filename(filename))
    if not filename.lower().endswith(".docx"):
        item["error"] = "Нужен .docx (старый .doc откройте в Word и сохраните как .docx)"
        return item
    try:
        tree = parse_resources(data)
    except Exception as e:  # noqa: BLE001 — показать пользователю причину
        item["error"] = f"Не удалось прочитать: {e}"
        return item
    if tree is None:
        item["error"] = "Не нашёл таблицу информационных ресурсов"
    else:
        item["tree"] = tree
    return item
