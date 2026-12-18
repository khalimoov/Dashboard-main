"""GLPI: окно «Создать заявку в GLPI» в карточке заявки ПК, личный ключ API сотрудника, отметка «исполнена»
вручную. Логика и обмен с GLPI — services/glpi.py."""
from flask import Blueprint, current_app, flash, jsonify, redirect, request, url_for

from ..auth import can, current_user, login_required, need
from ..constants import FILE_KINDS, KINDS
from ..db import get_db
from ..security import json_body
from ..services import categories as cats, files as file_store, glpi, orgs, requests
from .requests import _load_pc

bp = Blueprint("glpi", __name__)
TITLE_MAX = 250


def _cfg():
    return current_app.config["ZAYAVKI"]


def _need_right():
    if not can("glpi", True):
        return jsonify(error="Создавать заявки в GLPI вам не разрешено — право выдаёт администратор портала"), 403
    return None


def _title(db, r):
    """«Филиал-1 Рамазонов У.О.» — префикс учреждения (как в имени файла Word) и сотрудники заявки."""
    org = orgs.get(db, r["org_id"]) or {}
    who = ", ".join(e["short_fio"] or e["fio"] for e in r["employees"])
    return " ".join(x for x in ((org.get("prefix") or org.get("name") or "").strip(), who) if x)[:TITLE_MAX]


def _content(r):
    """Описание — короткие названия ресурсов заявки, каждое с новой строки («интернет», «сэп», «инфопро»…).
    Отказанное и убранное из заявки не пишется; заявка на удаление — с пометкой первой строкой."""
    names = []
    if r["kind"] == "exat":
        names.append("E-Xat")
    for n in r["resources"]:
        if n.get("outcome") or (n["children"] and all(c.get("outcome") for c in n["children"])):
            continue
        v = (n.get("short") or n["name"] or "").strip()
        if v and v not in names:
            names.append(v)
    head = ["Удаление полномочий"] if r["action"] == "revoke" else []
    return "\n".join(head + names)


def _logins(db, r):
    """[(сотрудник заявки, логин AD)] — логин из карточки сотрудника Mercury."""
    pids = [e["person_id"] for e in r["employees"] if e.get("person_id")]
    login = {p["id"]: p["login"] for p in db.all("SELECT id, login FROM persons WHERE id = ANY(:ids)", ids=pids)} if pids else {}
    return [(e, (login.get(e.get("person_id")) or "").strip()) for e in r["employees"]]


@bp.route("/api/requests/<int:rid>/glpi/form")
@login_required
def form(rid):
    """Данные окна: категории и группы GLPI, заявители (найдены ли в GLPI), заголовок, описание, файлы.
    Нет личного ключа — {need_token}: окно сначала попросит его."""
    r = _load_pc(rid)
    if (e := _need_right()):
        return e
    db, cfg = get_db(), _cfg()
    c = glpi.conf(db, cfg)
    if not c["ready"]:
        return jsonify(error="GLPI не настроен: адрес укажет администратор Mercury (Настройки → GLPI)"), 400
    if r["glpi_id"]:
        return jsonify(exists=True, id=r["glpi_id"], url=glpi.ticket_url(c, r["glpi_id"]))
    tok = glpi.user_token(db, cfg, current_user()["id"])
    if not tok:
        return jsonify(need_token=True, glpi=c["url"])
    try:
        with glpi.Session(c, tok) as s:
            mine = glpi.whoami(s)
            categories, places = glpi.form_lists(s)
            pairs = _logins(db, r)
            found = glpi.find_users(s, [lg for _, lg in pairs])
    except glpi.GlpiError as e:
        if "ключ" in str(e):
            return jsonify(need_token=True, glpi=c["url"], error=str(e))
        return jsonify(error=str(e)), 502
    people = [dict(fio=e["short_fio"] or e["fio"], login=lg, glpi=found.get(lg.lower())) for e, lg in pairs]
    files = [dict(id=a["id"], name=a["filename"], kind=FILE_KINDS.get(a["kind"], a["kind"]), size=a["size"],
                  on=a["kind"] == "scan")
             for a in db.all("SELECT id, filename, kind, size FROM attachments WHERE request_id = :id ORDER BY id", id=rid)]
    return jsonify(title=_title(db, r), content=_content(r), categories=categories, places=places, people=people, me=mine,
                   files=files, glpi=c["url"],
                   category=glpi.pick(categories, glpi.DEFAULT_CATEGORY) or (int(c["cat_id"]) if c["cat_id"] else None),
                   place=glpi.pick(places, glpi.DEFAULT_LOCATION) or (int(c["loc_id"]) if c["loc_id"] else None),
                   category_name=glpi.DEFAULT_CATEGORY, place_name=glpi.DEFAULT_LOCATION)


