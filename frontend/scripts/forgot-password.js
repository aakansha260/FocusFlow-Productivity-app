const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const RECENT_EMAIL_STORAGE_KEY = "focusflow_recent_email";
const form = document.getElementById("forgotPasswordForm");
const message = document.getElementById("forgotPasswordMessage");
const registeredEmailElement = document.getElementById("registeredEmail");
const resetLinkBox = document.getElementById("resetLinkBox");
const resetLinkElement = document.getElementById("resetLink");

function setMessage(text = "", type = "") {
  message.textContent = text;
  message.className = "form-message";
  if (type) {
    message.classList.add(type);
  }
}

function isValidEmail(email) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
}

function getStoredEmail() {
  return (localStorage.getItem(RECENT_EMAIL_STORAGE_KEY) || "")
    .trim()
    .toLowerCase();
}

function formatMaskedEmail(email) {
  const [localPart, domain = ""] = email.split("@");
  if (!localPart || !domain) {
    return email;
  }

  const visibleStart = localPart.slice(0, 2);
  const maskedPart = "*".repeat(Math.max(localPart.length - 2, 2));
  return `${visibleStart}${maskedPart}@${domain}`;
}

const email = getStoredEmail();
registeredEmailElement.textContent = email
  ? formatMaskedEmail(email)
  : "No registered email found yet.";

if (!email) {
  setMessage(
    "Go back to sign in, enter your registered email once, and then try forgot password again.",
    "error"
  );
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  resetLinkBox.classList.add("hidden");
  setMessage();

  if (!isValidEmail(email)) {
    setMessage(
      "We could not find a valid registered email. Go back and enter it on the sign-in page first.",
      "error"
    );
    return;
  }

  const submitButton = form.querySelector("button");
  submitButton.disabled = true;
  submitButton.textContent = "Sending...";

  try {
    const response = await fetch(`${BASE_URL}/api/forgot-password`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ email }),
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.message || "Something went wrong");
    }

    setMessage(
      data.debugMessage
        ? `${data.debugMessage} Reset link prepared for ${formatMaskedEmail(email)}.`
        : data.resetLink
        ? `Reset link created successfully for ${formatMaskedEmail(email)}.`
        : `If an account exists, a reset link has been sent to ${formatMaskedEmail(email)}. Please check your inbox.`,
      "success"
    );

    if (data.resetLink) {
      resetLinkElement.href = data.resetLink;
      resetLinkElement.textContent = data.resetLink;
      resetLinkBox.classList.remove("hidden");
    }
  } catch (error) {
    setMessage(error.message, "error");
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "Send reset link";
  }
});
