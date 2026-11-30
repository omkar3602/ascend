"""Takes the README's screenshots and animations (#114), in dark mode, into docs/images/.

    .venv/bin/python tools/readme_images.py              # all of them
    .venv/bin/python tools/readme_images.py swipe today  # just these

Built on tools/preview.py, so it runs on a throwaway database and settings file, never the
live data: the repo is public. Everyone and every company in the pictures is made up, and
the model's key is a dummy that is never used. Needs Google Chrome, ffmpeg and Pillow.
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Before .env is read (it never overrides these): nothing real can reach a picture.
os.environ.update(RESUME_EMAILS="jane@example.com", AZURE_OPENAI_ENDPOINT="https://sample.invalid", AZURE_OPENAI_API_KEY="sample",
                  AZURE_OPENAI_DEPLOYMENT="sample-model", DEFAULT_PROJECTS="transit,recipe", VAPID_CONTACT_EMAIL="jane@example.com")
from tools import preview  # noqa: E402 - sets its own temporary database, settings and instance folders

OUT = os.path.join(preview.ROOT, "docs", "images")
PORT = 8797
BASE = f"http://127.0.0.1:{PORT}"
LAPTOP, PHONE = (1440, 900), (390, 800)
ABOUT = ("You'll join a small team that owns its services end to end, from design to on-call.\n\n"
         "What you'll do\n• Build and ship backend features in Python and Go\n• Improve the pipelines behind our analytics\n"
         "• Review code and write tests\n\nWhat we look for\n• A degree in Computer Science, or similar experience\n"
         "• Solid SQL and data structures\n• Curiosity about how systems behave under load")


def seed():
    from apps.autoapply.models import AutoApplyRun, Job
    from apps.dreamlist import board, discover as openings, imports
    from apps.leadpursuit.models import Contact, LeadActivity, SearchRun
    from apps.leadpursuit.services import discover
    from apps.leadpursuit.services.import_sheet import Row
    from core import companies
    from core.db import db

    now, today = datetime.utcnow(), datetime.now().date()
    # LeadPursuit: leads in every stage, and a day of Discover.
    run = None
    for n, (name, title, company, stage) in enumerate([
            ("Maya Torres", "Technical Recruiter", "Brightloop", "reach"), ("Owen Price", "Engineering Manager", "Fernway", "reach"),
            ("Priya Nair", "Head of Talent", "Harborline", "contacted"), ("Sam Whitfield", "CTO", "Quillstack", "contacted"),
            ("Lena Fischer", "University Recruiter", "Tidewater AI", "follow"), ("Marcus Reed", "Founding Engineer", "Polar Grid", "replied"),
            ("Aisha Grant", "Recruiter", "Marlow Health", "interviewing"), ("Theo Park", "Staff Engineer", "Copperfield", "closed")]):
        row = companies.get_or_create(company)
        row.on_leads_board = True
        db.session.flush()
        run = SearchRun(company_id=row.id, kind="import", query_text="leads.xlsx", status="completed")
        db.session.add(run)
        db.session.flush()
        lead = Contact(company_id=row.id, first_surfaced_run_id=run.id, dedupe_key=f"name:{n}", full_name=name, title=title, stage=stage,
                       email=f"{name.split()[0].lower()}@example.com" if n % 2 == 0 else None,
                       linkedin_url="https://www.linkedin.com/in/example" if n % 2 else None, stage_changed_at=now - timedelta(days=n),
                       follow_up_on=today + timedelta(days=4) if stage == "contacted" else today if stage == "follow" else None)
        if stage not in ("reach",):
            lead.activities.append(LeadActivity(kind="outreach", channel="email", happened_at=now - timedelta(days=n + 2), text="Hi, I saw the opening."))
        if stage in ("replied", "interviewing"):
            lead.activities.append(LeadActivity(kind="reply", channel="email", happened_at=now - timedelta(days=n), text="Thanks, let's talk."))
        db.session.add(lead)
    discover.add_rows([
        Row(line=n, company=c, url="https://jobs.example/1" if role else "", name=name, email=email, title=role, linkedin=li, person_title=pt)
        for n, (c, role, name, pt, email, li) in enumerate([
            ("Northbeam", "Data Engineer", "Iris Cole", "Founder", "iris@example.com", "https://www.linkedin.com/in/example"),
            ("Corvid Systems", "Backend Engineer", "Dan Mercer", "VP Engineering", "", "https://www.linkedin.com/in/example"),
            ("Saltmarsh", "Software Engineer I", "Ruth Adeyemi", "Recruiter", "ruth@example.com", ""),
            ("Lanternfish", "Platform Engineer", "", "", "", ""),
            ("Oakridge Robotics", "Software Engineer, New Grad", "Ben Alvarez", "Hiring Manager", "", "https://www.linkedin.com/in/example")])],
        today, "sample leads")
    # DreamList: targets, a board in every stage, and Discover.
    for name in ("Brightloop", "Harborline", "Tidewater AI", "Polar Grid", "Copperfield"):
        imports.add_target(name, "https://careers.example", "")
    for n, (company, title, stage) in enumerate([
            ("Brightloop", "Software Engineer, Payments", "saved"), ("Tidewater AI", "ML Platform Engineer", "saved"),
            ("Harborline", "Backend Engineer", "applied"), ("Copperfield", "Data Engineer", "applied"),
            ("Polar Grid", "Software Engineer II", "interviewing"), ("Quillstack", "Full Stack Engineer", "interviewing"),
            ("Marlow Health", "Platform Engineer", "offer"), ("Fernway", "Data Analyst", "closed")]):
        card, _ = board.add_opening(company, title, f"https://jobs.example/dl/{n}", "New York, NY" if n % 2 else "Austin, TX", ABOUT)
        db.session.flush()
        board.move(card, stage)
        if company == "Copperfield":
            card.status_changed_at = card.applied_at = now - timedelta(days=20)
    for n, (company, role, where) in enumerate([
            ("Tidewater AI", "Software Engineer, New Grad", "San Francisco, CA"), ("Brightloop", "Data Engineer I", "New York, NY"),
            ("Harborline", "Backend Engineer, Platform", "Seattle, WA"), ("Polar Grid", "Software Engineer, Infrastructure", "Austin, TX"),
            ("Copperfield", "Machine Learning Engineer", "Remote, US")]):
        openings.add(company, role, where, f"https://jobs.example/dv/{n}", datetime(today.year, today.month, today.day), today)
    # AutoApply: a deck to swipe, today's applications, and a run.
    boards = ["https://boards.greenhouse.io/x/jobs/", "https://jobs.lever.co/x/", "https://jobs.ashbyhq.com/x/", "https://x.wd1.myworkdayjobs.com/x/"]
    for i, (title, company, where, tags) in enumerate([
            ("Software Engineer I", "Northbeam", "New York, NY", "Software, Bachelor's"), ("Data Engineer", "Saltmarsh", "Austin, TX", "Data, Bachelor's"),
            ("Backend Engineer, New Grad", "Lanternfish", "Seattle, WA", "Software, Master's"), ("Platform Engineer", "Corvid Systems", "Remote, US", "Infrastructure"),
            ("Machine Learning Engineer", "Oakridge Robotics", "Boston, MA", "AI, Master's"), ("Full Stack Engineer", "Quillstack", "Denver, CO", "Software")]):
        db.session.add(Job(source="simplify", external_id=f"readme-{i}", title=title, company=company, job_url=f"{boards[i % 4]}{i}",
                           location=where, posted_label=f"{i + 2} hours ago", posted_at=now - timedelta(hours=i + 1), tags=tags, description=ABOUT, status="new"))
    for i in range(7):
        db.session.add(Job(source="tsenta", external_id=f"readme-done-{i}", title="Software Engineer", company=f"Sample {i}", job_url=f"{boards[i % 4]}done{i}",
                           location="New York, NY", status="applied", applied_via="auto", status_changed_at=now - timedelta(minutes=5 * i)))
    evening = datetime.now().astimezone().replace(hour=23, minute=0, second=4, microsecond=0) - timedelta(days=1)
    while evening.weekday() > 4:   # the last weekday's last runs (#109)
        evening -= timedelta(days=1)
    for i in range(5):
        start = (evening - timedelta(hours=i)).astimezone(timezone.utc).replace(tzinfo=None)
        db.session.add(AutoApplyRun(started_at=start, finished_at=start + timedelta(seconds=90), dry_run=True, status="done", found=64 - 5 * i, passed=6 - i,
                                    would_apply=6 - i, skipped_json=json.dumps({"title": 21 + i, "location": 12 - i, "age": 18, "experience": 5 + i, "target-company": 2}),
                                    median_age_min=74 + 9 * i))
    db.session.commit()
    return seed_tailorkit()


def seed_tailorkit():
    """A made-up base resume, three finished runs and one reachout draft. No model is called."""
    import hashlib
    from apps.tailorkit import config
    from apps.tailorkit.services import jobs, reachout

    pdf = os.path.join(config.BASE_RESUME_DIR, "Jane_Doe.pdf")
    with open(pdf, "wb") as fh:
        fh.write(b"%PDF-1.4 sample")
    with open(os.path.join(config.BASE_RESUME_DIR, "base.json"), "w") as fh:
        json.dump({"source_sha": hashlib.sha256(b"%PDF-1.4 sample").hexdigest(), "resume": {"name": "Jane Doe", "projects": [
            {"name": n, "bullets": []} for n in ("Transit delay predictor", "Recipe search engine", "Home energy dashboard")]}}, fh)
    for n, (company, role) in enumerate([("Harborline", "Backend Engineer"), ("Polar Grid", "Software Engineer II"), ("Quillstack", "Full Stack Engineer")]):
        job_id = f"2026-sample-{n}"
        os.makedirs(os.path.join(config.OUTPUTS_DIR, job_id), exist_ok=True)
        with open(jobs.path(job_id, "job.json"), "w") as fh:
            json.dump({"id": job_id, "status": "done", "company": company, "role": role, "base_label": "Software Engineer", "job_description": ABOUT,
                       "created_at": (datetime.now() - timedelta(days=n, hours=1)).isoformat(timespec="seconds"), "changes": [], "notes": []}, fh)
    body = ("Hi Priya, I'm interested in the Backend Engineer opening at Harborline. It calls for Python services at scale, and I built "
            "a Python transit delay predictor serving 2,000 riders a day. Would you be open to a quick chat about the role? Thanks, Jane")
    return reachout.save({"body": body, "subject": "", "characters": len(body), "prompt_version": "a1b2c3d", "prompt_file": "reachout_linkedin.md",
                          "message": "quick_chat", "template_file": "linkedin_quick_chat.md", "template_version": "d4e5f6a", "lead": None, "channel": "linkedin",
                          "facts_used": ["Transit delay predictor", "Python", "2,000 riders a day"], "job_description": ABOUT,
                          "recipient": {"name": "Priya Nair", "title": "Head of Talent", "company": "Harborline"}}, run_id="2026-sample-0")


# --- pictures -----------------------------------------------------------------


def framed(png, radius, width):
    """Rounded corners with a thin border on a transparent background, so it sits well on GitHub in either theme."""
    from PIL import Image, ImageDraw
    im = Image.open(png).convert("RGB")
    im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    mask = Image.new("L", (im.width * 4, im.height * 4), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * 4, fill=255)
    ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius, outline="#2C323C", width=3)
    out = im.convert("RGBA")
    out.putalpha(mask.resize(im.size, Image.LANCZOS))
    out.quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(png, optimize=True)


def page_for(browser, size, phone):
    context = browser.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=2, color_scheme="dark",
                                  is_mobile=phone, has_touch=phone, locale="en-US", timezone_id="America/New_York")
    context.add_init_script("localStorage.setItem('ascend-theme', 'dark')")
    return context.new_page()


def shot(browser, name, path, phone=False, setup=None):
    page = page_for(browser, PHONE if phone else LAPTOP, phone)
    page.goto(BASE + path, wait_until="networkidle")
    if setup:
        setup(page)
    page.wait_for_timeout(300)
    target = os.path.join(OUT, name + ".png")
    page.screenshot(path=target)
    page.context.close()
    framed(target, 44 if phone else 24, 780 if phone else 1600)
    print(f"{name}.png  {os.path.getsize(target) // 1024} KB")


POINTER = """() => { const d = document.createElement('div'); d.id = 'pointer';
  d.style.cssText = 'position:fixed;left:0;top:0;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%;pointer-events:none;z-index:99999;' +
    'background:rgba(255,255,255,.28);border:2px solid rgba(255,255,255,.7);opacity:0;transition:opacity .15s';
  document.documentElement.appendChild(d);
  addEventListener('pointermove', e => { d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'; }, true);
  addEventListener('pointerdown', e => { d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'; d.style.opacity = 1; }, true);
  addEventListener('pointerup', () => { d.style.opacity = 0; }, true); }"""


def glide(page, start, end, seconds):
    page.mouse.move(*start)
    page.mouse.down()
    steps = max(2, int(seconds * 60))
    began = time.monotonic()
    for i in range(1, steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)   # ease in and out
        page.mouse.move(start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)
        wait = began + seconds * i / steps - time.monotonic()
        if wait > 0:
            page.wait_for_timeout(wait * 1000)
    page.mouse.up()


def record(browser, name, path, size, act, width):
    """Film `act` through Chrome's screencast and save it as a GIF."""
    page = page_for(browser, size, False)
    page.goto(BASE + path, wait_until="networkidle")
    page.evaluate(POINTER)
    cdp, frames = page.context.new_cdp_session(page), []

    def frame(event):
        frames.append((event["metadata"]["timestamp"], event["data"]))
        cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
    cdp.on("Page.screencastFrame", frame)
    cdp.send("Page.startScreencast", {"format": "png", "maxWidth": size[0] * 2, "maxHeight": size[1] * 2, "everyNthFrame": 1})
    page.wait_for_timeout(700)
    act(page)
    page.wait_for_timeout(300)
    end = time.time()
    cdp.send("Page.stopScreencast")
    page.context.close()
    with tempfile.TemporaryDirectory() as tmp:
        listing = []
        for i, (stamp, data) in enumerate(frames):
            file = os.path.join(tmp, f"{i:05}.png")
            with open(file, "wb") as fh:
                fh.write(base64.b64decode(data))
            until = frames[i + 1][0] if i + 1 < len(frames) else max(end, stamp + 0.5)
            listing.append(f"file '{file}'\nduration {max(0.001, until - stamp):.4f}\n")
        listing.append(f"file '{file}'\n")
        with open(os.path.join(tmp, "list.txt"), "w") as fh:
            fh.writelines(listing)
        target = os.path.join(OUT, name + ".gif")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", os.path.join(tmp, "list.txt"), "-vf",
                        f"fps=25,scale={width}:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=full[p];"
                        "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", "-loop", "0", target], check=True)
    print(f"{name}.gif  {os.path.getsize(target) // 1024} KB, {len(frames)} frames")


def swipe(page):
    for end in ((20, 380), (370, 380)):   # left to pass, right to apply
        glide(page, (195, 400), end, 0.8)
        page.wait_for_timeout(1000)


def drag_to_applied(page):
    handle = page.locator(".col-saved [data-drag-handle]").first.bounding_box()
    column = page.locator("section.col-applied").bounding_box()
    glide(page, (handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2),
          (column["x"] + column["width"] - 20, column["y"] + 110), 1.3)
    page.wait_for_timeout(1600)


def main():
    from playwright.sync_api import sync_playwright
    from app import create_app
    from core import push
    from core.db import db

    push.send_to_all = lambda *a, **k: (0, 0, 0)
    app = create_app({"SQLALCHEMY_DATABASE_URI": os.environ["DATABASE_URL"]}, background=False)
    with app.app_context():
        db.create_all()
        draft = seed()
    threading.Thread(target=lambda: app.run(host="127.0.0.1", port=PORT, threaded=True, use_reloader=False, load_dotenv=False), daemon=True).start()
    import logging
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    time.sleep(1.5)
    os.makedirs(OUT, exist_ok=True)

    def fill_job(page):
        page.locator("textarea[name=job_description]").fill("Backend Engineer, Harborline\n\n" + ABOUT)
    pictures = {
        "today": lambda b: shot(b, "today", "/"),
        "today-phone": lambda b: shot(b, "today-phone", "/", phone=True),
        "leads": lambda b: shot(b, "leads", "/leadpursuit"),
        "leads-discover-phone": lambda b: shot(b, "leads-discover-phone", "/leadpursuit/discover", phone=True),
        "dreamlist-discover": lambda b: shot(b, "dreamlist-discover", "/dreamlist/discover"),
        "dreamlist-discover-phone": lambda b: shot(b, "dreamlist-discover-phone", "/dreamlist/discover", phone=True),
        "tailorkit": lambda b: shot(b, "tailorkit", "/tailorkit/resume/", setup=fill_job),
        "reachout-phone": lambda b: shot(b, "reachout-phone", f"/tailorkit/reachout/drafts/{draft}", phone=True,
                                         setup=lambda p: p.locator(".ro-side").scroll_into_view_if_needed()),
        "autoapply": lambda b: shot(b, "autoapply", "/autoapply/history/auto/runs"),
        # Last: these change the sample data.
        "swipe": lambda b: record(b, "swipe", "/autoapply/swipe", PHONE, swipe, 390),
        "dreamlist-board": lambda b: record(b, "dreamlist-board", "/dreamlist/", (1440, 810), drag_to_applied, 1000),
    }
    wanted = sys.argv[1:] or list(pictures)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for name in wanted:
            pictures[name](browser)
        browser.close()


if __name__ == "__main__":
    main()
