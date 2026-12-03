import ast
import json
import operator
from typing import Any, Dict, Generator, List, Optional, Tuple
import requests

from backend.config import API_KEY, CHAT_MODEL, PROVIDER, TOP_K_RESULTS
from backend.rag_engine import rag_engine


def safe_calculate(expression: str) -> str:
    """
    Safely evaluate arithmetic expressions without using dangerous eval().
    Supports +, -, *, /, //, %, **, parentheses, and basic numbers.
    """
    operators = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }

    cleaned = expression.replace(" ", "").replace("x", "*").replace("X", "*")

    def eval_node(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp):
            left = eval_node(node.left)
            right = eval_node(node.right)
            op_type = type(node.op)
            if op_type in operators:
                return operators[op_type](left, right)
            raise ValueError(f"Unsupported operator: {op_type.__name__}")
        if isinstance(node, ast.UnaryOp):
            operand = eval_node(node.operand)
            op_type = type(node.op)
            if op_type in operators:
                return operators[op_type](operand)
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
        raise ValueError("Expression contains invalid syntax or non-numeric operations.")

    try:
        parsed = ast.parse(cleaned, mode="eval")
        res = eval_node(parsed.body)
        if isinstance(res, float):
            res = round(res, 6)
            if res.is_integer():
                res = int(res)
        return str(res)
    except Exception as e:
        return f"Calculation Error: {str(e)}"


