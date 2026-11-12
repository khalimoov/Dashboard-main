"""«Ссылки» — /links/: разделы и ссылки на разработки. Смотрят те, кому открыт раздел (галочка на карточке
пользователя) и администратор портала; добавляет и меняет — администратор. Логика и значки — portal/links.py.

Данные — в своей схеме links (своё подключение lk.get_db()); журнал действий — портала (core.audit_log, get_db()),
записи в него — после того, как изменение сохранено."""
from flask import Blueprint, Response, current_app, jsonify, render_template, request

from .. import audit, links as lk, shell, vault
from ..auth import current_user, login_required
from ..db import get_db as core_db
from ..security import CSP

bp = Blueprint("links", __name__, url_prefix="/links")

# на этой странице картинки — значки сайтов, в т.ч. прямо с сайта (localhost и др.), а значок сайта в интернете
# страница берёт у сервиса значков Яндекса (portal/links.py)
PAGE_CSP = (CSP.replace("img-src 'self' data: blob:", "img-src 'self' data: blob: http: https:")
               .replace("connect-src 'self'", "connect-src 'self' https://favicon.yandex.net"))


def can_view(u):
    return bool(u and (u["is_admin"] or u.get("links_access")))


shell.register_tab("links", "Ссылки", "/links/", "/static/links.svg", can_view)


@bp.teardown_app_request
def _release(exc=None):
    lk.release_db(exc)


def _log(*entries):
    """В журнал портала: entries — (действие, над чем, подробности)."""
    for action, target, *details in entries:
        audit.log(core_db(), "links", action, target, details[0] if details else "")


def _guard(edit=False):
    """None — можно; иначе готовый ответ «нет прав»."""
    u = current_user()
    if not can_view(u):
        return jsonify(error="Раздел «Ссылки» вам не открыт — доступ выдаёт администратор портала"), 403
    if edit and not u["is_admin"]:
        return jsonify(error="Добавлять и менять ссылки может администратор портала"), 403
    return None


def _state(**extra):
    return jsonify(state=lk.state(lk.get_db(), current_user()["is_admin"]), **extra)


@bp.route("/")
@login_required
def page():
    u = current_user()
    if not can_view(u):
        return render_template("error.html", title="Нет доступа",
                               text="Раздел «Ссылки» вам не открыт — доступ выдаёт администратор портала"), 403
    resp = Response(render_template("links.html", state=lk.state(lk.get_db(), u["is_admin"]), active_app="links"))
    resp.headers["Content-Security-Policy"] = PAGE_CSP
    return resp


@bp.route("/icon/<int:lid>")
@login_required
def icon(lid):
    if not can_view(current_user()):
        return Response(status=403)
    row = lk.get_db().one("SELECT icon, icon_type FROM links WHERE id = :id AND icon IS NOT NULL", id=lid)
    if not row:
        return Response(status=404)
    resp = Response(bytes(row["icon"]), mimetype=row["icon_type"] or "application/octet-stream")
    # значок может быть SVG со скриптом: открытый напрямую, он ничего не выполнит
    resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    resp.headers["Cache-Control"] = "private, max-age=31536000"  # адрес меняется вместе со значком (?v=)
    return resp


# ================================================================ разделы

@bp.route("/api/sections", methods=["POST"])
@bp.route("/api/sections/<int:sid>", methods=["POST"])
@login_required
def section_save(sid=None):
    if (bad := _guard(edit=True)):
        return bad
    db, f = lk.get_db(), request.get_json(silent=True) or {}
    try:
        if sid:
            old = db.one("SELECT * FROM sections WHERE id = :id", id=sid)
            if not old:
                return jsonify(error="Раздела уже нет — обновите страницу"), 404
            name = lk.section_name(db, f.get("name"), sid)
            db.run("UPDATE sections SET name = :n, color = :c WHERE id = :id", n=name, c=lk.color(f.get("color")), id=sid)
            if name != old["name"]:
                _log(("Переименован раздел ссылок", name, f"было: {old['name']}"))
        else:
            sid = lk.create_section(db, f.get("name"), f.get("color"))
            _log(("Создан раздел ссылок", " ".join(f.get("name", "").split())))
    except lk.LinkError as e:
        return jsonify(error=str(e)), 400
    return _state(id=sid)


def _ids(v):
    """Список id из запроса или LinkError."""
    try:
        return [int(x) for x in (v or [])]
    except (TypeError, ValueError):
        raise lk.LinkError("Неверный порядок — обновите страницу") from None


@bp.route("/api/sections/order", methods=["POST"])
@login_required
def sections_order():
    """Порядок разделов после перетаскивания: ids — сверху вниз."""
    if (bad := _guard(edit=True)):
        return bad
    db = lk.get_db()
    try:
        ids = _ids((request.get_json(silent=True) or {}).get("ids"))
    except lk.LinkError as e:
        return jsonify(error=str(e)), 400
    with db.tx():
        for i, sid in enumerate(ids):
            db.run("UPDATE sections SET sort = :o WHERE id = :id", o=i, id=sid)
    return _state()


