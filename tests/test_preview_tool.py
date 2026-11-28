"""#91: tools/preview.py is a throwaway copy of the suite with sample data, never the live one."""
import os
import subprocess
import sys

from app import ROOT


def test_the_preview_never_touches_live_data_and_seeds_every_app(tmp_path):
    code = (
        "import sys; sys.argv = ['preview']; sys.path.insert(0, %r)\n"
        "import tools.preview as p, os\n"
        "assert os.environ['DATABASE_URL'].startswith('sqlite:///') and p.TMP in os.environ['DATABASE_URL']\n"
        "assert p.TMP in os.environ['ASCEND_SETTINGS_FILE'] and os.environ['LEADS_INBOX_TOKEN'] == ''\n"
        "from app import create_app; from core.db import db; from core import settings\n"
        "app = create_app({'SQLALCHEMY_DATABASE_URI': os.environ['DATABASE_URL']}, background=False)\n"
        "with app.app_context():\n"
        "    db.create_all(); p.seed()\n"
        "    from apps.autoapply.models import Job; from apps.leadpursuit.models import Candidate, Contact\n"
        "    from core.models import Application\n"
        "    assert Contact.query.count() == 2 and Candidate.query.count() == 3 and Application.query.filter_by(channel='manual').count() == 10\n"
        "    assert Job.query.filter_by(status='new').count() == 3 and settings.get('autoapply.live') is False\n"
        "print('ok')\n" % ROOT)
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "ASCEND_SETTINGS_FILE", "TEST_DATABASE_URL")}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0 and done.stdout.strip().endswith("ok"), done.stderr[-2000:]
