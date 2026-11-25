"""HTTP routes for text CRUD and processing workflows with owner scoping."""

from fastapi import APIRouter, Depends, HTTPException

from app_state import text_service
from core.auth import get_current_owner_id
from repositories.text_repository import AnnotationConflictError
from schemas.texts import (
    AnnotationUpdateRequest,
    HintRequest,
    WorkflowControl,
    DeleteResponse,
    ProgressUpdateRequest,
    RegenerateWordsRequest,
    TextResponse,
    TextsResponse,
    TextUpdateRequest,
    TextUploadRequest,
    TitlesResponse,
    UploadResponse,
)
from services import preprocessing_service

from schemas.imports import ImportPreview, ImportPreviewRequest
from services.web_import import ImportFailure, preview_url

router = APIRouter(prefix="/texts", tags=["texts"])


@router.post("/import-preview", response_model=ImportPreview)
def import_preview(payload: ImportPreviewRequest, owner_id: str = Depends(get_current_owner_id)) -> ImportPreview:
    """Fetch a reviewable draft without saving or enriching anything."""
    try:
        return preview_url(payload.url, payload.language)
    except ImportFailure as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("", response_model=TextsResponse)
def get_texts(owner_id: str = Depends(get_current_owner_id)) -> TextsResponse:
    """Return all stored text entries for the authenticated owner."""
    try:
        return TextsResponse(
            message="Here is all the texts data!",
            data=text_service.get_all(owner_id),
        )
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error retrieving texts: {error}"
        )


@router.get("/titles", response_model=TitlesResponse)
def get_text_titles(
    owner_id: str = Depends(get_current_owner_id),
) -> TitlesResponse:
    """Return lightweight title metadata for all texts belonging to the owner."""
    try:
        titles = text_service.get_titles(owner_id)
        return TitlesResponse(
            message="Here are all the text titles!", titles=titles
        )
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving text titles: {error}",
        )


@router.get("/{text_id}", response_model=TextResponse)
def get_text(
    text_id: str,
    owner_id: str = Depends(get_current_owner_id),
) -> TextResponse:
    """Return one text entry identified by its database ID and owner."""
    try:
        data = text_service.get_one(text_id, owner_id)
        return TextResponse(
            message=f"Here is the data for text {text_id}!",
            data=data,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid text ID format")
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error retrieving text: {error}"
        )


