"""Категории хранения («Камеры», «Пропуска»…) и со своим бланком: заявки, справочник объектов категории,
конструктор бланка. Список заявок категории — /c/<id> (общий адрес с категориями ПК, см. views.requests.category)."""
import io
import json
import re

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from ..auth import can, current_user, default_category, denied, login_required, open_category, org_id, same_org
from ..constants import STORE_ACTIONS, STORE_TYPES
from ..db import get_db
from ..services import approvers, blank as blanks, cameras, docx_safe, orgs, requests
from .requests import DOCX_MIME, _converter, _pdf_response, flash_too_big

bp = Blueprint("cameras", __name__)

# статус заявки хранения — только есть ли скан: исполнять её программа не помогает
SCAN_STATES = {"done": "Скан приложен", "created": "Без скана"}


def _store_category(cid, edit=None):
    c = open_category(cid, edit)
    if c["type"] not in STORE_TYPES:
        abort(404)
    return c


def _form_category(cid, edit=None):
    c = _store_category(cid, edit)
    if c["type"] != "form":
        abort(404)
    return c


def _load(rid, edit=None):
    """Заявка хранения своего учреждения, в категории, открытой пользователю."""
    r = requests.load(get_db(), rid)
    if not r or r["kind"] != "store":
        abort(404)
    same_org(r["org_id"])
    return r, open_category(r["category_id"], edit)


def index(c):
    """Список заявок категории хранения (вызывается из views.requests.category)."""
    db = get_db()
    a = request.args
    q, status, year, zone = a.get("q", "").strip(), a.get("status", ""), a.get("year", ""), a.get("zone", type=int)
    return render_template("cameras.html", cat=c, rows=requests.search(db, c, q, "", status, year, zone),
                           q=q, status=status, year=year, zone=zone, years=requests.years(db, c),
                           counts=requests.status_counts(db, c), zones=cameras.zones(db, c))


@bp.route("/store/<int:rid>")
@login_required
def view(rid):
    db = get_db()
    r, c = _load(rid)
    files = db.all("SELECT a.*, u.name AS who FROM attachments a LEFT JOIN users u ON u.id = a.uploaded_by "
                   "WHERE request_id = :id ORDER BY a.id", id=rid)
    d = blanks.get(c) if c["type"] == "form" else None
    return render_template("camera_view.html", r=r, cat=c, files=files, hist=requests.history(db, rid),
                           values=blanks.shown_values(d, r["data"]) if d else [])


@bp.route("/c/<int:cid>/new", methods=["GET", "POST"])
@login_required
def new(cid):
    return _form(_store_category(cid, edit=True))


@bp.route("/store/<int:rid>/edit", methods=["GET", "POST"])
@login_required
def edit(rid):
    r, c = _load(rid, edit=True)
    return _form(c, r)


def _form(c, r=None):
    db = get_db()
    rid = r["id"] if r else None
    r = r or cameras.blank()
    if request.method == "POST":
        r, errors = cameras.from_form(db, c, request.form)
        r["id"] = rid
        for e in errors:
            flash(e, "error")
        if not errors:
            uid = current_user()["id"]
            rid = cameras.save(db, c, r, uid, rid)
            n, big = requests.attach(db, rid, request.files.getlist("files"), "scan", uid)
            if n:
                with db.tx():
                    requests.refresh_status(db, rid, uid)
            flash("Заявка сохранена" + (f", файлов загружено: {n}" if n else ""), "ok")
            flash_too_big(big)
            return redirect(url_for(".view", rid=rid))
    elif not rid and request.args.get("person", type=int):
        pid = request.args.get("person", type=int)
        r["employees"] = cameras.from_person(db, org_id(), pid)
        if r["employees"] and request.args.get("revoke"):  # из карточки: прекратить всё, что выдано сейчас
            r.update(action="revoke", zones=cameras.current_zones(db, c, pid))
    if not rid and request.method == "GET" and c["type"] == "form":
        r["approvers"] = cameras.default_approvers(db, c["org_id"],
                                                   r["employees"][0]["subdivision"] if r["employees"] else "")
    chosen = {z["zone_id"] for z in r["zones"]}
    # скрытые объекты в форме не предлагаются, но уже отмеченные в заявке остаются
    zones = [z for z in cameras.zones(db, c) if z["active"] or z["id"] in chosen]
    extra = {}
    if c["type"] == "form":
        d = blanks.get(c)
        pool = [dict(position=a["position"], name=a["name"]) for a in approvers.all_approvers(db, c["org_id"])]
        appr = r["approvers"] + [a for a in pool if a not in r["approvers"]]
        extra = dict(blank=d, appr_all=appr if blanks.needs_approvers(d) else [],
                     uses_head=blanks.uses(d, *blanks.HEAD), appr_sets=approvers.for_form(db, c["org_id"]),
                     auto_appr=not rid and request.method == "GET")
    return render_template("camera_form.html", r=r, cat=c, zones=zones, chosen=chosen, actions=STORE_ACTIONS,
                           **extra)


