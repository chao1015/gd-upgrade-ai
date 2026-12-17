from fastapi import APIRouter

from app.api.v1 import (
    admin,
    ai,
    auth,
    exam_bank,
    exams,
    knowledge,
    materials,
    mistakes,
    plans,
    practice,
    questions,
    reading,
    review,
    stats,
    study,
    subjects,
    system,
    vocab,
)

api_router = APIRouter()
for module in (
    system,
    auth,
    subjects,
    knowledge,
    questions,
    practice,
    exams,
    mistakes,
    study,
    stats,
    review,
    plans,
    vocab,
    reading,
    materials,
    exam_bank,
    ai,
    admin,
):
    api_router.include_router(module.router)
