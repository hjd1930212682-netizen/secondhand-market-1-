"""交易评价及用户评分接口。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import current_user
from app.database import get_db
from app.models import User
from app.schemas import ReviewIn
from app.services import reviews


router = APIRouter(prefix="/api", tags=["评价"])


@router.post("/orders/{id}/review", status_code=201)
def review(id: int, payload: ReviewIn, user: Annotated[User, Depends(current_user)],
           db: Annotated[Session, Depends(get_db)]) -> dict:
    return reviews.create_review(db, id, user, payload)


@router.get("/goods/{id}/reviews")
def goods_reviews(id: int, db: Annotated[Session, Depends(get_db)],
                  page: int = Query(1, ge=1), size: int = Query(12, ge=1, le=100)) -> dict:
    return reviews.goods_reviews(db, id, page, size)


@router.get("/users/{id}/rating")
def user_rating(id: int, db: Annotated[Session, Depends(get_db)]) -> dict:
    return reviews.user_rating(db, id)

