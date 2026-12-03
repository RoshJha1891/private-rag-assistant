// Landing Page Interactive Script

document.addEventListener('DOMContentLoaded', () => {
  initWorkspaceBanner();
  initInteractiveDemo();
  initFAQ();
  fetchLiveStatus();
});

// 1. Workspace Top Announcement Banner Handler (No Auto-Redirect)
function initWorkspaceBanner() {
  const banner = document.getElementById('redirectBanner');
  const dismissBtn = document.getElementById('dismissBannerBtn');

  if (sessionStorage.getItem('dismiss_landing_banner') === 'true' && banner) {
    banner.style.display = 'none';
  }

  if (dismissBtn && banner) {
    dismissBtn.addEventListener('click', () => {
      banner.style.display = 'none';
      sessionStorage.setItem('dismiss_landing_banner', 'true');
    });
  }
}

// 2. Interactive Demo Simulation
const DEMO_RESPONSES = {
  1: {
    question: "Summarize the key AWS Cloud architecture patterns from the document.",
    doc: "AWS_Cloud_Guide.pdf",
    page: "Page 2",
    excerpt: "Section 3.1: Decoupled microservices architecture using SQS and Lambda reduces blast radius and enhances elasticity...",
    answer: "Based on <strong>AWS_Cloud_Guide.pdf</strong>, the primary architecture pattern emphasizes decoupled, event-driven microservices. Key components include:\n\n• <strong>SQS & SNS</strong> for asynchronous message buffering.\n• <strong>AWS Lambda</strong> for auto-scaling serverless compute.\n• <strong>Multi-AZ deployments</strong> ensuring 99.99% high availability with zero single-point-of-failure."
  },
  2: {
    question: "Calculate the total cost of running the database instance ($0.18/hr) for 30 days.",
    doc: "Pricing_Sheet.pdf",
    page: "Page 1",
    excerpt: "Standard RDS PostgreSQL db.m5.large hourly rate: $0.180 per instance hour...",
    answer: "<strong>[Agent Mode &bull; Calculator Tool Execution]</strong>\n\n• Retrieved hourly rate: <code>$0.18/hr</code> from <em>Pricing_Sheet.pdf (p.1)</em>\n• Computation: <code>0.18 * 24 * 30 = $129.60</code>\n\nThe total estimated cost for running the database instance across a 30-day period (720 hours) is <strong>$129.60</strong>."
  },
  3: {
    question: "What are the strict anti-hallucination guardrails implemented in this system?",
    doc: "System_Architecture.pdf",
    page: "Page 4",
    excerpt: "Section 4.2: Guardrail Prompt enforces strict RAG. If context vector similarity does not exceed threshold, model must output explicit unknown disclaimer...",
    answer: "According to the architectural specifications:\n\n1. <strong>Strict Context Grounding:</strong> The LLM is restricted to synthesize answers solely from retrieved ChromaDB vector chunks.\n2. <strong>Explicit Refusal:</strong> If a query cannot be answered directly from the provided PDFs, the system responds with <em>&ldquo;I don't know based on the provided documents&rdquo;</em>.\n3. <strong>Verifiable Citations:</strong> Every assertion maps to an exact source file and page index."
  }
};

function initInteractiveDemo() {
  const chips = document.querySelectorAll('.demo-chip-btn');
  const userMsgEl = document.getElementById('demoUserMsg');
  const aiMsgEl = document.getElementById('demoAiMsg');
  const citationEl = document.getElementById('demoCitation');

  if (!chips.length || !userMsgEl || !aiMsgEl) return;

  chips.forEach(chip => {
    chip.addEventListener('click', () => {
      chips.forEach(c => c.classList.remove('active'));
      chip.classList.add('active');

      const id = chip.getAttribute('data-demo-id');
      const data = DEMO_RESPONSES[id];
      if (!data) return;

      // Update question bubble
      userMsgEl.textContent = data.question;

      // Simulate retrieval & thinking
      aiMsgEl.innerHTML = `
        <div class="demo-thinking-state">
          <span class="spinner-mini"></span>
          <span>Querying ChromaDB vector embeddings &amp; verifying citations...</span>
        </div>
      `;
      if (citationEl) citationEl.style.display = 'none';

      setTimeout(() => {
        aiMsgEl.innerHTML = data.answer.replace(/\n/g, '<br>');
        if (citationEl) {
          citationEl.style.display = 'inline-flex';
          citationEl.innerHTML = `
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>
            <span>${data.doc} (${data.page})</span>
          `;
        }
      }, 500);
    });
  });
}

// 3. FAQ Accordion Handler
function initFAQ() {
  const headers = document.querySelectorAll('.faq-header');
  headers.forEach(header => {
    header.addEventListener('click', () => {
      const item = header.parentElement;
      const isOpen = item.classList.contains('open');

      document.querySelectorAll('.faq-item').forEach(i => i.classList.remove('open'));

      if (!isOpen) {
        item.classList.add('open');
      }
    });
  });
}

// 4. Live Health Check & Stats
async function fetchLiveStatus() {
  const liveBadge = document.getElementById('liveStatusBadge');
  try {
    const res = await fetch('/health');
    if (res.ok) {
      const data = await res.json();
      if (liveBadge) {
        liveBadge.innerHTML = `
          <span class="dot"></span>
          <span>System Healthy &bull; ${data.total_documents || 0} Docs Indexed</span>
        `;
      }
    }
  } catch (err) {
    // Graceful fallback
    if (liveBadge) {
      liveBadge.innerHTML = `
        <span class="dot"></span>
        <span>Local RAG Server Ready</span>
      `;
    }
  }
}
