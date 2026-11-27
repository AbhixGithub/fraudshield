(function () {
  "use strict";

  const alertBox = document.getElementById("authAlert");

  function showAlert(message) {
    if (!alertBox) return;
    alertBox.textContent = message;
    alertBox.classList.add("show");
  }

  function hideAlert() {
    if (alertBox) alertBox.classList.remove("show");
  }

  document.querySelectorAll(".toggle-pass").forEach((button) => {
    button.addEventListener("click", () => {
      const input = document.getElementById(button.dataset.target);
      if (!input) return;
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.innerHTML = '<i class="bi ' + (show ? "bi-eye-slash" : "bi-eye") + '"></i>';
    });
  });

  document.querySelectorAll(".demo-cred").forEach((card) => {
    card.addEventListener("click", () => {
      const email = document.getElementById("email");
      const password = document.getElementById("password");
      if (email) email.value = card.dataset.email || "";
      if (password) password.value = card.dataset.password || "";
      hideAlert();
      FS.toast("Demo credentials filled in. Click sign in to continue.", "info");
    });
  });

  function safeNext() {
    const next = new URLSearchParams(window.location.search).get("next");
    if (next && next.startsWith("/") && !next.startsWith("//")) return next;
    return "/dashboard";
  }

  const loginForm = document.getElementById("loginForm");
  if (loginForm) {
    loginForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      hideAlert();
      FS.clearFieldErrors(loginForm);
      const button = document.getElementById("loginBtn");
      const email = document.getElementById("email").value.trim();
      const password = document.getElementById("password").value;
      if (!email || !password) {
        showAlert("Enter your email and password to continue.");
        return;
      }
      FS.setBusy(button, true, "Signing in…");
      try {
        const payload = await FS.api("/api/auth/login", {
          method: "POST",
          body: { email, password },
        });
        FS.setToken(payload.data.csrf_token);
        window.location.href = safeNext();
      } catch (error) {
        showAlert(error.message);
        FS.setBusy(button, false);
      }
    });
  }

  const registerForm = document.getElementById("registerForm");
  if (registerForm) {
    registerForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      hideAlert();
      FS.clearFieldErrors(registerForm);
      const button = document.getElementById("registerBtn");
      const name = document.getElementById("name").value.trim();
      const email = document.getElementById("email").value.trim();
      const password = document.getElementById("password").value;
      const confirm = document.getElementById("confirm_password").value;
      if (!name || !email || !password || !confirm) {
        showAlert("Complete every field to create your account.");
        return;
      }
      if (password !== confirm) {
        FS.showFieldErrors(registerForm, { confirm_password: "Passwords do not match." });
        return;
      }
      FS.setBusy(button, true, "Creating account…");
      try {
        const payload = await FS.api("/api/auth/register", {
          method: "POST",
          body: { name, email, password, confirm_password: confirm },
        });
        FS.setToken(payload.data.csrf_token);
        window.location.href = "/dashboard";
      } catch (error) {
        if (error.fields && Object.keys(error.fields).length) {
          FS.showFieldErrors(registerForm, error.fields);
        }
        showAlert(error.message);
        FS.setBusy(button, false);
      }
    });
  }
})();
