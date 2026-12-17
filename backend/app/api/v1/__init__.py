from fastapi import APIRouter

from app.api.v1 import (
    admin,
    ai,
    auth,
    exams,
    knowledge,
    materials,
    mistakes,
    plans,
    practice,
    questions,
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
    materials,
    ai,
    admin,
):
    api_router.include_router(module.router)
