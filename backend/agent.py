import re
import ast
import json
import operator
from typing import Dict, Any, List
import requests

from backend.rag_engine import rag_engine
from backend.config import (
    API_KEY,
    PROVIDER,
    CHAT_MODEL,
    OPENAI_CHAT_MODEL,
    TOP_K_RESULTS
)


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
        elif isinstance(node, ast.BinOp):
            left = eval_node(node.left)
            right = eval_node(node.right)
            op_type = type(node.op)
            if op_type in operators:
                return operators[op_type](left, right)
            raise ValueError(f"Unsupported operator: {op_type.__name__}")
        elif isinstance(node, ast.UnaryOp):
            operand = eval_node(node.operand)
            op_type = type(node.op)
            if op_type in operators:
                return operators[op_type](operand)
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
        else:
            raise ValueError("Expression contains invalid syntax or non-numeric operations.")

    try:
        parsed = ast.parse(cleaned, mode='eval')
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
    1. document_search: queries ChromaDB knowledge base for document facts.
    2. calculator: executes mathematical operations.
    Supports both Google Gemini and OpenAI providers.
    """

    def __init__(self):
        # OpenAI tool format
        self.openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": "document_search",
                    "description": "Searches the uploaded PDF knowledge base for specific facts, numbers, or details.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "The search query to look up inside the documents."
                            }
                        },
                        "required": ["query"]
                    }
                }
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
                                "description": "The arithmetic expression to evaluate, such as '12.5 * 24' or '(100 + 50) * 0.18'."
                            }
                        },
                        "required": ["expression"]
                    }
                }
            }
        ]

        # Gemini tool format
        self.gemini_tools = [
            {
                "function_declarations": [
                    {
                        "name": "document_search",
                        "description": "Searches the uploaded PDF knowledge base for specific facts, numbers, or details.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "query": {
                                    "type": "STRING",
                                    "description": "The search query to look up inside the documents."
                                }
                            },
                            "required": ["query"]
                        }
                    },
                    {
                        "name": "calculator",
                        "description": "Performs mathematical arithmetic calculation on numeric expressions.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "expression": {
                                    "type": "STRING",
                                    "description": "The arithmetic expression to evaluate, e.g. '0.04 * 24'."
                                }
                            },
                            "required": ["expression"]
                        }
                    }
                ]
            }
        ]

    def _execute_gemini(self, user_query: str, history: List[Dict[str, str]] = None) -> Dict[str, Any]:
        if not API_KEY:
            raise ValueError("Gemini API key is not configured in .env.")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{CHAT_MODEL}:generateContent?key={API_KEY}"
        system_instruction = (
            "You are an AI Agent with access to tools. "
            "When answering questions about the user's uploaded documents, ALWAYS use the 'document_search' tool. "
            "When any mathematical or financial calculation is required, ALWAYS use the 'calculator' tool. "
            "If the document_search yields no information or the documents do not contain the answer, "
            "state clearly that the information is not in the documents."
        )

        contents = []
        if history:
            for h in history[-4:]:
                role = "user" if h.get("role") == "user" else "model"
                contents.append({"role": role, "parts": [{"text": h.get("content", "")}]})
        contents.append({"role": "user", "parts": [{"text": user_query}]})

        collected_citations = []
        max_iterations = 5

        for _ in range(max_iterations):
            payload = {
                "system_instruction": {"parts": [{"text": system_instruction}]},
                "contents": contents,
                "tools": self.gemini_tools
            }
            resp = requests.post(url, json=payload, timeout=45)
            if resp.status_code != 200:
                raise ValueError(f"Gemini agent call failed ({resp.status_code}): {resp.text}")

            data = resp.json()
            candidates = data.get("candidates", [])
            if not candidates:
                break

            candidate = candidates[0]
            model_content = candidate.get("content", {})
            parts = model_content.get("parts", [])

            # Check for functionCall
            fn_call = None
            for p in parts:
                if "functionCall" in p:
                    fn_call = p["functionCall"]
                    break

            if not fn_call:
                # Text answer reached
                text_answer = "".join([p.get("text", "") for p in parts if "text" in p])
                return {
                    "answer": text_answer,
                    "sources": collected_citations,
                    "agent_used": True
                }

            # Execute tool call
            fn_name = fn_call.get("name")
            fn_args = fn_call.get("args", {})

            if fn_name == "document_search":
                query_arg = fn_args.get("query", user_query)
                chunks = rag_engine.similarity_search(query_arg, k=TOP_K_RESULTS)
                if chunks:
                    context_pieces = []
                    for ch in chunks:
                        context_pieces.append(f"[{ch['source']} - Page {ch['page']}]: {ch['text']}")
                        collected_citations.append({
                            "source": ch["source"],
                            "page": ch["page"],
                            "excerpt": ch["text"][:160] + "..." if len(ch["text"]) > 160 else ch["text"]
                        })
                    tool_result = "\n\n".join(context_pieces)
                else:
                    tool_result = "No relevant context found in documents."
            elif fn_name == "calculator":
                expr = fn_args.get("expression", "")
                tool_result = safe_calculate(expr)
            else:
                tool_result = f"Unknown tool: {fn_name}"

            # Append model turn and function response
            contents.append(model_content)
            contents.append({
                "role": "user",
                "parts": [{
                    "functionResponse": {
                        "name": fn_name,
                        "response": {"result": tool_result}
                    }
                }]
            })

        return {
            "answer": "Agent reached maximum reasoning steps.",
            "sources": collected_citations,
            "agent_used": True
        }

    def _execute_openai(self, user_query: str, history: List[Dict[str, str]] = None) -> Dict[str, Any]:
        client = rag_engine.get_openai_client()

        system_message = (
            "You are an AI Agent with access to tools. "
            "When answering questions about the user's uploaded documents, ALWAYS use the 'document_search' tool. "
            "When any mathematical or financial calculation is required, ALWAYS use the 'calculator' tool. "
            "If the document_search yields no information or the documents do not contain the answer, "
            "state clearly that the information is not in the documents. "
            "Provide clear, well-structured, and helpful answers."
        )

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_message}
        ]
        if history:
            for h in history[-4:]:
                messages.append({"role": h.get("role", "user"), "content": h.get("content", "")})
        messages.append({"role": "user", "content": user_query})

        collected_citations = []
        max_iterations = 5

        for _ in range(max_iterations):
            response = client.chat.completions.create(
                model=CHAT_MODEL,
                messages=messages,
                tools=self.openai_tools,
                tool_choice="auto",
                temperature=0.0
            )

            msg = response.choices[0].message
            tool_calls = msg.tool_calls

            if not tool_calls:
                return {
                    "answer": msg.content or "",
                    "sources": collected_citations,
                    "agent_used": True
                }

            messages.append(msg)

            for tool_call in tool_calls:
                fn_name = tool_call.function.name
                call_id = tool_call.id
                try:
                    args = ast.literal_eval(tool_call.function.arguments) if tool_call.function.arguments.startswith("{") else {}
                except Exception:
                    args = json.loads(tool_call.function.arguments)

                if fn_name == "document_search":
                    search_query = args.get("query", user_query)
                    chunks = rag_engine.similarity_search(search_query, k=TOP_K_RESULTS)
                    if chunks:
                        context_pieces = []
                        for ch in chunks:
                            context_pieces.append(f"[{ch['source']} - Page {ch['page']}]: {ch['text']}")
                            collected_citations.append({
                                "source": ch["source"],
                                "page": ch["page"],
                                "excerpt": ch["text"][:160] + "..." if len(ch["text"]) > 160 else ch["text"]
                            })
                        tool_result = "\n\n".join(context_pieces)
                    else:
                        tool_result = "No relevant context found in documents."

                elif fn_name == "calculator":
                    expr = args.get("expression", "")
                    tool_result = safe_calculate(expr)

                else:
                    tool_result = f"Unknown tool: {fn_name}"

                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": str(tool_result)
                })

        return {
            "answer": "Agent finished processing without conclusive response.",
            "sources": collected_citations,
            "agent_used": True
        }

    def execute(self, user_query: str, history: List[Dict[str, str]] = None) -> Dict[str, Any]:
        """Routes execution to active provider (Gemini or OpenAI)."""
        if PROVIDER == "gemini":
            return self._execute_gemini(user_query, history=history)
        return self._execute_openai(user_query, history=history)


# Global agent instance
ai_agent = AIAgent()
