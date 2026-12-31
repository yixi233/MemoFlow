'use strict';

function bindGestures({list, ordering, busy, locked, perform, collapse, save}) {
  const $ = (selector, root) => root.querySelector(selector);
  // 只变换 .face，底层操作区保持固定，宽度随按钮文案实际测量。
  const THRESHOLD = 80, SLOP = 7;
  let revealed = null, drag = null, wheel = null, wheelTimer, clickGuard;
  let tap = null, holdTimer, eligiblePress;
  const HOLD_MS = 200;

  function disarm() {
    clearTimeout(holdTimer);
    holdTimer = null;
  }

  function arm(state) {
    holdTimer = setTimeout(() => {
      holdTimer = null;
      if (drag !== state || state.axis || locked() || !getSelection().isCollapsed) return;
      // 本次按压只有一个拥有者。单卡组或已失效的按压仍走普通点击。
      if (!ordering.begin(state.card,state.id,state.y,true)) return;
      drag = null;
      clickGuard = state.card;
    },HOLD_MS);
  }
  const control = 'button,input,textarea,select,a,[contenteditable],.checklist';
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
    disarm();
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
    disarm();
    // 在关闭浮层 / 左滑槽之前判断。如果这次按下只是收起操作，不计入排序。
    eligiblePress = e.isPrimary && e.button === 0 && list.contains(e.target) &&
      !ordering.blocked() && !ordering.active() ? e.pointerId : null;
    tap = null;
    clickGuard = null;
    if (wheel) cancelGesture();
    if (revealed && !revealed.contains(e.target)) settle(revealed);
  }, true);

  list.addEventListener('pointerdown', e => {
    if (!e.isPrimary || e.button !== 0 || drag || e.shiftKey) return;
    const handle = e.target.closest('.grip');
    if (handle && e.pointerId === eligiblePress &&
        ordering.begin(handle,e.pointerId,e.clientY)) e.preventDefault();
    if (e.target.closest(control)) return;
    const card = e.target.closest('.card');
    if (!card) return;
    // 仅空白处起按可收起。输入框拖选或调整 textarea 高度后，
    // 浏览器即使把 click 派发给共同父元素，也不会产生候选点击。
    if ($('details[open]', card)) {
      tap = {card, id:e.pointerId, x:e.clientX, y:e.clientY, released:false};
      return;
    }
    if (locked() || !getSelection().isCollapsed || !e.target.closest('.face')) return;
    cancelGesture();
    drag = {...begin(card), id:e.pointerId, x:e.clientX, y:e.clientY, axis:null};
    if (e.pointerId === eligiblePress && !drag.wasOpen) arm(drag);
  });

  function checkTap(e) {
    if (tap?.id !== e.pointerId) return;
    if (Math.hypot(e.clientX - tap.x, e.clientY - tap.y) >= SLOP) tap = null;
  }

  // 确认横向意图以后才捕获指针，原生 click 和垂直滚动都能正常工作。
  window.addEventListener('pointermove', e => {
    checkTap(e);
    if (drag?.id !== e.pointerId) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.axis) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) < SLOP) return;
      disarm();
      drag.axis = Math.abs(dx) > Math.abs(dy) * 1.2 ? 'x' : 'y';
      if (drag.axis === 'x') drag.card.setPointerCapture(e.pointerId);
    }
    if (drag.axis === 'x') {
      e.preventDefault();
      track(drag, dx);
    }
  }, {passive:false});

  window.addEventListener('pointerup', e => {
    checkTap(e);
    if (tap?.id === e.pointerId) {
      tap.released = tap.card.contains(e.target) && !e.target.closest(control);
    }
    if (drag?.id !== e.pointerId) return;
    disarm();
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
  window.addEventListener('pointercancel', e => {
    tap = null;
    abortPointer(e);
  });
  list.addEventListener('lostpointercapture', e => {
    if (drag?.axis === 'x' && e.target !== drag.card) return;
    abortPointer(e);
  });
  list.parentElement.addEventListener('scroll',disarm,{passive:true});
  window.addEventListener('resize',disarm);
  window.addEventListener('keydown',disarm,true);
  window.addEventListener('blur', () => {
    tap = null;
    cancelGesture();
    save();
  });

  // 精确式触控板的双指横滑通常只发送 wheel 事件。
  list.addEventListener('wheel', e => {
    disarm();
    if (locked() || drag || e.ctrlKey || e.target.closest('textarea,.checklist')) return;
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
    if (button) return perform(card, button.dataset.action);
    if (!$('details[open]', card)) {
      // summary 自己处理正文单击，外侧留白补齐同样的展开行为。
      if (e.target.closest('.face') && !e.target.closest(control + ',summary') &&
          !locked() && getSelection().isCollapsed) $('details',card).open = true;
      return;
    }
    const closeButton = e.target.closest('.collapse');
    if (!closeButton && e.target.closest(control)) return;
    // 统一接管已展开时的 summary 默认激活，避免异步保存前原生折叠。
    e.preventDefault();
    const keyboard = e.detail === 0 && e.target.closest('summary');
    const blank = tap?.card === card && tap.released && getSelection().isCollapsed;
    tap = null;
    if (closeButton || keyboard || blank) collapse(card);
  }, true);


  return {
    reset() { ordering.cancel(); cancelGesture(); settle(revealed); },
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
