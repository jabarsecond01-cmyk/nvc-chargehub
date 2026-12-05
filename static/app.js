const themeToggle = document.querySelector("#themeToggle");
const root = document.documentElement;
const savedTheme = localStorage.getItem("nvc-chargehub-theme");

if (savedTheme === "dark" || savedTheme === "light") {
  root.dataset.theme = savedTheme;
}

themeToggle?.addEventListener("click", () => {
  const nextTheme = root.dataset.theme === "dark" ? "light" : "dark";
  root.dataset.theme = nextTheme;
  localStorage.setItem("nvc-chargehub-theme", nextTheme);
});

const staffShell = document.querySelector("#staffShell");
const sidebarToggle = document.querySelector("#sidebarToggle");
const sidebarScrim = document.querySelector("#sidebarScrim");
const staffSidebar = document.querySelector("#staffSidebar");
const staffContent = document.querySelector(".staff-content");

const setSidebarOpen = (open, restoreFocus = false) => {
  if (!staffShell || !sidebarToggle || !staffSidebar) return;
  const isMobile = window.matchMedia("(max-width: 767px)").matches;
  if (isMobile) {
    document.body.classList.toggle("sidebar-open", open);
    staffSidebar.inert = !open;
    staffSidebar.setAttribute("aria-hidden", String(!open));
    if (staffContent) staffContent.inert = open;
  } else {
    staffShell.classList.toggle("sidebar-collapsed", !open);
    staffSidebar.inert = false;
    staffSidebar.removeAttribute("aria-hidden");
    if (staffContent) staffContent.inert = false;
  }
  sidebarToggle.setAttribute("aria-expanded", String(open));
  sidebarToggle.setAttribute(
    "aria-label",
    isMobile
      ? (open ? "Close navigation" : "Open navigation")
      : (open ? "Collapse navigation" : "Expand navigation"),
  );
  if (restoreFocus) sidebarToggle.focus();
};

if (staffShell) {
  const isMobile = window.matchMedia("(max-width: 767px)").matches;
  const isCompact = window.matchMedia("(max-width: 1100px)").matches;
  setSidebarOpen(!isMobile && !isCompact);
}

sidebarToggle?.addEventListener("click", () => {
  const isMobile = window.matchMedia("(max-width: 767px)").matches;
  const isOpen = isMobile
    ? document.body.classList.contains("sidebar-open")
    : !staffShell.classList.contains("sidebar-collapsed");
  setSidebarOpen(!isOpen);
  if (!isOpen && isMobile) staffSidebar?.querySelector(".sidebar-link")?.focus();
});

sidebarScrim?.addEventListener("click", () => setSidebarOpen(false, true));

