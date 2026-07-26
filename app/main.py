from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field


app = FastAPI(
    title="Cross-border E-commerce AI Operations Agent",
    description="Backend API for the e-commerce AI agent project.",
    version="0.2.0",
)


class ReviewRequest(BaseModel):
    """Data received when a product review is submitted."""

    product_id: str = Field(min_length=1)
    review_text: str = Field(min_length=3, max_length=2000)
    rating: int = Field(ge=1, le=5)


class ReviewAnalysis(BaseModel):
    """Structured analysis returned by the API."""

    product_id: str
    sentiment: Literal["negative", "neutral", "positive"]
    priority: Literal["low", "medium", "high"]
    summary: str


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "message": "Cross-border E-commerce AI Operations Agent",
        "status": "running",
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "healthy"}


@app.post("/reviews/analyze", response_model=ReviewAnalysis)
def analyze_review(review: ReviewRequest) -> ReviewAnalysis:
    """Analyze a review using simple rules.

    This rule-based implementation will later be replaced by an LLM.
    """

    if review.rating <= 2:
        sentiment = "negative"
    elif review.rating == 3:
        sentiment = "neutral"
    else:
        sentiment = "positive"

    if review.rating == 1:
        priority = "high"
    elif review.rating <= 3:
        priority = "medium"
    else:
        priority = "low"

    summary = (
        f"Review classified as {sentiment}. "
        f"Customer gave a rating of {review.rating}/5."
    )

    return ReviewAnalysis(
        product_id=review.product_id,
        sentiment=sentiment,
        priority=priority,
        summary=summary,
    )