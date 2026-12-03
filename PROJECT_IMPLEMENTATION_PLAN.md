# PROJECT_IMPLEMENTATION_PLAN

## 1. Project Overview
* **Project Name:** AI Knowledge Assistant
* **One-line description:** A document-aware AI chatbot that reads your personal PDFs, searches for exact answers, and generates responses with citations.
* **Problem being solved:** Standard LLMs hallucinate facts and cannot access your private documents, notes, or company data. Finding specific answers inside massive, dense PDFs manually is slow and inefficient. 
* **Proposed solution:** A web application where you upload documents, the system reads and converts them into semantic vectors, and an AI agent retrieves the exact paragraphs needed to answer your questions accurately.
* **Target users:** Students, researchers, and professionals who need to extract actionable insights from large text repositories.
* **Main objective:** Build a complete, end-to-end AI application that masters LLM APIs, Retrieval-Augmented Generation (RAG), vector databases, and Agent tool calling.

---

## 2. Final Product Vision
The finished product will feel like a personalized, private ChatGPT. 

* **User Experience:** A clean, two-pane interface. Fast interactions with clear loading states when the AI is "reading" or "thinking."
* **Main Screens/Pages:**
  * **Sidebar:** A document management area where you can drag-and-drop PDFs. It displays a list of currently active files (e.g., `AWS_Notes.pdf`).
  * **Chat Interface:** The main window containing the conversation history, a text input bar, and a send button.
* **Main Workflows:**
  1. **Upload:** User drops a PDF into the sidebar. The system silently processes it.
  2. **Query:** User asks, "What is an EC2 instance?".
  3. **Response & Citation:** The AI streams the answer and attaches a clickable citation at the bottom (e.g., `Sources: AWS_Notes.pdf - Page 12`).
* **Core Functionality:** Secure file handling, fast semantic search, conversational memory, and strict boundary enforcement (preventing the AI from answering outside the provided documents).

---

## 3. Requirements

### Functional Requirements
* Must allow users to upload PDF documents via the UI.
* Must extract raw text from uploaded PDFs while preserving structure.
* Must split text into small, overlapping chunks (to preserve context).
* Must convert chunks into vector embeddings and store them in a database.
* Must accept user text queries and convert them into matching vectors.
* Must retrieve the most relevant text chunks based on mathematical similarity.
* Must pass the chunks to an LLM to generate an answer.
* Must append source metadata (filename/page) to the LLM's response.
* Must support an "Agent" that decides whether to search the documents, use a calculator, or search the web.

### Non-Functional Requirements
* **Performance:** Document ingestion should process a 10MB file in under 15 seconds. Query response time must be under 3 seconds.
* **Security:** API keys must never be exposed to the frontend or version control. 
* **Reliability:** The app must not crash if the LLM provider API is temporarily down.
* **Usability:** The interface must clearly indicate when the AI is processing data.

---

## 4. Feature Breakdown

| Feature | Description | Priority | Complexity | Dependencies |
| :--- | :--- | :--- | :--- | :--- |
| **Upload PDF** | API endpoint to accept and save files | P0 | Low | FastAPI Setup |
| **Text Extraction** | Parse PDF into raw text strings | P0 | Low | Upload PDF |
| **Chunking** | Split text with overlap to retain context | P0 | Medium | Text Extraction |
| **Embedding & Storage** | Convert chunks to vectors & store locally | P0 | Medium | ChromaDB Setup |
| **Semantic Search** | Query vector DB for similar text chunks | P0 | High | Embedding |
| **LLM Generation** | Send prompt + retrieved context to LLM | P0 | Low | LLM API |
| **Citations** | Append source document/page to response | P1 | Medium | LLM Generation |
| **Tool Calling (Agent)** | Let LLM choose tools (search, calc) | P2 | High | LLM Generation |
| **Conversational Memory** | Remember previous chat turns | P2 | Medium | Database/Memory |

---

## 5. Technology Stack

* **Frontend: HTML/CSS/Vanilla JS (MVP)**
  * *Why:* Keeps the focus on AI logic rather than UI frameworks. Native `fetch()` API is sufficient for handling chat and uploads.
* **Backend: Python with FastAPI**
  * *Why:* The industry standard for AI applications. It is natively asynchronous, extremely fast, and leverages Pydantic v2 for robust data validation.
* **Database (Vector): ChromaDB**
  * *Why:* Runs locally as a lightweight file. Perfect for beginners and prototyping. No cloud setup required.
* **AI/ML Logic: LangChain**
  * *Why:* Provides excellent pre-built modules for loading PDFs, splitting text, and building agent tool-calling loops.
* **LLM API: OpenAI (gpt-4o-mini)**
  * *Why:* Exceptionally cheap, fast, and highly capable of strict instruction following and tool use.
