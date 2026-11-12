"""Заявки категорий ПК: список, карточка, форма, Word, отправка по почте. Сканы и файлы — общие с заявками
категорий хранения. Список любой категории — /c/<id>."""
import io
import os
import re
from urllib.parse import quote, urlencode

from flask import (Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template, request,
                   send_file, url_for)
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..auth import (access, can, current_org, current_user, default_category, home_url, login_required, need,
                    open_category, org_id, same_org)
from ..constants import FILE_KINDS, PC_KINDS, PERMS, STORE_TYPES
from ..db import get_db
from ..security import app_path, json_body, safe_path
from ..services import (approvers, athena, catalog, categories as cats, docgen, files as file_store, orgs, pdf,
                        persons, requests, rights)

bp = Blueprint("requests", __name__)


def _load(rid, guard=True, edit=None):
    """Заявка по id — только своего учреждения и категории, открытой пользователю; менять (edit=None — любой
    запрос, кроме GET) — если ему можно. guard=False — для подписанной ссылки без входа."""
    r = requests.load(get_db(), rid)
    if not r:
        abort(404)
    if guard:
        same_org(r["org_id"])
        open_category(r["category_id"], edit)
    return r


def _load_pc(rid, guard=True, edit=None):
    """Заявка ПК: у заявок хранения нет бланка, печати и формы ПК."""
    r = _load(rid, guard, edit)
    if r["kind"] == "store":
        abort(404)
    return r


def _docname(r):
    """Имя файла Word с префиксом учреждения заявки («ГМЗ-6_заявка на …»)."""
    org = orgs.get(get_db(), r["org_id"]) if r.get("org_id") else current_org()
    return docgen.filename(r, org["prefix"])


def _card_url(r):
    return url_for("cameras.view", rid=r["id"]) if r["kind"] == "store" else url_for(".view", rid=r["id"])


@bp.route("/")
@login_required
def index():
    """Со входа — в текущую категорию (или на первую открытую страницу)."""
    url = home_url()
    if not url:
        return render_template("error.html", title="Нет доступа",
                               text="Вам не открыта ни одна страница — обратитесь к администратору"), 403
    return redirect(url)


@bp.route("/c/<int:cid>")
@login_required
def category(cid):
    """Заявки категории: ПК — здесь, хранения — views.cameras.index."""
    c = open_category(cid)
    if c["type"] in STORE_TYPES:
        from . import cameras as store_views  # views.cameras сам берёт отсюда flash_too_big
        return store_views.index(c)
    db = get_db()
    a = request.args
    q, kind, status, year = a.get("q", "").strip(), a.get("kind", ""), a.get("status", ""), a.get("year", "")
    return render_template("index.html", cat=c, rows=requests.search(db, c, q, kind, status, year), q=q, kind=kind,
                           status=status, year=year, years=requests.years(db, c),
                           counts=requests.status_counts(db, c), kinds=PC_KINDS)


@bp.route("/c/<int:cid>/go")
@login_required
def go(cid):
    """Кнопка строки категорий: выбранная категория, но та же страница — список, новая заявка, объекты / ресурсы,
    бланк; общие страницы (сотрудники, справочники…) — page=stay, остаёмся на next."""
    c = open_category(cid)
    page, store = request.args.get("page", ""), c["type"] in STORE_TYPES
    if page == "stay":
        return redirect(app_path(request.args.get("next"), url_for(".category", cid=cid)))
    if page == "new" and can(cats.page(cid), True):
        return redirect(url_for("cameras.new", cid=cid) if store else url_for(".new", cat=cid))
    if page == "objects" and store:
        return redirect(url_for("cameras.objects", cid=cid))
    if page == "objects" and can("resources"):
        return redirect(url_for("catalog.page"))
    if page == "blank" and c["type"] == "form":
        return redirect(url_for("cameras.builder", cid=cid))
    # список: поиск, статус и год остаются (фильтры типа заявки и объекта — свои у каждой категории)
    keep = {k: v for k, v in request.args.items() if k in ("q", "status", "year") and v}
    return redirect(url_for(".category", cid=cid, **keep))


@bp.route("/requests/<int:rid>")
@login_required
def view(rid):
    db = get_db()
    r = _load(rid)
    if r["kind"] == "store":
        return redirect(_card_url(r))
    files = db.all("SELECT a.*, u.name AS who FROM attachments a LEFT JOIN users u ON u.id = a.uploaded_by "
                   "WHERE request_id = :id ORDER BY a.id", id=rid)
    return render_template("request_view.html", r=r, files=files, hist=requests.history(db, rid),
                           author=r["author"] or "", docname=_docname(r),
                           label=r["display_label"])


