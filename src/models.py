from typing import Literal
from pydantic import BaseModel, model_validator

def hasText(text: str | None) -> bool:
    return bool((text or "").strip())

class ArticleCandidate(BaseModel):
    title: str
    link: str
    summary: str | None = None
    image_url: str | None = None


class DigestItem(BaseModel):
    title: str
    link: str
    summary: str | None = None
    image_url: str | None = None
    status: Literal["keep", "skip"]
    why_it_matters: str | None = None
    skip_reason: str | None = None

    @model_validator(mode="after")
    def verify_status(self):
        if (
            self.status == "keep"
            and (self.skip_reason is not None or not hasText(self.why_it_matters))
        ) or (
            self.status == "skip"
            and (self.why_it_matters is not None or not hasText(self.skip_reason) )
        ):
            raise ValueError("invalid status")
        return self
