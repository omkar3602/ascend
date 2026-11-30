"""The structured resume every step passes around. Text fields may carry
**bold** markup (the same as your base resumes' bolded keywords); nothing
else - document.py writes everything as plain text."""
from pydantic import BaseModel, Field

SECTIONS = ("summary", "education", "skills", "experience", "projects")
DEFAULT_ORDER = ["education", "skills", "experience", "projects"]


class Link(BaseModel):
    text: str = Field(description="As shown on the resume, e.g. linkedin.com/in/jane or 555-123-4567")
    url: str | None = Field(default=None, description="mailto:/https:// target if it's a link, else null")


class Education(BaseModel):
    school: str
    location: str = ""
    degree: str = Field("", description="Degree line exactly as written, including any concentration")
    dates: str = ""
    details: str = Field("", description="Optional extra line (GPA, coursework); empty if none")


class SkillGroup(BaseModel):
    category: str
    items: str = Field(description="Comma-separated, as one line")


class Job(BaseModel):
    title: str
    dates: str = ""
    company: str
    location: str = ""
    bullets: list[str] = []


class Project(BaseModel):
    name: str
    tech: str = Field("", description="Tech stack shown after the name, comma-separated")
    dates: str = ""
    url: str | None = None
    bullets: list[str] = []


class Resume(BaseModel):
    name: str
    contact: list[Link] = []
    summary: str = Field("", description="Only if the resume has one; empty otherwise")
    education: list[Education] = []
    skills: list[SkillGroup] = []
    experience: list[Job] = []
    projects: list[Project] = []
    section_order: list[str] = Field(
        default_factory=lambda: list(DEFAULT_ORDER),
        description=f"Order the sections appear in; any of {list(SECTIONS)}",
    )


class TailorResult(BaseModel):
    company: str = Field("", description="Hiring company named in the job description, else empty")
    role: str = Field("", description="Job title from the job description, else empty")
    changes: list[str] = Field(default=[], description="3-8 short notes on what you changed and why, then one 'Added, not in your base: ...' note for every added bullet and metric")
    resume: Resume


class ShortenResult(BaseModel):
    changes: list[str] = Field(default=[], description="What you cut or tightened")
    resume: Resume


class ReachoutDraft(BaseModel):
    """One LinkedIn note or email for one person about one role (red 3)."""
    subject: str = Field("", description="Email subject line; empty for a LinkedIn note")
    body: str = Field(description="The message itself, ready to paste")
    word_count: int = Field(0, description="Words in body")
    facts_used: list[str] = Field(default=[], description="Each fact from the candidate's BASE RESUME the message mentions, "
                                                          "as a short phrase, e.g. 'AWS pipelines, SculptSoft'")
