/**
 * Supabase Authentication Client & UI Controller - KnowledgeAI
 */

let supabaseClient = null;
let currentAuthMode = 'login'; // 'login' | 'signup'
let currentAccessToken = null;
let authReadyResolver = null;
const authReadyPromise = new Promise((resolve) => {
  authReadyResolver = resolve;
});

// Initialize on DOM Ready
document.addEventListener('DOMContentLoaded', async () => {
  await initSupabaseClient();
  injectAuthModal();
  bindGlobalAuthTriggers();
  await checkCurrentSession();
  if (authReadyResolver) authReadyResolver();
});

/**
 * 1. Fetch Supabase Public Credentials & Initialize Client
 */
async function initSupabaseClient() {
  try {
    let supabaseUrl = '';
    let supabaseKey = '';

    // Fetch from backend configuration endpoint
    const res = await fetch('/api/auth/config');
    if (res.ok) {
      const config = await res.json();
      supabaseUrl = config.supabase_url;
      supabaseKey = config.supabase_anon_key;
    }

    // Allow localStorage override for instant testing
    const savedUrl = localStorage.getItem('kb_supabase_url');
    const savedKey = localStorage.getItem('kb_supabase_key');
    if (savedUrl && savedKey) {
      supabaseUrl = savedUrl;
      supabaseKey = savedKey;
    }

    if (window.supabase && supabaseUrl && supabaseKey) {
      supabaseClient = window.supabase.createClient(supabaseUrl, supabaseKey);

      // Setup state change listener
      supabaseClient.auth.onAuthStateChange((event, session) => {
        handleAuthStateChanged(session ? session.user : null, session ? session.access_token : null);
      });
    } else {
      console.warn('[Supabase Auth] Missing SUPABASE_URL or SUPABASE_ANON_KEY.');
    }
  } catch (err) {
    console.error('[Supabase Auth] Initialization failed:', err);
  }
}

/**
 * 2. Check for Active Session on Load
 */
async function checkCurrentSession() {
  if (!supabaseClient) {
    currentAccessToken = null;
    updateAuthUI(null, false);
    return;
  }

  try {
    const { data: { session } } = await supabaseClient.auth.getSession();
    handleAuthStateChanged(session ? session.user : null, session ? session.access_token : null);
  } catch (err) {
    console.error('[Supabase Auth] Failed to restore session:', err);
    currentAccessToken = null;
    updateAuthUI(null, true);
  }
}

function handleAuthStateChanged(user, accessToken = null) {
  currentAccessToken = accessToken || null;
  const isConfigured = Boolean(supabaseClient);
  updateAuthUI(user, isConfigured);
  window.dispatchEvent(new CustomEvent('knowledge-auth-changed', {
    detail: { user, accessToken: currentAccessToken, isConfigured }
  }));
}

/**
 * 3. Update UI Elements on Page (Landing Page & App Workspace)
 */