const sidebarLinks = staffSidebar?.querySelectorAll(".sidebar-nav .sidebar-link[href]");
const updateSidebarActiveLink = () => {
  if (!sidebarLinks) return;
  const hash = window.location.hash || "#dashboard";
  sidebarLinks.forEach((link) => {
    const active = new URL(link.href).hash === hash;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
};
updateSidebarActiveLink();
window.addEventListener("hashchange", updateSidebarActiveLink);

staffSidebar?.querySelectorAll(".sidebar-link[href]").forEach((link) => {
  link.addEventListener("click", () => {
    if (window.matchMedia("(max-width: 767px)").matches) {
      window.setTimeout(() => setSidebarOpen(false, true), 0);
    }
  });
});

window.addEventListener("resize", () => {
  if (!staffShell) return;
  if (window.matchMedia("(max-width: 767px)").matches) {
    setSidebarOpen(false);
    return;
  }
  setSidebarOpen(!staffShell.classList.contains("sidebar-collapsed"));
});

const borrowStationSelect = document.querySelector("#borrowStationSelect");
const borrowModelSelect = document.querySelector("#borrowModelSelect");
const borrowAvailabilityHint = document.querySelector("#borrowAvailabilityHint");

if (borrowStationSelect && borrowModelSelect && borrowAvailabilityHint) {
  const modelOptions = Array.from(borrowModelSelect.options)
    .filter((option) => option.dataset.stationId);
  const modelPlaceholder = borrowModelSelect.options[0];

  const updateBorrowModels = () => {
    const stationId = borrowStationSelect.value;
    const stationName = borrowStationSelect.selectedOptions[0]?.textContent.trim();
    const stationModels = modelOptions.filter((option) => option.dataset.stationId === stationId);
    const availableCount = stationModels.reduce(
      (total, option) => total + Number(option.dataset.availableCount || 0),
      0,
    );
    const rentedCount = stationModels.reduce(
      (total, option) => total + Number(option.dataset.rentedCount || 0),
      0,
    );

    borrowModelSelect.value = "";
    modelOptions.forEach((option) => {
      const belongsToStation = Boolean(stationId) && option.dataset.stationId === stationId;
      option.hidden = !belongsToStation;
      option.disabled = !belongsToStation || Number(option.dataset.availableCount || 0) === 0;
    });

    if (!stationId) {
      borrowModelSelect.disabled = true;
      modelPlaceholder.textContent = "Choose a station first";
      borrowAvailabilityHint.dataset.state = "info";
      borrowAvailabilityHint.textContent = "Choose a station to see its available powerbanks. Rented units will be marked unavailable.";
      return;
    }

    if (stationModels.length === 0) {
      borrowModelSelect.disabled = true;
      modelPlaceholder.textContent = "No powerbanks stocked at this station";
      borrowAvailabilityHint.dataset.state = "empty";
      borrowAvailabilityHint.textContent = `No powerbanks are stocked at ${stationName}. Choose another station or ask NVC staff.`;
      return;
    }

    borrowModelSelect.disabled = false;
    if (availableCount === 0) {
      modelPlaceholder.textContent = "No available powerbanks";
      borrowAvailabilityHint.dataset.state = "unavailable";
      borrowAvailabilityHint.textContent = rentedCount === 1
        ? `The powerbank at ${stationName} is currently rented and unavailable.`
        : `All ${rentedCount} powerbanks at ${stationName} are currently rented and unavailable.`;
      return;
    }

    modelPlaceholder.textContent = "Select an available powerbank";
    borrowAvailabilityHint.dataset.state = "available";
    borrowAvailabilityHint.textContent = `${availableCount} available at ${stationName}${rentedCount ? ` · ${rentedCount} rented and unavailable` : ""}.`;
  };

  borrowStationSelect.addEventListener("change", updateBorrowModels);
  borrowStationSelect.closest("form")?.addEventListener("reset", () => {
    window.setTimeout(updateBorrowModels, 0);
  });
  updateBorrowModels();
}

const profileMenu = document.querySelector(".profile-menu");
themeToggle?.addEventListener("click", () => {
  if (profileMenu) profileMenu.open = false;
});

document.addEventListener("click", (event) => {
  if (profileMenu?.open && event.target instanceof Node && !profileMenu.contains(event.target)) {
    profileMenu.open = false;
  }

  if (event.target instanceof Element) {
    document.querySelectorAll(".create-disclosure[open], .edit-disclosure[open]").forEach((details) => {
      if (!details.contains(event.target)) details.open = false;
    });
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && profileMenu?.open) {
    profileMenu.open = false;
    profileMenu.querySelector("summary")?.focus();
  }
  if (event.key === "Escape" && document.body.classList.contains("sidebar-open")) {
    setSidebarOpen(false, true);
  }
  if (event.key === "Escape") {
    document.querySelectorAll(".create-disclosure[open], .edit-disclosure[open]").forEach((details) => {
      details.open = false;
    });
  }
});

profileMenu?.querySelectorAll(".profile-menu-item[href]").forEach((link) => {
  link.addEventListener("click", () => {
    profileMenu.open = false;
  });
});
profileMenu?.querySelector(".profile-menu-signout")?.addEventListener("submit", () => {
  profileMenu.open = false;
});

const profileImageInput = document.querySelector("#profileImageInput");
const profileImagePreview = document.querySelector("#profileImagePreview");
const profileImageHelp = document.querySelector("#profileImageHelp");
let profileImageObjectUrl = null;

if (profileImageInput && profileImagePreview && profileImageHelp) {
  const originalImageSrc = profileImagePreview.dataset.originalSrc;
  const allowedTypes = ["image/jpeg", "image/png", "image/webp"];
  const allowedExtensions = [".jpg", ".jpeg", ".png", ".webp"];
  const defaultHelpText = profileImageHelp.textContent;

  const restoreProfileImagePreview = () => {
    if (profileImageObjectUrl) {
      URL.revokeObjectURL(profileImageObjectUrl);
      profileImageObjectUrl = null;
    }
    profileImagePreview.src = originalImageSrc;
    profileImageHelp.textContent = defaultHelpText;
  };

  profileImageInput.addEventListener("change", () => {
    const file = profileImageInput.files?.[0];
    if (!file) {
      restoreProfileImagePreview();
      return;
    }

    const extension = file.name.slice(file.name.lastIndexOf(".")).toLocaleLowerCase();
    const supportedType = allowedTypes.includes(file.type)
      || (!file.type && allowedExtensions.includes(extension));
    if (!supportedType || file.size > 2 * 1024 * 1024) {
      profileImageInput.value = "";
      restoreProfileImagePreview();
      profileImageHelp.textContent = !supportedType
        ? "Choose a JPEG, PNG, or WebP image."
        : "The image must be no larger than 2 MB.";
      return;
    }

    if (profileImageObjectUrl) URL.revokeObjectURL(profileImageObjectUrl);
    profileImageObjectUrl = URL.createObjectURL(file);
    profileImagePreview.src = profileImageObjectUrl;
    profileImageHelp.textContent = `${file.name} · ${(file.size / 1024).toFixed(0)} KB`;
  });

  profileImageInput.closest("form")?.addEventListener("reset", () => {
    window.setTimeout(restoreProfileImagePreview, 0);
  });

  window.addEventListener("pagehide", () => {
    if (profileImageObjectUrl) URL.revokeObjectURL(profileImageObjectUrl);
  });
}

const confirmationDialog = document.querySelector("#actionConfirm");
const confirmationMessage = document.querySelector("#actionConfirmMessage");
const confirmActionButton = document.querySelector("#confirmAction");
let pendingForm = null;

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;

  if (form.dataset.confirm && form.dataset.confirmed !== "true") {
    event.preventDefault();
    pendingForm = form;
    confirmationMessage.textContent = form.dataset.confirm;
    confirmationDialog.showModal();
    return;
  }

  if (form.dataset.submitting === "true") {
    event.preventDefault();
    return;
  }

  form.dataset.submitting = "true";
  const submitButton = event.submitter || form.querySelector('button[type="submit"]');
  if (submitButton && !submitButton.disabled) {
    submitButton.disabled = true;
    submitButton.classList.add("is-loading");
    submitButton.setAttribute("aria-busy", "true");
  }
});

