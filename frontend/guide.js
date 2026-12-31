'use strict';

function bindGuide({desktop, closePanel, blocked, tryExample, report}) {
  const $ = s => document.querySelector(s);
  const dialog = $('#guide-dialog'), field = $('#quick-input');
  const shortcut = $('#guide-hotkey'), edit = $('#guide-edit');
  const narrow = matchMedia('(max-width:350px)');
  const full = field.placeholder;
  const placeholder = () => { field.placeholder = narrow.matches ? '试试 #正事 明天取快递' : full; };
  narrow.addEventListener('change',placeholder);
  placeholder();

  for (const icon of dialog.querySelectorAll('[data-guide-icon]'))
    icon.innerHTML = Icons.draw(icon.dataset.guideIcon);

  function paint(state) {
    const key = state?.hotkey;
    const conflict = !!key && state.registered !== key;
    shortcut.classList.toggle('conflict',conflict);
    const label = key?.replaceAll('+',' + ');
    shortcut.textContent = !state ? '桌面版可用' : !key ? '已关闭' :
      conflict ? label + '（注册冲突）' : label;
    edit.hidden = !state;
  }

  function open() {
    if (blocked() || desktop.composing() || $('dialog[open]')) return;
    closePanel();
    paint(desktop.current());
    dialog.showModal();
    $('#guide-body').scrollTop = 0;
    desktop.guard();
    desktop.refresh().then(() => {
      if (dialog.open) paint(desktop.current());
    }).catch(report);
  }

  $('#guide-open').onclick = open;
  $('#guide-close').onclick = () => dialog.close();
  edit.onclick = () => {
    dialog.close();
    desktop.settings().catch(report);
  };
  for (const button of dialog.querySelectorAll('[data-example]')) {
    button.onclick = () => {
      if (blocked()) return;
      dialog.close();
      tryExample(button.textContent.trim());
    };
  }
  // 捕获阶段拦截帮助快捷键，避免 WebView2 打开默认帮助页。
  document.addEventListener('keydown',event => {
    const help = event.key === 'F1' && !event.ctrlKey;
    const slash = event.ctrlKey && (event.key === '/' || event.code === 'Slash');
    if ((!help && !slash) || event.altKey || event.metaKey || event.shiftKey) return;
    if (event.isComposing || event.keyCode === 229 || desktop.composing()) return;
    event.preventDefault();
    if (!event.repeat) open();
  },true);
}