class AIAgent:
    """
    Intelligent Agent capable of tool calling:
    1. document_search: queries hybrid ChromaDB + BM25 knowledge base scoped to user_id.
    2. calculator: executes safe AST-based mathematical operations.
    Supports both Google Gemini and OpenAI providers with live SSE streaming.
    """

    def __init__(self):
        self.openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": "document_search",
                    "description": "Searches the uploaded document knowledge base for specific facts, numbers, or details.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "The search query to look up inside the documents.",
                            }
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "calculator",
                    "description": "Performs mathematical arithmetic calculation on numeric expressions (e.g. '0.04 * 24', '1500 / 12').",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "expression": {
                                "type": "string",
                                "description": "The arithmetic expression to evaluate, such as '12.5 * 24' or '(100 + 50) * 0.18'.",
                            }
                        },
                        "required": ["expression"],
                    },
                },
            },
        ]

        self.gemini_tools = [
            {
                "function_declarations": [
                    {
                        "name": "document_search",
                        "description": "Searches the uploaded document knowledge base for specific facts, numbers, or details.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "query": {
                                    "type": "STRING",
                                    "description": "The search query to look up inside the documents.",
                                }
                            },
                            "required": ["query"],
                        },
                    },
                    {
                        "name": "calculator",
                        "description": "Performs mathematical arithmetic calculation on numeric expressions.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "expression": {
                                    "type": "STRING",
                                    "description": "The arithmetic expression to evaluate, e.g. '0.04 * 24'.",
                                }
                            },
                            "required": ["expression"],
                        },
                    },
                ]
            }
        ]

        self.system_instruction = (
            "You are an AI Agent with access to tools. "
            "When answering questions about the user's uploaded documents, ALWAYS use the 'document_search' tool. "
            "When any mathematical or financial calculation is required, ALWAYS use the 'calculator' tool. "
            "If the document_search yields no information or the documents do not contain the answer, "
            "state clearly that the information is not in the documents. "
            "Provide clear, well-structured, and helpful answers."
        )

    def _run_tool(
        self,
        fn_name: str,
        fn_args: Dict[str, Any],
        user_query: str,
        user_id: str,
        collected_citations: List[Dict[str, Any]],
        seen_citations: set,
    ) -> Tuple[str, str]:
        """Execute a tool call and return (status_message, tool_result)."""
        if fn_name == "document_search":
            search_query = fn_args.get("query", user_query)
            status_msg = f"Searching documents for \"{search_query}\"..."
            chunks = rag_engine.similarity_search(search_query, k=TOP_K_RESULTS, user_id=user_id)
            if chunks:
                context_pieces = []
                for ch in chunks:
                    context_pieces.append(f"[{ch['source']} - Page {ch['page']}]: {ch['text']}")
                    key = (ch["source"], ch["page"])
                    if key not in seen_citations:
                        seen_citations.add(key)
                        collected_citations.append({
                            "source": ch["source"],
                            "page": ch["page"],
                            "excerpt": ch["text"][:160] + "..." if len(ch["text"]) > 160 else ch["text"],
                        })
                return status_msg, "\n\n".join(context_pieces)
            return status_msg, "No relevant context found in documents."

        if fn_name == "calculator":
            expr = str(fn_args.get("expression", ""))
            return f"Calculating \"{expr}\"...", safe_calculate(expr)

        return f"Running {fn_name}...", f"Unknown tool: {fn_name}"

    def _parse_tool_args(self, raw_args: str) -> Dict[str, Any]:
        if not raw_args:
            return {}
        try:
            return json.loads(raw_args)
        except Exception:
            try:
                parsed = ast.literal_eval(raw_args)
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

    def _execute_gemini(
        self, user_query: str, history: Optional[List[Dict[str, str]]] = None, user_id: str = "local"
    ) -> Dict[str, Any]:
        if not API_KEY:
            raise ValueError("Gemini API key is not configured in .env.")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:generateContent?key={API_KEY}"
        contents = []
        if history:
            for h in history[-4:]:
                role = "user" if h.get("role") == "user" else "model"
                contents.append({"role": role, "parts": [{"text": h.get("content", "")}]})
        contents.append({"role": "user", "parts": [{"text": user_query}]})

        collected_citations: List[Dict[str, Any]] = []
        seen_citations = set()
        max_iterations = 5

        for _ in range(max_iterations):
            payload = {
                "system_instruction": {"parts": [{"text": self.system_instruction}]},
                "contents": contents,
                "tools": self.gemini_tools,
            }
            resp = requests.post(url, json=payload, timeout=45)
            if resp.status_code != 200:
                raise ValueError(f"Gemini agent call failed ({resp.status_code}): {resp.text}")

            data = resp.json()
            candidates = data.get("candidates", [])
            if not candidates:
                break

            model_content = candidates[0].get("content", {})
            parts = model_content.get("parts", [])
            fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]

            if not fn_calls:
                text_answer = "".join([p.get("text", "") for p in parts if "text" in p])
                return {
                    "answer": text_answer,
                    "sources": collected_citations,
                    "agent_used": True,
                }

            contents.append(model_content)
            response_parts = []
            for fn_call in fn_calls:
                fn_name = fn_call.get("name", "")
                fn_args = fn_call.get("args", {})
                _, tool_result = self._run_tool(
                    fn_name, fn_args, user_query, user_id, collected_citations, seen_citations
                )
                response_parts.append({
                    "functionResponse": {
                        "name": fn_name,
                        "response": {"result": tool_result},
                    }
                })
            contents.append({"role": "user", "parts": response_parts})

        return {
            "answer": "Agent reached maximum reasoning steps.",
            "sources": collected_citations,
            "agent_used": True,
        }

    def _execute_openai(
        self, user_query: str, history: Optional[List[Dict[str, str]]] = None, user_id: str = "local"
    ) -> Dict[str, Any]:
        client = rag_engine.get_openai_client()
        messages: List[Dict[str, Any]] = [{"role": "system", "content": self.system_instruction}]
        if history:
            for h in history[-4:]:
                messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
        messages.append({"role": "user", "content": user_query})

        collected_citations: List[Dict[str, Any]] = []
        seen_citations = set()
        max_iterations = 5

        for _ in range(max_iterations):
            response = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                tools=self.openai_tools,
                tool_choice="auto",
                temperature=0.0,
            )

            msg = response.choices[0].message
            tool_calls = msg.tool_calls

            if not tool_calls:
                return {
                    "answer": msg.content or "",
                    "sources": collected_citations,
                    "agent_used": True,
                }

            messages.append(msg)
            for tool_call in tool_calls:
                fn_name = tool_call.function.name
                args = self._parse_tool_args(tool_call.function.arguments)
                _, tool_result = self._run_tool(
                    fn_name, args, user_query, user_id, collected_citations, seen_citations
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": str(tool_result),
                })

        return {
            "answer": "Agent finished processing without conclusive response.",
            "sources": collected_citations,
            "agent_used": True,
        }

    def _stream_openai(
        self, user_query: str, history: Optional[List[Dict[str, str]]] = None, user_id: str = "local"
    ) -> Generator[str, None, None]:
        client = rag_engine.get_openai_client()
        messages: List[Dict[str, Any]] = [{"role": "system", "content": self.system_instruction}]
        if history:
            for h in history[-4:]:
                messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
        messages.append({"role": "user", "content": user_query})

        collected_citations: List[Dict[str, Any]] = []
        seen_citations = set()
        max_iterations = 5

        for _ in range(max_iterations):
            stream = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                tools=self.openai_tools,
                tool_choice="auto",
                temperature=0.0,
                stream=True,
            )

            tool_calls_acc: Dict[int, Dict[str, str]] = {}
            streamed_text = False

            for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    streamed_text = True
                    yield f"data: {json.dumps({'type': 'token', 'content': delta.content})}\n\n"
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        entry = tool_calls_acc.setdefault(
                            tc.index, {"id": "", "name": "", "arguments": ""}
                        )
                        if tc.id:
                            entry["id"] = tc.id
                        if tc.function and tc.function.name:
                            entry["name"] += tc.function.name
                        if tc.function and tc.function.arguments:
                            entry["arguments"] += tc.function.arguments

            if not tool_calls_acc:
                yield f"data: {json.dumps({'type': 'sources', 'sources': collected_citations})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            ordered_calls = [tool_calls_acc[idx] for idx in sorted(tool_calls_acc)]
            messages.append({
                "role": "assistant",
                "content": None if not streamed_text else "",
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in ordered_calls
                ],
            })

            for tc in ordered_calls:
                args = self._parse_tool_args(tc["arguments"])
                status_msg, tool_result = self._run_tool(
                    tc["name"], args, user_query, user_id, collected_citations, seen_citations
                )
                yield f"data: {json.dumps({'type': 'status', 'content': status_msg})}\n\n"
                if collected_citations:
                    yield f"data: {json.dumps({'type': 'sources', 'sources': collected_citations})}\n\n"
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": str(tool_result),
                })

        yield f"data: {json.dumps({'type': 'sources', 'sources': collected_citations})}\n\n"
        yield f"data: {json.dumps({'type': 'token', 'content': 'Agent finished processing without conclusive response.'})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    def _stream_gemini(
        self, user_query: str, history: Optional[List[Dict[str, str]]] = None, user_id: str = "local"
    ) -> Generator[str, None, None]:
        if not API_KEY:
            yield f"data: {json.dumps({'type': 'token', 'content': 'Error: Gemini API key is not configured in .env.'})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:streamGenerateContent?key={API_KEY}&alt=sse"
        contents = []
        if history:
            for h in history[-4:]:
                role = "user" if h.get("role") == "user" else "model"
                contents.append({"role": role, "parts": [{"text": h.get("content", "")}]})
        contents.append({"role": "user", "parts": [{"text": user_query}]})

        collected_citations: List[Dict[str, Any]] = []
        seen_citations = set()
        max_iterations = 5

        for _ in range(max_iterations):
            payload = {
                "system_instruction": {"parts": [{"text": self.system_instruction}]},
                "contents": contents,
                "tools": self.gemini_tools,
            }
            resp = requests.post(url, json=payload, stream=True, timeout=60)
            if resp.status_code != 200:
                yield f"data: {json.dumps({'type': 'token', 'content': f'Gemini agent error ({resp.status_code}): {resp.text}'})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            fn_calls: List[Dict[str, Any]] = []
            raw_parts: List[Dict[str, Any]] = []

            for line in resp.iter_lines():
                if not line:
                    continue
                line_str = line.decode("utf-8")
                if not line_str.startswith("data: "):
                    continue
                try:
                    chunk_json = json.loads(line_str[6:])
                except Exception:
                    continue

                candidates = chunk_json.get("candidates", [])
                if not candidates:
                    continue
                parts = candidates[0].get("content", {}).get("parts", [])
                for part in parts:
                    if "functionCall" in part:
                        fn_calls.append(part["functionCall"])
                        raw_parts.append(part)
                    elif "text" in part and part["text"]:
                        yield f"data: {json.dumps({'type': 'token', 'content': part['text']})}\n\n"

            if not fn_calls:
                yield f"data: {json.dumps({'type': 'sources', 'sources': collected_citations})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            contents.append({"role": "model", "parts": raw_parts})
            response_parts = []
            for fn_call in fn_calls:
                fn_name = fn_call.get("name", "")
                fn_args = fn_call.get("args", {})
                status_msg, tool_result = self._run_tool(
                    fn_name, fn_args, user_query, user_id, collected_citations, seen_citations
                )
                yield f"data: {json.dumps({'type': 'status', 'content': status_msg})}\n\n"
                if collected_citations:
                    yield f"data: {json.dumps({'type': 'sources', 'sources': collected_citations})}\n\n"
                response_parts.append({
                    "functionResponse": {
                        "name": fn_name,
                        "response": {"result": tool_result},
                    }
                })
            contents.append({"role": "user", "parts": response_parts})

        yield f"data: {json.dumps({'type': 'sources', 'sources': collected_citations})}\n\n"
        yield f"data: {json.dumps({'type': 'token', 'content': 'Agent reached maximum reasoning steps.'})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    def execute(
        self, user_query: str, history: Optional[List[Dict[str, str]]] = None, user_id: str = "local"
    ) -> Dict[str, Any]:
        """Route synchronous execution to active provider (Gemini or OpenAI)."""
        if PROVIDER == "gemini":
            return self._execute_gemini(user_query, history=history, user_id=user_id)
        return self._execute_openai(user_query, history=history, user_id=user_id)

    def stream_execute(
        self, user_query: str, history: Optional[List[Dict[str, str]]] = None, user_id: str = "local"
    ) -> Generator[str, None, None]:
        """Stream agent tool status events, sources, and answer tokens via SSE."""
        if PROVIDER == "gemini":
            return self._stream_gemini(user_query, history=history, user_id=user_id)
        return self._stream_openai(user_query, history=history, user_id=user_id)


# Global agent instance
ai_agent = AIAgent()
