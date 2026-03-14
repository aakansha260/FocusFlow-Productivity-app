const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const form = document.getElementById("resetPasswordForm");
const message = document.getElementById("resetPasswordMessage");
const token = new URLSearchParams(window.location.search).get("token") || "";
const LOCAL_SIGNUP_PAGE = "pages/signup.html";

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

function setMessage(text = "", type = "") {
  message.textContent = text;
  message.className = "form-message";
  if (type) {
    message.classList.add(type);
  }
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

if (!token) {
  setMessage("This reset link is invalid or has expired", "error");
}

initializePasswordToggles();

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  setMessage();

  if (!token) {
    setMessage("This reset link is invalid or has expired", "error");
    return;
  }

  const password = form.password.value;
  const confirmPassword = form.confirmPassword.value;

  if (!password || !confirmPassword) {
    setMessage("All fields are required", "error");
    return;
  }

  const passwordError = validatePassword(password);
  if (passwordError) {
    setMessage(passwordError, "error");
    return;
  }

  if (password !== confirmPassword) {
    setMessage("Passwords do not match", "error");
    return;
  }

  const submitButton = form.querySelector("button");
  submitButton.disabled = true;
  submitButton.textContent = "Updating...";

  try {
    const response = await fetch(`${BASE_URL}/api/reset-password`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ token, password, confirmPassword }),
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.message || "Something went wrong");
    }

    setMessage(data.message, "success");
    form.reset();

    window.setTimeout(() => {
      window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
    }, 1200);
  } catch (error) {
    setMessage(error.message, "error");
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Update password";
  }
});
