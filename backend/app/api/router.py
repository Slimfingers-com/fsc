from fastapi import APIRouter

from app.api.article_confirmation import router as article_confirmation_router
from app.api.article_provenance import (
    review_router as article_provenance_review_router,
    router as article_provenance_router,
)
from app.api.claims import router as claims_router
from app.api.coverage import router as coverage_router
from app.api.consensus import router as consensus_router
from app.api.claim_relations import router as claim_relations_router
from app.api.evidence import router as evidence_router
from app.api.editorial_admin import router as editorial_admin_router
from app.api.editorial_public import router as editorial_public_router
from app.api.entity_topic import router as entity_topic_router
from app.api.perspectives import router as perspectives_router
from app.api.search import router as search_router
from app.api.sources import router as sources_router
from app.api.stories import router as stories_router
from app.api.story_analysis import router as story_analysis_router

api_router = APIRouter()

api_router.include_router(editorial_admin_router)
api_router.include_router(editorial_public_router)
api_router.include_router(article_confirmation_router)
api_router.include_router(article_provenance_router)
api_router.include_router(article_provenance_review_router)
api_router.include_router(sources_router)
api_router.include_router(search_router)
api_router.include_router(entity_topic_router)
api_router.include_router(evidence_router)
api_router.include_router(stories_router)
api_router.include_router(story_analysis_router)
api_router.include_router(claims_router)
api_router.include_router(claim_relations_router)
api_router.include_router(consensus_router)
api_router.include_router(coverage_router)
api_router.include_router(perspectives_router)
