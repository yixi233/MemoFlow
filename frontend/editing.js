'use strict';

// 标题在失焦或回车时提交。字段以卡片 ID 排队，与备注共享串行写入顺序。
function bindTitles(list, save, schedule, message, updateDate) {
  const changes = new Map();
  const composing = new WeakSet();
  list.addEventListener('compositionstart', e => composing.add(e.target));
  list.addEventListener('compositionend', e => composing.delete(e.target));
  list.addEventListener('keydown', e => {
    const field = e.target;
    if (!field.matches('.title-input') || e.isComposing || e.keyCode === 229 ||
        composing.has(field) || !['Enter', 'Escape'].includes(e.key)) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Escape') {
      const card = field.closest('.card');
      field.value = card.querySelector('.content').textContent;
    }
    field.blur();
  });
  list.addEventListener('focusout', e => {
    const field = e.target;
    if (!field.matches('.title-input')) return;
    const card = field.closest('.card');
    const id = Number(card.dataset.id);
    const original = card.querySelector('.content').textContent;
    const text = field.value.trim();
    if (!text) message('标题不能为空，已恢复原标题');
    field.value = text || original;
    if (field.value === original && !changes.has(id)) return;
    changes.set(id, {card, field, title:field.value});
    schedule();
  });
  return async function flushTitles() {
    while (changes.size) {
      const [id, entry] = changes.entries().next().value;
      const {card, field, title} = entry;
      try {
        card.dataset.updated = Date.parse(await save(id, title));
        card.querySelector('.content').textContent = title;
        field.removeAttribute('aria-invalid');
        updateDate(card);
        if (changes.get(id) === entry) changes.delete(id);
      } catch (error) {
        field.setAttribute('aria-invalid', 'true');
        throw new Error('标题未保存，请重试。' + error.message);
      }
    }
  };
}

function showMoveTargets(dialog, card, categories, current, select) {
  const list = dialog.querySelector('#destinations');
  dialog.querySelector('#move-caption').textContent = card.querySelector('.title-input').value;
  list.replaceChildren();
  for (const cat of categories) {
    if (cat.id === current) continue;
    const button = document.createElement('button');
    button.dataset.id = cat.id;
    button.dataset.theme = cat.theme;
    const icon = document.createElement('i');
    icon.innerHTML = Icons.draw(cat.icon);
    const name = document.createElement('span');
    name.textContent = cat.name;
    button.append(icon, name);
    button.onclick = () => { dialog.close(); select(cat); };
    list.append(button);
  }
  dialog.showModal();
  list.scrollTop = 0;
}
