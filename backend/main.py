import os
import json
from pathlib import Path
from typing import Optional, List, Dict, Any

from fastapi import Depends, FastAPI, File, UploadFile, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field

from backend.auth import AuthenticatedUser, get_current_user, is_auth_enforced
from backend.config import (
    ALLOWED_ORIGINS,
    UPLOADS_DIR,
    FRONTEND_DIR,
    MAX_FILE_SIZE_BYTES,
    SUPPORTED_EXTENSIONS,
    HOST,
    PORT,
    PROVIDER,
    CHAT_MODEL,
    EMBEDDING_MODEL,
    SUPABASE_URL,
    SUPABASE_ANON_KEY
)
from backend.rag_engine import get_user_uploads_dir, rag_engine
from backend.agent import ai_agent

# Initialize FastAPI App
app = FastAPI(
    title="AI Knowledge Assistant",
    description="Document-aware AI chatbot with Hybrid RAG, per-user isolation, and streaming Agent tool calling",
    version="1.2.0"
)

# Configure CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request & Response Schemas
class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, description="The user question to ask")
    use_agent: bool = Field(default=False, description="Enable tool calling agent mode")
    history: Optional[List[Dict[str, str]]] = Field(default_factory=list, description="Previous conversation turns")


class ResetResponse(BaseModel):
    message: str


@app.get("/health", tags=["System"])
async def health_check():
    """Health check endpoint to verify system status and active models."""
    doc_stats = rag_engine.list_documents()
    return {
        "status": "healthy",
        "service": "AI Knowledge Assistant",
        "provider": PROVIDER,
        "chat_model": CHAT_MODEL,
        "embedding_model": EMBEDDING_MODEL,
        "auth_required": is_auth_enforced(),
        "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
        "total_documents": len(doc_stats.get("documents", [])),
        "total_chunks": doc_stats.get("total_chunks", 0)
    }


@app.post("/upload", tags=["Ingestion"])
async def upload_document(
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """
    Upload and ingest a supported document (.pdf, .txt, .md, .csv, .docx) into ChromaDB:
    - Validates file extension and max file size (10MB)
    - Extracts text, chunks with word-boundary overlap, and computes vector embeddings
    - Isolates documents per authenticated user
    """
    raw_name = Path(file.filename or "").name
    ext = Path(raw_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        supported_list = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file format. Supported formats: {supported_list}."
        )

    safe_filename = raw_name.replace(" ", "_")
    user_uploads_dir = get_user_uploads_dir(current_user.user_id)
    target_path = user_uploads_dir / safe_filename

    try:
        content = await file.read()
        if len(content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {MAX_FILE_SIZE_BYTES / (1024 * 1024):.0f}MB."
            )

        with open(target_path, "wb") as f:
            f.write(content)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error saving file: {str(e)}"
        )
    finally:
        await file.close()

    try:
        result = rag_engine.ingest_document(target_path, user_id=current_user.user_id)
        return {
            "message": f"Successfully processed '{safe_filename}'",
            "filename": result["filename"],
            "pages": result["pages"],
            "chunks_created": result["chunks_created"],
            "total_documents_in_db": result["total_documents_in_db"]
        }
    except ValueError as ve:
        if target_path.exists():
            target_path.unlink()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    except Exception as e:
        if target_path.exists():
            target_path.unlink()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to ingest document: {str(e)}"
        )


@app.post("/chat", tags=["Chat & RAG"])
async def chat(
    request: ChatRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """
    Query the Knowledge Base scoped to the current user:
    - Normal mode: Hybrid RAG with context retrieval, guardrails, and citations.
    - Agent mode: Tool calling (calculator + document search).
    """
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query cannot be empty.")

    try:
        if request.use_agent:
            response = ai_agent.execute(query, history=request.history, user_id=current_user.user_id)
        else:
            response = rag_engine.answer_query(query, history=request.history, user_id=current_user.user_id)
        return response
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Chat generation failed: {str(e)}"
        )


@app.post("/chat/stream", tags=["Chat & RAG"])
async def chat_stream(
    request: ChatRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """
    Streams response token-by-token (and live agent tool status) using Server-Sent Events (SSE).
    """
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query cannot be empty.")

    try:
        if request.use_agent:
            return StreamingResponse(
                ai_agent.stream_execute(query, history=request.history, user_id=current_user.user_id),
                media_type="text/event-stream"
            )
        return StreamingResponse(
            rag_engine.stream_answer_query(query, history=request.history, user_id=current_user.user_id),
            media_type="text/event-stream"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Streaming failed: {str(e)}"
        )


@app.get("/documents", tags=["Knowledge Base"])
async def list_documents(current_user: AuthenticatedUser = Depends(get_current_user)):
    """Retrieve list of currently indexed documents and chunk metrics for the current user."""
    try:
        return rag_engine.list_documents(user_id=current_user.user_id)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.delete("/documents/{filename:path}", tags=["Knowledge Base"])
async def delete_single_document(
    filename: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Delete a single document owned by the current user and all of its associated vector chunks."""
    try:
        return rag_engine.delete_document(filename, user_id=current_user.user_id)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.post("/reset", tags=["Knowledge Base"])
async def reset_knowledge_base(current_user: AuthenticatedUser = Depends(get_current_user)):
    """Clear vector embeddings and cached uploaded files belonging to the current user."""
    try:
        res = rag_engine.reset_collection(user_id=current_user.user_id)
        user_uploads_dir = get_user_uploads_dir(current_user.user_id)
        for item in user_uploads_dir.iterdir():
            if item.is_file() and item.name != ".gitkeep":
                try:
                    item.unlink()
                except Exception:
                    pass
        return res
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/api/auth/config", tags=["Auth"])
async def get_auth_config():
    """Expose public Supabase configuration for client-side authentication."""
    return {
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": SUPABASE_ANON_KEY,
        "is_configured": bool(SUPABASE_URL and SUPABASE_ANON_KEY),
        "auth_required": is_auth_enforced(),
    }


@app.get("/", tags=["Frontend"])
async def get_root_page():
    """Serve the landing page as the root entry point."""
    landing_file = FRONTEND_DIR / "landing.html"
    if landing_file.exists():
        return FileResponse(landing_file)
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/app", tags=["Frontend"])
async def get_app_page():
    """Serve the primary AI Assistant interactive chat workspace."""
    app_file = FRONTEND_DIR / "app.html"
    if app_file.exists():
        return FileResponse(app_file)
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/landing", tags=["Frontend"])
async def get_landing_page():
    """Serve the promotional marketing landing page."""
    landing_file = FRONTEND_DIR / "landing.html"
    if landing_file.exists():
        return FileResponse(landing_file)
    return FileResponse(FRONTEND_DIR / "index.html")


# Mount frontend static files to serve the complete web UI
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host=HOST, port=PORT, reload=True)