@bp.route("/api/links/order", methods=["POST"])
@login_required
def links_order():
    """Порядок ссылок после перетаскивания. groups — [{section: id или null, ids: [...]}]: ссылки ids встают в раздел
    section в этом порядке (перетащили в другой раздел — ссылка переезжает туда)."""
    if (bad := _guard(edit=True)):
        return bad
    db = lk.get_db()
    try:
        groups = []
        for grp in (request.get_json(silent=True) or {}).get("groups") or []:
            sec = grp.get("section")
            if sec is not None:
                sec = int(sec)
                if not db.value("SELECT 1 FROM sections WHERE id = :id", id=sec):
                    raise lk.LinkError("Раздела уже нет — обновите страницу")
            groups.append((sec, _ids(grp.get("ids"))))
    except (lk.LinkError, TypeError, ValueError, AttributeError) as e:
        return jsonify(error=str(e) if isinstance(e, lk.LinkError) else "Неверный порядок — обновите страницу"), 400
    names = {s["id"]: s["name"] for s in db.all("SELECT id, name FROM sections")}
    moved = []
    with db.tx():
        for sec, ids in groups:
            for i, lid in enumerate(ids):
                old = db.one("SELECT title, section_id FROM links WHERE id = :id", id=lid)
                if not old:
                    continue
                db.run("UPDATE links SET section_id = :s, sort = :o WHERE id = :id", s=sec, o=i, id=lid)
                if old["section_id"] != sec:
                    moved.append(("Ссылка перенесена в другой раздел", old["title"],
                                  f"{names.get(old['section_id'], 'без раздела')} → {names.get(sec, 'без раздела')}"))
    _log(*moved)
    return _state()


@bp.route("/api/sections/<int:sid>/delete", methods=["POST"])
@login_required
def section_delete(sid):
    if (bad := _guard(edit=True)):
        return bad
    db = lk.get_db()
    old = db.one("SELECT * FROM sections WHERE id = :id", id=sid)
    if old:
        n = db.value("SELECT count(*) FROM links WHERE section_id = :id", id=sid)
        db.run("DELETE FROM sections WHERE id = :id", id=sid)  # ссылки остаются — «без раздела»
        _log(("Удалён раздел ссылок", old["name"], f"ссылок в нём: {n}" if n else ""))
    return _state()


# ================================================================ ссылки

def _icon_reply(lid, icon_mode, url, has_icon):
    """Ответ после сохранения: просить ли браузер администратора принести значок из интернета."""
    host = lk.host_of(url)
    return _state(id=lid, ask_browser=icon_mode == "site" and not has_icon and lk.public_host(host), host=host)


@bp.route("/api/links", methods=["POST"])
@bp.route("/api/links/<int:lid>", methods=["POST"])
@login_required
def link_save(lid=None):
    if (bad := _guard(edit=True)):
        return bad
    db, f = lk.get_db(), request.form
    old = db.one("SELECT * FROM links WHERE id = :id", id=lid) if lid else None
    if lid and not old:
        return jsonify(error="Ссылки уже нет — обновите страницу"), 404
    logs = []
    try:
        title = " ".join(f.get("title", "").split())
        if not title:
            raise lk.LinkError("Укажите название")
        url = lk.norm_url(f.get("url"))
        mode = f.get("icon_mode") if f.get("icon_mode") in ("site", "letters", "file") else "site"
        letters = "".join(f.get("letters", "").split())[:3].upper()
        sec = f.get("section", "")
        secret_new = None  # None — заметку не трогаем
        if "secret" in f:
            text = f.get("secret", "").strip()
            if len(text) > 4000:
                raise lk.LinkError("Скрытая заметка — не длиннее 4000 знаков")
            old_text = _secret_text(old) if old else ""
            secret_new = text if text != old_text else None
        icon = icon_type = None
        keep_icon = False
        if mode == "file":
            up = request.files.get("file")
            if up and up.filename:
                icon, icon_type = lk.check_icon(up.read(lk.MAX_ICON + 1))
            elif old and old["icon_mode"] == "file" and old["icon"] is not None:
                keep_icon = True
            else:
                raise lk.LinkError("Выберите файл значка")
        elif mode == "site":
            if old and old["icon_mode"] == "site" and old["url"] == url and old["icon"] is not None:
                keep_icon = True
            else:
                got = lk.fetch_icon(url)
                if got:
                    icon, icon_type = got
        with db.tx():
            if sec == "new":
                section_id = lk.create_section(db, f.get("new_section"), f.get("new_color"))
                logs.append(("Создан раздел ссылок", " ".join(f.get("new_section", "").split())))
            elif sec.isdigit() and db.value("SELECT 1 FROM sections WHERE id = :id", id=int(sec)):
                section_id = int(sec)
            else:
                section_id = None
            vals = dict(s=section_id, t=title[:120], u=url, d=" ".join(f.get("descr", "").split())[:300], m=mode,
                        l=letters, nw=bool(f.get("new_tab")))
            if old:
                db.run("UPDATE links SET section_id = :s, title = :t, url = :u, descr = :d, icon_mode = :m, "
                       "letters = :l, new_tab = :nw, updated_at = now() WHERE id = :id", id=lid, **vals)
                logs.append(("Изменена ссылка", title, url if url != old["url"] else ""))
            else:
                lid = db.insert("INSERT INTO links(section_id, title, url, descr, icon_mode, letters, new_tab, sort) "
                                "VALUES(:s, :t, :u, :d, :m, :l, :nw, "
                                "COALESCE((SELECT max(sort) + 1 FROM links), 0)) RETURNING id", **vals)
                logs.append(("Добавлена ссылка", title, url))
            if not keep_icon:
                db.run("UPDATE links SET icon = :i, icon_type = :it WHERE id = :id", i=icon, it=icon_type or "", id=lid)
            if secret_new is not None:
                db.run("UPDATE links SET secret = :x WHERE id = :id", id=lid,
                       x=vault.encrypt(_data_dir(), secret_new) if secret_new else None)
                logs.append(("Изменена скрытая заметка" if secret_new else "Удалена скрытая заметка", title))
    except (lk.LinkError, vault.VaultError) as e:
        return jsonify(error=str(e)), 400
    _log(*logs)
    return _icon_reply(lid, mode, url, keep_icon or icon is not None)


