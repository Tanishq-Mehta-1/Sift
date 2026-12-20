from typing import Literal
from pydantic import BaseModel, Field, ValidationError

class ArticleCandidate(BaseModel):
    title: str
    link: str
    summary: str = ""
    image_url: str | None = None

class DigestItem(BaseModel):
    title: str
    link: str
    image_url: str | None = None
    status:  Literal["keep", "skip"]
    why_it_matters: str
    skip_reason: str