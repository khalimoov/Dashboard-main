"""Настройки «Заявок», которые не переехали в портал: префикс учреждения в имени файла Word и ключи API для других
программ. Пользователи, их права, учреждения и AD — в портале (/admin/...)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..auth import admin_required, current_user, org_id
from ..db import get_db
from ..services import api_tokens, orgs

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
        return redirect(url_for(".page"))
    org_rows = orgs.all_orgs(db) if me["all_orgs"] else [orgs.get(db, org_id())]
    return render_template("settings.html", orgs_list=org_rows,
                           tokens=api_tokens.all_tokens(db) if me["all_orgs"] else [])