# ================================================================ скрытая заметка

def _data_dir():
    return current_app.config["IT_CONFIG"].data_dir


def _secret_text(row):
    return vault.decrypt(_data_dir(), row["secret"]) if row and row["secret"] is not None else ""


@bp.route("/api/links/<int:lid>/secret")
@login_required
def link_secret(lid):
    """Скрытая заметка ссылки — только администратору портала. Каждое открытие — в журнал."""
    if (bad := _guard(edit=True)):
        return bad
    row = lk.get_db().one("SELECT title, secret FROM links WHERE id = :id", id=lid)
    if not row:
        return jsonify(error="Ссылки уже нет — обновите страницу"), 404
    try:
        text = _secret_text(row)
    except vault.VaultError as e:
        return jsonify(error=str(e)), 500
    if text:
        _log(("Открыта скрытая заметка", row["title"]))
    resp = jsonify(secret=text)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/api/links/<int:lid>/delete", methods=["POST"])
@login_required
def link_delete(lid):
    if (bad := _guard(edit=True)):
        return bad
    db = lk.get_db()
    old = db.one("SELECT title, url FROM links WHERE id = :id", id=lid)
    if old:
        db.run("DELETE FROM links WHERE id = :id", id=lid)
        _log(("Удалена ссылка", old["title"], old["url"]))
    return _state()


@bp.route("/api/links/<int:lid>/refresh-icon", methods=["POST"])
@login_required
def link_refresh_icon(lid):
    """«Обновить значок»: сервер ещё раз ищет значок на сайте; не нашёл — попросит браузер."""
    if (bad := _guard(edit=True)):
        return bad
    db = lk.get_db()
    row = db.one("SELECT url FROM links WHERE id = :id", id=lid)
    if not row:
        return jsonify(error="Ссылки уже нет — обновите страницу"), 404
    got = lk.fetch_icon(row["url"])
    db.run("UPDATE links SET icon_mode = 'site', icon = :i, icon_type = :t, updated_at = now() WHERE id = :id",
           i=got[0] if got else None, t=got[1] if got else "", id=lid)
    return _icon_reply(lid, "site", row["url"], bool(got))


@bp.route("/api/links/<int:lid>/icon", methods=["POST"])
@login_required
def link_icon_upload(lid):
    """Значок сайта из интернета, который принёс браузер администратора (у сервера интернета нет)."""
    if (bad := _guard(edit=True)):
        return bad
    db = lk.get_db()
    if not db.value("SELECT 1 FROM links WHERE id = :id AND icon_mode = 'site'", id=lid):
        return jsonify(error="Ссылки уже нет — обновите страницу"), 404
    if (request.content_length or 0) > lk.MAX_ICON:
        return jsonify(error="Значок больше 256 КБ"), 400
    try:
        data, mime = lk.check_icon(request.get_data(cache=False))
    except lk.LinkError as e:
        return jsonify(error=str(e)), 400
    db.run("UPDATE links SET icon = :i, icon_type = :t, updated_at = now() WHERE id = :id", i=data, t=mime, id=lid)
    return _state(id=lid)