@bp.route("/c/<int:cid>/objects", methods=["GET", "POST"])
@login_required
def objects(cid):
    db = get_db()
    c = _store_category(cid)
    if request.method == "POST":
        f = request.form
        act, zid = f.get("act"), f.get("id", type=int)
        if zid and not db.value("SELECT 1 FROM camera_zones WHERE id = :id AND category_id = :c", id=zid, c=c["id"]):
            abort(404)
        try:
            if act == "add":
                cameras.save_zone(db, c, f.get("name"), f.get("note"))
                flash("Добавлено", "ok")
            elif act == "save" and zid:
                cameras.save_zone(db, c, f.get("name"), f.get("note"), zid)
                flash("Сохранено", "ok")
            elif act == "toggle" and zid:
                db.run("UPDATE camera_zones SET active = NOT active WHERE id = :id", id=zid)
            elif act == "delete" and zid:
                if db.value("SELECT 1 FROM request_zones WHERE zone_id = :id LIMIT 1", id=zid):
                    flash("Есть в заявках — можно только скрыть", "error")
                else:
                    db.run("DELETE FROM camera_zones WHERE id = :id", id=zid)
                    flash("Удалено", "ok")
        except cameras.ZoneError as e:
            flash(str(e), "error")
        return redirect(url_for(".objects", cid=cid))
    return render_template("camera_zones.html", cat=c, zones=cameras.zones(db, c),
                           edit_id=request.args.get("edit", type=int))


# ---------- свой бланк ----------

def _word(c):
    """Загруженный бланк Word категории: {filename, data, uploaded_at} или None."""
    return get_db().one("SELECT filename, data, uploaded_at FROM category_blanks WHERE category_id = :c", c=c["id"])


def _render(c, d, r, keep=False):
    w = _word(c) if d.get("mode") == "docx" else None
    return blanks.render(d, r, orgs.get(get_db(), c["org_id"])["name"], bytes(w["data"]) if w else None, keep)


def _blank_file(c, r):
    """(docx, имя файла) заявки категории со своим бланком."""
    org = orgs.get(get_db(), c["org_id"])
    return _render(c, blanks.get(c), r), blanks.filename(c, r, org["prefix"])


def _form_request(rid):
    r, c = _load(rid)
    if c["type"] != "form":
        abort(404)
    return r, c


@bp.route("/store/<int:rid>/docx")
@login_required
def blank_docx(rid):
    data, name = _blank_file(*reversed(_form_request(rid)))
    return send_file(data, as_attachment=True, download_name=name, mimetype=DOCX_MIME)


@bp.route("/store/<int:rid>/pdf")
@login_required
def blank_pdf(rid):
    data, name = _blank_file(*reversed(_form_request(rid)))
    return _pdf_response(data.getvalue(), name, download=request.args.get("dl") == "1")


@bp.route("/store/<int:rid>/blank")
@login_required
def blank_view(rid):
    """Бланк заявки в браузере (PDF, как его сделает Word) + скачать .docx."""
    r, c = _form_request(rid)
    return render_template("doc_view.html", name=blanks.filename(c, r, orgs.get(get_db(), c["org_id"])["prefix"]),
                           mode="docx", pdf=url_for(".blank_pdf", rid=rid), download=url_for(".blank_docx", rid=rid),
                           dl_label="Скачать .docx", pdf_download=url_for(".blank_pdf", rid=rid, dl=1),
                           back=url_for(".view", rid=rid), converter=_converter().name)


@bp.route("/c/<int:cid>/preview", methods=["POST"])
@login_required
def preview(cid):
    """Бланк ещё не сохранённой заявки (поля формы) — PDF для просмотра, ?docx=1 — сам .docx."""
    db = get_db()
    c = _form_category(cid, edit=True)
    r, _ = cameras.from_form(db, c, request.form)
    cameras.fill_head(db, c["org_id"], r)
    data, name = _blank_file(c, r)
    if request.args.get("docx"):
        return send_file(data, as_attachment=True, download_name=name, mimetype=DOCX_MIME)
    return _pdf_response(data.getvalue(), name)


@bp.route("/c/<int:cid>/blank")
@login_required
def builder(cid):
    """Конструктор бланка: смотреть — всем, кому открыта категория, менять — администратору."""
    db = get_db()
    c = _form_category(cid)
    d = blanks.get(c)
    w = _word(c)
    return render_template("blank_builder.html", cat=c, blank=d, edit=can("directories", True),
                           word=dict(name=w["filename"], at=w["uploaded_at"]) if w else None,
                           approver=blanks.APPROVER,
                           field_types=blanks.FIELD_TYPES, fonts=blanks.FONTS, general=blanks.GENERAL,
                           employee=blanks.EMPLOYEE, row_names=blanks.ROW, default=blanks.sample(),
                           pv=blanks.preview_data(_sample(db, c, d), orgs.get(db, c["org_id"])["name"]))


def _sample(db, c, d):
    return blanks.sample_request(d, [z["name"] for z in cameras.zones(db, c, active_only=True)],
                                 cameras.default_approvers(db, c["org_id"]))


