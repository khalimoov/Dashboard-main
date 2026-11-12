"""Справочник ресурсов, шаблоны и импорт ресурсов из старых заявок."""
from flask import Blueprint, g, jsonify, render_template, request

from ..auth import access, default_category, org_id
from ..db import get_db
from ..security import json_body
from ..services import catalog, docx_import

bp = Blueprint("catalog", __name__)


@bp.route("/resources")
@access("resources")
def page():
    c = default_category("pc")  # ресурсы — для заявок ПК: в шапке меню категории ПК
    if c:
        g.cat_id = c["id"]
    return render_template("resources.html")


@bp.route("/api/catalog")
@access("cats", "resources")  # ресурсы и шаблоны нужны и в форме заявки
def api_catalog():
    db = get_db()
    return jsonify(resources=catalog.resources(db, org_id()), templates=catalog.templates(db, org_id()))


@bp.errorhandler(catalog.CatalogError)
def bad_input(e):
    return jsonify(error=str(e)), 400


@bp.route("/api/resources", methods=["POST"])
@bp.route("/api/resources/<int:res_id>", methods=["PUT", "DELETE"])
@access("resources")
def api_resource(res_id=None):
    db = get_db()
    if request.method == "DELETE":
        catalog.delete_resource(db, org_id(), res_id)
        return jsonify(ok=True)
    return jsonify(id=catalog.save_resource(db, org_id(), json_body(), res_id))


@bp.route("/api/templates", methods=["POST"])
@bp.route("/api/templates/<int:tid>", methods=["PUT", "DELETE"])
@access("resources")
def api_template(tid=None):
    db = get_db()
    if request.method == "DELETE":
        catalog.delete_template(db, org_id(), tid)
        return jsonify(ok=True)
    return jsonify(id=catalog.save_template(db, org_id(), json_body(), tid))


@bp.route("/api/import/parse", methods=["POST"])
@access("resources")
def api_import_parse():
    return jsonify([docx_import.parse_upload(f.filename, f.read()) for f in request.files.getlist("files")])


@bp.route("/api/import/apply", methods=["POST"])
@access("resources")
def api_import_apply():
    added, tpls = catalog.import_trees(get_db(), org_id(), (json_body()).get("files") or [])
    return jsonify(added=added, templates=tpls)
