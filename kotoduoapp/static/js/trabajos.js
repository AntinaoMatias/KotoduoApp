document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('filterForm');
  if (!form) return;

  const selects = form.querySelectorAll('select');
  selects.forEach((select) => {
    select.addEventListener('change', () => form.submit());
  });
});