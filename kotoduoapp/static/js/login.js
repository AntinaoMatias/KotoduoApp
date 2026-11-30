document.addEventListener('DOMContentLoaded', () => {
  const brandLogoImg = document.getElementById('brandLogoImg');
  const brandLogoFallback = document.getElementById('brandLogoFallback');
  const form = document.getElementById('loginForm');
  const usernameInput = document.getElementById('username');
  const passwordInput = document.getElementById('password');
  const togglePasswordBtn = document.getElementById('togglePasswordBtn');
  const statusBanner = document.getElementById('statusBanner');
  const submitBtn = document.getElementById('submitBtn');

  if (brandLogoImg && brandLogoFallback) {
    brandLogoImg.addEventListener('error', () => {
      brandLogoImg.style.display = 'none';
      brandLogoFallback.classList.remove('hidden');
      brandLogoFallback.classList.add('inline-flex');
    });
  }

  // Reactivar el botón si el usuario cambia de cuenta tras un bloqueo
  if (usernameInput && submitBtn) {
    usernameInput.addEventListener('input', () => {
      if (submitBtn.disabled) {
        submitBtn.disabled = false;
        submitBtn.classList.remove('opacity-50', 'cursor-not-allowed');
        submitBtn.textContent = 'Ingresar';
      }
      if (statusBanner && !statusBanner.classList.contains('hidden')) {
        statusBanner.classList.add('hidden');
      }
    });
  }

  if (togglePasswordBtn && passwordInput) {
    togglePasswordBtn.addEventListener('click', () => {
      const isHidden = passwordInput.type === 'password';
      passwordInput.type = isHidden ? 'text' : 'password';
      togglePasswordBtn.textContent = isHidden ? 'Ocultar' : 'Mostrar';
    });
  }

  function showError(message) {
    if (!statusBanner) return;
    statusBanner.classList.remove('hidden');
    statusBanner.classList.add('bg-rose-50', 'border', 'border-rose-300', 'text-rose-900');
    statusBanner.textContent = message;
  }

  if (form) {
    form.addEventListener('submit', (e) => {
      const user = usernameInput.value.trim();
      const pass = passwordInput.value;

      if (!user || !pass) {
        e.preventDefault();
        showError('Por favor, completa tu usuario y contraseña.');
        return;
      }

      submitBtn.disabled = true;
      submitBtn.textContent = 'Verificando...';
    });
  }
});