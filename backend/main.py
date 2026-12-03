import os
import json
import shutil
from pathlib import Path
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, File, UploadFile, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field

from backend.config import (
    UPLOADS_DIR,
    FRONTEND_DIR,
    MAX_FILE_SIZE_BYTES,
    HOST,
    PORT,
    PROVIDER,
    CHAT_MODEL,
    EMBEDDING_MODEL,
    SUPABASE_URL,
    SUPABASE_ANON_KEY
)
from backend.rag_engine import rag_engine
from backend.agent import ai_agent

# Initialize FastAPI App
app = FastAPI(
    title="AI Knowledge Assistant",
    description="Document-aware AI chatbot with RAG and Agent tool calling",
    version="1.1.0"
)

# Configure CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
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
        "total_documents": len(doc_stats.get("documents", [])),
        "total_chunks": doc_stats.get("total_chunks", 0)
    }


@app.post("/upload", tags=["Ingestion"])
async def upload_document(file: UploadFile = File(...)):
    """
    Upload and ingest a PDF document into ChromaDB:
    - Validates file type and max file size (10MB)
    - Extracts text, performs chunking, and computes vector embeddings
    """
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only PDF files are supported."
        )

    safe_filename = Path(file.filename).name.replace(" ", "_")
    target_path = UPLOADS_DIR / safe_filename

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
        result = rag_engine.ingest_pdf(target_path)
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
async def chat(request: ChatRequest):
    """
    Query the Knowledge Base (Stateless or with History):
    - Normal mode: Strict RAG with context retrieval, guardrails, and citations.
    - Agent mode: Tool calling (calculator + document search).
    """
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query cannot be empty.")

    try:
        if request.use_agent:
            response = ai_agent.execute(query, history=request.history)
        else:
            response = rag_engine.answer_query(query, history=request.history)
        return response
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Chat generation failed: {str(e)}"
        )


@app.post("/chat/stream", tags=["Chat & RAG"])
async def chat_stream(request: ChatRequest):
    """
    Streams response token-by-token using Server-Sent Events (SSE).
    """
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query cannot be empty.")

    try:
        if request.use_agent:
            def agent_stream_generator():
                res = ai_agent.execute(query, history=request.history)
                yield f"data: {json.dumps({'type': 'sources', 'sources': res.get('sources', [])})}\n\n"
                yield f"data: {json.dumps({'type': 'token', 'content': res.get('answer', '')})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return StreamingResponse(agent_stream_generator(), media_type="text/event-stream")
        else:
            return StreamingResponse(
                rag_engine.stream_answer_query(query, history=request.history),
                media_type="text/event-stream"
            )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Streaming failed: {str(e)}"
        )


@app.get("/documents", tags=["Knowledge Base"])
async def list_documents():
    """Retrieve list of currently indexed PDF documents and chunk metrics."""
    try:
        return rag_engine.list_documents()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.delete("/documents/{filename:path}", tags=["Knowledge Base"])
async def delete_single_document(filename: str):
    """Delete a single document and all of its associated vector chunks."""
    try:
        return rag_engine.delete_document(filename)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.post("/reset", tags=["Knowledge Base"])
async def reset_knowledge_base():
    """Clear all vector embeddings and delete cached uploaded PDFs."""
    try:
        res = rag_engine.reset_collection()
        for item in UPLOADS_DIR.iterdir():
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
        "is_configured": bool(SUPABASE_URL and SUPABASE_ANON_KEY)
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
