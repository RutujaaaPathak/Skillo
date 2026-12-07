from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class InvitePerson(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    # Admins are made one by one, never from a list.
    role: Literal["student", "teacher"]
    institution_id: int | None = None
    department_id: int | None = None
    branch: str | None = Field(None, max_length=255)
    roll_number: str | None = Field(None, max_length=50)
    username: str | None = Field(None, max_length=255)
    phone: str | None = Field(None, pattern=r"^\+?[\d\s\-()]{7,20}$")
    year: str | None = Field(None, max_length=20)
    division: str | None = Field(None, max_length=50)
    batch: str | None = Field(None, max_length=255)


class InviteRequest(BaseModel):
    # The page sends a long list in small parts, to show how far it is.
    people: list[InvitePerson] = Field(min_length=1, max_length=20)
    by_email: bool = True
