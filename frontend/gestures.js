'use strict';

function bindGestures({list, busy, locked, perform, save}) {
  const $ = (selector, root) => root.querySelector(selector);
  // 只变换 .face，底层操作区保持固定，宽度随按钮文案实际测量。
  const THRESHOLD = 80, SLOP = 7;
  let revealed = null, drag = null, wheel = null, wheelTimer, clickGuard;
  const widthOf = card => $('.actions', card).offsetWidth;
  const translate = (card, dx) => card.style.setProperty('--dx', dx + 'px');

  function settle(card, open = false) {
    if (!card) return;
    if (open && revealed && revealed !== card) settle(revealed);
    if (open) revealed = card;
    else if (revealed === card) revealed = null;
    card.classList.remove('is-dragging', 'is-armed');
    card.classList.toggle('is-revealed', open);
    $('.actions', card).inert = !open;
    $('.more', card).setAttribute('aria-expanded', String(open));
    if (open) card.dataset.swipe = 'left';
    translate(card, open ? -widthOf(card) : 0);
    clearTimeout(card.resetTimer);
    if (!open) {
      // 回弹期间保留底色，避免露出白缝。
      card.resetTimer = setTimeout(() => { delete card.dataset.swipe; }, 240);
    }
  }

  function track(state, delta) {
    const {card, width, wasOpen} = state;
    clearTimeout(card.resetTimer);
    const x = delta - (wasOpen ? width : 0);
    // 已展开时向右拖只收起操作区，不跨过原点直接完成。
    state.dx = Math.max(-width, Math.min(x, wasOpen ? 0 : card.clientWidth));
    card.classList.add('is-dragging');
    card.classList.toggle('is-armed', state.dx >= THRESHOLD);
    card.dataset.swipe = state.dx > 0 ? 'right' : 'left';
    translate(card, state.dx);
  }

  function finish(state) {
    const {card, dx, width, wasOpen} = state;
    card.classList.remove('is-dragging');
    if (locked() || !card.isConnected) return settle(card, wasOpen);
    if (dx >= THRESHOLD) perform(card, 'complete');
    else settle(card, dx <= -(wasOpen ? width / 2 : THRESHOLD));
  }

  function cancelGesture() {
    clearTimeout(wheelTimer);
    for (const s of [drag, wheel]) {
      if (s) settle(s.card, s.wasOpen);
    }
    drag = wheel = null;
  }

  function begin(card) {
    if (revealed && revealed !== card) settle(revealed);
    const width = widthOf(card), wasOpen = revealed === card;
    return {card, width, wasOpen, dx:wasOpen ? -width : 0};
  }

  document.addEventListener('pointerdown', e => {
    clickGuard = null;
    if (wheel) cancelGesture();
    if (revealed && !revealed.contains(e.target)) settle(revealed);
  }, true);

  list.addEventListener('pointerdown', e => {
    if (locked() || !e.isPrimary || e.button !== 0 || drag) return;
    if (e.target.closest('.card')?.querySelector('details[open]') || !getSelection().isCollapsed || e.shiftKey) return;
    if (!e.target.closest('.face') || e.target.closest('button,textarea,input')) return;
    cancelGesture();
    drag = {...begin(e.target.closest('.card')), id:e.pointerId, x:e.clientX, y:e.clientY, axis:null};
  });

  // 确认横向意图以后才捕获指针，原生 click 和垂直滚动都能正常工作。
  window.addEventListener('pointermove', e => {
    if (drag?.id !== e.pointerId) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.axis) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) < SLOP) return;
      drag.axis = Math.abs(dx) > Math.abs(dy) * 1.2 ? 'x' : 'y';
      if (drag.axis === 'x') drag.card.setPointerCapture(e.pointerId);
    }
    if (drag.axis === 'x') {
      e.preventDefault();
      track(drag, dx);
    }
  }, {passive:false});

  window.addEventListener('pointerup', e => {
    if (drag?.id !== e.pointerId) return;
    const state = drag;
    drag = null;
    if (!state.axis) {
      const dx = Math.abs(e.clientX - state.x), dy = Math.abs(e.clientY - state.y);
      if (Math.max(dx, dy) >= SLOP) state.axis = dx > dy * 1.2 ? 'x' : 'y';
    }
    if (state.axis) {
      clickGuard = state.card;
      if (state.axis === 'x') {
        track(state, e.clientX - state.x);
        finish(state);
      }
    }
  });
  function abortPointer(e) {
    if (drag?.id === e.pointerId) cancelGesture();
  }
  window.addEventListener('pointercancel', abortPointer);
  list.addEventListener('lostpointercapture', abortPointer);
  window.addEventListener('blur', () => {
    cancelGesture();
    save();
  });

  // 精确式触控板的双指横滑通常只发送 wheel 事件。
  list.addEventListener('wheel', e => {
    if (locked() || drag || e.ctrlKey || e.target.closest('textarea')) return;
    if (e.target.closest('.card')?.querySelector('details[open]') || !getSelection().isCollapsed) return;
    if (!e.deltaX || Math.abs(e.deltaX) <= Math.abs(e.deltaY) * 1.3) return;
    const card = e.target.closest('.card');
    if (!card) return;
    e.preventDefault();
    if (wheel && wheel.card !== card) cancelGesture();
    if (!wheel) wheel = {...begin(card), delta:0};
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? card.clientWidth : 1;
    wheel.delta -= e.deltaX * unit;
    track(wheel, wheel.delta);
    clearTimeout(wheelTimer);
    wheelTimer = setTimeout(() => {
      const state = wheel;
      wheel = null;
      if (state) finish(state);
    }, 150);
  }, {passive:false});

  list.addEventListener('click', e => {
    const card = e.target.closest('.card');
    if (!card) return;
    // 仅吞掉本次拖动派生的 click。键盘激活和下一次单击不受影响。
    if (e.target.closest('.content') && !getSelection().isCollapsed) {
      e.preventDefault();
      return;
    }
    if (busy() || (e.detail > 0 && clickGuard === card)) {
      clickGuard = null;
      e.preventDefault();
      return;
    }
    if (card === revealed && e.target.closest('.face')) {
      e.preventDefault();
      settle(card);
      return;
    }
    const button = e.target.closest('[data-action]');
    if (button) perform(card, button.dataset.action);
  }, true);


  return {
    reset() { cancelGesture(); settle(revealed); },
    toggle(card) {
      settle(card, revealed !== card);
      if (revealed) $('[data-action="pin"]', card).focus({preventScroll:true});
    },
    close() {
      cancelGesture();
      if (!revealed) return false;
      const button = $('.more', revealed);
      settle(revealed);
      button.focus({preventScroll:true});
      return true;
    },
    settle
  };
}