@bp.route("/api/glpi/token", methods=["POST", "DELETE"])
@login_required
def token():
    """Личный ключ API GLPI сотрудника: проверить и сохранить (зашифрованным) или забыть."""
    if (e := _need_right()):
        return e
    db, cfg, me = get_db(), _cfg(), current_user()
    if request.method == "DELETE":
        glpi.save_user_token(db, cfg, me["id"], "")
        return jsonify(ok=True)
    tok = str(json_body().get("token", "")).strip()
    if not tok or len(tok) > 200:
        return jsonify(error="Вставьте ключ API из GLPI"), 400
    c = glpi.conf(db, cfg)
    try:
        name = glpi.check(c, tok)
    except glpi.GlpiError as e:
        return jsonify(error=str(e)), 400
    glpi.save_user_token(db, cfg, me["id"], tok)
    return jsonify(ok=True, name=name)


@bp.route("/api/requests/<int:rid>/glpi", methods=["POST"])
@login_required
def create(rid):
    """Создать заявку в GLPI (или привязать уже созданную вручную: link_id) — одну на заявку Mercury."""
    r = _load_pc(rid, edit=False)
    if (e := _need_right()):
        return e
    db, cfg, me = get_db(), _cfg(), current_user()
    d = json_body()
    c = glpi.conf(db, cfg)
    tok = glpi.user_token(db, cfg, me["id"])
    if not c["ready"] or not tok:
        return jsonify(error="Нет подключения к GLPI или вашего ключа API"), 400
    link_id = str(d.get("link_id") or "").strip().lstrip("№").strip()
    title = " ".join(str(d.get("title", "")).split())[:TITLE_MAX]
    content = str(d.get("content", "")).strip()
    if not link_id and not title:
        return jsonify(error="Укажите заголовок заявки"), 400
    if link_id and not link_id.isdigit():
        return jsonify(error="Номер заявки GLPI — число"), 400
    # одна заявка GLPI на заявку Mercury: «занимаем» её, пока создаём (двойной щелчок, двое одновременно)
    if not db.value("UPDATE requests SET glpi_at = now(), glpi_by = :u WHERE id = :id AND glpi_id IS NULL "
                    "AND (glpi_at IS NULL OR glpi_at < now() - interval '2 minutes') RETURNING id", id=rid, u=me["id"]):
        cur = db.value("SELECT glpi_id FROM requests WHERE id = :id", id=rid)
        return jsonify(error=f"Заявка в GLPI уже есть: № {cur}" if cur
                       else "Заявку в GLPI сейчас создаёт другой сотрудник — обновите страницу через минуту"), 409
    sent, failed = 0, []
    try:
        with glpi.Session(c, tok) as s:
            if link_id:
                tid = int(link_id)
                st = glpi.ticket_status(s, tid)
            else:
                who = [int(x) for x in d.get("requesters") or [] if str(x).isdigit()]
                if not who:  # без инициатора заявка не уходит: никто не отмечен — сам создающий
                    who = [x for x in (glpi.whoami(s)["id"],) if x]
                tid = glpi.create_ticket(s, title, glpi.content_html(content), d.get("category"), d.get("place"),
                                         list(dict.fromkeys(who)))
                st = 1
                want = {int(x) for x in d.get("files") or [] if str(x).isdigit()}
                for a in db.all("SELECT id, filename FROM attachments WHERE request_id = :id AND id = ANY(:ids) "
                                "ORDER BY id", id=rid, ids=list(want)):
                    try:
                        glpi.upload(s, tid, a["filename"], file_store.load(db, "attachments", a["id"]) or b"")
                        sent += 1
                    except glpi.GlpiError as e:
                        failed.append(f"{a['filename']} ({e})")
    except glpi.GlpiError as e:
        db.run("UPDATE requests SET glpi_at = NULL, glpi_by = NULL WHERE id = :id AND glpi_id IS NULL", id=rid)
        return jsonify(error=str(e)), 502
    with db.tx():
        db.run("UPDATE requests SET glpi_id = :t, glpi_status = :st, glpi_checked_at = now(), glpi_at = now(), "
               "glpi_by = :u, glpi_linked = :l WHERE id = :id", t=tid, st=st, u=me["id"], id=rid, l=bool(link_id))
        if link_id:
            requests.log(db, rid, me["id"], f"Привязана заявка GLPI № {tid}")
        else:
            requests.log(db, rid, me["id"], f"Создана заявка в GLPI № {tid}" + (f", файлов: {sent}" if sent else ""))
        if st in glpi.SOLVED:
            row = db.one("SELECT id, status, glpi_id, glpi_status FROM requests WHERE id = :id", id=rid)
            glpi.apply_status(db, dict(row, glpi_status=st), st, me["id"])
    return jsonify(id=tid, url=glpi.ticket_url(c, tid), failed=failed)


