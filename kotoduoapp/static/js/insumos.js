document.addEventListener('DOMContentLoaded', () => {
  const buttons = document.querySelectorAll('.urgencia-btn');
  const urgenciaInput = document.getElementById('urgenciaInput');

  buttons.forEach((btn) => {
    btn.addEventListener('click', () => {
      const val = btn.dataset.urgencia;
      urgenciaInput.value = val;

      buttons.forEach((b) => {
        const isSelected = b === btn;
        if (!isSelected) {
          b.className = 'urgencia-btn py-2 rounded-xl border border-koto-gray text-koto-dark bg-white';
        } else if (val === 'Agotado') {
          b.className = 'urgencia-btn py-2 rounded-xl bg-rose-600 text-white';
        } else {
          b.className = 'urgencia-btn py-2 rounded-xl bg-amber-500 text-white';
        }
      });
    });
  });
});