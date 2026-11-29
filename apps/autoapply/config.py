import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# AUTOAPPLY_INSTANCE_DIR is for tests (the root conftest.py points it at a temp folder).
INSTANCE_DIR = os.environ.get("AUTOAPPLY_INSTANCE_DIR") or os.path.join(BASE_DIR, "instance")
BROWSER_PROFILES_DIR = os.path.join(BASE_DIR, "browser_profiles")

os.makedirs(INSTANCE_DIR, exist_ok=True)
os.makedirs(BROWSER_PROFILES_DIR, exist_ok=True)


JOBRIGHT_FEED_URL = "https://jobright.ai/jobs/recommend"
JOBRIGHT_PROFILE_DIR = os.path.join(BROWSER_PROFILES_DIR, "jobright")

TSENTA_DASHBOARD_URL = "https://dashboard.tsenta.com/dashboard/recommendations"
TSENTA_PROFILE_DIR = os.path.join(BROWSER_PROFILES_DIR, "tsenta")

SIMPLIFY_LISTINGS_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"

# Shared target-role keyword list: a job's title must contain one of these
# phrases (case-insensitive) to count as relevant. Used by
# scrapers/common.title_is_relevant (scrape-time filtering, zapplyjobs only);
# the hourly run's own title rule is in automation/filters.py.
# Originally scoped to Dice's own search (removed 2026-10-26 - its real
# apply success rate never recovered from 0/154, even after building and
# fixing a logged-in redirect resolver: only ~1 in 6 postings had an
# external apply link at all, and the one we found didn't work with tsenta
# either), kept as the shared list since zapplyjobs still filters on it.
RELEVANT_TITLE_KEYWORDS = [
    "Software Engineer",
    "Machine Learning Engineer",
    "Data Scientist",
    "AI Engineer",
    "Data Engineer",
    # Added 2026-10-26, evidence-based: pulled every title currently
    # excluded across all active sources (1,731 distinct) and checked
    # real samples for each phrase below before adding it, to avoid
    # guessing. "Research Scientist" and bare "Data Analyst" were
    # considered and left out - real samples showed the former also
    # matches non-tech roles (economics, immunochemistry research), and
    # the latter is a meaningfully different role category, not just a
    # phrasing variant of the roles above.
    "Software Development Engineer",
    "Full Stack",
    "Backend",
    "Back End",
    "Developer",
    "Machine Learning Research Scientist",
    "AI Platform Engineer",
    "AI Product Engineer",
    "AI Prompt Engineer",
    "AI Research Engineer",
    "AI Security Engineer",
    "AI Solutions Engineer",
]

# zapplyjobs and speedyapply publish early-career listings as Markdown
# tables (not JSON like SimplifyJobs) on GitHub, refreshed frequently.
ZAPPLYJOBS_README_URL = "https://raw.githubusercontent.com/zapplyjobs/New-Grad-Jobs-2027/main/README.md"
SPEEDYAPPLY_USA_URL = "https://raw.githubusercontent.com/speedyapply/2027-AI-College-Jobs/main/NEW_GRAD_USA.md"


# --- auto-apply through Tsenta's MCP server (see automation/tsenta_mcp.py) ---
TSENTA_MCP_URL = os.environ.get("TSENTA_MCP_URL", "https://api.autojobs.me/api/v1/mcp")
# The one-time browser login (apps/autoapply/tools/tsenta_login.py) stores the OAuth tokens here.
# instance/ is git-ignored, so no token ever lands in the repo.
TSENTA_OAUTH_FILE = os.path.join(INSTANCE_DIR, "tsenta_oauth.json")

# Dry run unless "Apply for real" is on in the suite's settings (core/settings.py;
# it replaced the DRY_RUN environment variable in Phase 7, #52, and is off until
# you turn it on). While it's a dry run, nothing is applied through the MCP
# client: the scheduler only reports what it would do, and manual Apply keeps
# using the browser flow exactly as before. Read on every use, so the switch
# takes effect on the next run with no restart.
def dry_run():
    from core import settings
    return not settings.get("autoapply.live")
