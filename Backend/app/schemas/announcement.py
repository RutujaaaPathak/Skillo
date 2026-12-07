from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Audience = Literal["everyone", "students", "teachers"]


class AnnouncementCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=5000)
    category: str = Field("general", min_length=1, max_length=50)
    audience: Audience = "everyone"
    institution_id: int | None = None
    department_id: int | None = None


class AnnouncementUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(None, min_length=1, max_length=255)
    content: str | None = Field(None, min_length=1, max_length=5000)
    audience: Audience | None = None
    institution_id: int | None = None
    department_id: int | None = None
    is_active: bool | None = None


class AnnouncementResponse(BaseModel):
    id: int
    title: str
    content: str
    category: str
    audience: str
    created_by: int
    institution_id: int | None = None
    department_id: int | None = None
    institution: str | None = None
    department: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}