def _posted_blank():
    try:
        return blanks.normalize(request.get_json(silent=True) or {})
    except blanks.BlankError as e:
        abort(Response(json.dumps({"error": str(e)}, ensure_ascii=False), 400, mimetype="application/json"))


@bp.route("/api/categories/<int:cid>/blank", methods=["PUT"])
@login_required
def builder_save(cid):
    c = _form_category(cid)
    if not can("directories", True):
        return denied(True)
    d, warnings = _posted_blank()
    get_db().run("UPDATE categories SET blank = CAST(:b AS jsonb) WHERE id = :id",
                 b=json.dumps(d, ensure_ascii=False), id=c["id"])
    return jsonify(blank=d, warnings=warnings)


@bp.route("/api/categories/<int:cid>/blank/pdf", methods=["POST"])
@login_required
def builder_pdf(cid):
    """Бланк из конструктора (ещё не сохранённый) на заявке-примере — PDF, как его сделает Word; ?docx=1 — .docx."""
    db = get_db()
    c = _form_category(cid)
    d, _ = _posted_blank()
    if d["mode"] == "docx" and not _word(c):
        return Response("Бланк Word ещё не загружен", 400, mimetype="text/plain")
    data = _render(c, d, _sample(db, c, d), keep=True)
    name = f"Образец бланка {c['name']}.docx"
    if request.args.get("docx"):
        return send_file(data, as_attachment=True, download_name=name, mimetype=DOCX_MIME)
    return _pdf_response(data.getvalue(), name)


@bp.route("/api/categories/<int:cid>/blank/docx", methods=["POST"])
@login_required
def builder_upload(cid):
    """Загрузить бланк Word: поля программа находит в нём сама, бланк категории переключается на этот файл."""
    db = get_db()
    c = _form_category(cid)
    if not can("directories", True):
        return denied(True)
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith(".docx"):
        return jsonify(error="Выберите файл Word (.docx). Старый формат .doc — сохраните в Word как .docx"), 400
    data = f.read(blanks.MAX_DOCX + 1)
    if len(data) > blanks.MAX_DOCX:
        return jsonify(error="Файл больше 10 МБ"), 400
    try:
        data = docx_safe.clean(data)
        fields, found = blanks.recognize(data, blanks.get(c)["fields"])
        d, _ = blanks.normalize(dict(blanks.get(c), mode="docx", fields=fields, found=found))
    except docx_safe.UnsafeDocx as e:
        return jsonify(error="Бланк не принят: " + str(e).split(" — ")[0]), 400
    except blanks.BlankError as e:
        return jsonify(error=str(e)), 400
    name = re.sub(r'[\\/:*?"<>|]', "_", f.filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])[:200]
    with db.tx():
        db.run("INSERT INTO category_blanks(category_id, filename, data, uploaded_by) VALUES(:c, :n, :d, :u) "
               "ON CONFLICT (category_id) DO UPDATE SET filename = :n, data = :d, uploaded_by = :u, uploaded_at = now()",
               c=c["id"], n=name, d=data, u=current_user()["id"])
        db.run("UPDATE categories SET blank = CAST(:b AS jsonb) WHERE id = :id",
               b=json.dumps(d, ensure_ascii=False), id=c["id"])
    return jsonify(blank=d, word=dict(name=name))


@bp.route("/c/<int:cid>/blank/docx")
@login_required
def builder_word(cid):
    """Загруженный бланк Word — как есть, с подстановками (поправить и загрузить заново)."""
    w = _word(_form_category(cid))
    if not w:
        abort(404)
    return send_file(io.BytesIO(bytes(w["data"])), as_attachment=True, download_name=w["filename"], mimetype=DOCX_MIME)


@bp.route("/c/<int:cid>/blank/example")
@login_required
def builder_example(cid):
    """Пример бланка Word с подстановками — с чего начать: из конструктора категории (или образца)."""
    c = _form_category(cid)
    d = blanks.get(c)
    if d["mode"] == "docx" or not d["blocks"]:
        d = blanks.normalize(blanks.sample())[0] | dict(fields=d["fields"])
    data = blanks.build(d, {}, "", raw=True)
    return send_file(data, as_attachment=True, download_name=f"Бланк {c['name']} (пример).docx", mimetype=DOCX_MIME)


# ---------- прежние адреса раздела «Камеры» (ссылки в письмах, закладках, у других программ) ----------

def _first_store():
    c = default_category("store") or default_category("form")
    if not c:
        abort(404)
    return c


@bp.route("/cameras")
@login_required
def old_index():
    return redirect(url_for("requests.category", cid=_first_store()["id"]))


@bp.route("/cameras/new")
@login_required
def old_new():
    return redirect(url_for(".new", cid=_first_store()["id"], **request.args))


@bp.route("/cameras/zones")
@login_required
def old_zones():
    return redirect(url_for(".objects", cid=_first_store()["id"]))


@bp.route("/cameras/<int:rid>")
@login_required
def old_view(rid):
    return redirect(url_for(".view", rid=rid))


@bp.route("/cameras/<int:rid>/edit")
@login_required
def old_edit(rid):
    return redirect(url_for(".edit", rid=rid))