confirmActionButton?.addEventListener("click", () => {
  if (!pendingForm) return;
  const form = pendingForm;
  pendingForm = null;
  confirmationDialog.close();
  form.dataset.confirmed = "true";
  form.requestSubmit();
});

confirmationDialog?.addEventListener("close", () => {
  pendingForm = null;
});

document.querySelector("#cancelConfirmation")?.addEventListener("click", () => {
  confirmationDialog.close();
});

document.addEventListener("click", (event) => {
  const openButton = event.target.closest("[data-dialog-target]");
  if (openButton) {
    document.getElementById(openButton.dataset.dialogTarget)?.showModal();
    return;
  }

  const historyLink = event.target.closest("[data-rental-history-filter]");
  if (historyLink) {
    const filter = document.querySelector("#rentalFilter");
    if (filter) {
      filter.value = historyLink.dataset.rentalHistoryFilter;
      filter.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }

  const closeButton = event.target.closest("[data-close-dialog]");
  if (closeButton) {
    closeButton.closest("dialog")?.close();
  }

  const resetFilterButton = event.target.closest("[data-filter-reset]");
  if (resetFilterButton) {
    const filter = document.querySelector(resetFilterButton.dataset.filterReset);
    if (filter) {
      filter.value = "";
      filter.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }

  if (event.target.closest("[data-print]")) {
    window.print();
  }
});

document.addEventListener("reset", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.dataset.cancelClose !== "true") return;
  window.setTimeout(() => {
    const details = form.closest("details");
    if (details) details.open = false;
  }, 0);
});

document.querySelectorAll("[data-filter-target]").forEach((filter) => {
  const list = document.querySelector(filter.dataset.filterTarget);
  if (!list) return;

  filter.addEventListener("input", () => {
    const query = filter.value.trim().toLocaleLowerCase();
    let visibleCount = 0;
    list.querySelectorAll("[data-filter-item]").forEach((item) => {
      const visible = item.textContent.toLocaleLowerCase().includes(query);
      item.hidden = !visible;
      if (visible) visibleCount += 1;
    });

    const count = document.querySelector(`[data-filter-count="${list.id}"]`);
    if (count) count.textContent = `${visibleCount} shown`;
  });
});