* **Embedding Model: OpenAI `text-embedding-3-small`**
  * *Why:* Low-cost, highly accurate translation of text into vectors.
* **Environment Management: `python-dotenv`**
  * *Why:* Securely loads API keys from a `.env` file so they aren't hardcoded.

---

## 6. SYSTEM ARCHITECTURE

The system is broken into two main pipelines: **Ingestion** (saving data) and **Retrieval** (getting answers).

```mermaid
flowchart TD
    %% Ingestion Flow
    subgraph Ingestion Pipeline
        A[User Uploads PDF] --> B[FastAPI Backend]
        B --> C[PDF Loader extracts text]
        C --> D[Text Splitter creates chunks]
        D --> E[Embedding API creates vectors]
        E --> F[(ChromaDB Vector Store)]
    end

    %% Retrieval Flow
    subgraph Retrieval Pipeline
        G[User asks Question] --> H[FastAPI Backend]
        H --> I[Embed Question into Vector]
        I --> J[Similarity Search]
        F -.->|Return top 3 chunks| J
        J --> K[Construct Prompt + Context]
        K --> L[LLM Generates Answer]
        L --> M[Response + Citations to User]
    end
```

---

## 7. PROJECT ROADMAP

* **Phase 0 — Planning & Setup:** Environment configuration.
* **Phase 1 — Basic LLM Chat:** Direct API calls (no documents yet).
* **Phase 2 — UI/UX Implementation:** Building the web interface.
* **Phase 3 — Document Ingestion Pipeline:** Uploading, splitting, embedding.
* **Phase 4 — Core RAG:** Semantic search and answering from context.
* **Phase 5 — Citations:** Extracting metadata to prove answers.
* **Phase 6 — Agent & Tool Calling:** Making the AI smart enough to use calculators.

---

## 8. DETAILED TASK BREAKDOWN

### Phase 1 — Basic LLM Chat
* **Task:** Create a simple script that talks to OpenAI.
* **Why:** Verifies your API key works and you understand how LLMs accept prompts.
* **Implementation:** Install `openai` via pip. Write a Python script that sends a system prompt ("You are a helpful assistant") and a user prompt to `gpt-4o-mini`, then prints the response.
* **Expected Result:** A terminal script that replies to your questions.
* **Done When:** You can ask "What is the capital of France?" and it prints "Paris" in the terminal.

### Phase 2 — Setup Backend & Frontend
* **Task:** Set up FastAPI and serve a basic HTML page.
* **Why:** Web apps need a server to bridge the UI and the AI logic.
* **Implementation:** Create `main.py` with FastAPI. Use `StaticFiles` to serve an `index.html` containing a chat UI.
* **Expected Result:** Navigating to `http://localhost:8000` shows your chat interface.
* **Done When:** You can type a message in the browser, hit send, and the backend logs the message to the terminal.

### Phase 3 — Document Ingestion
* **Task:** Process uploaded PDFs and store them in ChromaDB.
* **Why:** The AI needs your data converted into a mathematical format (vectors) so it can search by meaning, not just keywords.
* **Implementation:** 
  1. Add an `/upload` endpoint to receive files.
  2. Use LangChain's `PyPDFLoader` to extract text.
  3. Use `RecursiveCharacterTextSplitter` (chunk size ~500 chars, overlap ~50 chars). 
  4. Pass chunks to OpenAI embeddings and save to ChromaDB.
* **Expected Result:** Uploading a PDF creates local database files in your project folder.
* **Done When:** You can successfully query ChromaDB directly in Python and see vector arrays.

### Phase 4 — Build RAG (Retrieval-Augmented Generation)
* **Task:** Search the database and feed results to the LLM.
* **Why:** This forces the LLM to read your document before answering.
* **Implementation:** 
  1. Create a `/chat` endpoint.
  2. Convert the user's question into an embedding.
  3. Query ChromaDB for the 3 most mathematically similar chunks.
  4. Combine the chunks and the user's question into a strict prompt: *"Answer using ONLY the following context..."*.
  5. Return the LLM response.
* **Expected Result:** The AI correctly answers questions based *only* on the uploaded PDF.
* **Done When:** The AI admits "I don't know" if you ask a question unrelated to the uploaded document.

### Phase 6 — Add an Agent
* **Task:** Implement LangChain Tool Calling.
* **Why:** Allows the AI to decide *how* to answer (e.g., using a calculator for math vs. searching the database for facts).
* **Implementation:** Wrap your RAG function into a LangChain `Tool`. Create a `Calculator` tool. Initialize an Agent and pass it the tools. Update the `/chat` endpoint to route questions through the Agent.
* **Expected Result:** The AI orchestrates multiple steps automatically.
* **Done When:** Asking "Search my notes for the cost of EC2, then multiply it by 24" results in the AI searching the DB, finding the number, using the calculator, and giving the final answer.

