import csv
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple

import chromadb
from chromadb.config import Settings
import docx
from openai import OpenAI
from pypdf import PdfReader
from rank_bm25 import BM25Okapi
import requests

from backend.config import (
    API_KEY,
    CHAT_MODEL,
    CHROMA_DIR,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    COLLECTION_NAME,
    EMBEDDING_MODEL,
    PROVIDER,
    SUPPORTED_EXTENSIONS,
    TOP_K_RESULTS,
    UPLOADS_DIR,
)

_TOKEN_RE = re.compile(r"\w+")
_RRF_K = 60


def _tokenize(text: str) -> List[str]:
    """Lowercase alphanumeric tokenizer for BM25 lexical matching."""
    return _TOKEN_RE.findall((text or "").lower())


def _safe_user_key(user_id: str) -> str:
    """Sanitize user_id for filesystem directory naming."""
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]", "_", (user_id or "local").strip())
    return cleaned or "local"


def get_user_uploads_dir(user_id: str = "local") -> Path:
    """Return the upload directory scoped to a user (root UPLOADS_DIR for local)."""
    if not user_id or user_id == "local":
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        return UPLOADS_DIR
    user_dir = UPLOADS_DIR / _safe_user_key(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    return user_dir


class RAGEngine:
    def __init__(self):
        self.chroma_client = chromadb.PersistentClient(
            path=str(CHROMA_DIR),
            settings=Settings(anonymized_telemetry=False),
        )
        self.collection = self.chroma_client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"description": f"AI Knowledge Assistant Document Chunks ({PROVIDER})"},
        )

    def get_openai_client(self) -> OpenAI:
        api_key = API_KEY or os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key or api_key == "your_openai_api_key_here":
            raise ValueError(
                "API key is missing or not configured. "
                "Please add a valid API key to your .env file."
            )
        return OpenAI(api_key=api_key)

    def extract_text_from_pdf(self, file_path: Path) -> List[Dict[str, Any]]:
        """Extract text page-by-page from a PDF file."""
        reader = PdfReader(str(file_path))
        pages_content: List[Dict[str, Any]] = []
        filename = file_path.name

        for page_idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages_content.append({
                    "text": text,
                    "page": page_idx,
                    "source": filename,
                })

        return pages_content

    def _paginate_sections(
        self, blocks: List[str], filename: str, chars_per_page: int = 2500
    ) -> List[Dict[str, Any]]:
        """Group text blocks from non-paginated formats into logical pages for citations."""
        pages: List[Dict[str, Any]] = []
        current: List[str] = []
        current_len = 0
        page_num = 1

        for block in blocks:
            cleaned = block.strip()
            if not cleaned:
                continue
            if current and current_len + len(cleaned) > chars_per_page:
                pages.append({
                    "text": "\n\n".join(current),
                    "page": page_num,
                    "source": filename,
                })
                page_num += 1
                current = [cleaned]
                current_len = len(cleaned)
            else:
                current.append(cleaned)
                current_len += len(cleaned)

        if current:
            pages.append({
                "text": "\n\n".join(current),
                "page": page_num,
                "source": filename,
            })

        return pages

    def extract_text_from_file(self, file_path: Path) -> List[Dict[str, Any]]:
        """
        Extract structured text segments with page/section numbers from:
        .pdf, .txt, .md, .csv, .docx
        """
        ext = file_path.suffix.lower()
        filename = file_path.name

        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file format '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            )

        if ext == ".pdf":
            return self.extract_text_from_pdf(file_path)

        if ext in {".txt", ".md"}:
            raw_text = file_path.read_text(encoding="utf-8", errors="replace").strip()
            if not raw_text:
                return []
            blocks = re.split(r"\n{2,}", raw_text)
            return self._paginate_sections(blocks, filename)

        if ext == ".csv":
            rows_text: List[str] = []
            with file_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
                reader = csv.reader(f)
                rows = list(reader)
            if not rows:
                return []
            headers = [h.strip() for h in rows[0]]
            for idx, row in enumerate(rows[1:], start=1):
                if not any(cell.strip() for cell in row):
                    continue
                pairs = []
                for col_idx, val in enumerate(row):
                    key = headers[col_idx] if col_idx < len(headers) and headers[col_idx] else f"col_{col_idx + 1}"
                    pairs.append(f"{key}: {val.strip()}")
                rows_text.append(f"Row {idx}: " + " | ".join(pairs))
            if not rows_text and headers:
                rows_text.append("Headers: " + " | ".join(headers))
            return self._paginate_sections(rows_text, filename)

        if ext == ".docx":
            document = docx.Document(str(file_path))
            blocks: List[str] = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                    if any(cells):
                        blocks.append(" | ".join(cells))
            return self._paginate_sections(blocks, filename)

        return []

    def split_text_into_chunks(
        self,
        pages_content: List[Dict[str, Any]],
        chunk_size: int = CHUNK_SIZE,
        chunk_overlap: int = CHUNK_OVERLAP,
    ) -> List[Dict[str, Any]]:
        """
        Split text from pages into overlapping chunks using recursive boundary logic
        (paragraphs -> sentences -> words -> characters) with word-aligned overlap.
        """
        chunks: List[Dict[str, Any]] = []
        separators = ["\n\n", "\n", ". ", " ", ""]

        def _word_aligned_overlap(prev_text: str) -> str:
            if chunk_overlap <= 0 or not prev_text:
                return ""
            if len(prev_text) <= chunk_overlap:
                return prev_text.strip()
            tail = prev_text[-chunk_overlap:]
            # Avoid slicing the leading word in half unless the tail is a single token
            if not prev_text[-chunk_overlap - 1].isspace() and " " in tail:
                tail = tail.split(" ", 1)[1]
            return tail.strip()

        def split_recursively(text: str, current_seps: List[str]) -> List[str]:
            if len(text) <= chunk_size:
                return [text] if text else []
            if not current_seps:
                step = max(1, chunk_size - chunk_overlap)
                return [text[i:i + chunk_size] for i in range(0, len(text), step)]

            sep = current_seps[0]
            remaining_seps = current_seps[1:]

            parts = text.split(sep) if sep else list(text)
            result: List[str] = []
            current_chunk = ""

            for part in parts:
                candidate = (current_chunk + sep + part).strip() if current_chunk else part.strip()
                if len(candidate) <= chunk_size:
                    current_chunk = candidate
                else:
                    if current_chunk:
                        result.append(current_chunk)
                    if len(part) > chunk_size:
                        result.extend(split_recursively(part, remaining_seps))
                        current_chunk = ""
                    else:
                        current_chunk = part.strip()

            if current_chunk:
                result.append(current_chunk)

            overlapping_result: List[str] = []
            for i, chunk in enumerate(result):
                if i > 0 and chunk_overlap > 0:
                    prefix = _word_aligned_overlap(result[i - 1])
                    if prefix and len(prefix) + 1 + len(chunk) <= chunk_size + chunk_overlap:
                        chunk = f"{prefix} {chunk}".strip()
                overlapping_result.append(chunk)

            return overlapping_result

        for page_data in pages_content:
            page_text = page_data["text"]
            page_num = page_data["page"]
            source = page_data["source"]

            raw_chunks = split_recursively(page_text, separators)
            for idx, chunk in enumerate(raw_chunks):
                chunk = chunk.strip()
                if len(chunk) >= 20:
                    chunks.append({
                        "text": chunk,
                        "source": source,
                        "page": page_num,
                        "chunk_index": idx,
                    })

        return chunks

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for a list of strings using active provider (Gemini or OpenAI)."""
        if not texts:
            return []

        if PROVIDER == "gemini":
            if not API_KEY:
                raise ValueError("Gemini API key is not configured in .env.")
            batch_size = 50
            all_embeddings: List[List[float]] = []
            for i in range(0, len(texts), batch_size):
                batch = texts[i:i + batch_size]
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{EMBEDDING_MODEL}:batchEmbedContents?key={API_KEY}"
                payload = {
                    "requests": [
                        {"model": f"models/{EMBEDDING_MODEL}", "content": {"parts": [{"text": t}]}}
                        for t in batch
                    ]
                }
                resp = requests.post(url, json=payload, timeout=30)
                if resp.status_code != 200:
                    raise ValueError(f"Gemini embedding failed ({resp.status_code}): {resp.text}")
                data = resp.json()
                all_embeddings.extend([item["values"] for item in data.get("embeddings", [])])
            return all_embeddings

        client = self.get_openai_client()
        batch_size = 100
        all_embeddings: List[List[float]] = []

        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            response = client.embeddings.create(model=EMBEDDING_MODEL, input=batch)
            all_embeddings.extend([item.embedding for item in response.data])

        return all_embeddings

    def ingest_document(self, file_path: Path, user_id: str = "local") -> Dict[str, Any]:
        """
        Full ingestion pipeline for supported documents:
        1. Extract text from file
        2. Chunk text with word-boundary overlap
        3. Compute embeddings
        4. Store chunks + user_id metadata in ChromaDB
        """
        pages = self.extract_text_from_file(file_path)
        if not pages:
            raise ValueError(
                f"No readable text found in '{file_path.name}'. "
                "The file may be empty, scanned/image-only, or password protected."
            )

        chunks = self.split_text_into_chunks(pages)
        if not chunks:
            raise ValueError(f"Could not extract sufficient text chunks from '{file_path.name}'.")

        texts = [c["text"] for c in chunks]
        embeddings = self.generate_embeddings(texts)

        uid_prefix = _safe_user_key(user_id)
        ids = [f"{uid_prefix}_{c['source']}_p{c['page']}_{idx}_{uuid.uuid4().hex[:6]}" for idx, c in enumerate(chunks)]
        metadatas = [
            {
                "source": c["source"],
                "page": int(c["page"]),
                "user_id": user_id,
                "chunk_index": int(c["chunk_index"]),
            }
            for c in chunks
        ]

        self.collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )

        user_docs = self.list_documents(user_id=user_id)
        return {
            "filename": file_path.name,
            "pages": len(pages),
            "chunks_created": len(chunks),
            "total_documents_in_db": user_docs["total_chunks"],
        }

    def ingest_pdf(self, file_path: Path, user_id: str = "local") -> Dict[str, Any]:
        """Backward-compatible alias for ingest_document."""
        return self.ingest_document(file_path, user_id=user_id)

    def _get_user_records(self, user_id: str = "local") -> Tuple[List[str], List[str], List[Dict[str, Any]]]:
        """Fetch all chunk IDs, texts, and metadatas scoped to user_id."""
        if self.collection.count() == 0:
            return [], [], []

        if user_id != "local":
            data = self.collection.get(where={"user_id": user_id}, include=["documents", "metadatas"])
            return (
                data.get("ids") or [],
                data.get("documents") or [],
                data.get("metadatas") or [],
            )

        # Local workspace: include explicit user_id='local' AND legacy chunks without user_id
        data = self.collection.get(include=["documents", "metadatas"])
        ids: List[str] = []
        docs: List[str] = []
        metas: List[Dict[str, Any]] = []
        for cid, doc, meta in zip(
            data.get("ids") or [],
            data.get("documents") or [],
            data.get("metadatas") or [],
        ):
            meta_dict = meta or {}
            if meta_dict.get("user_id", "local") == "local":
                ids.append(cid)
                docs.append(doc)
                metas.append(meta_dict)
        return ids, docs, metas

    def similarity_search(
        self, query: str, k: int = TOP_K_RESULTS, user_id: str = "local"
    ) -> List[Dict[str, Any]]:
        """
        Hybrid retrieval combining ChromaDB dense vector search and BM25 lexical matching
        fused via Reciprocal Rank Fusion (RRF), strictly scoped to user_id.
        """
        user_ids, user_docs, user_metas = self._get_user_records(user_id=user_id)
        if not user_ids:
            return []

        candidate_limit = min(max(k * 3, 10), len(user_ids))

        # 1. Dense semantic search
        dense_ranks: Dict[str, int] = {}
        try:
            query_embedding = self.generate_embeddings([query])[0]
            query_kwargs: Dict[str, Any] = {
                "query_embeddings": [query_embedding],
                "n_results": candidate_limit if user_id != "local" else min(self.collection.count(), max(candidate_limit * 2, 20)),
                "include": ["distances", "metadatas"],
            }
            if user_id != "local":
                query_kwargs["where"] = {"user_id": user_id}

            results = self.collection.query(**query_kwargs)
            if results and results.get("ids") and results["ids"][0]:
                rank = 1
                for cid, meta in zip(results["ids"][0], results.get("metadatas", [[]])[0]):
                    if user_id == "local" and (meta or {}).get("user_id", "local") != "local":
                        continue
                    dense_ranks[cid] = rank
                    rank += 1
                    if rank > candidate_limit:
                        break
        except Exception:
            # Allow BM25 lexical search to still serve results if embedding lookup fails
            pass

        # 2. BM25 lexical search over the user's chunks
        bm25_ranks: Dict[str, int] = {}
        query_tokens = _tokenize(query)
        if query_tokens:
            tokenized_corpus = [_tokenize(doc) for doc in user_docs]
            bm25 = BM25Okapi(tokenized_corpus)
            scores = bm25.get_scores(query_tokens)
            scored_indices = sorted(
                (i for i, s in enumerate(scores) if s > 0),
                key=lambda i: scores[i],
                reverse=True,
            )[:candidate_limit]
            for rank, idx in enumerate(scored_indices, start=1):
                bm25_ranks[user_ids[idx]] = rank

        # 3. Reciprocal Rank Fusion (RRF)
        record_by_id = {
            cid: {"text": doc, "meta": meta}
            for cid, doc, meta in zip(user_ids, user_docs, user_metas)
        }
        candidate_ids = set(dense_ranks.keys()) | set(bm25_ranks.keys())
        if not candidate_ids:
            return []

        fused: List[Tuple[str, float]] = []
        for cid in candidate_ids:
            rrf_score = 0.0
            if cid in dense_ranks:
                rrf_score += 1.0 / (_RRF_K + dense_ranks[cid])
            if cid in bm25_ranks:
                rrf_score += 1.0 / (_RRF_K + bm25_ranks[cid])
            fused.append((cid, rrf_score))

        fused.sort(key=lambda item: item[1], reverse=True)

        matched_chunks: List[Dict[str, Any]] = []
        for cid, rrf_score in fused[:k]:
            rec = record_by_id[cid]
            meta = rec["meta"]
            matched_chunks.append({
                "text": rec["text"],
                "source": meta.get("source", "Unknown Document"),
                "page": meta.get("page", 1),
                "score": round(rrf_score, 6),
            })

        return matched_chunks

    def _prepare_rag_prompt(
        self,
        query: str,
        retrieved_chunks: List[Dict[str, Any]],
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Tuple[str, str, List[Dict[str, Any]]]:
        """Build system prompt, user content with context/history, and deduplicated citations."""
        context_parts: List[str] = []
        citations: List[Dict[str, Any]] = []
        seen_citations = set()

        for chunk in retrieved_chunks:
            source_info = f"{chunk['source']} (Page {chunk['page']})"
            context_parts.append(f"--- Document Source: {source_info} ---\n{chunk['text']}")

            citation_key = (chunk["source"], chunk["page"])
            if citation_key not in seen_citations:
                seen_citations.add(citation_key)
                citations.append({
                    "source": chunk["source"],
                    "page": chunk["page"],
                    "excerpt": chunk["text"][:160] + "..." if len(chunk["text"]) > 160 else chunk["text"],
                })

        combined_context = "\n\n".join(context_parts)

        conversation_summary: List[str] = []
        if history:
            for h in history[-6:]:
                role = "User" if h.get("role") == "user" else "Assistant"
                conversation_summary.append(f"{role}: {h.get('content', '')}")
        history_block = (
            "Previous Conversation History:\n" + "\n".join(conversation_summary) + "\n\n"
            if conversation_summary
            else ""
        )

        system_prompt = (
            "You are an expert AI Knowledge Assistant. Use ONLY the following Context to answer the Question.\n"
            "If the answer cannot be found in the Context, respond strictly with:\n"
            "\"I don't know based on the provided documents.\"\n"
            "Do NOT extrapolate, hallucinate, or rely on outside knowledge.\n"
            "Always be accurate, direct, and concise."
        )
        user_content = f"Context:\n{combined_context}\n\n{history_block}Question: {query}"
        return system_prompt, user_content, citations

    def answer_query(
        self,
        query: str,
        history: Optional[List[Dict[str, str]]] = None,
        k: int = TOP_K_RESULTS,
        user_id: str = "local",
    ) -> Dict[str, Any]:
        """Execute strict RAG pipeline with hybrid retrieval, guardrails, and citations."""
        retrieved_chunks = self.similarity_search(query, k=k, user_id=user_id)

        if not retrieved_chunks:
            return {
                "answer": "No documents have been uploaded yet or no matching context was found. Please upload a document first.",
                "sources": [],
                "chunks_used": 0,
            }

        system_prompt, user_content, citations = self._prepare_rag_prompt(query, retrieved_chunks, history)

        if PROVIDER == "gemini":
            if not API_KEY:
                raise ValueError("Gemini API key is not configured in .env.")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:generateContent?key={API_KEY}"
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {"temperature": 0.0},
            }
            resp = requests.post(url, json=payload, timeout=45)
            if resp.status_code != 200:
                raise ValueError(f"Gemini generation failed ({resp.status_code}): {resp.text}")
            gemini_data = resp.json()
            candidates = gemini_data.get("candidates", [])
            if candidates and "content" in candidates[0] and "parts" in candidates[0]["content"]:
                answer = candidates[0]["content"]["parts"][0].get("text", "")
            else:
                answer = "No response generated by model."
        else:
            client = self.get_openai_client()
            messages = [{"role": "system", "content": system_prompt}]
            if history:
                for h in history[-6:]:
                    messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
            combined_ctx_only = user_content.split("Question: ")[0]
            messages.append({"role": "user", "content": f"{combined_ctx_only}Question: {query}"})

            completion = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                temperature=0.0,
            )
            answer = completion.choices[0].message.content or ""

        if "I don't know based on the provided documents" in answer:
            citations = []

        return {
            "answer": answer,
            "sources": citations,
            "chunks_used": len(retrieved_chunks),
        }

    def stream_answer_query(
        self,
        query: str,
        history: Optional[List[Dict[str, str]]] = None,
        k: int = TOP_K_RESULTS,
        user_id: str = "local",
    ) -> Generator[str, None, None]:
        """Stream answers token-by-token using Server-Sent Events (SSE)."""
        retrieved_chunks = self.similarity_search(query, k=k, user_id=user_id)

        if not retrieved_chunks:
            msg = "No documents have been uploaded yet or no matching context was found. Please upload a document first."
            yield f"data: {json.dumps({'type': 'token', 'content': msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return

        system_prompt, user_content, citations = self._prepare_rag_prompt(query, retrieved_chunks, history)
        yield f"data: {json.dumps({'type': 'sources', 'sources': citations})}\n\n"

        if PROVIDER == "gemini":
            if not API_KEY:
                yield f"data: {json.dumps({'type': 'token', 'content': 'Error: Gemini API key is missing.'})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:streamGenerateContent?key={API_KEY}&alt=sse"
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {"temperature": 0.0},
            }

            resp = requests.post(url, json=payload, stream=True, timeout=60)
            if resp.status_code != 200:
                yield f"data: {json.dumps({'type': 'token', 'content': f'Streaming error ({resp.status_code}): {resp.text}'})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            for line in resp.iter_lines():
                if line:
                    line_str = line.decode("utf-8")
                    if line_str.startswith("data: "):
                        try:
                            chunk_json = json.loads(line_str[6:])
                            cands = chunk_json.get("candidates", [])
                            if cands and "content" in cands[0] and "parts" in cands[0]["content"]:
                                text_piece = cands[0]["content"]["parts"][0].get("text", "")
                                if text_piece:
                                    yield f"data: {json.dumps({'type': 'token', 'content': text_piece})}\n\n"
                        except Exception:
                            pass
        else:
            client = self.get_openai_client()
            messages = [{"role": "system", "content": system_prompt}]
            if history:
                for h in history[-6:]:
                    messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
            combined_ctx_only = user_content.split("Question: ")[0]
            messages.append({"role": "user", "content": f"{combined_ctx_only}Question: {query}"})

            stream = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                temperature=0.0,
                stream=True,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices and chunk.choices[0].delta else ""
                if delta:
                    yield f"data: {json.dumps({'type': 'token', 'content': delta})}\n\n"

        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    def delete_document(self, filename: str, user_id: str = "local") -> Dict[str, Any]:
        """Delete all chunks belonging to filename & user_id from ChromaDB and disk."""
        safe_name = Path(filename).name
        ids, _, metas = self._get_user_records(user_id=user_id)
        target_ids = [
            cid for cid, meta in zip(ids, metas)
            if meta.get("source") == safe_name
        ]

        if target_ids:
            self.collection.delete(ids=target_ids)

        file_path = get_user_uploads_dir(user_id) / safe_name
        if file_path.exists() and file_path.is_file():
            try:
                file_path.unlink()
            except Exception:
                pass

        remaining = self.list_documents(user_id=user_id)["total_chunks"]
        deleted_chunks = len(target_ids)

        return {
            "message": f"Successfully removed '{safe_name}' and purged {deleted_chunks} chunks.",
            "filename": safe_name,
            "deleted_chunks": deleted_chunks,
            "remaining_total_chunks": remaining,
        }

    def list_documents(self, user_id: str = "local") -> Dict[str, Any]:
        """Return currently indexed documents and chunk statistics scoped to user_id."""
        ids, _, metas = self._get_user_records(user_id=user_id)
        if not ids:
            return {"total_chunks": 0, "documents": []}

        docs_summary: Dict[str, Dict[str, Any]] = {}
        for meta in metas:
            src = meta.get("source", "Unknown")
            page = meta.get("page", 1)
            if src not in docs_summary:
                docs_summary[src] = {"filename": src, "pages": set(), "chunks": 0}
            docs_summary[src]["pages"].add(page)
            docs_summary[src]["chunks"] += 1

        documents_list = [
            {
                "filename": item["filename"],
                "total_pages": len(item["pages"]),
                "total_chunks": item["chunks"],
            }
            for item in docs_summary.values()
        ]

        return {
            "total_chunks": len(ids),
            "documents": documents_list,
        }

    def reset_collection(self, user_id: str = "local") -> Dict[str, Any]:
        """Clear all embeddings and chunks belonging to user_id."""
        ids, _, _ = self._get_user_records(user_id=user_id)
        if ids:
            self.collection.delete(ids=ids)
        return {"message": "Knowledge base successfully reset."}


# Global singleton instance
rag_engine = RAGEngine()
