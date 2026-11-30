document.addEventListener('DOMContentLoaded', () => {
  const MAX_BYTES = 26214400; // 25 MB (SEG-07)
  const fileInput = document.getElementById('archivo_diseno');
  const fileInfo = document.getElementById('fileInfoText');
  const container = document.getElementById('insumosContainer');
  const addBtn = document.getElementById('addInsumoBtn');
  const fechaInput = document.getElementById('fecha_compromiso');

  // Establecer fecha mínima hoy (CP-08)
  if (fechaInput) {
    const today = new Date().toISOString().split('T')[0];
    fechaInput.min = today;
  }

  // Validación cliente de tamaño de archivo (25 MB)
  if (fileInput && fileInfo) {
    fileInput.addEventListener('change', () => {
      const file = fileInput.files[0];
      if (!file) {
        fileInfo.textContent = 'Ningún archivo seleccionado (máximo 25 MB).';
        return;
      }
      if (file.size > MAX_BYTES) {
        alert('El archivo supera el límite máximo permitido de 25 MB.');
        fileInput.value = '';
        fileInfo.textContent = 'Archivo rechazado por superar 25 MB.';
        return;
      }
      const mb = (file.size / (1024 * 1024)).toFixed(2);
      fileInfo.textContent = `Seleccionado: ${file.name} (${mb} MB)`;
    });
  }

  // Clonar fila de insumos
  if (addBtn && container) {
    addBtn.addEventListener('click', () => {
      const firstRow = container.querySelector('.insumo-row');
      if (!firstRow) return;
      const clone = firstRow.cloneNode(true);
      clone.querySelectorAll('select, input').forEach((el) => { el.value = ''; });
      container.appendChild(clone);
    });

    container.addEventListener('click', (e) => {
      if (e.target.classList.contains('remove-insumo-btn')) {
        const rows = container.querySelectorAll('.insumo-row');
        if (rows.length > 1) {
          e.target.closest('.insumo-row').remove();
        }
      }
    });
  }
});