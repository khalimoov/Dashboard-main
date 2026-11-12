"""Обезвреживание .docx перед тем, как его откроет Word или LibreOffice на сервере (просмотр в виде PDF).

Загруженный файл может прийти от кого угодно, а Word на сервере при открытии выполнил бы макросы, подтянул бы
шаблон или картинку по ссылке \\\\сервер\\... (и отдал бы чужому серверу NTLM-хеш учётки, под которой работает
программа), обновил бы поля DDE / INCLUDETEXT. Поэтому в Word идёт не сам файл, а копия, в которой:
  * только настоящий .docx — zip с документом Word; RTF, .doc, HTML с расширением .docx не принимаются;
  * нет макросов, ActiveX и встроенных HTML/RTF-фрагментов (altChunk) — такие файлы только скачиваются;
  * внешние ссылки (шаблон, картинки, связанные объекты, рамки, источник слияния) никуда не ведут;
  * поля, кроме безобидных (номер страницы, дата, ссылки внутри документа…), заменены сохранённым в файле
    результатом — обычным текстом: Word ничего не обновляет и ни о чём не спрашивает.
"""
import io
import posixpath
import re
import zipfile

from lxml import etree

MAX_PARTS = 3000
MAX_SIZE = 300 * 1024 * 1024  # в распакованном виде — защита от zip-бомбы
MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
FORBIDDEN = re.compile(r"macroEnabled|vbaProject|vbaData|activeX|keyMapCustomizations|aFChunk", re.I)
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
W_NS = ("http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main")  # обычный и Strict OOXML
VML_NS = ("urn:schemas-microsoft-com:vml", "urn:schemas-microsoft-com:office:office")
O_NS = "urn:schemas-microsoft-com:office:office"
NOWHERE = "removed"  # внешняя ссылка -> несуществующий файл рядом с документом: Word никуда не ходит
# поля, которые не обращаются ни к файлам, ни к сети, ни к пользователю — их Word по-прежнему обновляет
SAFE_FIELDS = {
    "=", "PAGE", "NUMPAGES", "SECTIONPAGES", "SECTION", "DATE", "TIME", "CREATEDATE", "SAVEDATE", "PRINTDATE",
    "EDITTIME", "REF", "PAGEREF", "NOTEREF", "SEQ", "STYLEREF", "TOC", "TC", "TOA", "TA", "INDEX", "XE",
    "MERGEFIELD", "MERGEREC", "MERGESEQ", "NEXT", "NEXTIF", "SKIPIF", "DOCPROPERTY", "DOCVARIABLE", "AUTHOR",
    "TITLE", "SUBJECT", "KEYWORDS", "COMMENTS", "LASTSAVEDBY", "NUMCHARS", "NUMWORDS", "REVNUM", "FORMTEXT",
    "FORMCHECKBOX", "FORMDROPDOWN", "HYPERLINK", "SYMBOL", "EQ", "IF", "COMPARE", "QUOTE", "LISTNUM", "AUTONUM",
    "AUTONUMLGL", "AUTONUMOUT", "BARCODE", "DISPLAYBARCODE", "ADVANCE", "BIDIOUTLINE", "PRIVATE", "SET",
    "ADDRESSBLOCK", "GREETINGLINE",
}
NOT_DOCX = "Это не документ Word (.docx) — открыть его можно только скачав"
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


class UnsafeDocx(Exception):
    pass


def _split(tag):
    ns, _, local = tag[1:].partition("}") if tag.startswith("{") else ("", "", tag)
    return ns, local


def _parse(body):
    try:
        return etree.fromstring(body, _PARSER)
    except (etree.XMLSyntaxError, ValueError, TypeError) as e:
        raise UnsafeDocx("Документ повреждён — открыть его можно только скачав") from e


def _safe_field(instr):
    m = re.match(r"\s*(=|[A-Za-z]+)", instr or "")
    return bool(m) and m.group(1).upper() in SAFE_FIELDS


def _remove(el):
    parent = el.getparent()
    if parent is not None:
        parent.remove(el)


