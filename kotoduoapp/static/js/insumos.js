document.addEventListener('DOMContentLoaded', () => {
  const buttons = document.querySelectorAll('.urgencia-btn');
  const urgenciaInput = document.getElementById('urgenciaInput');

  buttons.forEach((btn) => {
    btn.addEventListener('click', () => {
      urgenciaInput.value = btn.dataset.urgencia;
      buttons.forEach((b) => {
        const active = b === btn;
        b.className = active
          ? 'urgencia-btn py-2 rounded-xl bg-rose-600 text-white'
          : 'urgencia-btn py-2 rounded-xl border border-koto-gray text-koto-dark bg-white';
      });
    });
  });
});