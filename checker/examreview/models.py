"""Pydantic request models for the web API."""

from typing import Optional

from pydantic import BaseModel, Field


class ExamCreate(BaseModel):
    name: str = Field(default="", max_length=200)
    root_dir: str = Field(min_length=1)
    interval: int = Field(default=5, ge=1, le=300)
    width: int = Field(default=1280, ge=320, le=3840)
    workers: int = Field(default=2, ge=1, le=8)
    rules: str = ""
    start: bool = True


class ExamRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class StartRequest(BaseModel):
    mode: str = Field(default="process", pattern="^(process|reevaluate)$")


class ReviewUpdate(BaseModel):
    student_id: str
    verdict: Optional[str] = Field(default=None, pattern="^(confirmed|dismissed)$")
    note: str = Field(default="", max_length=2000)


class RulesText(BaseModel):
    text: str


class MarkerCreate(BaseModel):
    chunk: str = Field(min_length=1)
    t: float = Field(ge=0)
    severity: str = Field(default="suspicious", pattern="^(violation|suspicious)$")
    note: str = Field(default="", max_length=2000)


class MarkerUpdate(BaseModel):
    severity: Optional[str] = Field(default=None, pattern="^(violation|suspicious)$")
    note: Optional[str] = Field(default=None, max_length=2000)
