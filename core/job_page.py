"""A posting's description from its page, and whether a text is one at all
(Phase 7, #107). Used when the job site has no feed (core/job_feeds.py).

Works on what a browser already has: the page's HTML, and the text it shows
(innerText of its main area). It never opens a page itself.
"""
import collections
import logging
import re

from core.job_feeds import tidy

log = logging.getLogger(__name__)

# A line that begins what comes after the posting: the application form, other jobs, the cookie notice.
_AFTER = re.compile(
    r"(?im)^[ \t]*(?:apply (?:for|to) this (?:job|position|role)|submit (?:your|an) application|apply now for this job|similar (?:jobs|openings|positions|roles)"
    r"|related (?:jobs|openings|positions)|more jobs like this|recommended jobs|other jobs at .{1,60}|jobs you may (?:be interested in|like)|people also viewed"
    r"|create (?:a job )?alert|autofill (?:with|from) resume|accept all(?: cookies)?|cookie preferences?|cookie settings|share this job|(?:legal )?first name)[ \t:*✱]*$|^[ \t]*sorry the share function is not working")
MIN_CHARS = 300
_KEEP_AT_LEAST = 800     # never cut the end off before this much: "Apply for this job" is often a button above the posting
_COVERS = 0.85           # trafilatura must have this much of the trimmed main area, or it dropped a section


def trim(text, title=""):
    """The page's main text from the job's title to where the posting ends."""
    text = re.sub(r"(?im)^skip to (?:main )?content$", "", tidy(text)).strip()
    title = " ".join((title or "").split(" | ")[0].split()).lower()
    if title:
        at = text.lower().find(title)
        if 0 <= at < len(text) / 2:
            text = text[at:]
    after = _AFTER.search(text, _KEEP_AT_LEAST)
    return text[:after.start()].strip() if after else text


def _runs(text, n=4):
    words = re.findall(r"\w+", (text or "").lower())
    return collections.Counter(tuple(words[i:i + n]) for i in range(len(words) - n + 1))


def _covers(text, other):
    a, b = _runs(text), _runs(other)
    return sum((a & b).values()) / max(1, sum(b.values()))


def _trafilatura(html):
    try:
        import trafilatura
    except ImportError:      # pulled but not yet pip-installed: the main area alone still works
        log.warning("[job text] trafilatura isn't installed: pip install -r requirements.txt")
        return ""
    try:
        return tidy(trafilatura.extract(html, favor_recall=True, include_comments=False) or "")
    except Exception:  # noqa: BLE001 - any page must never break a sync
        log.exception("[job text] trafilatura failed")
        return ""


def text_of(html="", main_text="", title=""):
    """The description: trafilatura's reading, which leaves out menus and other
    jobs, unless it dropped part of the main area; then the main area, trimmed."""
    main = trim(main_text, title)
    clean = trim(_trafilatura(html), title) if html else ""
    if not main or problem(main):
        return clean or main
    return clean if clean and _covers(clean, main) >= _COVERS else main


# --- is it a description? -------------------------------------------------------

_BOT = re.compile(r"performing security verification|verify (?:that )?you are (?:a )?human|checking your browser|unusual traffic|access denied|enable (?:java)?script and cookies|captcha", re.I)
_GONE = re.compile(r"(?:job|position|posting|role|requisition|opportunity|page|vacancy)[^.\n]{0,40}(?:has expired|is expired|no longer (?:available|accepting|open|active|exists?)|has been (?:filled|closed|removed)|(?:was|is|could) ?n.t (?:be )?found|not (?:be )?found|either does not exist|does ?n.t exist|(?:is|are) (?:now|already) closed)"
                   r"|no longer accepting applications|page not found|sorry, this job", re.I)
_FORM = [re.compile(p, re.I | re.M) for p in (
    r"^first name", r"^last name", r"^(?:full )?name ?[*✱]?$", r"^e-?mail(?: address)?\b", r"^phone\b", r"^(?:resume|cv)(?: ?/ ?(?:cv|resume))?\b.{0,12}$", r"attach resume|upload (?:your )?(?:resume|file)|drop (?:your )?files? here|or drag and drop",
    r"autofill (?:with|from)", r"linkedin (?:profile|url)", r"indicates a required field|required field", r"^submit (?:application|your application)", r"accepted file types|max(?:imum)? file size",
    r"^select\.\.\.$", r"^cover letter", r"gender identity|^gender$|^race\b|veteran status ?$|voluntary self[- ]identification")]
_JOB = [re.compile(p, re.I) for p in (
    r"responsibilit", r"qualification", r"requirements?\b", r"\byou(?:['’]ll| will)\b", r"\bwe(?:['’]re| are) (?:looking|seeking|hiring)|is (?:looking|seeking) ", r"\babout (?:the|this) (?:role|job|position|team|opportunity)|\bthe (?:role|opportunity)\b",
    r"what you(?:['’]ll| will)? (?:do|bring|need|have)|who you are", r"\b(?:years?|yrs?)\b[^.\n]{0,25}experience|experience (?:with|in|using|working)", r"\b(?:bachelor|master|degree|ph\.?d)", r"\bskills?\b|proficien", r"\b(?:you have|your (?:role|impact|work))\b",
    r"\b(?:design|develop|build|implement|maintain|support|collaborate|analy[sz]e|lead)\b", r"\bbenefits\b|\bsalary\b|compensation|pay range", r"equal opportunity|all qualified applicants|reasonable accommodation", r"\bjob (?:description|summary)|position (?:summary|overview)|\boverview\b")]


def problem(text):
    """Why this text isn't a job's description, or None if it is one."""
    text = tidy(text)
    if len(text) < MIN_CHARS:
        return "too short"
    job = sum(1 for p in _JOB if p.search(text))
    if len(text) < 2500 and _BOT.search(text):
        return "a bot check"
    if _GONE.search(text[:600]):      # however much follows: a closed posting often shows the other jobs
        return "the posting is closed"
    form = sum(1 for p in _FORM if p.search(text))
    if form >= 4:
        return "an application form"
    if job < 4:
        return "no job on the page"
    return None
