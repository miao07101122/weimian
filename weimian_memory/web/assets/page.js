// 未眠记忆页：只做页面上必须的几件事（写请求带 CSRF、弹层、翻页、重试轮询）。不依赖任何库。
(() => {
  'use strict';
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  let csrf = null;

  async function token() {
    // Home 的写请求要 X-CSRF-Token；直接访问记忆服务时没有这个接口，就不带。
    if (csrf === null) {
      csrf = fetch('/api/auth/me', {credentials: 'same-origin', cache: 'no-store'})
        .then(r => r.ok ? r.json() : {}).then(j => j.csrf_token || '').catch(() => '');
    }
    return csrf;
  }

  async function post(url, body) {
    const headers = {'Content-Type': 'application/json'};
    const t = await token();
    if (t) headers['X-CSRF-Token'] = t;
    const r = await fetch(url, {method: 'POST', headers, body: JSON.stringify(body || {}), credentials: 'same-origin'});
    let data = {};
    try { data = await r.json(); } catch (e) { /* 不是 JSON */ }
    if (!r.ok) {
      const why = typeof data.detail === 'string' ? data.detail : '';
      throw new Error(why || (r.status === 401 || r.status === 403 ? '登录过期了，刷新页面再试' : `没成功（${r.status}）`));
    }
    return data;
  }

  let timer;
  function toast(text, bad) {
    const el = $('.toast');
    if (!el) return;
    el.textContent = text;
    el.classList.toggle('is-bad', !!bad);
    el.classList.add('is-on');
    clearTimeout(timer);
    timer = setTimeout(() => el.classList.remove('is-on'), bad ? 4200 : 2400);
  }
  function flash(text) { try { sessionStorage.setItem('wm-flash', text); } catch (e) { /* 隐私模式 */ } }
  function go(url, text) { if (text) flash(text); location.href = url; }
  function reload(text) { if (text) flash(text); location.reload(); }
  function busy(el, on) { if (el) { el.classList.toggle('is-busy', on); el.disabled = on; } }

  // ---------- 通用按钮：data-post + data-body，成功后 data-after=reload/remove ----------
  document.addEventListener('click', async e => {
    const btn = e.target.closest('[data-post]');
    if (!btn) return;
    e.preventDefault();
    if (btn.dataset.confirm && !confirm(btn.dataset.confirm)) return;
    busy(btn, true);
    try {
      await post(btn.dataset.post, JSON.parse(btn.dataset.body || '{}'));
      const card = btn.closest('[data-card]');
      if (btn.dataset.after === 'remove' && card) {
        toast(btn.dataset.done || '好了');
        card.classList.add('is-gone');
        setTimeout(() => { const list = card.parentElement; card.remove(); counted(list); }, 260);
      } else {
        reload(btn.dataset.done);
      }
    } catch (err) {
      toast(err.message, true);
      busy(btn, false);
    }
  });
  // 处理掉一张卡：当前分类的数字减一；待选的沉淀，顶部"沉淀"上的数字也减一；这一页空了说一声
  function counted(list) {
    const down = el => { if (!el) return; const n = Math.max(0, (parseInt(el.textContent, 10) || 0) - 1); el.textContent = n; return n; };
    down($('.seg.is-on small'));
    if (list && list.dataset.tab === 'pending') ['.tab.is-on b', '.subtab.is-on b'].forEach(q => { const b = $(q); if (down(b) === 0) b.remove(); });
    if (list && !$('[data-card]', list)) list.insertAdjacentHTML('afterend', '<div class="empty"><p>这一页处理完了</p></div>');
  }

  // ---------- 沉淀批量：勾选（或一个没勾就是这页全部）一起选入 / 跳过 / 放回 ----------
  const bar = $('[data-batch-bar]');
  if (bar) {
    const picks = () => $$('[data-pick]');
    const chosen = () => picks().filter(x => x.checked);
    const label = () => {
      const n = chosen().length;
      $('[data-pick-count]', bar).textContent = n ? `勾了 ${n} 件` : '没勾就处理这一页全部';
      $$('[data-batch]', bar).forEach(b => { b.textContent = b.textContent.replace(/^(全部|勾选的)/, n ? '勾选的' : '全部'); });
    };
    document.addEventListener('change', e => {
      if (e.target.matches('[data-pick-all]')) picks().forEach(x => { x.checked = e.target.checked; });
      if (e.target.matches('[data-pick], [data-pick-all]')) label();
    });
    label();
    bar.addEventListener('click', async e => {
      const btn = e.target.closest('[data-batch]');
      if (!btn) return;
      const ids = (chosen().length ? chosen() : picks()).map(x => x.value);
      if (!ids.length) return;
      if (!confirm(`${btn.textContent}：${ids.length} 件？`)) return;
      busy(btn, true);
      try {
        const r = await post(bar.dataset.api, {action: btn.dataset.batch, ids});
        const ok = new Set(r.done || []);
        picks().filter(x => ok.has(x.value)).forEach(x => x.closest('[data-card]').remove());
        const failed = (r.failed || []).length;
        reload(`处理了 ${ok.size} 件` + (failed ? `，${failed} 件没成：${r.failed[0].detail}` : ''));
      } catch (err) {
        toast(err.message, true);
        busy(btn, false);
      }
    });
  }

  // ---------- 弹层：标过时 / 归档 ----------
  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-open]');
    if (!btn) return;
    const dlg = document.getElementById(btn.dataset.open);
    if (!dlg) return;
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
    const first = $('input[type=search]', dlg);
    if (first) setTimeout(() => first.focus(), 50);
  });
  $$('[data-status-form]').forEach(form => form.addEventListener('submit', async e => {
    if (!e.submitter || e.submitter.value !== 'ok') return;   // "算了"：直接关
    e.preventDefault();
    const body = {status: form.dataset.status, reason: form.elements.reason.value.trim()};
    if (form.elements.replaced_by && form.elements.replaced_by.value) body.replaced_by = form.elements.replaced_by.value;
    busy(e.submitter, true);
    try {
      await post(form.dataset.api, body);
      reload(form.dataset.done);
    } catch (err) { toast(err.message, true); busy(e.submitter, false); }
  }));

  // ---------- 通用表单：把输入框按 name 收成 JSON 发到 data-api（这条不准、随身加一条） ----------
  $$('[data-json-form]').forEach(form => form.addEventListener('submit', async e => {
    if (form.method === 'dialog' && (!e.submitter || e.submitter.value !== 'ok')) return;
    e.preventDefault();
    const body = JSON.parse(form.dataset.body || '{}');
    $$('input[name], select[name], textarea[name]', form).forEach(el => {
      const v = el.value.trim();
      if (v) body[el.name] = v;
    });
    const btn = e.submitter || $('button[type=submit]', form);
    busy(btn, true);
    try {
      await post(form.dataset.api, body);
      reload(form.dataset.done);
    } catch (err) { toast(err.message, true); busy(btn, false); }
  }));

  // ---------- 导入：读文件，先看看（dry_run）或真导 ----------
  $$('[data-import-form]').forEach(form => form.addEventListener('submit', async e => {
    e.preventDefault();
    const file = $('input[type=file]', form).files[0];
    const out = $('[data-import-result]', form);
    if (!file) return;
    const real = e.submitter && e.submitter.value === 'real';
    if (real && !confirm('导入库里没有的记忆？已有的不会动。')) return;
    busy(e.submitter, true);
    try {
      const data = JSON.parse(await file.text());
      const r = await post(form.dataset.api, {data, dry_run: !real});
      out.textContent = `文件里 ${r.total} 条：新的 ${r.new} 条，库里已有 ${r.already} 条，坏的 ${r.bad} 条` + (real ? `，导入了 ${r.imported || 0} 条` : '（还没导）');
    } catch (err) { toast(err.message, true); }
    busy(e.submitter, false);
  }));

  // ---------- 备份恢复：两次确认，带上名字才真恢复 ----------
  $$('[data-restore]').forEach(btn => btn.addEventListener('click', async () => {
    const name = btn.dataset.restore;
    if (!confirm(`把记忆库恢复到 ${btn.dataset.when} 那一份？之后写的都会没掉（会先自动备份现在的库）。`)) return;
    if (!confirm('真的恢复吗？这一步会覆盖现在的库。')) return;
    busy(btn, true);
    try {
      const r = await post(btn.dataset.api, {name, confirm: name});
      reload(`恢复好了，原来的库存成 ${r.before}`);
    } catch (err) { toast(err.message, true); busy(btn, false); }
  }));

  // 标过时时找新版：按字搜有效的记忆
  $$('[data-pick]').forEach(input => {
    const form = input.closest('form');
    const list = $('[data-pick-list]', form);
    const hidden = form.elements.replaced_by;
    let wait, seq = 0;
    input.addEventListener('input', () => {
      clearTimeout(wait);
      wait = setTimeout(async () => {
        const q = input.value.trim();
        const mine = ++seq;
        if (!q) { list.innerHTML = ''; return; }
        try {
          const r = await fetch(`/memory/api/memories?status=active&limit=8&q=${encodeURIComponent(q)}`, {credentials: 'same-origin'});
          const data = await r.json();
          if (mine !== seq) return;
          list.innerHTML = '';
          const items = (data.items || []).filter(i => i.id !== input.dataset.exclude);
          if (!items.length) { list.innerHTML = '<p class="dim">没找到，换个词</p>'; return; }
          for (const item of items) {
            const b = document.createElement('button');
            b.type = 'button'; b.className = 'pick' + (hidden.value === item.id ? ' is-on' : '');
            const t = document.createElement('b'); t.textContent = item.title;
            const s = document.createElement('small'); s.textContent = item.date + (item.preview ? ' · ' + item.preview.slice(0, 30) : '');
            b.append(t, s);
            b.addEventListener('click', () => {
              const on = hidden.value !== item.id;
              hidden.value = on ? item.id : '';
              $$('.pick', list).forEach(x => x.classList.remove('is-on'));
              b.classList.toggle('is-on', on);
            });
            list.append(b);
          }
        } catch (err) { list.innerHTML = '<p class="dim">搜索没成功</p>'; }
      }, 280);
    });
  });

  // ---------- 改 ----------
  $$('[data-edit-form]').forEach(form => {
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const f = form.elements;
      const body = {title: f.title.value, date: f.date.value, body: f.body.value, reason: f.reason.value,
        revision: Number(form.dataset.revision)};
      if (form.dataset.kind === 'scene') {
        body.moods = f.moods.value; body.cues = f.cues.value;
      }
      const btn = $('button[type=submit]', form);
      busy(btn, true);
      try {
        const saved = await post(form.dataset.api, body);
        go(form.dataset.back, `保存好了，现在是第 ${saved.revision} 版`);
      } catch (err) { toast(err.message, true); busy(btn, false); }
    });
  });
  $$('[data-portrait-form]').forEach(form => form.addEventListener('submit', async e => {
    e.preventDefault();
    const f = form.elements, btn = $('button[type=submit]', form);
    busy(btn, true);
    try {
      const r = await post(form.dataset.api, {stable: f.stable.value, recent: f.recent.value, reason: f.reason.value});
      reload(r.changed ? '保存好了' : '内容没变');
    } catch (err) { toast(err.message, true); busy(btn, false); }
  }));
  // ---------- 模型：拉取、勾选、添加、删除 ----------
  $$('[data-model-form]').forEach(form => {
    const f = form.elements, api = form.dataset.api;
    const pick = $('[data-model-pick]', form), manual = $('[data-model-manual]', form);
    const fetchBtn = $('[data-model-fetch]', form), addBtn = $('button[type=submit]', form);
    const chosen = () => [...$$('input[type=checkbox]:checked', pick).map(c => c.value),
      ...f.manual.value.split(/[,，\n]/).map(x => x.trim()).filter(Boolean)];
    const sync = () => { addBtn.disabled = !chosen().length; };
    form.addEventListener('input', sync);
    fetchBtn.addEventListener('click', async () => {
      if (!f.base_url.value.trim() || !f.api_key.value.trim()) { toast('先填地址和 key', true); return; }
      busy(fetchBtn, true);
      manual.hidden = false;
      try {
        const r = await post(api + '/fetch', {base_url: f.base_url.value, api_key: f.api_key.value});
        pick.textContent = '';
        r.names.forEach(name => {
          const label = document.createElement('label'), box = document.createElement('input');
          box.type = 'checkbox'; box.value = name;
          label.className = 'model-opt';
          label.append(box, document.createTextNode(' ' + name + (r.have.includes(name) ? '（已有同名：会自动加渠道后缀，或者填自定义名称）' : '')));
          pick.append(label);
        });
        pick.hidden = false;
        toast('拉到 ' + r.names.length + ' 个模型，勾上要的');
      } catch (err) { toast(err.message, true); }
      busy(fetchBtn, false);
      sync();
    });
    form.addEventListener('submit', async e => {
      e.preventDefault();
      busy(addBtn, true);
      try {
        const r = await post(api + '/add', {base_url: f.base_url.value, api_key: f.api_key.value,
          protocol: f.protocol.value, names: chosen(), alias: f.alias.value});
        if (r.added.length) reload('加好了：' + r.added.join('、'));
        else { toast('这个渠道的这些模型已经有了。想再加一份，填一个「自定义名称」再点添加', true); busy(addBtn, false); }
      } catch (err) { toast(err.message, true); busy(addBtn, false); }
    });
  });
  $$('[data-model-remove]').forEach(btn => btn.addEventListener('click', async () => {
    if (!confirm('删掉「' + btn.dataset.modelRemove + '」？聊天、自由活动设置里正在用它的话，先去换成别的。')) return;
    busy(btn, true);
    try { await post('/memory/api/models/remove', {name: btn.dataset.modelRemove}); reload('删掉了'); }
    catch (err) { toast(err.message, true); busy(btn, false); }
  }));
  $$('[data-task-model]').forEach(sel => sel.addEventListener('change', async () => {
    sel.disabled = true;
    try { await post('/memory/api/models/tasks', {[sel.dataset.taskModel]: sel.value}); toast('改好了，下一次就用这个'); }
    catch (err) { toast(err.message, true); }
    sel.disabled = false;
  }));
  // ---------- 召回模拟：拿一句话试一下，结果直接显示在下面 ----------
  $$('[data-recall-form]').forEach(form => form.addEventListener('submit', async e => {
    e.preventDefault();
    const btn = $('button[type=submit]', form), out = $('[data-recall-result]', form);
    busy(btn, true);
    try {
      const r = await post(form.dataset.api, {query: form.elements.query.value});
      out.innerHTML = r.html || '';
    } catch (err) { toast(err.message, true); }
    busy(btn, false);
  }));
  // ---------- 翻页：取下一页接在后面（失败就整页跳过去） ----------
  document.addEventListener('click', async e => {
    const more = e.target.closest('[data-more]');
    const list = $('#list');
    if (!more || !list) return;
    e.preventDefault();
    more.classList.add('is-loading');
    try {
      const r = await fetch(more.href, {credentials: 'same-origin'});
      if (!r.ok) throw new Error();
      const doc = new DOMParser().parseFromString(await r.text(), 'text/html');
      const next = $('#list', doc);
      if (next) list.append(...next.children);
      const again = $('[data-more]', doc);
      if (again) { more.href = again.href; more.classList.remove('is-loading'); } else more.remove();
    } catch (err) { location.href = more.href; }
  });

  $$('[data-autosubmit]').forEach(el => el.addEventListener('change', () => el.form.submit()));

  // ---------- 整理失败的段：重试，几秒问一次跑完没有 ----------
  document.addEventListener('click', async e => {
    const btn = e.target.closest('[data-retry]');
    if (!btn) return;
    const box = btn.closest('[data-organize]');
    const id = btn.dataset.retry;
    busy(btn, true);
    btn.textContent = '正在重试…';
    try {
      await post('/memory/api/organize/retry', {id});
      toast('开始重试了，要一两分钟');
    } catch (err) { toast(err.message, true); busy(btn, false); btn.textContent = '重试'; return; }
    const started = Date.now();
    const poll = async () => {
      try {
        const data = await (await fetch(box.dataset.organize, {credentials: 'same-origin'})).json();
        const item = (data.items || []).find(i => i.id === id);
        if (!item) return reload('这一段整理好了');
        if (!item.running) return reload('又没写成，原因见卡片');
      } catch (err) { /* 网络抖一下，接着问 */ }
      if (Date.now() - started < 6 * 60 * 1000) setTimeout(poll, 4000);
      else reload();
    };
    setTimeout(poll, 3000);
  });

  // ---------- 小细节 ----------
  $$('[data-scroll-on]').forEach(strip => {
    const on = $('.is-on', strip);
    if (on) strip.scrollLeft = on.offsetLeft - strip.clientWidth / 2 + on.clientWidth / 2;
  });
  // 各标签/子标签页（随身、备份、日期线…）都记住自己（带着搜索条件），详情页的"返回"回到来源子标签，
  // 不再一律落回页首「记忆」。详情/改/历史（/memory/m/…）不算，免得详情之间互跳后返回到另一条详情
  if (location.pathname.startsWith('/memory/') && !location.pathname.startsWith('/memory/m/')) {
    try { sessionStorage.setItem('wm-list', location.pathname + location.search); } catch (e) { /* 没关系 */ }
  }
  $$('[data-back]').forEach(a => {
    try {
      const saved = sessionStorage.getItem('wm-list');
      if (saved && a.getAttribute('href') === '/memory/' && saved.startsWith('/memory/')) a.href = saved;
    } catch (e) { /* 没关系 */ }
  });
  $$('.prose.clamp').forEach(p => {
    if (p.scrollHeight <= p.clientHeight + 4) { p.classList.add('is-open'); return; }
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'btn btn-ghost btn-sm'; b.textContent = '展开全文';
    b.addEventListener('click', () => { const open = p.classList.toggle('is-open'); b.textContent = open ? '收起' : '展开全文'; });
    p.after(b);
  });
  try {
    const text = sessionStorage.getItem('wm-flash');
    if (text) { sessionStorage.removeItem('wm-flash'); toast(text); }
  } catch (e) { /* 没关系 */ }
})();
