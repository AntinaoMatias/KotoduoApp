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

  togglePasswordBtn.addEventListener('click', () => {
    const isHidden = passwordInput.type === 'password';
    passwordInput.type = isHidden ? 'text' : 'password';
    togglePasswordBtn.textContent = isHidden ? 'Ocultar' : 'Mostrar';
  });

  function showError(message) {
    statusBanner.classList.remove('hidden');
    statusBanner.classList.add('bg-rose-50', 'border', 'border-rose-300', 'text-rose-900');
    statusBanner.textContent = message;
  }

  form.addEventListener('submit', (e) => {
    const user = usernameInput.value.trim();
    const pass = passwordInput.value;

    if (!user || !pass) {
      e.preventDefault();
      showError('Por favor, completa tu usuario y contraseña.');
      return;
    }

    // Evita doble clic mientras el servidor valida Argon2id
    submitBtn.disabled = true;
    submitBtn.textContent = 'Verificando...';
  });
});