"""Настройки «Заявок», которые не переехали в портал: префикс учреждения в имени файла Word и ключи API для других
программ. Пользователи, их права, учреждения и AD — в портале (/admin/...)."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from ..auth import admin_required, current_user, org_id
from ..db import get_db
from ..services import api_tokens, glpi, orgs

bp = Blueprint("users", __name__)


@bp.route("/users")
def old_page():
    """Старые закладки: пользователи теперь в портале."""
    return redirect("/admin/users")


@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def page():
    db = get_db()
    me = current_user()
    if request.method == "POST":
        f = request.form
        act, oid = f.get("act"), f.get("id", type=int)
        if act == "prefix":
            o = orgs.get(db, oid)
            if o and (me["all_orgs"] or o["id"] == org_id()):
                prefix = " ".join(f.get("prefix", "").split()) or o["name"]
                db.run("UPDATE orgs SET prefix = :p WHERE id = :id", p=prefix, id=o["id"])
                flash(f"Префикс «{o['name']}»: {prefix}", "ok")
        elif not me["all_orgs"]:
            pass  # ключи API — только главный администратор «Заявок»
        elif act == "token_add":
            name = f.get("name", "").strip()
            if not name:
                flash("Укажите, для какой программы ключ", "error")
            else:
                # ключ показывается один раз — в базе остаётся только его хеш
                flash(f"Ключ API для «{name}»: {api_tokens.create(db, name, me['id'])} — скопируйте его сейчас, "
                      f"больше он показан не будет", "ok")
        elif act == "token_revoke":
            api_tokens.revoke(db, oid)
            flash("Ключ отозван — программа с ним больше не получит данные", "ok")
        elif act in ("glpi_save", "glpi_check"):
            cfg = current_app.config["ZAYAVKI"]
            if act == "glpi_save":
                app_tok = f.get("app_token", "")
                bad = glpi.check_ca(f.get("ca", ""))
                if bad:
                    flash(f"GLPI: {bad}", "error")
                    return redirect(url_for(".page"))
                glpi.save_conf(db, cfg, f.get("url", ""), "" if f.get("app_clear") else (app_tok or None),
                               f.get("verify") == "1", f.get("ca", ""), f.get("cat_id", ""), f.get("loc_id", ""))
                flash("Подключение к GLPI сохранено", "ok")
            c = glpi.conf(db, cfg)
            if not c["url"]:
                flash("Адрес GLPI не указан — кнопка «Создать заявку в GLPI» не показывается", "ok")
            else:
                try:
                    glpi.check_app(c)
                    flash(f"Связь с GLPI есть ({c['url']}), App-Token принят", "ok")
                except glpi.GlpiError as e:
                    flash(f"GLPI: {e}", "error")
        return redirect(url_for(".page"))
    org_rows = orgs.all_orgs(db) if me["all_orgs"] else [orgs.get(db, org_id())]
    return render_template("settings.html", orgs_list=org_rows,
                           tokens=api_tokens.all_tokens(db) if me["all_orgs"] else [],
                           glpi=glpi.conf(db, current_app.config["ZAYAVKI"]) if me["all_orgs"] else None,
                           glpi_users=db.all("SELECT name FROM users WHERE glpi_token IS NOT NULL AND active "
                                             "AND deleted_at IS NULL ORDER BY name") if me["all_orgs"] else [])
