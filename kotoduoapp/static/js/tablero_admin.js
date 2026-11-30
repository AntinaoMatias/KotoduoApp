document.addEventListener('DOMContentLoaded', () => {
  const tabBtns = document.querySelectorAll('.admin-tab-btn');
  const panels = document.querySelectorAll('.admin-tab-panel');

  tabBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;

      tabBtns.forEach((b) => {
        const active = b === btn;
        b.className = active
          ? 'admin-tab-btn px-3 py-1.5 rounded-lg bg-koto-mid text-white'
          : 'admin-tab-btn px-3 py-1.5 rounded-lg text-koto-dark';
      });

      panels.forEach((panel) => {
        panel.classList.toggle('hidden', panel.id !== `tab-${target}`);
      });
    });
  });
});