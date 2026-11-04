"""Owner-scoped vocabulary browsing and deliberate dictionary lookups."""

from fastapi import APIRouter, Depends, HTTPException, Query
from app_state import vocabulary_service
from core.auth import get_current_owner_id
from schemas.vocabulary import VocabularyDetail, VocabularyLookup, VocabularyPage, VocabularySort, VocabularyKind, LearningStatus, VocabularyLearningUpdate

router = APIRouter(prefix="/vocabulary", tags=["vocabulary"])


@router.get("", response_model=VocabularyPage)
def browse_vocabulary(language: str | None = Query(default=None, max_length=40),
                      text_id: int | None = Query(default=None, ge=1),
                      q: str = Query(default="", max_length=200), sort: VocabularySort = "frequency",
                      offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100),
                      kind: VocabularyKind = "all", status: LearningStatus = "learning",
                      owner_id: str = Depends(get_current_owner_id)) -> VocabularyPage:
    try:
        return vocabulary_service.browse(owner_id, language, text_id, q, sort, offset, limit, kind, status)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Text not found") from error


@router.get("/word", response_model=VocabularyDetail)
def get_word(language: str = Query(max_length=40), word: str = Query(min_length=1, max_length=200),
             owner_id: str = Depends(get_current_owner_id)) -> VocabularyDetail:
    try:
        return vocabulary_service.detail(owner_id, language, word)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Word not found") from error


@router.post("/lookup", response_model=VocabularyDetail)
def lookup_word(payload: VocabularyLookup, owner_id: str = Depends(get_current_owner_id)) -> VocabularyDetail:
    try:
        return vocabulary_service.lookup(owner_id, payload.language, payload.word)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Word not found") from error


@router.patch("/learned", response_model=VocabularyDetail)
def update_learning(payload: VocabularyLearningUpdate,
                    owner_id: str = Depends(get_current_owner_id)) -> VocabularyDetail:
    try:
        return vocabulary_service.set_learned(owner_id, payload.language, payload.word, payload.learned)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Word not found") from error