@router.post("", response_model=UploadResponse)
def upload_text(
    payload: TextUploadRequest,
    owner_id: str = Depends(get_current_owner_id),
) -> UploadResponse:
    """Generate and persist structured text content from raw input."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    try:
        record = text_service.upload(
            text=text,
            source_import=payload.source_import,
            submission_id=payload.submission_id,
            language=payload.language,
            owner_id=owner_id,
            title=payload.title,
            difficulty_level=payload.difficulty_level,
            author=payload.author,
            category=payload.category,
            filtering_method=payload.filtering_method,
        )

        return UploadResponse(
            message="Text uploaded successfully", text=text, id=record.id
        )
    except preprocessing_service.MissingLanguageModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Error processing and saving text: {error}",
        )


@router.delete("/{text_id}", response_model=DeleteResponse)
def delete_text(
    text_id: str,
    owner_id: str = Depends(get_current_owner_id),
) -> DeleteResponse:
    """Delete one stored text entry by database ID and owner."""
    try:
        deleted = text_service.delete(text_id, owner_id)
        remaining = len(text_service.get_all(owner_id))
        return DeleteResponse(
            message=f"Text deleted successfully, {remaining} texts remaining",
            deleted_text=deleted,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid text ID format")
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error deleting text: {error}"
        )


@router.patch("/{text_id}", response_model=TextResponse)
def update_text_metadata(
    text_id: str,
    payload: TextUpdateRequest,
    owner_id: str = Depends(get_current_owner_id),
) -> TextResponse:
    """Update text metadata (language and/or difficulty level)."""
    try:
        data = text_service.update_metadata(text_id, payload, owner_id)
        return TextResponse(
            message="Text metadata updated successfully!",
            data=data,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error updating text: {error}"
        )


@router.patch("/{text_id}/annotations", response_model=TextResponse)
def update_annotations(text_id: str, payload: AnnotationUpdateRequest,
                       owner_id: str = Depends(get_current_owner_id)) -> TextResponse:
    try:
        return TextResponse(message="Corrections saved", data=text_service.update_annotations(text_id, payload, owner_id))
    except AnnotationConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Text or sentence not found") from error


@router.post("/{text_id}/vocabulary/rebuild", response_model=TextResponse)
def rebuild_vocabulary(text_id: str, owner_id: str = Depends(get_current_owner_id)) -> TextResponse:
    """Refresh only local vocabulary; preserve annotations, exercises and progress."""
    try:
        return TextResponse(message="Vocabulary refreshed", data=text_service.rebuild_vocabulary(text_id, owner_id))
    except AnnotationConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except preprocessing_service.MissingLanguageModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Text not found") from error


@router.post("/{text_id}/dictionary/repair", response_model=TextResponse)
def repair_dictionary(text_id: str, owner_id: str = Depends(get_current_owner_id)) -> TextResponse:
    """Fetch missing definitions without translating or regenerating exercises."""
    try:
        return TextResponse(message="Dictionary lookup finished", data=text_service.repair_dictionary(text_id, owner_id))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid text ID format") from error
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Text not found") from error


@router.post("/{text_id}/progress")
def update_progress(
    text_id: str,
    payload: ProgressUpdateRequest,
    owner_id: str = Depends(get_current_owner_id),
):
    """Update the completed sentences count for a text based on the highest completed index."""
    try:
        updated = text_service.update_progress(
            text_id, payload.sentence_index, owner_id
        )
        return {
            "message": "Progress updated",
            "completed_sentences": updated.completed_sentences,
        }
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error updating progress: {error}"
        )


@router.post("/{text_id}/reset")
def reset_progress(
    text_id: str,
    owner_id: str = Depends(get_current_owner_id),
):
    """Reset the completed sentences count for a text."""
    try:
        updated = text_service.reset_progress(text_id, owner_id)
        return {
            "message": "Progress reset",
            "completed_sentences": updated.completed_sentences,
        }
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error resetting progress: {error}"
        )


@router.post("/{text_id}/regenerate-words", response_model=TextResponse)
def regenerate_words(
    text_id: str,
    payload: RegenerateWordsRequest | None = None,
    owner_id: str = Depends(get_current_owner_id),
) -> TextResponse:
    """Regenerate top words and trigger background practice sentence generation."""
    try:
        method = payload.filtering_method if payload else "spacy"
        data = text_service.regenerate_words(
            text_id, owner_id, filtering_method=method
        )

        return TextResponse(
            message="Regenerating words and practice sentences...",
            data=data,
        )
    except preprocessing_service.MissingLanguageModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error regenerating words: {error}"
        )


@router.post("/{text_id}/retry", response_model=TextResponse)
def retry_enrichment(
    text_id: str,
    owner_id: str = Depends(get_current_owner_id),
) -> TextResponse:
    """Retry enrichment processing for a failed or stalled text."""
    try:
        data = text_service.retry_enrichment(text_id, owner_id)
        return TextResponse(
            message="Retrying enrichment...",
            data=data,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except IndexError:
        raise HTTPException(status_code=404, detail="Text not found")
    except Exception as error:
        raise HTTPException(
            status_code=500, detail=f"Error retrying enrichment: {error}"
        )


@router.post("/{text_id}/workflow", response_model=TextResponse)
def control_workflow(text_id: str, payload: WorkflowControl, owner_id: str = Depends(get_current_owner_id)):
    try:
        return TextResponse(message="Workflow updated", data=text_service.control_workflow(text_id, owner_id, payload))
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Text not found") from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/{text_id}/hints")
def request_hints(text_id: int, payload: HintRequest, owner_id: str = Depends(get_current_owner_id)) -> dict:
    """Prioritize this sentence and two ahead; never block practice on a provider call."""
    try:
        text_service.request_hints(text_id, owner_id, payload.target_type, payload.sentence_index, payload.retry)
    except IndexError as error:
        raise HTTPException(status_code=404, detail="Text or sentence not found") from error
    return {"message": "Hints requested"}
