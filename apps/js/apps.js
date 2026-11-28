document.addEventListener('DOMContentLoaded', () => {
  const searchInput = document.getElementById('appSearchInput');
  const filterButtons = Array.from(document.querySelectorAll('.apps-filter-btn'));
  const cards = Array.from(document.querySelectorAll('.app-card'));
  const countEl = document.getElementById('appsVisibleCount');
  const emptyEl = document.getElementById('appsEmptyState');

  if (!cards.length) return;

  let activeCategory = 'all';

  const applyFilters = () => {
    const query = (searchInput?.value || '').trim().toLowerCase();
    let visible = 0;

    cards.forEach((card) => {
      const category = card.dataset.category || '';
      const haystack = (card.dataset.search || '').toLowerCase();
      const matchesCategory = activeCategory === 'all' || category === activeCategory;
      const matchesQuery = !query || haystack.includes(query);
      const show = matchesCategory && matchesQuery;
      card.hidden = !show;
      if (show) visible += 1;
    });

    if (countEl) {
      countEl.textContent = `${visible} of ${cards.length} Android apps`;
    }
    if (emptyEl) {
      emptyEl.hidden = visible > 0;
    }
  };

  filterButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      activeCategory = btn.dataset.category || 'all';
      filterButtons.forEach((b) => {
        b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
      });
      applyFilters();
    });
  });

  if (searchInput) {
    searchInput.addEventListener('input', applyFilters);
  }

  applyFilters();
});
