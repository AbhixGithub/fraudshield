(function () {
  "use strict";

  let user = null;

  function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value || "—";
  }

  function fill(userData) {
    user = userData;
    setText("profileName", user.name);
    setText("profileEmail", user.email);
    setText("profileRole", user.role);
    setText("profileJoined", FS.dateOnly(user.created_at));
    setText("profileLastLogin", FS.dateTime(user.last_login_at));
    const avatar = document.getElementById("profileAvatar");
    avatar.textContent = user.initials;
    avatar.style.background = user.avatar_color;

    document.getElementById("name").value = user.name;
    document.getElementById("email").value = user.email;
    document.getElementById("role").value = user.role;
    const prefs = user.preferences || {};
    document.getElementById("timezone").value = prefs.timezone || "UTC";
    const threshold = Math.round(Number(prefs.alert_threshold || 0.5) * 100);
    document.getElementById("alert_threshold").value = String(threshold);
    document.getElementById("thresholdValue").textContent = threshold + "%";
    document.getElementById("email_alerts").checked = Boolean(prefs.email_alerts);

    const sidebarName = document.querySelector(".sidebar-user-name");
    const sidebarRole = document.querySelector(".sidebar-user-role");
    const chipName = document.querySelector(".user-chip-name");
    const chips = document.querySelectorAll(".avatar.sm, .sidebar-user .avatar");
    if (sidebarName) sidebarName.textContent = user.name;
    if (chipName) chipName.textContent = user.name;
    if (sidebarRole) sidebarRole.textContent = user.role;
    chips.forEach((el) => {
      el.textContent = user.initials;
      el.style.background = user.avatar_color;
    });
  }

  async function load() {
    try {
      const payload = await FS.api("/api/auth/me");
      fill(payload.data.user);
    } catch (error) {
      FS.toast(error.message, "error");
    }
  }

  const profileForm = document.getElementById("profileForm");
  profileForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    FS.clearFieldErrors(profileForm);
    const button = document.getElementById("saveProfileBtn");
    const name = document.getElementById("name").value.trim();
    if (name.length < 2) {
      FS.showFieldErrors(profileForm, { name: "Use 2-80 characters." });
      return;
    }
    FS.setBusy(button, true, "Saving…");
    try {
      const payload = await FS.api("/api/me", {
        method: "PATCH",
        body: {
          name,
          preferences: {
            timezone: document.getElementById("timezone").value,
          },
        },
      });
      fill(payload.data.user);
      FS.toast("Profile updated.", "success");
    } catch (error) {
      if (error.fields) FS.showFieldErrors(profileForm, error.fields);
      FS.toast(error.message, "error");
    } finally {
      FS.setBusy(button, false);
    }
  });

  const thresholdInput = document.getElementById("alert_threshold");
  thresholdInput.addEventListener("input", () => {
    document.getElementById("thresholdValue").textContent = thresholdInput.value + "%";
  });

  const preferencesForm = document.getElementById("preferencesForm");
  preferencesForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = document.getElementById("savePrefsBtn");
    FS.setBusy(button, true, "Saving…");
    try {
      const payload = await FS.api("/api/me", {
        method: "PATCH",
        body: {
          preferences: {
            alert_threshold: Number(thresholdInput.value) / 100,
            email_alerts: document.getElementById("email_alerts").checked,
          },
        },
      });
      fill(payload.data.user);
      FS.toast("Alert preferences saved.", "success");
    } catch (error) {
      if (error.fields) FS.showFieldErrors(preferencesForm, error.fields);
      FS.toast(error.message, "error");
    } finally {
      FS.setBusy(button, false);
    }
  });

  const passwordForm = document.getElementById("passwordForm");
  passwordForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    FS.clearFieldErrors(passwordForm);
    const button = document.getElementById("changePasswordBtn");
    const current = document.getElementById("current_password").value;
    const next = document.getElementById("new_password").value;
    const confirm = document.getElementById("confirm_password").value;
    if (!current || !next || !confirm) {
      FS.toast("Complete all password fields.", "error");
      return;
    }
    if (next !== confirm) {
      FS.showFieldErrors(passwordForm, { confirm_password: "Passwords do not match." });
      return;
    }
    FS.setBusy(button, true, "Updating…");
    try {
      await FS.api("/api/auth/change-password", {
        method: "POST",
        body: { current_password: current, new_password: next, confirm_password: confirm },
      });
      passwordForm.reset();
      FS.toast("Password updated successfully.", "success");
    } catch (error) {
      if (error.fields) FS.showFieldErrors(passwordForm, error.fields);
      FS.toast(error.message, "error", 6000);
    } finally {
      FS.setBusy(button, false);
    }
  });

  document.querySelectorAll(".toggle-pass").forEach((button) => {
    button.addEventListener("click", () => {
      const input = document.getElementById(button.dataset.target);
      if (!input) return;
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.innerHTML = '<i class="bi ' + (show ? "bi-eye-slash" : "bi-eye") + '"></i>';
    });
  });

  document.getElementById("settingsLogout").addEventListener("click", async () => {
    try {
      await FS.api("/api/auth/logout", { method: "POST" });
    } catch (error) {
      // Session may already be gone.
    }
    window.location.href = "/login";
  });

  document.addEventListener("DOMContentLoaded", load);
})();