@bp.route("/requests/<int:rid>/delete", methods=["POST"])
@login_required
def delete(rid):
    r = _load(rid)
    requests.delete(get_db(), rid)
    flash("Заявка удалена", "ok")
    return redirect(url_for(".category", cid=r["category_id"]))


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@bp.route("/requests/<int:rid>/docx")
@login_required
def docx(rid):
    r = _load_pc(rid)
    return send_file(docgen.build(r), as_attachment=True, download_name=_docname(r),
                     mimetype=DOCX_MIME)


@bp.route("/requests/<int:rid>/pdf")
@login_required
def pdf_doc(rid):
    r = _load_pc(rid)
    return _pdf_response(docgen.build(r).getvalue(), _docname(r), download=request.args.get("dl") == "1")


@bp.route("/requests/<int:rid>/view")
@login_required
def view_doc(rid):
    """Бланк заявки в браузере в виде PDF (как его сделает Word) + скачать .docx."""
    r = _load_pc(rid)
    name = _docname(r)
    return render_template("doc_view.html", name=name, mode="docx", pdf=url_for(".pdf_doc", rid=rid),
                           download=url_for(".docx", rid=rid), dl_label="Скачать .docx",
                           pdf_download=url_for(".pdf_doc", rid=rid, dl=1), back=url_for(".view", rid=rid),
                           converter=_converter().name)


@bp.route("/api/requests/preview", methods=["POST"])
@access("cats")
def api_preview():
    """Предпросмотр ещё не сохранённой заявки из формы: ?fmt=pdf (по умолчанию) или ?fmt=docx."""
    r = requests.clean(json_body())
    data, name = docgen.build(r).getvalue(), _docname(r)
    if request.args.get("fmt") == "docx":
        return send_file(io.BytesIO(data), as_attachment=True, download_name=name, mimetype=DOCX_MIME)
    return _pdf_response(data, name)


# ---------- ПК из «Учёта ИТ» (Athena) для строки «Рабочая станция» ----------

@bp.route("/api/athena/pc")
@access("cats")
def api_athena_pc():
    """Характеристики ПК по инв. № (?inv=): {found, inv, type, owner, place, status, specs}."""
    found = athena.pc(get_db(), request.args.get("inv", ""), org_id())
    return jsonify(found=bool(found), **(found or {}))


@bp.route("/api/athena/suggest")
@access("cats")
def api_athena_suggest():
    """Подсказки к полю «Инв. №» (?q=, от двух знаков)."""
    return jsonify(items=athena.suggest(get_db(), request.args.get("q", ""), org_id()))


def _converter():
    return current_app.extensions["pdf"]


# ---------- отправка по почте через Lotus Notes ----------
# Браузер не может сам открыть почтовую программу с вложением, поэтому на компьютер один раз ставится помощник
# (установщик и инструкция — в портале: «Администрирование → Программы», portal/tools): он принимает ссылки
# zayavki-mail:, скачивает файл заявки (Word или PDF — выбирает пользователь) и открывает новое письмо в Lotus Notes.
MAIL_LINK_TTL = 600  # секунд действует ссылка на файл для помощника
MAIL_FORMATS = ("docx", "pdf")


def _mail_tokens():
    return URLSafeTimedSerializer(current_app.secret_key, salt="mail-pdf")


@bp.route("/api/requests/<int:rid>/mail", methods=["POST"])
@login_required
def api_mail(rid):
    """Ссылка zayavki-mail: для помощника — с одноразовой ссылкой на файл заявки, именем файла и темой письма.
    Формат — ?fmt=docx (по умолчанию) или ?fmt=pdf. Отправить заявку можно и тому, кто её только смотрит."""
    r = _load_pc(rid, edit=False)
    fmt = request.args.get("fmt", "docx")
    if fmt not in MAIL_FORMATS:
        return jsonify(error="Неизвестный формат: " + fmt), 400
    if fmt == "pdf":
        if not _converter().available:
            return jsonify(error="Чтобы отправить заявку в PDF, на сервере нужен Microsoft Word или LibreOffice"), 503
        try:  # PDF собирается сейчас (и кешируется): ошибка видна здесь, а помощник скачает готовый файл сразу
            _converter().to_pdf(docgen.build(r).getvalue())
        except pdf.PdfError as e:
            return jsonify(error=str(e)), 503
    name = re.sub(r'[\\/:*?"<>|]+', "_", os.path.splitext(_docname(r))[0]).strip()
    link = url_for(".mail_doc", token=_mail_tokens().dumps([rid, fmt]), _external=True)
    return jsonify(url="zayavki-mail:?" + urlencode({"u": link, "n": name + "." + fmt, "s": name}, quote_via=quote))