function updateAuthUI(user, isConfigured = true) {
  // Update Landing Page Navigation Group
  const authNavContainer = document.getElementById('authNavContainer');
  if (authNavContainer) {
    if (user) {
      const name = user.user_metadata?.full_name || user.email.split('@')[0];
      const initial = (name || 'U').charAt(0).toUpperCase();

      authNavContainer.innerHTML = `
        <div class="user-profile-menu" id="userProfileMenu">
          <button class="user-profile-trigger" id="userProfileTrigger" aria-label="User Menu">
            <span class="user-avatar-circle">${initial}</span>
            <span class="user-profile-email">${escapeHtml(name)}</span>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M6 9l6 6 6-6"/></svg>
          </button>
          <div class="user-dropdown-panel" id="userDropdownPanel">
            <div class="user-dropdown-header">
              <div class="user-dropdown-name">${escapeHtml(name)}</div>
              <div class="user-dropdown-sub">${escapeHtml(user.email)}</div>
            </div>
            <a href="/app.html" class="user-dropdown-item">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="9" y1="21" x2="9" y2="9"/></svg>
              <span>AI Workspace</span>
            </a>
            <button class="user-dropdown-item danger" id="btnLogoutDropdown">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
              <span>Sign Out</span>
            </button>
          </div>
        </div>
      `;

      // Profile dropdown toggle
      const trigger = document.getElementById('userProfileTrigger');
      const menu = document.getElementById('userProfileMenu');
      if (trigger && menu) {
        trigger.addEventListener('click', (e) => {
          e.stopPropagation();
          menu.classList.toggle('open');
        });
        document.addEventListener('click', () => menu.classList.remove('open'));
      }

      // Logout button
      const btnLogout = document.getElementById('btnLogoutDropdown');
      if (btnLogout) {
        btnLogout.addEventListener('click', handleSignOut);
      }
    } else {
      authNavContainer.innerHTML = `
        <div class="auth-nav-group">
          <button class="btn-auth-login" id="navLoginBtn">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/></svg>
            <span>Log In</span>
          </button>
          <button class="btn-auth-signup" id="navSignupBtn">
            <span>Sign Up</span>
          </button>
        </div>
      `;

      document.getElementById('navLoginBtn')?.addEventListener('click', () => openAuthModal('login'));
      document.getElementById('navSignupBtn')?.addEventListener('click', () => openAuthModal('signup'));
    }
  }

  // Update App.html Sidebar Auth Widget
  const sidebarAuthContainer = document.getElementById('sidebarAuthContainer');
  if (sidebarAuthContainer) {
    if (user) {
      const name = user.user_metadata?.full_name || user.email.split('@')[0];
      const initial = (name || 'U').charAt(0).toUpperCase();

      sidebarAuthContainer.innerHTML = `
        <div class="sidebar-user-pill">
          <div class="sidebar-user-info">
            <div class="user-avatar-circle">${initial}</div>
            <div class="sidebar-user-text">
              <div class="sidebar-user-name">${escapeHtml(name)}</div>
              <div class="sidebar-user-email">${escapeHtml(user.email)}</div>
            </div>
          </div>
          <button class="btn-sidebar-signout" id="sidebarSignoutBtn" title="Sign Out">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
          </button>
        </div>
      `;

      document.getElementById('sidebarSignoutBtn')?.addEventListener('click', handleSignOut);
    } else {
      sidebarAuthContainer.innerHTML = `
        <button class="btn-sidebar-login-prompt" id="sidebarLoginPromptBtn">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/></svg>
          <span>Sign In / Sign Up</span>
        </button>
      `;

      document.getElementById('sidebarLoginPromptBtn')?.addEventListener('click', () => openAuthModal('login'));
    }
  }
}

/**
 * 4. Inject Modal HTML into DOM
 */
