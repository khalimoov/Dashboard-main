"""Сотрудники: список, карточка с полномочиями, заявками хранения (камеры и др.) и файлами Lotus / E-Xat,
автоподстановка в формах."""
import io

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from ..auth import access, can, current_user, need, org_id, same_org
from ..constants import PERSON_FILE_EXT
from ..db import get_db
from ..security import app_path
from ..services import ad_sync, athena, cameras, categories as cats, files as file_store, persons, rights
from ..text import fmt_date

bp = Blueprint("persons", __name__)
PAGE_SIZE = 50


def _back(default):
    return app_path(request.form.get("back"), default)


def _delete(db, p):
    """Удалить карточку (заявки остаются). Учётку, которая есть в AD, — ещё и в исключения учреждения,
    иначе при следующей синхронизации она загрузится снова."""
    if p["ad_state"] == "active":
        ad_sync.add_exclusion(db, p["org_id"], "ad_exclude_logins", p["login"] or p["fio"])
    persons.delete(db, p["id"])


def _person(pid):
    """Карточка своего учреждения (администратора переключает на учреждение карточки)."""
    p = persons.get(get_db(), pid)
    if not p:
        abort(404)
    same_org(p["org_id"])
    return p


@bp.route("/persons")
@access("persons")
def index():
    db = get_db()
    a = request.args
    q, state, sub = a.get("q", "").strip(), a.get("state", ""), a.get("sub", "")
    org = org_id()
    counts = persons.counts(db, org)
    rows = persons.search(db, org, q, state, sub)
    in_ad = sum(1 for r in rows if r["ad_state"] == "active")
    pages = max(1, -(-len(rows) // PAGE_SIZE))
    page = min(max(1, a.get("page", 1, type=int)), pages)
    return render_template("persons.html", rows=rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], found=len(rows),
                           page=page, pages=pages, first=(page - 1) * PAGE_SIZE, q=q, state=state, sub=sub,
                           subs=persons.subdivisions_in_use(db, org), counts=counts, in_ad=in_ad,
                           total=sum(v for k, v in counts.items() if k != "pending"))


@bp.route("/persons/<int:pid>", methods=["GET", "POST"])
@access("persons", edit=False)
def card(pid):
    db = get_db()
    p = _person(pid)
    if request.method == "POST":
        act = request.form.get("act")
        # «заявка на удаление не нужна» — дело того, кто ведёт заявки ПК; остальное меняет администратор
        need("cats" if act == "ack" else "persons", True)
        if act == "ack":
            db.run("UPDATE persons SET revoke_ack = true WHERE id = :id", id=pid)
            flash("Уведомление закрыто", "ok")
        elif act == "delete":
            with db.tx():
                _delete(db, p)
            flash(f"Сотрудник {p['fio']} удалён" +
                  (" и больше не загружается из AD" if p["ad_state"] == "active" else "") + ". Заявки остались", "ok")
            return redirect(url_for(".index"))
        elif act == "exclude" and p["ad_guid"]:
            with db.tx():
                ad_sync.add_exclusion(db, p["org_id"], "ad_exclude_logins", p["login"] or p["fio"])
                kept = ad_sync.detach(db, p) == "kept"
            flash(f"Учётка {p['login']} больше не загружается из AD" +
                  (" — карточка осталась как «вписан вручную», потому что по ней есть заявки" if kept else ""), "ok")
            if not kept:
                return redirect(url_for(".index"))
        elif act == "save":
            with db.tx():
                persons.update_card(db, p, request.form)
                persons.refresh_search(db, [pid])
            flash("Сохранено", "ok")
        return redirect(url_for(".card", pid=pid))
    reqs, items, removed = rights.person_rights(db, pid)
    # заявки хранения — только по категориям, открытым пользователю
    storage = [x for x in cameras.person_storage(db, pid) if can(cats.page(x["category"]["id"]))]
    return render_template("person_view.html", p=p, reqs=reqs, rights=items, removed=removed,
                           can_revoke=any(not it["revoke"] for it in items), files=persons.files(db, pid),
                           storage=storage)


@bp.route("/persons/<int:pid>/files", methods=["POST"])
@access("persons.files")
def files_upload(pid):
    db = get_db()
    p = _person(pid)
    n, old, wrong, big = 0, 0, [], []
    for f in request.files.getlist("files"):
        if not f or not f.filename:
            continue
        if not persons.file_kind(f.filename):
            wrong.append(f.filename)
            continue
        try:
            data = file_store.read_upload(f)
        except file_store.TooLarge:
            big.append(f.filename)
            continue
        old += persons.add_file(db, pid, f.filename, data, current_user()["id"])
        n += 1
    if n:
        who = f"{p['short_fio'] or p['fio']}: з" if request.form.get("back") else "З"
        flash(f"{who}агружено файлов: {n}" + (f", заменено прежних: {old}" if old else ""), "ok")
    if wrong:
        flash(f"Не загружено: {', '.join(wrong)} — нужен файл Lotus (.id) или ключ E-Xat "
              f"({', '.join(e for e, k in PERSON_FILE_EXT.items() if k == 'exat')})", "error")
    if big:
        flash(f"Не загружено: {', '.join(big)} — файл больше {file_store.MAX_SIZE // 2**20} МБ", "error")
    if not (n or wrong or big):
        flash("Файлы не выбраны", "error")
    # из карточки заявки («Lotus и ключи E-Xat») — обратно в заявку
    return redirect(_back(url_for(".card", pid=pid)))


def _file(fid):
    f = get_db().one("SELECT * FROM person_files WHERE id = :id", id=fid)
    if not f:
        abort(404)
    _person(f["person_id"])  # файл — только из карточки своего учреждения
    return f


@bp.route("/persons/files/<int:fid>")
@access("persons.files", edit=True)  # ключи E-Xat — секрет: скачивает тот, кто их выдаёт
def file_get(fid):
    f = _file(fid)
    data = file_store.load(get_db(), "person_files", fid)
    if data is None:
        flash(f"Файла {f['filename']} нет в базе — загрузите его заново", "error")
        return redirect(url_for(".card", pid=f["person_id"]))
    return send_file(io.BytesIO(data), download_name=f["filename"], as_attachment=True,
                     mimetype="application/octet-stream")


@bp.route("/persons/files/<int:fid>/delete", methods=["POST"])
@access("persons.files")
def file_delete(fid):
    f = _file(fid)
    get_db().run("DELETE FROM person_files WHERE id = :id", id=fid)
    flash(f"Файл {f['filename']} удалён", "ok")
    return redirect(url_for(".card", pid=f["person_id"]))


@bp.route("/persons/delete", methods=["POST"])
@access("persons")
def delete_many():
    db = get_db()
    ids = {int(x) for x in request.form.getlist("id") if x.isdigit()}
    done = 0
    with db.tx():
        for pid in sorted(ids):
            p = persons.get(db, pid, org_id())
            if p:
                _delete(db, p)
                done += 1
    if done:
        flash(f"Удалено сотрудников: {done}. Заявки остались", "ok")
    return redirect(_back(url_for(".index")))


@bp.route("/persons/delete-all", methods=["POST"])
@access("persons")
def delete_all():
    """Удалить всех найденных — по тем же условиям, что список (поиск, подразделение, состояние), на всех
    страницах. Нужно вписать их число: случайно не нажмёшь. Если с тех пор, как открыли страницу, список
    изменился (кто-то загрузил из AD, удалил), — ничего не удаляется: число должно совпасть с тем, что видели.
    Учётки из AD в исключения — только по галочке: тысячи логинов в исключениях потом не разобрать."""
    db, f = get_db(), request.form
    org = org_id()
    back = url_for(".index", q=f.get("q", ""), state=f.get("state", ""), sub=f.get("sub", ""))
    rows = persons.search(db, org, f.get("q", "").strip(), f.get("state", ""), f.get("sub", ""))
    shown = f.get("expect", type=int)
    if not rows:
        flash("Удалять некого — список пуст", "error")
        return redirect(back)
    if shown != len(rows):
        flash(f"Список изменился: было {shown}, сейчас {len(rows)}. Ничего не удалено — проверьте и повторите", "error")
        return redirect(back)
    if (f.get("confirm") or "").strip() != str(len(rows)):
        flash(f"Для подтверждения нужно вписать число {len(rows)}. Ничего не удалено", "error")
        return redirect(back)
    exclude = bool(f.get("exclude"))
    with db.tx():
        logins = [p["login"] or p["fio"] for p in rows if exclude and p["ad_state"] == "active"]
        for p in rows:
            persons.delete(db, p["id"])
        added = ad_sync.add_exclusions(db, org, "ad_exclude_logins", logins) if logins else 0
    flash(f"Удалено сотрудников: {len(rows)}. Заявки остались" +
          (f". В исключения AD добавлено учёток: {added}" if added else ""), "ok")
    return redirect(url_for(".index"))


@bp.route("/api/persons/<int:pid>/rights")
@access("cats", "persons")
def api_rights(pid):
    """Действующие полномочия сотрудника — для формы заявки, чтобы не запросить то, что уже есть."""
    _person(pid)
    _, items, _ = rights.person_rights(get_db(), pid, skip=request.args.get("skip", type=int))
    return jsonify([dict(resource_id=it["resource_id"], group=it["group"], name=it["name"], perm=it["perm"],
                         info=it["info"], exat=it["key"] == ("exat",),
                         req=dict(it["req"], doc_date=fmt_date(it["req"]["doc_date"])), revoke=bool(it["revoke"]))
                    for it in items])


@bp.route("/api/persons/<int:pid>/ips")
@access("cats")
def api_ips(pid):
    """IP-адреса ПК сотрудника из «Athena» — для «Информация, связи» в форме заявки."""
    _person(pid)
    return jsonify(items=athena.person_ips(get_db(), pid))


@bp.route("/api/persons/<int:pid>/pcs")
@access("cats")
def api_pcs(pid):
    """ПК сотрудника из «Athena» — для строки «Рабочая станция» в форме заявки; первым — с IP и данными AD."""
    _person(pid)
    return jsonify(items=athena.person_pcs(get_db(), pid))


@bp.route("/api/persons")
@access("cats", "persons")  # подстановка сотрудника в формах заявок
def api_autocomplete():
    return jsonify(persons.autocomplete(get_db(), org_id(), request.args.get("q", "")))