---

## 9. FOLDER STRUCTURE

```text
ai-knowledge-assistant/
├── frontend/
│   ├── index.html       # The chat UI
│   ├── style.css        # Styling
│   └── app.js           # Handles button clicks and API fetches
├── backend/
│   ├── main.py          # FastAPI application & routes
│   ├── rag_engine.py    # Chunking, embeddings, and ChromaDB logic
│   ├── agent.py         # LangChain agent and tools setup
│   └── config.py        # Loads environment variables
├── data/
│   ├── uploads/         # Temporary storage for uploaded PDFs
│   └── chromadb/        # Local vector database storage
├── .env                 # API Keys (DO NOT COMMIT THIS)
├── .gitignore           # Excludes .env and data/ from GitHub
├── requirements.txt     # Python dependencies
└── README.md            # Setup instructions
```
* **`rag_engine.py`**: Separates the complex AI logic from the web server logic.
* **`data/`**: Ignored by git so you don't accidentally publish private PDFs or huge database files.

---

## 10. DATA FLOW

**The User Journey: Asking a Question**
1. User types "What is RAG?" and clicks send.
2. `app.js` sends a POST request to `/chat`.
3. FastAPI receives the request and validates the text.
4. `rag_engine.py` converts "What is RAG?" into a vector array.
5. ChromaDB performs a similarity search, comparing the query vector against all document vectors.
6. ChromaDB returns the top 3 closest text chunks.
7. The Backend builds a super-prompt: combining the 3 chunks + the user question.
8. The OpenAI API processes the super-prompt and generates an answer.
9. FastAPI packages the answer and chunk metadata (citations) into a JSON response.
10. `app.js` updates the UI to show the final response.

---

## 11. API PLAN

