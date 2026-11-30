document.addEventListener('DOMContentLoaded', () => {
  const modal = document.getElementById('detenerModal');
  const openBtn = document.getElementById('openDetenerModalBtn');
  const closeBtn = document.getElementById('closeDetenerModalBtn');
  const detenerForm = document.getElementById('detenerForm');
  const motivoInput = document.getElementById('motivo_detencion');

  if (openBtn && modal) {
    openBtn.addEventListener('click', () => {
      modal.classList.remove('hidden');
      if (motivoInput) motivoInput.focus();
    });
  }

  if (closeBtn && modal) {
    closeBtn.addEventListener('click', () => {
      modal.classList.add('hidden');
    });
  }

  if (detenerForm && motivoInput) {
    detenerForm.addEventListener('submit', (e) => {
      if (!motivoInput.value.trim()) {
        e.preventDefault();
        alert('El motivo de detención es obligatorio.');
      }
    });
  }
});