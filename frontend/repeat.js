'use strict';

// 预览使用纯日历日期，写入时由后端独立校验并对齐。
const Repeat = (() => {
  const iso = d => [String(d.getFullYear()).padStart(4,'0'),d.getMonth()+1,d.getDate()]
    .map(n=>String(n).padStart(2,'0')).join('-');
  const weekday = d => d.getDay() || 7;
  const short = s => Number(s.slice(5,7))+'月'+Number(s.slice(8))+'日';
  function align(start,rule) {
    if (!/^\d{4}-\d\d-\d\d$/.test(start)) return '';
    const d = new Date(start+'T12:00:00');
    if (!Number.isFinite(d.getTime())) return '';
    if (rule.kind==='monthly') d.setMonth(d.getMonth()+1,0);
    if (rule.kind==='weekly') d.setDate(d.getDate()+7-weekday(d));
    if (rule.kind==='weekdays' && weekday(d)>5) d.setDate(d.getDate()+8-weekday(d));
    if (d.getFullYear()>9999 && rule.target) return rule.until || '9999-12-31';
    if (d.getFullYear()>9999) return '';
    return rule.target && rule.until && rule.until<iso(d) ? rule.until : iso(d);
  }
  function label(rule) {
    if (rule.kind==='weekly' || rule.kind==='monthly')
      return (rule.kind==='weekly'?'每周':'每月')+' '+rule.target+' 次';
    return rule.kind==='daily'?'每天':'工作日';
  }
  const tooltip = (text,until)=>until ? text+' · 至 '+until : text;
  async function complete(api,id,rule) {
    if (!rule?.until && !rule?.target) return {token:await api.act(id,'complete'),label:rule?'已完成本次':'已完成'};
    const {token,archived,period_done,progress} = await api.act(id,'complete',true);
    const label = archived ? '已完成全部周期' : period_done ?
      (rule.kind==='weekly'?'已完成本周目标':'已完成本月目标') :
      progress ? '已完成 '+progress.join('/') : '已完成本次';
    return {token,label};
  }
  function badge(item,compact=false) {
    const text = item.repeat_label;
    const el = document.createElement('span');
    el.className = 'repeat-badge';
    el.title = tooltip(text,item.repeat?.until || item.repeat_until);
    el.setAttribute('aria-label',el.title);
    el.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 2 4 4-4 4M19 6H8a5 5 0 0 0-5 5m6 11-4-4 4-4M5 18h11a5 5 0 0 0 5-5"/></svg>';
    if (!compact || item.repeat_progress) el.append(text);
    return el;
  }
  function setup(save) {
    const $ = s=>document.querySelector(s);
    const form = $('#repeat-panel'), start = $('#repeat-start');
    const auto = $('#repeat-auto'), goal = $('#repeat-goal'), preview = $('#repeat-preview');
    const until = $('#repeat-until'), clear = $('#clear-until');
    const kinds = [...form.querySelectorAll('[data-kind]')];
    let kind, target;
    const presets = $('#goal-presets');
    function selectKind(next,count=1) {
      kind = next;
      target = count;
      goal.hidden = !['weekly','monthly'].includes(kind);
      presets.replaceChildren();
      if (goal.hidden) return;
      for (const n of kind==='weekly'?[1,2,3,5]:[1,2,4]) {
        const b = document.createElement('button');
        b.type = 'button';
        b.dataset.target = n;
        b.textContent = n+'次';
        b.onclick = ()=>{ target=n; update(); };
        presets.append(b);
      }
    }
    function mode(repeating) {
      form.hidden = !repeating;
      $('#single-panel').hidden = repeating;
      $('#single-mode').setAttribute('aria-pressed',!repeating);
      $('#repeat-mode').setAttribute('aria-pressed',repeating);
    }
    function rule() {
      const value = {kind,auto_focus:auto.checked};
      if (!goal.hidden) value.target = target;
      if (until.value) value.until = until.value;
      return value;
    }
    function update() {
      for (const b of kinds) b.setAttribute('aria-pressed',kind===b.dataset.kind);
      for (const b of presets.children) b.setAttribute('aria-pressed',Number(b.dataset.target)===target);
      $('#repeat-target').value = target+' 次';
      $('#goal-less').disabled = target<=1;
      $('#goal-more').disabled = target>=(kind==='weekly'?7:31);
      const next = align(start.value,rule());
      const end = until.value;
      clear.hidden = !end && until.validity.valid;
      $('#until-hint').hidden = !clear.hidden;
      const error = !next ? '请检查开始日期' : !until.validity.valid ? '请检查结束日期' :
        end && end < (goal.hidden?next:start.value) ?
          (goal.hidden?'结束日期不能早于下次执行日':'结束日期不能早于开始日期') : '';
      preview.textContent = error || (goal.hidden?'下次执行 · ':'本周期截止 · ')+short(next);
      if (!error && (!goal.hidden || end)) {
        const limit = document.createElement('span');
        limit.textContent = '（'+(goal.hidden?'至 '+short(end):label(rule()))+'）';
        preview.append(limit);
      }
      preview.title = error || tooltip(next,end);
      preview.classList.toggle('invalid',!!error);
      $('#repeat-panel .primary').disabled = !!error;
    }
    $('#single-mode').onclick = ()=>mode(false);
    $('#repeat-mode').onclick = ()=>mode(true);
    $('#goal-less').onclick = ()=>{ target--; update(); };
    $('#goal-more').onclick = ()=>{ target++; update(); };
    kinds.forEach(b=>b.onclick=()=>{
      if (kind===b.dataset.kind) return;
      selectKind(b.dataset.kind);
      auto.checked = ['daily','weekdays'].includes(kind);
      update();
    });
    until.oninput = update;
    clear.onclick = ()=>{ until.value=''; update(); until.focus(); };
    start.oninput = update;
    form.onsubmit = e=>{ e.preventDefault(); save(start.value,rule()); };
    return (base,value)=>{
      start.value=value?.start || base;
      until.value=value?.until || '';
      selectKind(value?.kind || 'daily',value?.target);
      auto.checked=value?.auto_focus ?? true;
      mode(!!value);
      update();
    };
  }
  return {align,short,iso,weekday,label,tooltip,badge,complete,setup};
})();