def _unlink_token(db, cfg, r):
    """Удаляет в GLPI тот, кто нажал «Отвязать» (своим ключом); нет его ключа — ключом создавшего заявку."""
    return glpi.user_token(db, cfg, current_user()["id"]) or (glpi.user_token(db, cfg, r["glpi_by"]) if r["glpi_by"] else "")


def _glpi_row(db, rid):
    return db.one("SELECT glpi_id, glpi_by, glpi_linked FROM requests WHERE id = :id", id=rid)


@bp.route("/api/requests/<int:rid>/glpi/unlink")
@login_required
def unlink_check(rid):
    """Перед «Отвязать»: что сделано с заявкой в GLPI. state: clean — ничего, удалим сами; busy — есть действия
    (actions), нужно согласие; gone — в GLPI её уже нет; error — GLPI не ответил (можно только отвязать)."""
    _load_pc(rid, edit=False)
    if (e := _need_right()):
        return e
    db, cfg = get_db(), _cfg()
    r = _glpi_row(db, rid)
    if not r["glpi_id"]:
        return jsonify(state="none")
    c = glpi.conf(db, cfg)
    tok = _unlink_token(db, cfg, r)
    base = dict(id=r["glpi_id"], url=glpi.ticket_url(c, r["glpi_id"]) if c["url"] else "")
    if not c["ready"] or not tok:
        return jsonify(base, state="error", error="нет подключения к GLPI или ключа API — удалить заявку в GLPI портал не может")
    try:
        with glpi.Session(c, tok) as s:
            a = glpi.activity(s, r["glpi_id"], r["glpi_linked"])
    except glpi.GlpiError as e:
        return jsonify(base, state="error", error=str(e))
    state = "gone" if a["gone"] else "busy" if a["actions"] else "clean"
    return jsonify(base, state=state, actions=a["actions"], status=glpi.STATUS.get(a["status"], ""))


@bp.route("/api/requests/<int:rid>/glpi/unlink", methods=["POST"])
@login_required
def unlink(rid):
    """Отвязать заявку GLPI. delete — заодно удалить её в GLPI (в корзину). Портал ещё раз проверяет GLPI:
    если там с заявкой что-то сделали, а согласия (force) не было — не удаляет, а возвращает список действий."""
    _load_pc(rid, edit=False)
    if (e := _need_right()):
        return e
    db, cfg, me = get_db(), _cfg(), current_user()
    d = json_body()
    r = _glpi_row(db, rid)
    tid = r["glpi_id"]
    if not tid:
        return jsonify(ok=True)
    note = ""
    if d.get("delete"):
        c = glpi.conf(db, cfg)
        tok = _unlink_token(db, cfg, r)
        if not c["ready"] or not tok:
            return jsonify(error="Нет подключения к GLPI или ключа API — заявку можно только отвязать"), 400
        try:
            with glpi.Session(c, tok) as s:
                a = glpi.activity(s, tid, r["glpi_linked"])
                if a["actions"] and not d.get("force"):
                    return jsonify(state="busy", id=tid, actions=a["actions"], url=glpi.ticket_url(c, tid),
                                   error="С заявкой в GLPI уже что-то сделали — удалить её всё равно?"), 409
                if not a["gone"]:
                    glpi.delete_ticket(s, tid)
                    note = " и удалена в GLPI (в корзину)" + (" — несмотря на: " + "; ".join(a["actions"]) if a["actions"] else "")
        except glpi.GlpiError as e:
            return jsonify(error=f"Заявка не отвязана: {e}"), 502
    with db.tx():
        db.run("UPDATE requests SET glpi_id = NULL, glpi_status = NULL, glpi_by = NULL, glpi_at = NULL, "
               "glpi_checked_at = NULL, glpi_linked = false WHERE id = :id AND glpi_id = :t", id=rid, t=tid)
        requests.log(db, rid, me["id"], f"Отвязана заявка GLPI № {tid}{note}")
    flash(f"Заявка GLPI № {tid} отвязана" + (" и удалена в GLPI" if note else ""), "ok")
    return jsonify(ok=True, deleted=bool(note))


@bp.route("/requests/<int:rid>/done", methods=["POST"])
@login_required
def done(rid):
    """Исполнена не через GLPI — отметить вручную (и вернуть «готова к исполнению», если отметили по ошибке)."""
    r = _load_pc(rid)
    need(cats.page(r["category_id"]), True)
    on = request.form.get("on") == "1"
    db = get_db()
    with db.tx():
        ok = requests.set_done(db, rid, on, current_user()["id"])
    if ok:
        flash("Заявка исполнена" if on else "Статус снова «Готова к исполнению»", "ok")
    return redirect(url_for("requests.view", rid=rid))
