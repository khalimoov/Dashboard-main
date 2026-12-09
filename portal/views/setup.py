"""Первый запуск: пока в портале нет ни одного учреждения, работать в нём нельзя — администратор сначала заводит
учреждения (одно или сразу несколько), потом портал открывается. Остальным — «портал ещё настраивается».
Проверка — portal/__init__.py (first_run), учреждения заводит orgs.create (сразу во всех приложениях)."""
from flask import Blueprint, flash, redirect, render_template, request

from .. import audit, orgs
from ..auth import admin_required
from ..db import get_db

bp = Blueprint("setup", __name__)
_ready = {"yes": False}  # учреждение появилось — больше не проверяем (последнее удалить нельзя, orgs.delete)


def ready(db):
    if not _ready["yes"] and db.value("SELECT 1 FROM orgs LIMIT 1"):
        _ready["yes"] = True
    return _ready["yes"]


@bp.route("/setup", methods=["GET", "POST"])
@admin_required
def page():
    db = get_db()
    if ready(db):
        return redirect("/")
    names = []
    if request.method == "POST":
        seen = set()
        for n in request.form.getlist("name"):
            n = " ".join(n.split())
            if n and orgs.norm(n) not in seen:
                seen.add(orgs.norm(n))
                names.append(n)
        if not names:
            flash("Впишите название хотя бы одного учреждения", "error")
        else:
            errors = []
            for n in names:
                try:
                    orgs.create(db, n)
                    audit.log(db, "orgs", "Заведено учреждение (первый запуск)", n)
                except orgs.OrgError as e:
                    errors.append(str(e))
            if errors:
                flash("; ".join(errors), "error")
            if ready(db):
                flash("Учреждения заведены — портал готов к работе", "ok")
                return redirect("/")
    return render_template("setup.html", names=names or [""])
