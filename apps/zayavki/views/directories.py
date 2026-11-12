"""Справочники учреждения: подразделения с руководителями, согласующие и их наборы по подразделениям,
подписант заявок на удаление, категории заявок."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..auth import access, org_id
from ..db import get_db
from ..services import approvers, categories as cats, orgs
from ..text import norm

bp = Blueprint("directories", __name__)


def _save_subdivision(db, org, f, oid):
    name = f.get("name", "").strip()
    vals = dict(n=name, k=norm(name), p=f.get("head_position", "").strip(), h=f.get("head_name", "").strip(), o=org,
                s=f.get("approver_set_id", type=int))
    if vals["s"] and not db.value("SELECT 1 FROM approver_sets WHERE id = :s AND org_id = :o", s=vals["s"], o=org):
        vals["s"] = None
    if not name:
        return
    other = db.value("SELECT id FROM subdivisions WHERE org_id = :o AND name_key = :k", o=org, k=vals["k"])
    if other and other != oid:
        flash(f"Подразделение «{name}» уже есть", "error")
        return
    if oid:
        db.run("UPDATE subdivisions SET name = :n, name_key = :k, head_position = :p, head_name = :h, approver_set_id = :s "
               "WHERE id = :id AND org_id = :o", id=oid, **vals)
    else:
        db.run("INSERT INTO subdivisions(org_id, name, name_key, head_position, head_name, approver_set_id) "
               "VALUES(:o, :n, :k, :p, :h, :s)", **vals)


@bp.route("/directories", methods=["GET", "POST"])
@access("directories")
def page():
    db, org = get_db(), org_id()
    if request.method == "POST":
        f = request.form
        what, act, oid = f.get("what"), f.get("act"), f.get("id", type=int)
        if what == "sub":
            if act == "delete":
                db.run("DELETE FROM subdivisions WHERE id = :id AND org_id = :o", id=oid, o=org)
            else:
                _save_subdivision(db, org, f, oid)
        elif what == "appr":
            vals = dict(p=f.get("position", "").strip(), n=f.get("name", "").strip(), s=f.get("sort", type=int) or 0,
                        o=org)
            if act == "delete":
                db.run("DELETE FROM approvers WHERE id = :id AND org_id = :o", id=oid, o=org)
            elif vals["p"] or vals["n"]:
                if oid:
                    db.run("UPDATE approvers SET position = :p, name = :n, sort = :s WHERE id = :id AND org_id = :o",
                           id=oid, **vals)
                else:
                    db.run("INSERT INTO approvers(org_id, position, name, is_default, sort) VALUES(:o, :p, :n, false, :s)",
                           **vals)
        elif what == "aset":
            if act == "delete":
                approvers.delete_set(db, org, oid)
            elif not approvers.save_set(db, org, f, oid):
                flash("Укажите название набора", "error")
                return redirect(url_for(".page", tab="appr"))
        elif what == "cat":
            try:
                if act == "delete":
                    cats.delete(db, org, oid)
                elif act == "toggle":
                    db.run("UPDATE categories SET active = NOT active WHERE id = :id AND org_id = :o", id=oid, o=org)
                elif oid:
                    if db.value("SELECT 1 FROM categories WHERE id = :id AND org_id = :o", id=oid, o=org):
                        cats.save(db, org, f, oid)
                elif f.get("name", "").strip():
                    cats.save(db, org, f)
            except cats.CategoryError as e:
                flash(str(e), "error")
                return redirect(url_for(".page", tab="cat"))
        elif what == "revoke_signer":
            orgs.put_setting(db, org, "revoke_head_position", f.get("position", "").strip())
            orgs.put_setting(db, org, "revoke_head_name", f.get("name", "").strip())
        flash("Сохранено", "ok")
        return redirect(url_for(".page", tab=f.get("tab", "")))
    if request.args.get("tab") == "person":
        return redirect(url_for("persons.index"))
    subs = db.all("SELECT s.*, (SELECT count(*) FROM persons p WHERE p.subdivision_id = s.id) AS npersons "
                  "FROM subdivisions s WHERE s.org_id = :o ORDER BY s.name", o=org)
    return render_template("directories.html", subs=subs,
                           appr=approvers.all_approvers(db, org), sets=approvers.sets(db, org),
                           revoke_signer=(orgs.setting(db, org, "revoke_head_position"),
                                          orgs.setting(db, org, "revoke_head_name")),
                           cat_list=cats.all_cats(db, org),
                           tab=request.args.get("tab", "sub"))