| Method | Endpoint | Purpose | Request | Response | Auth |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/upload` | Ingest a new document | `multipart/form-data` (file) | `{ "message": "Document processed", "chunks": 42 }` | None (MVP) |
| `POST` | `/chat` | Ask the AI a question | `{ "query": "What is RAG?" }` | `{ "answer": "RAG is...", "sources": ["file.pdf - p.12"] }` | None (MVP) |

---

## 12. DATABASE DESIGN

For the MVP, a traditional relational database (SQL) is unnecessary. We only need a **Vector Database**.

**ChromaDB Collection:** `document_store`
* **ID:** `chunk_001` (Auto-generated unique identifier)
* **Embedding:** `[0.021, -0.182, 0.731, ...]` (1536 dimensions from OpenAI)
* **Document (Text):** *"RAG stands for Retrieval-Augmented Generation..."*
* **Metadata:** `{"source": "GenAI_Course.pdf", "page": 12}`

*Concept:* We store the metadata alongside the chunk so that when ChromaDB retrieves the text, it brings the filename and page number with it, allowing us to display citations.

---

## 13. AI/GENAI COMPONENT

* **Chunking Strategy:** 
  * Use `RecursiveCharacterTextSplitter`.
  * **Size:** 500 characters. **Overlap:** 50 characters. 
  * *Why:* If a crucial sentence sits on the boundary of a chunk, the 50-character overlap ensures it isn't cut in half, preserving its meaning.
* **Embeddings:** Convert the 500-character text blocks into numbers using OpenAI's embedding API.
* **Prompt Strategy (The RAG Guardrail):**
  ```text
  You are an expert assistant. Use ONLY the following Context to answer the Question.
  If the answer is not contained in the Context, say "I don't know based on the provided documents."
  Context: {retrieved_chunks}
  Question: {user_query}
  ```
* **Hallucination Mitigation:** Setting the LLM API `temperature` parameter to `0.0`. This forces the model to be deterministic and analytical, drastically reducing the chance it invents facts.

---

## 14. SECURITY

* **API Keys:** Store `OPENAI_API_KEY` in a `.env` file. Add `.env` to `.gitignore` immediately.
* **Input Validation:** Enforce that the `/upload` endpoint only accepts `.pdf` MIME types. Reject files larger than 10MB to prevent memory exhaustion.
* **Prompt Injection:** By strictly defining the system prompt structure, users cannot easily command the LLM to "ignore previous instructions."

---

## 15. TESTING STRATEGY

* **Unit Tests:** Write a script to test your chunking logic. Ensure a 1000-character string correctly splits into two overlapping pieces.
* **API Tests:** Use Postman or Thunder Client to send a PDF to `/upload` without touching the frontend.
* **AI/Edge Cases:**
  * *Test:* Ask a question unrelated to the document (e.g., "Who won the Super Bowl?"). 
  * *Pass Criteria:* The AI must refuse to answer, citing a lack of document context.
  * *Test:* Upload a PDF containing only images (no text).
  * *Pass Criteria:* The system should gracefully return an error: "No readable text found."

---

## 16. DEPLOYMENT PLAN

* **Local Development:** Run via `uvicorn backend.main:app --reload`.
* **Version Control:** Push to GitHub (ensure `.env` and database files are ignored).
* **Production Deployment:**
  * Use **Render.com** or **Railway.app** (free tiers are sufficient).
  * Deploy the FastAPI backend as a web service. The frontend HTML/JS is served directly by FastAPI.
  * **Environment Variables:** Manually paste your `OPENAI_API_KEY` into the deployment platform's dashboard settings.
  * *Note:* Because ChromaDB is file-based, deploying to a stateless server means your database resets on every deployment. For MVP, this is fine. For V2, migrate to Pinecone (Cloud Vector DB).

---

## 17. MVP VERSION

To avoid wasting time and getting overwhelmed, strictly adhere to this scope:

* **Build First (MVP):** Single-user system running locally. PDF text extraction, ChromaDB vector search, LLM answering, and citations. 
* **Build Later:** Agent tool-calling (Calculator/Web Search), React frontend, user accounts, chatting with multiple PDFs simultaneously.
* **Ignore for MVP:** OCR (reading text from images inside PDFs), cloud vector databases, payment gateways, and authentication.

---

## 18. FINAL MASTER CHECKLIST

- [ ] Install Python, Git, and create a virtual environment (`venv`).
- [ ] Create `.env` file, add OpenAI API key, and configure `.gitignore`.
- [ ] Write `main.py` and get FastAPI running on `localhost:8000`.
- [ ] Build basic frontend (`index.html` and `app.js`).
- [ ] Connect frontend to backend (test API routes).
- [ ] Implement `PyPDFLoader` to read uploaded PDFs.
- [ ] Implement text chunking and overlap logic.
- [ ] Initialize local ChromaDB and generate embeddings for chunks.
- [ ] Implement similarity search query logic.
- [ ] Construct the RAG prompt with retrieved context.
- [ ] Parse LLM response and display citations in the UI.
- [ ] ⚠️ **NEEDS DECISION:** Decide if you want to implement Agent tool-calling immediately, or deploy the core RAG system first. (Recommendation: Deploy RAG first).

---

## 19. RISKS & COMMON MISTAKES

* **Beginner Mistake:** Exposing API keys on GitHub.
  * *Prevention:* Run `git status` before committing. If you see `.env`, stop and fix your `.gitignore`.
* **Architecture Mistake:** Trying to send a 200-page PDF directly to the LLM.
  * *Prevention:* This causes "Context Window Exceeded" errors and costs heavily. Always use RAG (chunking and vector search) to filter down to the 3 most relevant paragraphs.
* **Technical Risk:** CORS (Cross-Origin Resource Sharing) blocking frontend requests to the backend.
  * *Prevention:* Use FastAPI's `CORSMiddleware` to allow `localhost` traffic.
* **AI Mistake:** Setting chunk overlap to zero.
  * *Prevention:* Without overlap, a sentence split across two chunks loses its meaning. Always set overlap to 10-15% of the chunk size.

---

## 20. LEARNING ROADMAP

* **Learn Before Implementation (Beginner):**
  * Basics of FastAPI (routing, accepting JSON/files).
  * Python environment variables (`dotenv`).
  * Basic HTML/JS `fetch()` logic.
* **Learn While Building (Intermediate):**
  * Vector math intuition (how text becomes numbers).
  * ChromaDB collections and similarity search parameters.
  * Prompt engineering (setting strict system instructions).
* **Learn After MVP (Advanced):**
  * LangChain ReAct Agents (how LLMs execute reasoning loops).
  * Cloud deployment of stateful AI applications.
  * Hybrid Search (combining keyword search with vector search).

---

## 21. DEFINITION OF DONE

The project is complete when:
1. You can launch the app with a single command (`uvicorn backend.main:app`).
2. You can upload a multi-page PDF through the web UI without errors.
3. You can ask a factual question and receive an accurate answer derived *only* from the text.
4. The answer includes a visible citation (e.g., `Source: Page 4`).
5. The code is structured cleanly into modules, fully commented, and pushed to GitHub with a professional `README.md` containing a system architecture diagram.

---

### NEXT STEP
**Action:** Create your project folder, set up your Python virtual environment, and install the core dependencies.
Run these commands in your terminal:
```bash
mkdir ai-knowledge-assistant
cd ai-knowledge-assistant
python -m venv venv
# On Mac/Linux: source venv/bin/activate
# On Windows: venv\Scripts\activate
pip install fastapi uvicorn python-multipart python-dotenv openai langchain chromadb pypdf
```
