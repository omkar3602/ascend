"""DreamList inside Ascend. Until red 1 and red 2 build it (Phase 5), /dreamlist is
a placeholder page so the suite nav has somewhere to go."""
from flask import Blueprint, render_template

bp = Blueprint("dreamlist", __name__, template_folder="templates", url_prefix="/dreamlist")


@bp.route("/")
def index():
    return render_template("dreamlist/placeholder.html", active_app="dreamlist")


def init_app(app, background):
    app.register_blueprint(bp)
