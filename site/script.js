(() => {
  // Mobile navigation drawer
  const menuBtn = document.querySelector('[data-menu-toggle]');
  const navLinks = document.querySelector('[data-nav-links]');
  if (menuBtn && navLinks) {
    menuBtn.addEventListener('click', () => {
      const isOpen = navLinks.classList.toggle('open');
      menuBtn.setAttribute('aria-expanded', String(isOpen));
    });
    navLinks.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => {
        navLinks.classList.remove('open');
        menuBtn.setAttribute('aria-expanded', 'false');
      });
    });
  }

  // Interactive preview filter (source tabs + search input)
  const preview = document.querySelector('[data-preview]');
  if (preview) {
    const filterBtns = preview.querySelectorAll('[data-source-btn]');
    const searchInput = preview.querySelector('[data-preview-search]');
    const cards = preview.querySelectorAll('[data-session-card]');
    let activeSource = 'all';

    const applyFilter = () => {
      const q = (searchInput?.value || '').trim().toLowerCase();
      cards.forEach((card) => {
        const source = card.getAttribute('data-source') || '';
        const text = (card.textContent || '').toLowerCase();
        const matchesSource = activeSource === 'all' || source === activeSource;
        const matchesQuery = !q || text.includes(q);
        card.style.display = matchesSource && matchesQuery ? '' : 'none';
      });
    };

    filterBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        activeSource = btn.getAttribute('data-source-btn') || 'all';
        filterBtns.forEach((b) => b.classList.toggle('active', b === btn));
        applyFilter();
      });
    });

    if (searchInput) {
      searchInput.addEventListener('input', applyFilter);
    }
  }

  // Copy-to-clipboard buttons
  document.querySelectorAll('[data-copy-target]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const targetId = btn.getAttribute('data-copy-target');
      const target = targetId ? document.getElementById(targetId) : null;
      if (!target) return;

      const text = target.textContent || '';
      const originalLabel = btn.getAttribute('data-label') || btn.textContent || 'Copy';
      const copiedLabel = btn.getAttribute('data-copied') || 'Copied';

      try {
        await navigator.clipboard.writeText(text.trim());
        btn.textContent = copiedLabel;
        setTimeout(() => {
          btn.textContent = originalLabel;
        }, 1800);
      } catch {
        const range = document.createRange();
        range.selectNodeContents(target);
        const sel = window.getSelection();
        if (sel) {
          sel.removeAllRanges();
          sel.addRange(range);
        }
      }
    });
  });
})();
