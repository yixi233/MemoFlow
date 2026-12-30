'use strict';

// 在加载样式表前同步应用启动偏好，文件 URL 的片段由 main.py 提供。
const Appearance = (() => {
  const root = document.documentElement;
  const media = matchMedia('(prefers-color-scheme: dark)');
  const initial = location.hash.slice(1);
  let mode = ['light', 'dark'].includes(initial) ? initial : 'system';
  let timer;
  function paint(animated) {
    if (animated && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      clearTimeout(timer);
      root.classList.add('switching');
      timer = setTimeout(() => root.classList.remove('switching'), 260);
    }
    root.dataset.appearance = mode === 'system' ? (media.matches ? 'dark' : 'light') : mode;
    for (const b of document.querySelectorAll('[data-mode]')) {
      b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    }
  }
  paint(false);
  media.addEventListener('change', () => { if (mode === 'system') paint(true); });

  function bind(save, report) {
    paint(false);
    let saving = false;
    document.querySelector('#modes').onclick = async e => {
      const b = e.target.closest('[data-mode]');
      if (saving || !b || b.dataset.mode === mode) return;
      const previous = mode;
      mode = b.dataset.mode;
      paint(true);
      saving = true;
      try {
        await save(mode);
      } catch (error) {
        mode = previous;
        paint(true);
        report(error);
      } finally {
        saving = false;
      }
    };
  }
  return {bind};
})();
