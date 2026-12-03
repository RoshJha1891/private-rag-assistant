document.addEventListener("DOMContentLoaded", () => {
  // Elements
  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("fileInput");
  const uploadStatus = document.getElementById("uploadStatus");
  const uploadStatusText = document.getElementById("uploadStatusText");
  const documentsList = document.getElementById("documentsList");
  const emptyDocsState = document.getElementById("emptyDocsState");
  const docCount = document.getElementById("docCount");
  const agentToggle = document.getElementById("agentToggle");
  const modeSubtitle = document.getElementById("modeSubtitle");
  const resetBtn = document.getElementById("resetBtn");
  const statusDot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");

  const messagesArea = document.getElementById("messagesArea");
  const welcomeCard = document.getElementById("welcomeCard");
  const thinkingBar = document.getElementById("thinkingBar");
  const thinkingStatus = document.getElementById("thinkingStatus");
  const chatForm = document.getElementById("chatForm");
  const userInput = document.getElementById("userInput");
  const sendBtn = document.getElementById("sendBtn");
  const toast = document.getElementById("toast");
  const sidebarToggle = document.getElementById("sidebarToggle");
  const sidebar = document.getElementById("sidebar");

  let isAgentMode = false;
  let isSubmitting = false;
  let chatHistory = [];
  const SUPPORTED_EXTENSIONS = [".pdf", ".txt", ".md", ".csv", ".docx"];

  // Authenticated fetch helper
  async function authFetch(url, options = {}) {
    if (window.KnowledgeAuth?.ready) {
      await window.KnowledgeAuth.ready;
    }
    const headers = new Headers(options.headers || {});
    const token = window.KnowledgeAuth?.getAccessToken?.();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    const response = await fetch(url, { ...options, headers });
    if (response.status === 401) {
      window.KnowledgeAuth?.openModal?.("login");
      throw new Error("Authentication required. Please sign in to access your workspace.");
    }
    return response;
  }

  // Clear Chat Button
  const clearChatBtn = document.getElementById("clearChatBtn");
  if (clearChatBtn) {
    clearChatBtn.addEventListener("click", () => {
      chatHistory = [];
      messagesArea.innerHTML = "";
      if (welcomeCard) {
        welcomeCard.style.display = "block";
        messagesArea.appendChild(welcomeCard);
      }
      showToast("Conversation cleared.", "info");
    });
  }

  // Initial Load
  checkHealth();
  fetchDocuments();

  // Refresh documents when auth session changes
  window.addEventListener("knowledge-auth-changed", () => {
    fetchDocuments();
  });

  // Sidebar Mobile Toggle & Backdrop
  const sidebarBackdrop = document.getElementById("sidebarBackdrop");
  if (sidebarToggle) {
    sidebarToggle.addEventListener("click", () => {
      sidebar.classList.toggle("open");
    });
  }
  if (sidebarBackdrop) {
    sidebarBackdrop.addEventListener("click", () => {
      sidebar.classList.remove("open");
    });
  }

  // Auto-resize textarea
  userInput.addEventListener("input", () => {
    userInput.style.height = "auto";
    userInput.style.height = Math.min(userInput.scrollHeight, 150) + "px";
  });

  // Handle Enter key (without Shift)
  userInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      chatForm.dispatchEvent(new Event("submit"));
    }
  });

  // Agent Mode Toggle
  agentToggle.addEventListener("change", (e) => {
    isAgentMode = e.target.checked;
    if (isAgentMode) {
      modeSubtitle.textContent = "Mode: AI Agent (Reasoning, Document Search & Calculator)";
      showToast("AI Agent mode activated with tool calling.", "info");
    } else {
      modeSubtitle.textContent = "Mode: Strict RAG (Zero Hallucination with Sources)";
      showToast("Strict RAG mode activated.", "info");
    }
  });

  // Quick Prompt Chips
  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const prompt = chip.getAttribute("data-prompt");
      userInput.value = prompt;
      userInput.style.height = "auto";
      chatForm.dispatchEvent(new Event("submit"));
    });
  });

  // Drag & Drop Upload
  ["dragenter", "dragover"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      dropZone.classList.remove("dragover");
    });
  });

  dropZone.addEventListener("drop", (e) => {
    const files = e.dataTransfer.files;
    if (files.length > 0) {
      handleFileUpload(files[0]);
    }
  });

  fileInput.addEventListener("change", (e) => {
    if (e.target.files.length > 0) {
      handleFileUpload(e.target.files[0]);
      fileInput.value = ""; // Reset
    }
  });

  // Upload Logic
  async function handleFileUpload(file) {
    const lowerName = file.name.toLowerCase();
    const hasSupportedExt = SUPPORTED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!hasSupportedExt) {
      showToast(`Unsupported file. Use ${SUPPORTED_EXTENSIONS.join(", ")}.`, "error");
      return;
    }

    if (file.size > 10 * 1024 * 1024) {
      showToast("File size exceeds 10MB limit.", "error");
      return;
    }

    uploadStatus.style.display = "flex";
    uploadStatusText.textContent = `Processing "${file.name}"...`;

    const formData = new FormData();
    formData.append("file", file);

    try {
      const response = await authFetch("/upload", {
        method: "POST",
        body: formData,
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Upload failed");
      }

      showToast(`Ingested ${data.chunks_created} chunks from "${data.filename}"`, "success");
      await fetchDocuments();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      uploadStatus.style.display = "none";
    }
  }

  // Fetch Documents List
  async function fetchDocuments() {
    try {
      const res = await authFetch("/documents");
      if (!res.ok) return;

      const data = await res.json();
      renderDocuments(data.documents || [], data.total_chunks || 0);
    } catch (err) {
      console.warn("Could not fetch documents:", err);
    }
  }

  function renderDocuments(docs, totalChunks) {
    docCount.textContent = `${docs.length} ${docs.length === 1 ? "file" : "files"} (${totalChunks} chunks)`;

    if (docs.length === 0) {
      emptyDocsState.style.display = "block";
      documentsList.innerHTML = "";
      documentsList.appendChild(emptyDocsState);
      return;
    }

    emptyDocsState.style.display = "none";
    documentsList.innerHTML = "";

    docs.forEach((doc) => {
      const item = document.createElement("div");
      item.className = "doc-item";
      item.innerHTML = `
        <div class="doc-info">
          <div class="doc-icon">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <polyline points="14 2 14 8 20 8"></polyline>
            </svg>
          </div>
          <div class="doc-details">
            <span class="doc-name" title="${doc.filename}">${doc.filename}</span>
            <span class="doc-meta">${doc.total_pages} pages &bull; ${doc.total_chunks} chunks</span>
          </div>
        </div>
      `;

      // Single document delete button
      const delBtn = document.createElement("button");
      delBtn.className = "doc-delete-btn";
      delBtn.title = `Delete ${doc.filename}`;
      delBtn.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <polyline points="3 6 5 6 21 6"></polyline>
          <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
        </svg>
      `;
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        if (!confirm(`Delete "${doc.filename}" and its vector chunks?`)) return;
        try {
          const res = await authFetch(`/documents/${encodeURIComponent(doc.filename)}`, { method: "DELETE" });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Deletion failed");
          showToast(`Deleted "${doc.filename}"`, "success");
          await fetchDocuments();
        } catch (err) {
          showToast(err.message, "error");
        }
      });

      item.appendChild(delBtn);
      documentsList.appendChild(item);
    });
  }

  // Reset Knowledge Base
  resetBtn.addEventListener("click", async () => {
    if (!confirm("Are you sure you want to reset the entire knowledge base? All indexed vectors will be deleted.")) {
      return;
    }

    try {
      const res = await authFetch("/reset", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Reset failed");

      showToast("Knowledge base reset successfully.", "success");
      await fetchDocuments();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Health Check
  async function checkHealth() {
    const modelBadgeText = document.getElementById("modelBadgeText");
    try {
      const res = await fetch("/health");
      if (res.ok) {
        const data = await res.json();
        statusDot.className = "status-dot online";
        statusText.textContent = `ChromaDB Connected (${data.provider || "active"})`;
        if (modelBadgeText && data.chat_model && data.embedding_model) {
          modelBadgeText.innerHTML = `<strong>${data.chat_model}</strong> &bull; ${data.embedding_model}`;
        }
      } else {
        throw new Error();
      }
    } catch {
      statusDot.className = "status-dot";
      statusText.textContent = "Server Offline";
    }
  }

  // Chat Form Submission (Real-Time SSE Streaming)
  chatForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const query = userInput.value.trim();
    if (!query || isSubmitting) return;

    if (welcomeCard) {
      welcomeCard.style.display = "none";
    }

    // Append User Message and register turn in history
    appendMessage(query, "user");
    chatHistory.push({ role: "user", content: query });

    userInput.value = "";
    userInput.style.height = "auto";

    isSubmitting = true;
    sendBtn.disabled = true;
    thinkingBar.style.display = "flex";
    thinkingStatus.textContent = isAgentMode
      ? "Agent deliberating tools (RAG / Calculator)..."
      : "Searching vectors & streaming response...";

    // Create assistant message bubble with blinking cursor
    const row = document.createElement("div");
    row.className = "message-row bot-row";

    const avatar = document.createElement("div");
    avatar.className = "avatar bot-avatar";
    avatar.textContent = isAgentMode ? "AG" : "AI";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";

    const contentDiv = document.createElement("div");
    contentDiv.className = "bubble-text";

    const cursor = document.createElement("span");
    cursor.className = "typing-cursor";
    contentDiv.appendChild(cursor);
    bubble.appendChild(contentDiv);

    row.appendChild(avatar);
    row.appendChild(bubble);
    messagesArea.appendChild(row);
    messagesArea.scrollTop = messagesArea.scrollHeight;

    let accumulatedText = "";
    let receivedSources = [];

    try {
      const response = await authFetch("/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: query,
          use_agent: isAgentMode,
          history: chatHistory.slice(0, -1), // Prior context turns
        }),
      });

      if (!response.ok) {
        const errJson = await response.json().catch(() => ({}));
        throw new Error(errJson.detail || `Server error (${response.status})`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (trimmed.startsWith("data: ")) {
            try {
              const event = JSON.parse(trimmed.slice(6));
              if (event.type === "status") {
                thinkingBar.style.display = "flex";
                thinkingStatus.textContent = event.content || "Agent working...";
              } else if (event.type === "sources") {
                receivedSources = event.sources || [];
              } else if (event.type === "token") {
                thinkingBar.style.display = "none";
                accumulatedText += event.content;
                contentDiv.innerHTML = formatMarkdown(accumulatedText);
                contentDiv.appendChild(cursor);
                messagesArea.scrollTop = messagesArea.scrollHeight;
              }
            } catch {
              // Ignore partial parsing ticks
            }
          }
        }
      }

      // Remove typing cursor
      if (cursor.parentNode) cursor.remove();
      contentDiv.innerHTML = formatMarkdown(accumulatedText);

      // Render citations
      if (receivedSources && receivedSources.length > 0) {
        renderCitationsContainer(bubble, receivedSources);
      }

      // Add copy button toolbar
      const actions = document.createElement("div");
      actions.className = "msg-actions";
      actions.appendChild(createCopyButton(accumulatedText));
      bubble.appendChild(actions);

      // Save assistant response to conversation history
      chatHistory.push({ role: "assistant", content: accumulatedText });

    } catch (err) {
      if (cursor.parentNode) cursor.remove();
      contentDiv.innerHTML = `<strong>Error:</strong> ${err.message}. Please check your API key and ensure documents are uploaded.`;
      showToast(err.message, "error");
    } finally {
      isSubmitting = false;
      sendBtn.disabled = false;
      thinkingBar.style.display = "none";
      messagesArea.scrollTop = messagesArea.scrollHeight;
    }
  });

  // Citations Container Helper
  function renderCitationsContainer(bubble, sources) {
    const citationsContainer = document.createElement("div");
    citationsContainer.className = "citations-container";

    const citationsTitle = document.createElement("div");
    citationsTitle.className = "citations-title";
    citationsTitle.innerHTML = `
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
        <polyline points="14 2 14 8 20 8"></polyline>
      </svg>
      <span>Sources & Citations:</span>
    `;
    citationsContainer.appendChild(citationsTitle);

    const citationsList = document.createElement("div");
    citationsList.className = "citations-list";

    sources.forEach((src, idx) => {
      const pill = document.createElement("button");
      pill.type = "button";
      pill.className = "citation-pill";
      pill.innerHTML = `<span>📄 ${src.source} (p.${src.page})</span>`;

      const snippet = document.createElement("div");
      snippet.className = "citation-snippet";
      snippet.id = `snippet-${idx}-${Date.now()}`;
      snippet.textContent = `"${src.excerpt}"`;

      pill.addEventListener("click", () => {
        snippet.classList.toggle("visible");
      });

      citationsList.appendChild(pill);
      citationsContainer.appendChild(snippet);
    });

    citationsContainer.insertBefore(citationsList, citationsContainer.children[1]);
    bubble.appendChild(citationsContainer);
  }

  // Copy to Clipboard Helper
  function createCopyButton(text) {
    const btn = document.createElement("button");
    btn.className = "copy-btn";
    btn.innerHTML = `
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
        <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
        <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
      </svg>
      <span>Copy</span>
    `;
    btn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(text);
        showToast("Copied to clipboard!", "success");
      } catch {
        showToast("Failed to copy", "error");
      }
    });
    return btn;
  }

  // Message Rendering (Static Fallback)
  function appendMessage(text, role, sources = [], agentUsed = false) {
    const row = document.createElement("div");
    row.className = `message-row ${role === "user" ? "user-row" : "bot-row"}`;

    const avatar = document.createElement("div");
    avatar.className = `avatar ${role === "user" ? "user-avatar" : "bot-avatar"}`;
    avatar.textContent = role === "user" ? "You" : (agentUsed ? "AG" : "AI");

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";

    bubble.innerHTML = formatMarkdown(text);

    if (sources && sources.length > 0) {
      renderCitationsContainer(bubble, sources);
    }

    if (role === "assistant") {
      const actions = document.createElement("div");
      actions.className = "msg-actions";
      actions.appendChild(createCopyButton(text));
      bubble.appendChild(actions);
    }

    if (role === "user") {
      row.appendChild(bubble);
      row.appendChild(avatar);
    } else {
      row.appendChild(avatar);
      row.appendChild(bubble);
    }

    messagesArea.appendChild(row);
    messagesArea.scrollTop = messagesArea.scrollHeight;
  }

  // Markdown parsing helper
  function formatMarkdown(text) {
    if (!text) return "";
    let formatted = text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");

    // Code blocks ```code```
    formatted = formatted.replace(/```([\s\S]*?)```/g, '<pre><code>$1</code></pre>');

    // Inline code `code`
    formatted = formatted.replace(/`([^`]+)`/g, '<code>$1</code>');

    // Bold **text**
    formatted = formatted.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

    // Italic *text*
    formatted = formatted.replace(/\*([^*]+)\*/g, '<em>$1</em>');

    // Unordered lists
    formatted = formatted.replace(/^\s*-\s+(.+)$/gm, '<li>$1</li>');
    formatted = formatted.replace(/(<li>.*<\/li>)/s, '<ul>$1</ul>');

    // Line breaks to paragraphs
    const paragraphs = formatted.split(/\n\n+/);
    return paragraphs
      .map((p) => {
        p = p.trim();
        if (p.startsWith("<pre>") || p.startsWith("<ul>")) return p;
        return `<p>${p.replace(/\n/g, "<br>")}</p>`;
      })
      .join("");
  }

  // Toast helper
  function showToast(message, type = "info") {
    toast.textContent = message;
    toast.className = `toast show ${type}`;
    setTimeout(() => {
      toast.className = "toast";
    }, 3800);
  }
});