function injectAuthModal() {
  if (document.getElementById('authModalBackdrop')) return;

  const modalHtml = `
    <div class="auth-modal-backdrop" id="authModalBackdrop">
      <div class="auth-modal-container" role="dialog" aria-modal="true" aria-labelledby="authModalTitle">
        <button class="auth-modal-close" id="authModalCloseBtn" aria-label="Close Auth Modal">&times;</button>
        
        <div class="auth-modal-body">
          <div class="auth-brand-badge">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
            <span>Supabase Authentication</span>
          </div>

          <h2 class="auth-modal-title" id="authModalTitle">Welcome to KnowledgeAI</h2>
          <p class="auth-modal-subtitle" id="authModalSubtitle">Sign in to sync your document chats and custom indexes</p>

          <!-- Supabase Config Status Banner (shown if credentials are not configured yet) -->
          <div class="auth-config-banner" id="authConfigBanner" style="display: none;">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
            <div>
              <strong>Supabase not configured in .env</strong><br>
              <span>Add <code>SUPABASE_URL</code> &amp; <code>SUPABASE_ANON_KEY</code> to <code>.env</code> or <a id="btnQuickConfigKeys">click here to enter keys</a>.</span>
            </div>
          </div>

          <!-- Tab Switcher -->
          <div class="auth-tabs-nav">
            <button class="auth-tab-btn active" id="tabBtnLogin" type="button">Sign In</button>
            <button class="auth-tab-btn" id="tabBtnSignup" type="button">Sign Up</button>
          </div>

          <!-- Alert Notification Box -->
          <div class="auth-alert" id="authAlertBox"></div>

          <!-- Auth Form -->
          <form id="authForm" novalidate>
            <!-- Full Name (Only visible in Sign Up) -->
            <div class="auth-form-group" id="groupFullName" style="display: none;">
              <label class="auth-label" for="authFullName">Full Name</label>
              <div class="auth-input-wrapper">
                <span class="auth-input-icon">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
                </span>
                <input class="auth-input" type="text" id="authFullName" placeholder="e.g. John Doe" autocomplete="name" />
              </div>
            </div>

            <!-- Email -->
            <div class="auth-form-group">
              <label class="auth-label" for="authEmail">Email Address</label>
              <div class="auth-input-wrapper">
                <span class="auth-input-icon">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg>
                </span>
                <input class="auth-input" type="email" id="authEmail" placeholder="you@domain.com" required autocomplete="email" />
              </div>
            </div>

            <!-- Password -->
            <div class="auth-form-group">
              <div class="auth-label-row">
                <label class="auth-label" for="authPassword">Password</label>
                <a href="#" id="btnForgotPassword" class="auth-forgot-link" tabindex="-1">Forgot?</a>
              </div>
              <div class="auth-input-wrapper">
                <span class="auth-input-icon">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
                </span>
                <input class="auth-input" type="password" id="authPassword" placeholder="••••••••" required autocomplete="current-password" />
                <button type="button" class="auth-password-toggle" id="authTogglePwd" aria-label="Toggle password visibility">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                </button>
              </div>
            </div>

            <!-- Submit Button -->
            <button type="submit" class="btn-auth-submit" id="btnAuthSubmit">
              <span id="btnAuthSubmitText">Sign In to KnowledgeAI</span>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
            </button>
          </form>

          <!-- Social Divider -->
          <div class="auth-divider">
            <span>Or continue with</span>
          </div>

          <!-- Social Providers -->
          <div class="auth-social-grid">
            <button type="button" class="btn-auth-social" id="btnGoogleAuth">
              <svg width="16" height="16" viewBox="0 0 24 24"><path fill="#EA4335" d="M12 5c1.6 0 3 .6 4.1 1.6l3.1-3.1C17.3 1.7 14.8 1 12 1 7.4 1 3.5 3.6 1.6 7.4l3.7 2.9C6.2 7.3 8.9 5 12 5z"/><path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.6h6.5c-.3 1.5-1.1 2.8-2.4 3.7l3.7 2.9c2.2-2 3.7-5 3.7-8.9z"/><path fill="#FBBC05" d="M5.3 14.7c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3L1.6 7.2C.6 9.2 0 11.5 0 14s.6 4.8 1.6 6.8l3.7-2.9z"/><path fill="#34A853" d="M12 23c3.2 0 6-1.1 8-3l-3.7-2.9c-1.1.7-2.5 1.2-4.3 1.2-3.1 0-5.8-2.3-6.7-5.3L1.6 16c1.9 3.8 5.8 6.4 10.4 6.4z"/></svg>
              <span>Google</span>
            </button>
            <button type="button" class="btn-auth-social" id="btnGithubAuth">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12z"/></svg>
              <span>GitHub</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  `;

  document.body.insertAdjacentHTML('beforeend', modalHtml);
  setupModalEvents();
}

/**
 * 5. Setup Modal Event Handlers
 */