@bp.route("/mail/<token>")
def mail_doc(token):
    """Файл заявки (Word или PDF) для помощника Lotus Notes — без входа в программу: ссылка подписана
    и действует 10 минут."""
    try:
        data = _mail_tokens().loads(token, max_age=MAIL_LINK_TTL)
    except BadSignature:
        abort(404)
    rid, fmt = data if isinstance(data, list) else (data, "pdf")  # ссылки, выданные до выбора формата, — PDF
    r = _load_pc(rid, guard=False)
    if fmt == "pdf":
        return _pdf_response(docgen.build(r).getvalue(), _docname(r))
    return send_file(docgen.build(r), as_attachment=True, download_name=_docname(r), mimetype=DOCX_MIME)


@bp.route("/lotus-helper.cmd")
def lotus_helper():
    """Прежняя ссылка на установщик — теперь он в портале."""
    return redirect("/admin/tools")


def _pdf_response(docx_bytes, name, download=False):
    try:
        data = _converter().to_pdf(docx_bytes)
    except pdf.PdfError as e:
        return Response(str(e), status=503, mimetype="text/plain")
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=os.path.splitext(name)[0] + ".pdf",
                     as_attachment=download)


# ---------- форма ----------

def _form(req, auto_appr=False):
    db, org = get_db(), org_id()
    return render_template("request_form.html", req=req, cat=cats.get(db, req["category_id"]),
                           resources=catalog.resources(db, org),
                           templates=catalog.templates(db, org),
                           subdivisions=db.all("SELECT * FROM subdivisions WHERE org_id = :o ORDER BY name", o=org),
                           approvers=approvers.all_approvers(db, org), appr_sets=approvers.for_form(db, org),
                           auto_appr=auto_appr, perms=PERMS, prefix=current_org()["prefix"])


def _ids(arg):
    return [int(x) for x in (arg or "").split(",") if x.strip().isdigit()]


def _new_category(cid):
    """Категория ПК для новой заявки: указанная (?cat=) или текущая / первая, где пользователю можно создавать."""
    if not cid:
        c = default_category("pc", edit=True)
        if not c:
            abort(Response(render_template("error.html", title="Нет категории ПК",
                                           text="Нет категории заявок ПК, в которой вам можно создавать заявки"), 403))
        cid = c["id"]
    c = open_category(cid, edit=True)
    if c["type"] != "pc":
        abort(404)
    return c


@bp.route("/requests/new")
@login_required
def new():
    db = get_db()
    a = request.args
    # «по образцу» — в категорию образца, иначе — в указанную или текущую
    c = None if a.get("from", type=int) else _new_category(a.get("cat", type=int))
    if a.get("revoke"):
        req = rights.revoke_draft(db, org_id(), _ids(a["revoke"]))
        if not req["employees"]:
            abort(404)
        if not req["resources"]:
            flash("По заявкам у сотрудника нет действующих полномочий — добавьте ресурсы вручную", "error")
    elif a.get("from", type=int):
        req = _load_pc(a.get("from", type=int), edit=True)
        req.update(id=None, number="", status="created", label="", note="",
                   doc_date=requests.blank()["doc_date"])
        if a.get("keep_people") != "1":
            req.update(employees=[], workstations=[])
    else:
        p = persons.get(db, a.get("person", type=int), org_id())
        req = requests.blank(a.get("kind", "access"), "grant",
                             requests.default_approvers(db, org_id(), p["subdivision"] if p else ""))
        if p:
            req["employees"] = [dict(person_id=p["id"], ad_state=p["ad_state"], fio=p["fio"], short_fio=p["short_fio"],
                                     subdivision=p["subdivision"], department=p["department"],
                                     position=p["position"], phone=p["phone"], passport=p["passport"], note="")]
            req["head_position"], req["head_name"] = persons.head_for(db, org_id(), p["id"], p["subdivision"])
    if c:
        req["category_id"] = c["id"]
    # согласующие новой пустой заявки следуют за подразделением первого сотрудника, пока их не меняли руками
    return _form(req, auto_appr=not a.get("revoke") and not a.get("from"))


@bp.route("/requests/<int:rid>/edit")
@login_required
def edit(rid):
    r = _load(rid, edit=True)
    if r["kind"] == "store":
        return redirect(url_for("cameras.edit", rid=rid))
    return _form(r)


