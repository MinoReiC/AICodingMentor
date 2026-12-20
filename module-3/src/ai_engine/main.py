from fastapi import FastAPI

from ai_engine.api.routes import analysis, documents, health

app = FastAPI(
    title="AI Coding Mentor - AI Engine",
    description="AI & RAG Engine for Guided Code Debugging",
    version="0.1.0",
)

app.include_router(
    analysis.router,
    prefix="/internal/v1/ai",
    tags=["Analysis"]
)

app.include_router(
    health.router,
    prefix="/internal/v1",
    tags=["Health"]
)


app.include_router(
    documents.router,
    prefix="/internal/v1/rag",
    tags=["Documents"]
)


@app.get("/")
async def root():
    return {"message": "AI Coding Mentor Engine is running"}