function setupModalEvents() {
  const backdrop = document.getElementById('authModalBackdrop');
  const closeBtn = document.getElementById('authModalCloseBtn');
  const tabLogin = document.getElementById('tabBtnLogin');
  const tabSignup = document.getElementById('tabBtnSignup');
  const form = document.getElementById('authForm');
  const togglePwd = document.getElementById('authTogglePwd');
  const pwdInput = document.getElementById('authPassword');
  const forgotBtn = document.getElementById('btnForgotPassword');
  const btnGoogle = document.getElementById('btnGoogleAuth');
  const btnGithub = document.getElementById('btnGithubAuth');
  const quickConfigBtn = document.getElementById('btnQuickConfigKeys');

  closeBtn?.addEventListener('click', closeAuthModal);
  backdrop?.addEventListener('click', (e) => {
    if (e.target === backdrop) closeAuthModal();
  });

  tabLogin?.addEventListener('click', () => switchAuthTab('login'));
  tabSignup?.addEventListener('click', () => switchAuthTab('signup'));

  togglePwd?.addEventListener('click', () => {
    const isPassword = pwdInput.type === 'password';
    pwdInput.type = isPassword ? 'text' : 'password';
  });

  form?.addEventListener('submit', handleFormSubmit);

  forgotBtn?.addEventListener('click', async (e) => {
    e.preventDefault();
    const email = document.getElementById('authEmail').value.trim();
    if (!email) {
      showAuthAlert('Please enter your email above to receive a password reset link.', 'warning');
      return;
    }
    if (!supabaseClient) {
      showAuthAlert('Supabase configuration missing in .env.', 'error');
      return;
    }
    try {
      const { error } = await supabaseClient.auth.resetPasswordForEmail(email);
      if (error) throw error;
      showAuthAlert('Password reset instructions sent to your email!', 'success');
    } catch (err) {
      showAuthAlert(err.message, 'error');
    }
  });

  btnGoogle?.addEventListener('click', () => handleSocialLogin('google'));
  btnGithub?.addEventListener('click', () => handleSocialLogin('github'));

  quickConfigBtn?.addEventListener('click', () => {
    const url = prompt('Enter your Supabase Project URL (e.g. https://xyz.supabase.co):');
    if (!url) return;
    const key = prompt('Enter your Supabase Anon Public Key:');
    if (!key) return;

    localStorage.setItem('kb_supabase_url', url.trim());
    localStorage.setItem('kb_supabase_key', key.trim());
    location.reload();
  });
}

function bindGlobalAuthTriggers() {
  document.querySelectorAll('[data-auth-trigger]').forEach((el) => {
    el.addEventListener('click', (e) => {
      e.preventDefault();
      const mode = el.getAttribute('data-auth-trigger') || 'login';
      openAuthModal(mode);
    });
  });
}

/**
 * 6. Modal Open / Close & Tab Switching
 */
function openAuthModal(mode = 'login') {
  injectAuthModal();
  const backdrop = document.getElementById('authModalBackdrop');
  if (!backdrop) return;

  switchAuthTab(mode);
  clearAuthAlert();

  // Check if Supabase client is configured
  const configBanner = document.getElementById('authConfigBanner');
  if (configBanner) {
    configBanner.style.display = supabaseClient ? 'none' : 'flex';
  }

  backdrop.classList.add('active');
  document.body.style.overflow = 'hidden';
}

function closeAuthModal() {
  const backdrop = document.getElementById('authModalBackdrop');
  if (!backdrop) return;
  backdrop.classList.remove('active');
  document.body.style.overflow = '';
}

function switchAuthTab(mode) {
  currentAuthMode = mode;
  const tabLogin = document.getElementById('tabBtnLogin');
  const tabSignup = document.getElementById('tabBtnSignup');
  const groupFullName = document.getElementById('groupFullName');
  const submitText = document.getElementById('btnAuthSubmitText');
  const modalSubtitle = document.getElementById('authModalSubtitle');

  clearAuthAlert();

  if (mode === 'signup') {
    tabSignup?.classList.add('active');
    tabLogin?.classList.remove('active');
    if (groupFullName) groupFullName.style.display = 'block';
    if (submitText) submitText.textContent = 'Create Free Account';
    if (modalSubtitle) modalSubtitle.textContent = 'Join KnowledgeAI to index documents and access your private models';
  } else {
    tabLogin?.classList.add('active');
    tabSignup?.classList.remove('active');
    if (groupFullName) groupFullName.style.display = 'none';
    if (submitText) submitText.textContent = 'Sign In to KnowledgeAI';
    if (modalSubtitle) modalSubtitle.textContent = 'Sign in to sync your document chats and custom indexes';
  }
}

