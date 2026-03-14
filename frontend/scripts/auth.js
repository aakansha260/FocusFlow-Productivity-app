const container = document.getElementById("container");

const signupForm = document.getElementById("signupForm");
const signinForm = document.getElementById("signinForm");
const signupMessage = document.getElementById("signupMessage");
const signinMessage = document.getElementById("signinMessage");

const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const SIGNUP_ENDPOINT = `${BASE_URL}/api/signup`;
const LOGIN_ENDPOINT = `${BASE_URL}/api/login`;
const GOOGLE_ENDPOINT = `${BASE_URL}/auth/google`;
const DASHBOARD_ENDPOINT = `${BASE_URL}/api/dashboard`;
const GOOGLE_CONFIG_ENDPOINT = `${BASE_URL}/api/auth/config`;

const TOKEN_STORAGE_KEY = "focusflow_token";
const RECENT_EMAIL_STORAGE_KEY = "focusflow_recent_email";
const LOCAL_SIGNUP_PAGE = "pages/signup.html";
const LOCAL_DASHBOARD_PAGE = "pages/dashboard.html";

function initializePasswordToggles() {
  const toggleButtons = document.querySelectorAll("[data-password-toggle]");

  toggleButtons.forEach((button) => {
    const passwordInput = button.previousElementSibling;
    if (!(passwordInput instanceof HTMLInputElement)) {
      return;
    }

    button.addEventListener("click", () => {
      const showingPassword = passwordInput.type === "text";
      passwordInput.type = showingPassword ? "password" : "text";
      button.textContent = showingPassword ? "Show" : "Hide";
      button.setAttribute(
        "aria-label",
        showingPassword ? "Show password" : "Hide password"
      );
    });
  });
}

function setFormMessage(element, message = "", type = "") {
  element.textContent = message;
  element.className = "form-message";
  if (type) {
    element.classList.add(type);
  }
}

function validateEmail(email) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
}

function validatePassword(password) {
  if (password.length < 8) {
    return "Password must be at least 8 characters";
  }

  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return "Password must contain letters and numbers";
  }

  return "";
}

function saveRecentEmail(email) {
  if (!email) {
    return;
  }

  localStorage.setItem(RECENT_EMAIL_STORAGE_KEY, email.trim().toLowerCase());
}

function saveToken(token, remember = false) {
  const storage = remember ? localStorage : sessionStorage;
  const otherStorage = remember ? sessionStorage : localStorage;

  otherStorage.removeItem(TOKEN_STORAGE_KEY);
  storage.setItem(TOKEN_STORAGE_KEY, token);
}

function getToken() {
  return (
    localStorage.getItem(TOKEN_STORAGE_KEY) ||
    sessionStorage.getItem(TOKEN_STORAGE_KEY) ||
    ""
  );
}

function clearSession() {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  sessionStorage.removeItem(TOKEN_STORAGE_KEY);
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.message || "Something went wrong");
  }

  return data;
}

async function redirectIfAuthenticated() {
  const token = getToken();
  if (!token) {
    return;
  }

  try {
    await requestJson(DASHBOARD_ENDPOINT, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    });

    if (
      !window.location.pathname.endsWith("/dashboard") &&
      !window.location.pathname.endsWith("/pages/dashboard.html")
    ) {
      window.location.href =
        window.location.protocol === "file:" ? LOCAL_DASHBOARD_PAGE : "/dashboard";
    }
  } catch (error) {
    clearSession();
  }
}

if (signupForm) {
  signupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setFormMessage(signupMessage);

    const name = signupForm.name.value.trim();
    const email = signupForm.email.value.trim().toLowerCase();
    const password = signupForm.password.value;
    const confirmPassword = signupForm.confirmPassword.value;

    if (!name || !email || !password || !confirmPassword) {
      setFormMessage(signupMessage, "All fields are required", "error");
      return;
    }

    if (!validateEmail(email)) {
      setFormMessage(signupMessage, "Enter a valid email address", "error");
      return;
    }

    const passwordError = validatePassword(password);
    if (passwordError) {
      setFormMessage(signupMessage, passwordError, "error");
      return;
    }

    if (password !== confirmPassword) {
      setFormMessage(signupMessage, "Passwords do not match", "error");
      return;
    }

    const submitButton = signupForm.querySelector("button[type='submit']");
    submitButton.disabled = true;
    submitButton.textContent = "Creating account...";

    try {
      saveRecentEmail(email);
      const data = await requestJson(SIGNUP_ENDPOINT, {
        method: "POST",
        body: JSON.stringify({
          name,
          email,
          password,
          confirmPassword,
        }),
      });

      setFormMessage(signupMessage, data.message, "success");
      container.classList.remove("active");
    } catch (error) {
      setFormMessage(signupMessage, error.message, "error");
    } finally {
      submitButton.disabled = false;
      submitButton.textContent = "Create Account";
    }
  });
}

if (signinForm) {
  signinForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setFormMessage(signinMessage);

    const email = signinForm.email.value.trim().toLowerCase();
    const password = signinForm.password.value;
    const remember = document.getElementById("rememberMe").checked;

    if (!email) {
      setFormMessage(signinMessage, "Email is required", "error");
      return;
    }

    if (!password) {
      setFormMessage(signinMessage, "Password is required", "error");
      return;
    }

    const submitButton = signinForm.querySelector("button[type='submit']");
    submitButton.disabled = true;
    submitButton.textContent = "Signing in...";

    try {
      saveRecentEmail(email);
      const data = await requestJson(LOGIN_ENDPOINT, {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });

      saveToken(data.token, remember);
      setFormMessage(signinMessage, data.message, "success");

      setTimeout(() => {
        window.location.href =
          window.location.protocol === "file:" ? LOCAL_DASHBOARD_PAGE : "/dashboard";
      }, 700);
    } catch (error) {
      setFormMessage(signinMessage, error.message, "error");
    } finally {
      submitButton.disabled = false;
      submitButton.textContent = "Let's Focus";
    }
  });
}

