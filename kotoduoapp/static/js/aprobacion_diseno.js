document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('aprobacionForm');
  const resultadoInput = document.getElementById('resultadoInput');
  const obsInput = document.getElementById('observacion');
  const btnAprobar = document.getElementById('btnAprobar');
  const btnRechazar = document.getElementById('btnRechazar');

  if (!form || !resultadoInput) return;

  btnAprobar.addEventListener('click', () => {
    resultadoInput.value = 'APROBADO';
    form.submit();
  });

  btnRechazar.addEventListener('click', () => {
    // Regla UI-05 / CP-07: observación obligatoria al rechazar
    if (!obsInput.value.trim()) {
      alert('Debes ingresar una observación obligatoria antes de rechazar el diseño.');
      obsInput.focus();
      return;
    }
    resultadoInput.value = 'RECHAZADO';
    form.submit();
  });
});