/**
 * 7. Form Submission Handler (Sign In & Sign Up)
 */
async function handleFormSubmit(e) {
  e.preventDefault();

  const emailInput = document.getElementById('authEmail');
  const passwordInput = document.getElementById('authPassword');
  const fullNameInput = document.getElementById('authFullName');
  const submitBtn = document.getElementById('btnAuthSubmit');
  const submitText = document.getElementById('btnAuthSubmitText');

  const email = emailInput?.value.trim();
  const password = passwordInput?.value;
  const fullName = fullNameInput?.value.trim() || '';

  if (!email || !password) {
    showAuthAlert('Please enter both email and password.', 'error');
    return;
  }

  if (password.length < 6) {
    showAuthAlert('Password must be at least 6 characters long.', 'error');
    return;
  }

  if (!supabaseClient) {
    showAuthAlert('Supabase is not configured yet. Please configure SUPABASE_URL and SUPABASE_ANON_KEY in .env, or use the quick configuration link above.', 'warning');
    return;
  }

  // Set loading state
  submitBtn.disabled = true;
  const origText = submitText.textContent;
  submitText.textContent = 'Processing...';

  try {
    if (currentAuthMode === 'signup') {
      const { data, error } = await supabaseClient.auth.signUp({
        email,
        password,
        options: {
          data: {
            full_name: fullName
          }
        }
      });

      if (error) throw error;

      if (data.session) {
        showAuthAlert('Account created and signed in successfully!', 'success');
        setTimeout(() => {
          closeAuthModal();
        }, 1200);
      } else {
        showAuthAlert('Sign up successful! Please check your email inbox to confirm your account.', 'success');
      }
    } else {
      // Sign In
      const { data, error } = await supabaseClient.auth.signInWithPassword({
        email,
        password
      });

      if (error) throw error;

      showAuthAlert('Welcome back! Signed in successfully.', 'success');
      setTimeout(() => {
        closeAuthModal();
      }, 900);
    }
  } catch (err) {
    showAuthAlert(err.message || 'Authentication failed. Please verify your credentials.', 'error');
  } finally {
    submitBtn.disabled = false;
    submitText.textContent = origText;
  }
}

/**
 * 8. Social OAuth Login
 */
async function handleSocialLogin(provider) {
  if (!supabaseClient) {
    showAuthAlert(`Supabase not configured in .env. Cannot initiate ${provider} auth.`, 'warning');
    return;
  }

  try {
    const { error } = await supabaseClient.auth.signInWithOAuth({
      provider: provider,
      options: {
        redirectTo: window.location.origin
      }
    });
    if (error) throw error;
  } catch (err) {
    showAuthAlert(`Failed to connect with ${provider}: ${err.message}`, 'error');
  }
}

/**
 * 9. Sign Out
 */
async function handleSignOut() {
  if (!supabaseClient) return;
  try {
    await supabaseClient.auth.signOut();
    location.reload();
  } catch (err) {
    console.error('[Supabase Auth] Sign out error:', err);
  }
}

/**
 * 10. Alert Box Helpers
 */
function showAuthAlert(msg, type = 'error') {
  const alertBox = document.getElementById('authAlertBox');
  if (!alertBox) return;

  alertBox.className = `auth-alert ${type}`;
  alertBox.innerHTML = `
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
    <span>${escapeHtml(msg)}</span>
  `;
}

function clearAuthAlert() {
  const alertBox = document.getElementById('authAlertBox');
  if (alertBox) {
    alertBox.className = 'auth-alert';
    alertBox.innerHTML = '';
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

// Expose functions globally for custom triggers
window.KnowledgeAuth = {
  ready: authReadyPromise,
  getAccessToken: () => currentAccessToken,
  isConfigured: () => Boolean(supabaseClient),
  openModal: openAuthModal,
  closeModal: closeAuthModal,
  signOut: handleSignOut
};
