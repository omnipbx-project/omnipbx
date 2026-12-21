(function () {
  const modal = document.getElementById("setup-details-modal");
  const openButton = document.getElementById("open-setup-details-modal");
  const closeButton = document.getElementById("close-setup-details-modal");
  const cancelButton = document.getElementById("cancel-setup-details-modal");

  if (!modal || !openButton) return;

  function openModal() {
    modal.hidden = false;
    document.body.classList.add("settings-modal-open");
    const firstInput = modal.querySelector("form input, form select, form button");
    if (firstInput) firstInput.focus();
  }

  function closeModal() {
    modal.hidden = true;
    document.body.classList.remove("settings-modal-open");
    openButton.focus();
  }

  openButton.addEventListener("click", openModal);
  closeButton?.addEventListener("click", closeModal);
  cancelButton?.addEventListener("click", closeModal);
  modal.addEventListener("click", function (event) {
    if (event.target === modal) closeModal();
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !modal.hidden) closeModal();
  });

  // Date, Time & Location Modal
  const dtModal = document.getElementById("datetime-modal");
  const dtOpenBtn = document.getElementById("open-datetime-modal");
  const dtCloseBtn = document.getElementById("close-datetime-modal");
  const dtCancelBtn = document.getElementById("cancel-datetime-modal");
  const modeNet = document.getElementById("sync-mode-network");
  const modeMan = document.getElementById("sync-mode-manual");
  const manualField = document.getElementById("manual-datetime-field");
  const dtSubmitBtn = document.getElementById("btn-submit-datetime");
  const manualDtInput = document.getElementById("manual_datetime");

  if (dtModal && dtOpenBtn) {
    function openDtModal() {
      dtModal.style.display = "grid";
      dtModal.hidden = false;
      document.body.classList.add("settings-modal-open");
      // Populate current local time into input as default
      const now = new Date();
      now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
      if (manualDtInput) {
        manualDtInput.value = now.toISOString().slice(0, 16);
      }
    }

    function closeDtModal() {
      dtModal.style.display = "none";
      dtModal.hidden = true;
      document.body.classList.remove("settings-modal-open");
      dtOpenBtn.focus();
    }

    function updateSyncMode() {
      if (modeMan?.checked) {
        if (manualField) manualField.style.display = "block";
        if (dtSubmitBtn) dtSubmitBtn.textContent = "Apply Manual Time";
      } else {
        if (manualField) manualField.style.display = "none";
        if (dtSubmitBtn) dtSubmitBtn.textContent = "Sync Clock by Network";
      }
    }

    modeNet?.addEventListener("change", updateSyncMode);
    modeMan?.addEventListener("change", updateSyncMode);

    dtOpenBtn.addEventListener("click", openDtModal);
    dtCloseBtn?.addEventListener("click", closeDtModal);
    dtCancelBtn?.addEventListener("click", closeDtModal);
    dtModal.addEventListener("click", function (event) {
      if (event.target === dtModal) closeDtModal();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !dtModal.hidden) closeDtModal();
    });
  }
})();
