import os
import uuid
import json
from typing import List, Dict, Any, Tuple, Generator
from pathlib import Path

from pypdf import PdfReader
import chromadb
from chromadb.config import Settings
import requests
from openai import OpenAI

from backend.config import (
    CHROMA_DIR,
    UPLOADS_DIR,
    API_KEY,
    PROVIDER,
    CHAT_MODEL,
    EMBEDDING_MODEL,
    OPENAI_API_KEY,
    OPENAI_CHAT_MODEL,
    OPENAI_EMBEDDING_MODEL,
    COLLECTION_NAME,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    TOP_K_RESULTS,
)


class RAGEngine:
    def __init__(self):
        self.chroma_client = chromadb.PersistentClient(
            path=str(CHROMA_DIR),
            settings=Settings(anonymized_telemetry=False)
        )
        self.collection = self.chroma_client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"description": f"AI Knowledge Assistant Document Chunks ({PROVIDER})"}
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
        """
        Extract text page-by-page from a PDF file.
        Returns a list of dicts: [{"text": str, "page": int, "source": str}]
        """
        reader = PdfReader(str(file_path))
        pages_content = []
        filename = file_path.name

        for page_idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            text = text.strip()
            if text:
                pages_content.append({
                    "text": text,
                    "page": page_idx,
                    "source": filename
                })

        return pages_content

    def split_text_into_chunks(
        self,
        pages_content: List[Dict[str, Any]],
        chunk_size: int = CHUNK_SIZE,
        chunk_overlap: int = CHUNK_OVERLAP
    ) -> List[Dict[str, Any]]:
        """
        Splits text from pages into overlapping chunks using recursive boundary logic
        (paragraphs -> sentences -> words -> characters).
        """
        chunks: List[Dict[str, Any]] = []

        separators = ["\n\n", "\n", ". ", " ", ""]

        def split_recursively(text: str, current_seps: List[str]) -> List[str]:
            if len(text) <= chunk_size:
                return [text] if text else []
            if not current_seps:
                # Direct slice fallback
                return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size - chunk_overlap)]

            sep = current_seps[0]
            remaining_seps = current_seps[1:]

            parts = text.split(sep)
            result = []
            current_chunk = ""

            for part in parts:
                candidate = (current_chunk + sep + part).strip() if current_chunk else part.strip()
                if len(candidate) <= chunk_size:
                    current_chunk = candidate
                else:
                    if current_chunk:
                        result.append(current_chunk)
                    if len(part) > chunk_size:
                        sub_parts = split_recursively(part, remaining_seps)
                        result.extend(sub_parts)
                        current_chunk = ""
                    else:
                        current_chunk = part.strip()

            if current_chunk:
                result.append(current_chunk)

            # Apply overlap across chunks
            overlapping_result = []
            for i, chunk in enumerate(result):
                if i > 0 and chunk_overlap > 0:
                    overlap_prefix = result[i - 1][-chunk_overlap:]
                    chunk = (overlap_prefix + " " + chunk).strip()
                overlapping_result.append(chunk)

            return overlapping_result

        for page_data in pages_content:
            page_text = page_data["text"]
            page_num = page_data["page"]
            source = page_data["source"]

            raw_chunks = split_recursively(page_text, separators)
            for idx, chunk in enumerate(raw_chunks):
                chunk = chunk.strip()
                if len(chunk) >= 20:  # Skip tiny meaningless fragments
                    chunks.append({
                        "text": chunk,
                        "source": source,
                        "page": page_num,
                        "chunk_index": idx
                    })

        return chunks

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Generates embeddings for a list of strings using active provider (Gemini or OpenAI)."""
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

        # OpenAI fallback
        client = self.get_openai_client()
        batch_size = 100
        all_embeddings: List[List[float]] = []

        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            response = client.embeddings.create(
                model=EMBEDDING_MODEL,
                input=batch
            )
            all_embeddings.extend([item.embedding for item in response.data])

        return all_embeddings

    def ingest_pdf(self, file_path: Path) -> Dict[str, Any]:
        """
        Full ingestion pipeline:
        1. Extract text from PDF
        2. Chunk text with overlap
        3. Create embeddings via OpenAI
        4. Store chunks and metadata in ChromaDB
        """
        pages = self.extract_text_from_pdf(file_path)
        if not pages:
            raise ValueError(
                f"No readable text found in '{file_path.name}'. "
                "The PDF may be scanned/image-only or password protected."
            )

        chunks = self.split_text_into_chunks(pages)
        if not chunks:
            raise ValueError(f"Could not extract sufficient text chunks from '{file_path.name}'.")

        # Prepare records for ChromaDB
        texts = [c["text"] for c in chunks]
        embeddings = self.generate_embeddings(texts)

        ids = [f"{c['source']}_p{c['page']}_{idx}_{uuid.uuid4().hex[:6]}" for idx, c in enumerate(chunks)]
        metadatas = [{"source": c["source"], "page": int(c["page"])} for c in chunks]

        self.collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas
        )

        return {
            "filename": file_path.name,
            "pages": len(pages),
            "chunks_created": len(chunks),
            "total_documents_in_db": self.collection.count()
        }

    def similarity_search(self, query: str, k: int = TOP_K_RESULTS) -> List[Dict[str, Any]]:
        """Performs vector search in ChromaDB."""
        count = self.collection.count()
        if count == 0:
            return []

        limit = min(k, count)
        query_embedding = self.generate_embeddings([query])[0]

        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=limit,
            include=["documents", "metadatas", "distances"]
        )

        matched_chunks = []
        if results and "documents" in results and results["documents"]:
            docs = results["documents"][0]
            metas = results["metadatas"][0] if "metadatas" in results else []
            distances = results["distances"][0] if "distances" in results else []

            for i in range(len(docs)):
                meta = metas[i] if i < len(metas) else {}
                matched_chunks.append({
                    "text": docs[i],
                    "source": meta.get("source", "Unknown Document"),
                    "page": meta.get("page", 1),
                    "score": distances[i] if i < len(distances) else None
                })

        return matched_chunks

    def answer_query(self, query: str, history: List[Dict[str, str]] = None, k: int = TOP_K_RESULTS) -> Dict[str, Any]:
        """
        Executes strict RAG pipeline with optional conversational history:
        1. Retrieve top-k context chunks
        2. Enforce guardrail prompt + previous turns
        3. Call LLM with temperature=0.0
        4. Return response with structured citations
        """
        retrieved_chunks = self.similarity_search(query, k=k)

        if not retrieved_chunks:
            return {
                "answer": "No documents have been uploaded yet or no matching context was found. Please upload a PDF first.",
                "sources": [],
                "chunks_used": 0
            }

        # Build context string
        context_parts = []
        citations = []
        seen_citations = set()

        for idx, chunk in enumerate(retrieved_chunks, start=1):
            source_info = f"{chunk['source']} (Page {chunk['page']})"
            context_parts.append(f"--- Document Source: {source_info} ---\n{chunk['text']}")

            citation_key = (chunk["source"], chunk["page"])
            if citation_key not in seen_citations:
                seen_citations.add(citation_key)
                citations.append({
                    "source": chunk["source"],
                    "page": chunk["page"],
                    "excerpt": chunk["text"][:160] + "..." if len(chunk["text"]) > 160 else chunk["text"]
                })

        combined_context = "\n\n".join(context_parts)

        # Build conversation history summary if present
        conversation_summary = []
        if history:
            for h in history[-6:]:
                role = "User" if h.get("role") == "user" else "Assistant"
                conversation_summary.append(f"{role}: {h.get('content', '')}")
        history_block = ("Previous Conversation History:\n" + "\n".join(conversation_summary) + "\n\n") if conversation_summary else ""

        # Strict RAG Guardrail prompt
        system_prompt = (
            "You are an expert AI Knowledge Assistant. Use ONLY the following Context to answer the Question.\n"
            "If the answer cannot be found in the Context, respond strictly with:\n"
            "\"I don't know based on the provided documents.\"\n"
            "Do NOT extrapolate, hallucinate, or rely on outside knowledge.\n"
            "Always be accurate, direct, and concise."
        )

        user_content = f"Context:\n{combined_context}\n\n{history_block}Question: {query}"

        if PROVIDER == "gemini":
            if not API_KEY:
                raise ValueError("Gemini API key is not configured in .env.")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:generateContent?key={API_KEY}"
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {"temperature": 0.0}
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
            messages.append({"role": "user", "content": f"Context:\n{combined_context}\n\nQuestion: {query}"})

            completion = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                temperature=0.0
            )
            answer = completion.choices[0].message.content or ""

        # If model answered that it doesn't know based on docs, omit source citations to avoid confusion
        if "I don't know based on the provided documents" in answer:
            citations = []

        return {
            "answer": answer,
            "sources": citations,
            "chunks_used": len(retrieved_chunks)
        }

    def stream_answer_query(
        self,
        query: str,
        history: List[Dict[str, str]] = None,
        k: int = TOP_K_RESULTS
    ) -> Generator[str, None, None]:
        """
        Streams answers token-by-token using Server-Sent Events (SSE).
        Yields events:
        - data: {"type": "sources", "sources": [...]}
        - data: {"type": "token", "content": "..."}
        - data: {"type": "done"}
        """
        retrieved_chunks = self.similarity_search(query, k=k)

        if not retrieved_chunks:
            msg = "No documents have been uploaded yet or no matching context was found. Please upload a PDF first."
            yield f"data: {json.dumps({'type': 'token', 'content': msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return

        context_parts = []
        citations = []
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
                    "excerpt": chunk["text"][:160] + "..." if len(chunk["text"]) > 160 else chunk["text"]
                })

        # Yield citations first
        yield f"data: {json.dumps({'type': 'sources', 'sources': citations})}\n\n"

        combined_context = "\n\n".join(context_parts)
        conversation_summary = []
        if history:
            for h in history[-6:]:
                role = "User" if h.get("role") == "user" else "Assistant"
                conversation_summary.append(f"{role}: {h.get('content', '')}")
        history_block = ("Previous Conversation History:\n" + "\n".join(conversation_summary) + "\n\n") if conversation_summary else ""

        system_prompt = (
            "You are an expert AI Knowledge Assistant. Use ONLY the following Context to answer the Question.\n"
            "If the answer cannot be found in the Context, respond strictly with:\n"
            "\"I don't know based on the provided documents.\"\n"
            "Do NOT extrapolate, hallucinate, or rely on outside knowledge.\n"
            "Always be accurate, direct, and concise."
        )
        user_content = f"Context:\n{combined_context}\n\n{history_block}Question: {query}"

        if PROVIDER == "gemini":
            if not API_KEY:
                yield f"data: {json.dumps({'type': 'token', 'content': 'Error: Gemini API key is missing.'})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:streamGenerateContent?key={API_KEY}&alt=sse"
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {"temperature": 0.0}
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
            messages.append({"role": "user", "content": f"Context:\n{combined_context}\n\nQuestion: {query}"})

            stream = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                temperature=0.0,
                stream=True
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices and chunk.choices[0].delta else ""
                if delta:
                    yield f"data: {json.dumps({'type': 'token', 'content': delta})}\n\n"

        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    def delete_document(self, filename: str) -> Dict[str, Any]:
        """Deletes all chunks belonging to a document from ChromaDB and removes cached file."""
        count_before = self.collection.count()

        # Delete matching chunks in ChromaDB
        try:
            self.collection.delete(where={"source": filename})
        except Exception:
            all_records = self.collection.get(where={"source": filename})
            if all_records and all_records.get("ids"):
                self.collection.delete(ids=all_records["ids"])

        # Delete physical file in uploads
        file_path = UPLOADS_DIR / filename
        if file_path.exists():
            try:
                file_path.unlink()
            except Exception:
                pass

        count_after = self.collection.count()
        deleted_chunks = count_before - count_after

        return {
            "message": f"Successfully removed '{filename}' and purged {deleted_chunks} chunks.",
            "filename": filename,
            "deleted_chunks": deleted_chunks,
            "remaining_total_chunks": count_after
        }

    def list_documents(self) -> Dict[str, Any]:
        """Returns details on currently indexed documents and chunk statistics."""
        count = self.collection.count()
        if count == 0:
            return {"total_chunks": 0, "documents": []}

        data = self.collection.get(include=["metadatas"])
        docs_summary: Dict[str, Dict[str, Any]] = {}

        if data and "metadatas" in data and data["metadatas"]:
            for meta in data["metadatas"]:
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
                "total_chunks": item["chunks"]
            }
            for item in docs_summary.values()
        ]

        return {
            "total_chunks": count,
            "documents": documents_list
        }

    def reset_collection(self) -> Dict[str, Any]:
        """Clears all embeddings and chunks from ChromaDB."""
        self.chroma_client.delete_collection(COLLECTION_NAME)
        self.collection = self.chroma_client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"description": "AI Knowledge Assistant Document Chunks"}
        )
        return {"message": "Knowledge base successfully reset."}


# Global singleton instance
rag_engine = RAGEngine()
