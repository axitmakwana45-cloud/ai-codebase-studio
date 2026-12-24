
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db

from app.models.user import Usermodel
from app.models.ai_provider_credential import AIProviderCredential

from app.schemas.ai import (
    AIProviderCredentialCreate,
    AIProviderCredentialResponse,
    AIModelConfigurationCreate,
    AIModelConfigurationResponse,
    AIModelSelectionResponse,
)

from app.services.ai.credential_service import (
    CredentialServiceError,
    CredentialConfigurationError,
    get_credential_service,
)

from app.services.ai.model_config_service import (
    AIModelConfigurationError,
    AIProviderCredentialNotFoundError,
    UnsupportedProviderError,
    get_ai_model_configuration_service,
    SUPPORTED_PROVIDERS,
)


router = APIRouter(
    prefix="/ai",
    tags=["AI Configuration"],
)


# =====================================================
# 1. SAVE / REPLACE PROVIDER CREDENTIAL
# =====================================================

@router.post(
    "/credentials",
    response_model=AIProviderCredentialResponse,
    status_code=status.HTTP_200_OK,
)
def save_provider_credential(
    payload: AIProviderCredentialCreate,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    if payload.provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unsupported AI provider.",
        )

    try:
        credential_service = get_credential_service()

        credential = credential_service.save_credential(
            db,
            user_id=current_user.id,
            provider=payload.provider,
            api_key=payload.api_key,
        )

        db.commit()
        db.refresh(credential)

        return credential

    except CredentialConfigurationError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AI credential encryption is not configured correctly.",
        )

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    except CredentialServiceError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to save AI provider credential.",
        )

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Credential could not be saved due to a database conflict.",
        )


# =====================================================
# 2. GET ALL USER PROVIDER CREDENTIALS
# =====================================================

@router.get(
    "/credentials",
    response_model=list[AIProviderCredentialResponse],
)
def get_provider_credentials(
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    statement = (
        select(AIProviderCredential)
        .where(
            AIProviderCredential.user_id == current_user.id
        )
        .order_by(AIProviderCredential.created_at.desc())
    )

    credentials = db.scalars(statement).all()

    return credentials


# =====================================================
# 3. DELETE PROVIDER CREDENTIAL
# =====================================================

@router.delete(
    "/credentials/{provider}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_provider_credential(
    provider: str,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    provider = provider.strip().lower()

    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unsupported AI provider.",
        )

    try:
        credential_service = get_credential_service()

        deleted = credential_service.delete_credential(
            db,
            user_id=current_user.id,
            provider=provider,
        )

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Provider credential not found.",
            )

        db.commit()

    except HTTPException:
        db.rollback()
        raise

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This credential is currently used by your "
                "selected model. Delete or change the model "
                "configuration first."
            ),
        )

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    except CredentialServiceError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to delete provider credential.",
        )

    return None


# =====================================================
# 4. SELECT / REPLACE AI MODEL
# =====================================================

@router.post(
    "/model",
    response_model=AIModelConfigurationResponse,
    status_code=status.HTTP_200_OK,
)
def configure_ai_model(
    payload: AIModelConfigurationCreate,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    try:
        model_service = get_ai_model_configuration_service()

        configuration = model_service.configure_model(
            db,
            user_id=current_user.id,
            credential_id=payload.credential_id,
            provider=payload.provider,
            model_name=payload.model_name,
        )

        db.commit()
        db.refresh(configuration)

        return configuration

    except AIProviderCredentialNotFoundError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Active provider credential was not found "
                "for this user and provider."
            ),
        )

    except UnsupportedProviderError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unsupported AI provider.",
        )

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    except AIModelConfigurationError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to configure the selected AI model.",
        )

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Model configuration conflict. Please try again.",
        )


# =====================================================
# 5. GET SELECTED AI MODEL
# =====================================================

@router.get(
    "/model",
    response_model=AIModelSelectionResponse,
)
def get_selected_ai_model(
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    model_service = get_ai_model_configuration_service()

    configuration = model_service.get_configuration(
        db,
        user_id=current_user.id,
    )

    return AIModelSelectionResponse(
        configured=configuration is not None,
        configuration=configuration,
    )


# =====================================================
# 6. DELETE SELECTED AI MODEL
# =====================================================

@router.delete(
    "/model",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_selected_ai_model(
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(get_current_user),
):
    try:
        model_service = get_ai_model_configuration_service()

        deleted = model_service.delete_configuration(
            db,
            user_id=current_user.id,
        )

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active model configuration found.",
            )

        db.commit()

    except HTTPException:
        db.rollback()
        raise

    except AIModelConfigurationError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to delete model configuration.",
        )

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Model configuration could not be deleted.",
        )

    return None
