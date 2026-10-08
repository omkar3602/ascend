"""Pydantic response models for every structured LLM call, plus the schema
helper used by services/llm.py's complete_json().

Kept in one module so the shape of what the model is allowed to return is
reviewable in one place - the resume-tailoring schema in particular is
deliberately narrow so the model has no field through which to invent a
job, a degree, or a date.
"""
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    # additionalProperties: false on every object - Pydantic v2 already
    # emits this for every nested object when extra="forbid" is set, so no
    # vendor-specific schema transform is needed to make it API-safe.
    model_config = ConfigDict(extra="forbid")


# --- email drafting ---------------------------------------------------------

class DraftEmail(_Strict):
    subject: str
    body_text: str = Field(
        description="Plain-text email body. Greeting through sign-off. No markdown."
    )


class PersuasionLine(_Strict):
    text: str = Field(
        description="One or two plain-text sentences naming a specific project/skill/experience and tying it to the role. No greeting, no sign-off, no line breaks."
    )


# --- resume tailoring -------------------------------------------------------

class ExperienceRewrite(_Strict):
    experience_index: int = Field(
        description="0-based index into the candidate's experience list"
    )
    bullets: List[str] = Field(
        description="Rewritten bullets for that role, same count as the original, same facts"
    )


class ProjectRewrite(_Strict):
    project_index: int
    bullets: List[str]


class TailoredResumeContent(_Strict):
    summary: str = Field(description="Rewritten professional summary, 2-3 sentences")
    experience_rewrites: List[ExperienceRewrite]
    project_rewrites: List[ProjectRewrite]
    emphasized_skills: List[str] = Field(
        description="Subset of the candidate's existing skills to list first, most relevant first"
    )


# --- resume shortening (fit-to-one-page by rephrasing, not shrinking type) --

class ShortenedExperienceRewrite(_Strict):
    experience_index: int
    bullets: List[str] = Field(
        description="Tighter bullets for that role - fewer and/or shorter than the original is expected, never more"
    )


class ShortenedProjectRewrite(_Strict):
    project_index: int
    bullets: List[str]


class ShortenedResumeContent(_Strict):
    summary: str = Field(description="Rewritten professional summary, 1-2 sentences - shorter than the original")
    experience_rewrites: List[ShortenedExperienceRewrite]
    project_rewrites: List[ShortenedProjectRewrite]
    drop_project_indices: List[int] = Field(
        default_factory=list,
        description="0-based indexes of the least relevant projects to remove entirely if space is still tight",
    )


def to_structured_output_schema(model_cls):
    """The JSON schema services/llm.py embeds in the system prompt and
    validates responses against."""
    return model_cls.model_json_schema()


# --- resume import (free text -> structured profile) -----------------------

class ExperienceEntry(_Strict):
    title: str
    company: str
    location: Optional[str] = None
    start: Optional[str] = Field(default=None, description="e.g. 'Jun 2024'")
    end: Optional[str] = Field(default=None, description="e.g. 'Aug 2024' or 'Present'")
    bullets: List[str]


class EducationEntry(_Strict):
    school: str
    location: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    details: Optional[str] = Field(default=None, description="GPA, honors, relevant coursework")


class ProjectEntry(_Strict):
    name: str
    description: Optional[str] = None
    url: Optional[str] = None
    bullets: List[str]


class ResumeImport(_Strict):
    full_name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None
    linkedin_url: Optional[str] = None
    website_url: Optional[str] = None
    headline: Optional[str] = Field(default=None, description="One line, e.g. 'Software Engineer · New grad, MS CS'")
    summary: Optional[str] = None
    skills: List[str]
    experience: List[ExperienceEntry]
    education: List[EducationEntry]
    projects: List[ProjectEntry]


# --- opening fetch (one posting URL -> what the tailor needs) --------------

class OpeningDetails(_Strict):
    found: bool = Field(description="False if the URL isn't a readable job posting (expired, login wall, wrong page)")
    title: Optional[str] = Field(default=None, description="Job title exactly as posted")
    company_name: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = Field(
        default=None,
        description="Faithful summary of the role: responsibilities, required and preferred qualifications, team, level. Up to ~250 words, in your own words but keeping specific technologies and requirements verbatim.",
    )