@bp.route("/api/requests", methods=["POST"])
@bp.route("/api/requests/<int:rid>", methods=["PUT"])
@login_required
def api_save(rid=None):
    db = get_db()
    body = json_body()
    r = requests.clean(body)
    if rid:
        _load_pc(rid)  # изменённая заявка остаётся в своей категории
        c = None
    else:
        cid = body.get("category_id")
        c = _new_category(cid if isinstance(cid, int) else None)  # новая — в категорию ПК из формы
    if not r["employees"]:
        return jsonify(error="Добавьте хотя бы одного сотрудника"), 400
    rid = requests.save(db, org_id(), r, current_user()["id"], rid, category=c)
    return jsonify(id=rid, url=url_for(".view", rid=rid))


# ---------- сканы и файлы ----------

@bp.route("/requests/<int:rid>/files", methods=["POST"])
@login_required
def files_upload(rid):
    db = get_db()
    r = _load(rid)
    kind = request.form.get("kind", "scan")
    kind = kind if kind in FILE_KINDS else "other"
    n, big = requests.attach(db, rid, request.files.getlist("files"), kind, current_user()["id"])
    with db.tx():
        st = requests.refresh_status(db, rid, current_user()["id"])
    if n:
        done = st == "done" and r["kind"] != "store"  # у заявок хранения исполнения нет — только хранение
        flash(f"Загружено файлов: {n}" + (" · заявка исполнена" if done else ""), "ok")
    flash_too_big(big)
    if not (n or big):
        flash("Файлы не выбраны", "error")
    return redirect(_card_url(r))


def flash_too_big(names):
    if names:
        flash(f"Не загружено: {', '.join(names)} — файл больше {file_store.MAX_SIZE // 2**20} МБ", "error")


def _attachment(aid):
    """Файл заявки своего учреждения и открытого пользователю раздела."""
    a = get_db().one("SELECT a.*, r.org_id, r.category_id FROM attachments a JOIN requests r ON r.id = a.request_id "
                     "WHERE a.id = :id", id=aid)
    if not a:
        abort(404)
    same_org(a["org_id"])
    need(cats.page(a["category_id"]))
    return a


def _attachment_data(a):
    data = file_store.load(get_db(), "attachments", a["id"])
    if data is None:
        abort(Response(render_template("error.html", title="Файл не найден",
                                       text=f"Файла {a['filename']} нет в базе — загрузите его заново."), 404))
    return data


# что показывается в браузере: PDF и картинки — как есть, .docx — через PDF; остальное только скачивается
VIEW_INLINE = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
               ".gif": "image/gif", ".bmp": "image/bmp", ".webp": "image/webp"}


def _ext(name):
    return os.path.splitext(name or "")[1].lower()


@bp.route("/files/<int:aid>")
@login_required
def file_get(aid):
    """Файл заявки. В браузере открываются только PDF и картинки, остальное (в т.ч. HTML, SVG) — всегда скачивание:
    иначе загруженная страница выполнилась бы от имени сайта."""
    a = _attachment(aid)
    mime = VIEW_INLINE.get(_ext(a["filename"]))
    inline = mime and request.args.get("dl") != "1"
    return send_file(io.BytesIO(_attachment_data(a)), download_name=a["filename"], as_attachment=not inline,
                     mimetype=mime or "application/octet-stream")


@bp.route("/files/<int:aid>/view")
@login_required
def file_view(aid):
    """Просмотр файла заявки с кнопкой «Скачать»: PDF и картинки — как есть, .docx — в виде PDF."""
    a = _attachment(aid)
    ext = _ext(a["filename"])
    if ext != ".docx" and ext not in VIEW_INLINE:
        return redirect(url_for(".file_get", aid=aid, dl=1))
    mode = "docx" if ext == ".docx" else "pdf" if ext == ".pdf" else "image"
    return render_template("doc_view.html", name=a["filename"], mode=mode,
                           pdf=url_for(".file_pdf", aid=aid) if mode == "docx" else url_for(".file_get", aid=aid),
                           download=url_for(".file_get", aid=aid, dl=1), dl_label="Скачать " + ext,
                           back=_card_url(_load(a["request_id"])), converter=_converter().name)


@bp.route("/files/<int:aid>/pdf")
@login_required
def file_pdf(aid):
    a = _attachment(aid)
    return _pdf_response(_attachment_data(a), a["filename"])


@bp.route("/files/<int:aid>/delete", methods=["POST"])
@login_required
def file_delete(aid):
    db = get_db()
    a = _attachment(aid)
    r = _load(a["request_id"])
    with db.tx():
        db.run("DELETE FROM attachments WHERE id = :id", id=aid)
        requests.log(db, a["request_id"], current_user()["id"], f"Удалён файл: {a['filename']}")
        if requests.refresh_status(db, a["request_id"], current_user()["id"]) and r["kind"] != "store":
            flash("Скана заявки больше нет — статус снова «Заявка создана»", "ok")
    return redirect(_card_url(r))

