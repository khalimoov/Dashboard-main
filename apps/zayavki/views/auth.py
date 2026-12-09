"""Вход, выход и пароль — в портале (единый вход); здесь только переходы туда для старых ссылок и закладок,
и выбор учреждения (главный администратор «Заявок»)."""
from flask import Blueprint, abort, flash, g, redirect, request, session

from portal import sso

from ..auth import allowed_org, current_user, login_required
from ..db import get_db
from ..security import safe_path
from ..services import orgs

bp = Blueprint("auth", __name__)


@bp.route("/login")
def login():
    nxt = safe_path(request.args.get("next"))
    return redirect(sso.login_url(request.script_root + nxt))


@bp.route("/logout")
def logout():
    return redirect("/logout")


@bp.route("/password")
def password():
    return redirect("/password")


@bp.route("/org/select", methods=["POST"])
@login_required
def org_select():
    """Главный администратор переключается на другое учреждение. Со страницы записи — в список раздела:
    запись принадлежит прежнему учреждению."""
    org = orgs.get(get_db(), request.form.get("org", type=int))
    if not org or not allowed_org(org["id"]):
        abort(403)
    if org:
        session["org"] = org["id"]
        g.portal_org = org["id"]  # и для всех разделов портала
        flash(f"Учреждение: {org['name']}", "ok")
    back = safe_path(request.form.get("back"))
    if any(p.isdigit() for p in back.split("/")):
        back = "/cameras" if back.startswith("/cameras") else "/persons" if back.startswith("/persons") else "/"
    return redirect(request.script_root + back)
