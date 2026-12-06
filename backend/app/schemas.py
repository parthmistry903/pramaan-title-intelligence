"""Request and response shapes of the API (ARCHITECTURE §11)."""

from pydantic import BaseModel, ConfigDict, Field

from app.models import Role


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # lets it be built straight from a User row

    id: int
    email: str
    name: str
    role: Role