def _unfield(root):
    """Опасные поля превращаются в обычный текст — сохранённый в файле результат поля. Просто заблокировать их
    (w:fldLock) мало: увидев в документе связи (INCLUDEPICTURE, DDE…), Word на сервере ждёт ответа в невидимом окне.

    Поле со сложной разметкой: begin, инструкция (instrText, может содержать вложенные поля), separate, результат,
    end. Тип поля — первое слово его собственной инструкции; если она начинается с вложенного поля, тип собирается
    при обновлении — такое поле тоже убирается. От убранного поля остаётся только результат."""
    order = {el: i for i, el in enumerate(root.iter(etree.Element))}
    marks, stack = [], []  # marks: (begin, separate|None, end|None) опасных полей
    tags = [f"{{{ns}}}{t}" for ns in W_NS for t in ("fldChar", "instrText", "fldSimple")]
    for el in root.iter(*tags):
        ns, tag = _split(el.tag)
        if tag == "fldSimple":
            if not _safe_field(el.get(f"{{{ns}}}instr")):
                marks.append(("simple", el))
        elif tag == "instrText":
            if stack and stack[-1]["collect"]:
                stack[-1]["text"] += el.text or ""
        else:
            kind = el.get(f"{{{ns}}}fldCharType")
            if kind == "begin":
                if stack:
                    stack[-1]["collect"] = False
                stack.append({"begin": el, "sep": None, "text": "", "collect": True})
            elif kind == "separate" and stack:
                stack[-1]["sep"], stack[-1]["collect"] = el, False
            elif kind == "end" and stack:
                f = stack.pop()
                if not _safe_field(f["text"]):
                    marks.append(("complex", f["begin"], f["sep"], el))
    for f in stack:  # незакрытое поле: убираем его начало и всю инструкцию после него
        marks.append(("complex", f["begin"], None, None))
    if not marks:
        return False

    elements = list(order)
    instr_tags = {f"{{{ns}}}{t}" for ns in W_NS for t in ("fldSimple", "instrText", "fldChar")}
    run_tags = {f"{{{ns}}}r" for ns in W_NS}
    drop = set()
    for m in marks:
        if m[0] == "simple":
            continue
        _, begin, sep, end = m
        stop = sep if sep is not None else end
        drop.update(e for e in (begin, sep, end) if e is not None)
        if stop is None:  # незакрытое поле: только инструкции до конца части, текст остаётся
            drop.update(e for e in elements[order[begin] + 1:] if e.tag in instr_tags)
            continue
        keep = set(stop.iterancestors())  # прогон, в котором separate/end, не трогаем — в нём может быть результат
        drop.update(e for e in elements[order[begin] + 1:order[stop]]
                    if e.tag in instr_tags or (e.tag in run_tags and e not in keep))
    for el in sorted(drop, key=order.get):
        if not any(a in drop for a in el.iterancestors()):
            _remove(el)
    for m in marks:  # простое поле: на его место — его содержимое (результат)
        if m[0] == "simple" and m[1].getparent() is not None:
            el, parent = m[1], m[1].getparent()
            at = parent.index(el)
            for i, child in enumerate(list(el)):
                parent.insert(at + i, child)
            parent.remove(el)
    return True


def _clean_xml(body):
    root = _parse(body)
    changed = False
    for el in list(root.iter(etree.Element)):
        ns, tag = _split(el.tag)
        if tag == "Relationship":
            if FORBIDDEN.search(el.get("Type", "")):
                raise UnsafeDocx("В документе макросы или активные элементы — открыть его можно только скачав")
            if (el.get("TargetMode") or "").lower() == "external" and not el.get("Type", "").endswith("/hyperlink"):
                el.set("Target", NOWHERE)
                changed = True
        elif ns in W_NS and tag in ("updateFields", "mailMerge"):  # «обновить поля при открытии», источник слияния
            el.getparent().remove(el)
            changed = True
        elif ns in VML_NS:  # старые (VML) картинки и объекты: путь к исходному файлу
            for attr in [a for a in el.attrib if a in (f"{{{O_NS}}}href", f"{{{O_NS}}}althref", "src")]:
                del el.attrib[attr]
                changed = True
    changed |= _unfield(root)
    if not changed:
        return body
    return etree.tostring(root.getroottree(), xml_declaration=True, encoding="UTF-8", standalone=True)


def clean(data):
    """Обезвреженная копия .docx (bytes) или UnsafeDocx с понятным объяснением."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in z.infolist() if not i.is_dir()]
        names = [i.filename for i in infos]
        if len(infos) > MAX_PARTS or sum(i.file_size for i in infos) > MAX_SIZE:
            raise UnsafeDocx("Документ слишком большой — открыть его можно только скачав")
        if len({n.lower() for n in names}) != len(names):  # одинаковые имена: Word и мы прочли бы разные части
            raise UnsafeDocx(NOT_DOCX)
        parts = {i.filename: z.read(i) for i in infos}
    except UnsafeDocx:
        raise
    except Exception as e:  # не zip, зашифрован паролем, повреждён
        raise UnsafeDocx(NOT_DOCX) from e

    if "[Content_Types].xml" not in parts:
        raise UnsafeDocx(NOT_DOCX)
    ct = _parse(parts["[Content_Types].xml"])
    defaults = {e.get("Extension", "").lower(): e.get("ContentType", "") for e in ct.iter(f"{{{CT_NS}}}Default")}
    overrides = {e.get("PartName", "").lstrip("/").lower(): e.get("ContentType", "")
                 for e in ct.iter(f"{{{CT_NS}}}Override")}
    if MAIN_TYPE not in overrides.values():
        raise UnsafeDocx(NOT_DOCX)
    if any(FORBIDDEN.search(s) for s in names + list(defaults.values()) + list(overrides.values())):
        raise UnsafeDocx("В документе макросы или активные элементы — открыть его можно только скачав")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for name in names:
            body = parts[name]
            ctype = overrides.get(name.lower()) or defaults.get(posixpath.splitext(name)[1][1:].lower(), "")
            if name != "[Content_Types].xml" and (ctype.endswith("xml") or name.lower().endswith((".xml", ".rels"))):
                body = _clean_xml(body)
            zo.writestr(name, body)
    return out.getvalue()