async function handleGoogleCredential(response) {
  const activeMessage = container.classList.contains("active")
    ? signupMessage
    : signinMessage;

  try {
    const data = await requestJson(GOOGLE_ENDPOINT, {
      method: "POST",
      body: JSON.stringify({ token: response.credential }),
    });

    saveToken(data.token, true);
    setFormMessage(activeMessage, "Welcome to FocusFlow", "success");

    setTimeout(() => {
      window.location.href =
        window.location.protocol === "file:" ? LOCAL_DASHBOARD_PAGE : "/dashboard";
    }, 700);
  } catch (error) {
    setFormMessage(activeMessage, error.message, "error");
  }
}

async function initializeGoogleAuth() {
  const signinButton = document.getElementById("googleSigninButton");
  const signupButton = document.getElementById("googleSignupButton");
  const hiddenSignin = document.getElementById("googleSigninHidden");
  const hiddenSignup = document.getElementById("googleSignupHidden");

  function waitForGoogleIdentity(maxAttempts = 20, delayMs = 250) {
    return new Promise((resolve) => {
      let attempts = 0;

      function checkGoogle() {
        attempts += 1;
        if (window.google?.accounts?.id) {
          resolve(true);
          return;
        }

        if (attempts >= maxAttempts) {
          resolve(false);
          return;
        }

        window.setTimeout(checkGoogle, delayMs);
      }

      checkGoogle();
    });
  }

  try {
    const config = await requestJson(GOOGLE_CONFIG_ENDPOINT, { method: "GET" });

    if (!config.googleEnabled) {
      const message = "Google sign-in is not configured on this server";
      signinButton.addEventListener("click", (event) => {
        event.preventDefault();
        setFormMessage(signinMessage, message, "error");
      });
      signupButton.addEventListener("click", (event) => {
        event.preventDefault();
        setFormMessage(signupMessage, message, "error");
      });
      return;
    }

    const googleReady = await waitForGoogleIdentity();

    function clickRenderedGoogleButton(hiddenContainer) {
      const clickableElement = hiddenContainer?.querySelector('div[role="button"], iframe');
      if (!clickableElement) {
        return false;
      }

      clickableElement.dispatchEvent(
        new MouseEvent("click", {
          view: window,
          bubbles: true,
          cancelable: true,
        })
      );
      return true;
    }

    function openGooglePrompt(event, hiddenContainer) {
      event.preventDefault();
      if (!googleReady || !window.google?.accounts?.id) {
        const message = "Google sign-in is still loading";
        setFormMessage(
          container.classList.contains("active") ? signupMessage : signinMessage,
          message,
          "error"
        );
        return;
      }

      if (!clickRenderedGoogleButton(hiddenContainer)) {
        window.google.accounts.id.prompt();
      }
    }

    if (googleReady) {
      window.google.accounts.id.initialize({
        client_id: config.googleClientId,
        callback: handleGoogleCredential,
        ux_mode: "popup",
        auto_select: false,
      });

      window.google.accounts.id.renderButton(hiddenSignin, {
        type: "standard",
        theme: "outline",
        size: "large",
        text: "signin_with",
        width: 240,
      });

      window.google.accounts.id.renderButton(hiddenSignup, {
        type: "standard",
        theme: "outline",
        size: "large",
        text: "signup_with",
        width: 240,
      });
    }

    signinButton.addEventListener("click", (event) =>
      openGooglePrompt(event, hiddenSignin)
    );
    signupButton.addEventListener("click", (event) =>
      openGooglePrompt(event, hiddenSignup)
    );
  } catch (error) {
    signinButton.addEventListener("click", (event) => {
      event.preventDefault();
      setFormMessage(signinMessage, "Google sign-in is unavailable right now", "error");
    });
    signupButton.addEventListener("click", (event) => {
      event.preventDefault();
      setFormMessage(signupMessage, "Google sign-in is unavailable right now", "error");
    });
  }
}

initializePasswordToggles();

if (signinForm?.email) {
  signinForm.email.addEventListener("input", (event) => {
    saveRecentEmail(event.target.value);
  });
}

if (signupForm?.email) {
  signupForm.email.addEventListener("input", (event) => {
    saveRecentEmail(event.target.value);
  });
}

const signUpButton = document.getElementById("signUp");
const signInButton = document.getElementById("signIn");
const goSignUp = document.getElementById("goSignUp");
const goSignIn = document.getElementById("goSignIn");

if (signUpButton) {
  signUpButton.addEventListener("click", () => {
    container.classList.add("active");
    setFormMessage(signinMessage);
  });
}

if (signInButton) {
  signInButton.addEventListener("click", () => {
    container.classList.remove("active");
    setFormMessage(signupMessage);
  });
}

if (goSignUp) {
  goSignUp.addEventListener("click", () => {
    container.classList.add("active");
    setFormMessage(signinMessage);
  });
}

if (goSignIn) {
  goSignIn.addEventListener("click", () => {
    container.classList.remove("active");
    setFormMessage(signupMessage);
  });
}

redirectIfAuthenticated();
initializeGoogleAuth();
