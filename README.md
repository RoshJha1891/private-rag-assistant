# AI Knowledge Assistant (Document-Aware RAG)

A private, document-aware AI chatbot that ingests your personal PDF documents, converts them into mathematical semantic vectors via ChromaDB and OpenAI embeddings, enforces strict RAG grounding to prevent hallucinations, and outputs verifiable answers with clickable source citations.

---

## System Architecture

```mermaid
flowchart TD
    %% Ingestion Pipeline
    subgraph Ingestion Pipeline
        A[User Drops PDF via Web UI] --> B[FastAPI /upload Endpoint]
        B --> C[PyPDF extracts structured text & page numbers]
        C --> D[RecursiveCharacterTextSplitter (500 chars, 50 overlap)]
        D --> E[OpenAI text-embedding-3-small]
        E --> F[(ChromaDB Local Vector Store)]
    end

    %% Retrieval & Chat Pipeline
    subgraph Retrieval & Agent Pipeline
        G[User asks Question] --> H[FastAPI /chat Endpoint]
        H --> I{Agent Mode Enabled?}
        I -->|No: Strict RAG| J[Embed Query & Similarity Search ChromaDB]
        I -->|Yes: Tool Calling| K[AI Agent with Calculator & Doc Search]
        K --> J
        J --> L[Construct Context + Guardrail Prompt]
        L --> M[OpenAI gpt-4o-mini completion]
        M --> N[Stream Answer & Sources to Web UI]
    end
```

---

## Features

- **Document Ingestion**: Drag-and-drop PDF upload with automatic text parsing, recursive chunking (500 characters, 50-character overlap), and metadata tracking (source file name, page numbers).
- **Vector Database**: Local, persistent ChromaDB storage (`data/chromadb`) requiring zero external cloud database setup.
- **Strict RAG Guardrail**: Zero-hallucination system prompt that answers **only** from the retrieved context chunks and explicitly states *"I don't know based on the provided documents"* when ungrounded.
- **Verifiable Citations**: Returns document source and page numbers with interactive preview snippets in the UI.
- **AI Agent Tool Calling**: Toggleable agent mode allowing the LLM to autonomously orchestrate document search and a secure calculator for mathematical calculations.
- **Modern Glassmorphic UI**: Vanilla HTML5, modern CSS with responsive two-pane layout, dark mode, thinking state indicators, and real-time document list metrics.

---

## Project Structure

```text
mini gpt/
├── backend/
│   ├── __init__.py
│   ├── config.py           # Paths, models, and environment settings
│   ├── rag_engine.py       # PDF parsing, chunking, ChromaDB, and strict RAG
│   ├── agent.py            # Tool-calling agent (document search + calculator)
│   └── main.py             # FastAPI server, endpoints, and static files
├── frontend/
│   ├── index.html          # Web application UI
│   ├── style.css           # Styling (dark mode, glassmorphism, responsive)
│   └── app.js              # Frontend logic, fetch requests, citations
├── data/
│   ├── uploads/            # Temporary storage for uploaded PDFs
│   └── chromadb/           # Local persistent ChromaDB vector store
├── .env.example            # Environment variables template
├── .env                    # Local environment secrets (ignored by git)
├── .gitignore              # Git ignore rules
├── requirements.txt        # Python backend dependencies
└── README.md               # Documentation
```

---

## Quickstart Guide

### 1. Prerequisites
- Python 3.12 (recommended for pre-compiled ChromaDB wheels)
- OpenAI API Key

### 2. Setup Virtual Environment
```bash
# Create virtual environment with Python 3.12
py -3.12 -m venv venv

# Activate the virtual environment
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Windows (CMD):
venv\Scripts\activate.bat
# Linux / macOS:
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env` and set your OpenAI API key:
```bash
cp .env.example .env
```
Edit `.env`:
```env
OPENAI_API_KEY=sk-proj-...
OPENAI_CHAT_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

### 5. Run the Application
Launch the FastAPI development server:
```bash
uvicorn backend.main:app --reload --port 8000
```
Open your browser and navigate to:
```
http://localhost:8000
```

---

## API Documentation

| Method | Endpoint | Description | Request Payload | Response |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health` | Server health and indexed stats | None | `{"status": "healthy", "total_documents": 2, "total_chunks": 35}` |
| `POST` | `/upload` | Ingest PDF into ChromaDB | `multipart/form-data` (`file`) | `{"message": "...", "chunks_created": 18, "pages": 4}` |
| `POST` | `/chat` | Query document knowledge base | `{"query": "...", "use_agent": false}` | `{"answer": "...", "sources": [{"source": "...", "page": 1, "excerpt": "..."}]}` |
| `GET` | `/documents` | List all indexed PDFs & chunk counts | None | `{"total_chunks": 35, "documents": [...]}` |
| `POST` | `/reset` | Clear all vector embeddings and files | None | `{"message": "Knowledge base successfully reset."}` |

Interactive Swagger API documentation is available at `http://localhost:8000/docs`.

---

## Testing & Verification

1. **Upload Test**: Drop a PDF (e.g. course syllabus or AWS whitepaper) into the sidebar. Check that the file appears in the "Active Documents" list with page and chunk count.
2. **Factual RAG Test**: Ask a specific question answered in the document. Verify the AI answers accurately and displays citation pills (`📄 doc.pdf (p.X)`).
3. **Guardrail / Anti-Hallucination Test**: Ask an unrelated question (e.g., *"Who won the 1998 World Cup?"*). Verify the response states *"I don't know based on the provided documents."* without fabricating facts.
4. **Agent Tool-Calling Test**: Toggle the **AI Agent Mode** in the sidebar. Ask a multi-step query requiring retrieval and calculation (e.g., *"Find the hourly price of the database in my notes and calculate the total cost for 30 days"*).
