(() => {
  const M = JSON.parse(document.getElementById('menu-data').textContent);
  const CFG = JSON.parse(document.getElementById('cfg').textContent);
  const ITEMS = Object.fromEntries(M.items.map(i => [i.id, i]));
  const SHOP = Object.fromEntries(M.shops.map(s => [s.id, s]));
  const sel = Object.fromEntries(M.rules.map(r => [r.kind, []]));   // kind -> [{item_id, options:{gid:[names]}}]
  const tab = Object.fromEntries(M.rules.map(r => [r.kind, 'all']));
  // Catering menu vs regular (Eats365) menu, shown as two tabs when both exist.
  const BOTH_MENUS = M.has_catering && M.has_regular;
  let menuTab = M.has_catering ? 'catering' : 'regular';
  const inMenuTab = it => !BOTH_MENUS || (menuTab === 'catering') === !!it.catering_only;

  const $ = id => document.getElementById(id);
  const money = v => '$' + (Number.isInteger(v) ? v : v.toFixed(1)).toLocaleString();
  function el(tag, attrs = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'class') n.className = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) n.append(c.nodeType ? c : document.createTextNode(c));
    return n;
  }

  // ── prefill when editing ───────────────────────────────────────────
  if (CFG.order) {
    for (const l of CFG.order.lines) {
      const it = ITEMS[l.item_id];
      if (!it || !sel[it.kind]) continue;
      const options = {};
      for (const o of l.options) (options[o.group_id] ||= []).push(o.name);
      sel[it.kind].push({ item_id: it.id, options });
    }
  }

  if (BOTH_MENUS && CFG.order) {   // open on the tab where their main is
    const main = (sel.main || [])[0];
    if (main && ITEMS[main.item_id] && !ITEMS[main.item_id].catering_only) menuTab = 'regular';
  }

  // ── already ordered on this device? ────────────────────────────────
  if (CFG.joinCode) {
    try {
      const prev = JSON.parse(localStorage.getItem('order:' + CFG.joinCode) || 'null');
      if (prev) {
        const box = $('already');
        box.hidden = false;
        box.append('You already ordered as ', el('b', {}, `#${String(prev.no).padStart(2, '0')} ${prev.name}`), '. ',
          el('a', { href: prev.url }, 'Edit that order'), ' or fill this in for someone else.');
      }
    } catch (e) { /* ignore */ }
  }

  const linePrice = s => {
    const it = ITEMS[s.item_id];
    let p = it.price;
    for (const g of it.groups) for (const name of (s.options[g.id] || [])) {
      const o = g.options.find(o => o.name === name);
      if (o) p += o.extra;
    }
    return p;
  };
  const optText = s => {
    const it = ITEMS[s.item_id];
    return it.groups.flatMap(g => s.options[g.id] || []).join(' · ');
  };

  // ── sections ───────────────────────────────────────────────────────
  function renderSection(rule) {
    const list = M.items.filter(i => i.kind === rule.kind && inMenuTab(i));
    const elsewhere = sel[rule.kind].filter(x => !list.some(i => i.id === x.item_id));
    if (!list.length && !elsewhere.length) return null;
    const shopsHere = M.shops.filter(s => list.some(i => i.shop === s.id));
    const picked = sel[rule.kind];
    const done = picked.length >= rule.min;
    const countTxt = rule.max === 1 ? (picked.length ? '✓ picked' : (rule.min ? 'Required' : 'Optional'))
      : `${picked.length}/${rule.max}`;

    const tabs = el('div', { class: 'tabs' },
      [{ id: 'all', label: 'All' }, ...shopsHere].map(s =>
        el('button', {
          type: 'button', class: (tab[rule.kind] === s.id ? 'on ' : '') + (s.id !== 'all' ? s.id : ''),
          onclick: () => { tab[rule.kind] = s.id; render(); },
        }, s.label)));

    const body = el('div');
    for (const shop of shopsHere) {
      if (tab[rule.kind] !== 'all' && tab[rule.kind] !== shop.id) continue;
      const cats = [...new Set(list.filter(i => i.shop === shop.id).map(i => i.category))];
      for (const cat of cats) {
        body.append(el('div', { class: 'cat' }, el('span', { class: 'tag ' + shop.id }, shop.label), cat));
        body.append(el('div', { class: 'items' },
          list.filter(i => i.shop === shop.id && i.category === cat).map(it => itemCard(it, rule))));
      }
    }
    return el('section', { class: 'section', id: 'sec-' + rule.kind },
      el('div', { class: 'section-head' },
        el('h2', {}, rule.label, rule.label_zh ? el('span', { class: 'zh' }, ' ' + rule.label_zh) : null,
          el('span', { class: 'muted small', style: 'font-weight:400;margin-left:8px' }, rule.hint)),
        el('span', { class: 'count' + (done && picked.length ? ' done' : '') }, countTxt)),
      elsewhere.length ? el('div', { class: 'elsewhere' }, 'Picked from the ',
        menuTab === 'catering' ? 'Regular' : 'Catering', ' menu: ',
        el('b', {}, elsewhere.map(x => ITEMS[x.item_id].name).join(', ')),
        rule.max === 1 ? ' · picking one here will replace it' : '') : null,
      shopsHere.length > 1 ? tabs : null, body);
  }

  function itemCard(it, rule) {
    const s = sel[rule.kind].find(x => x.item_id === it.id);
    const from = it.groups.some(g => g.options.some(o => o.extra > 0));
    return el('button', {
      type: 'button', class: `item ${it.shop}${s ? ' sel' : ''}`, onclick: () => onItem(it, rule),
      'aria-pressed': s ? 'true' : 'false',
    },
      it.image_url ? el('img', { class: 'thumb', src: it.image_url, alt: '', loading: 'lazy',
        onerror: e => e.target.remove() }) : null,
      el('span', { class: 'tick' }, s ? '✓' : ''),
      el('span', { class: 'nm' }, it.name, it.name_zh ? el('span', { class: 'zh' }, it.name_zh) : null),
      it.description ? el('span', { class: 'ds' }, it.description) : null,
      (it.portion || it.tags.length || (it.catering_only && !BOTH_MENUS)) ? el('span', { class: 'meta' },
        it.catering_only && !BOTH_MENUS ? el('span', { class: 'badge' }, 'Catering') : null,
        it.portion && it.portion !== '1 pax' ? el('span', {}, it.portion) : null,
        it.tags.map(t => el('span', { class: 'allergen', title: t.label + (t.label_zh ? ' ' + t.label_zh : '') },
          (t.icon || '') + ' ' + t.label))) : null,
      s && it.groups.length ? el('span', { class: 'chosen' }, optText(s)) : null,
      el('span', { class: 'row', style: 'gap:8px;margin-top:auto' },
        CFG.showPrices ? el('span', { class: 'pr' }, (from ? 'from ' : '') + money(it.price)) : null,
        it.groups.length && !s ? el('span', { class: 'has-opts' }, 'Choose options →') : null,
        s && it.groups.length ? el('span', { class: 'has-opts' }, 'Tap to change') : null));
  }

  function onItem(it, rule) {
    hideErr();
    const list = sel[rule.kind];
    const idx = list.findIndex(x => x.item_id === it.id);
    if (it.groups.length) return openDialog(it, rule, idx >= 0 ? list[idx] : null);
    if (idx >= 0) list.splice(idx, 1);
    else add(rule, { item_id: it.id, options: {} });
    render();
  }

  function add(rule, s) {
    const list = sel[rule.kind];
    const i = list.findIndex(x => x.item_id === s.item_id);
    if (i >= 0) { list[i] = s; return; }
    if (rule.max === 1) list.splice(0, list.length, s);
    else if (list.length < rule.max) list.push(s);
    else showErr(`Up to ${rule.max} ${rule.label.toLowerCase()} per person. Untick one first.`);
  }

  // ── options dialog ─────────────────────────────────────────────────
  const dlg = $('dlg');
  let dlgState = null;
  function openDialog(it, rule, existing) {
    const picks = Object.fromEntries(it.groups.map(g => [g.id, [...((existing && existing.options[g.id]) || [])]]));
    dlgState = { it, rule, picks, existing };
    $('dlg-title').textContent = it.name;
    $('dlg-desc').textContent = [it.name_zh, it.description].filter(Boolean).join(' · ');
    $('dlg-remove').hidden = !existing;
    drawDialog();
    dlg.showModal();
  }
  function drawDialog() {
    const { it, picks } = dlgState;
    const body = $('dlg-body');
    body.replaceChildren();
    let ok = true, extra = 0;
    for (const g of it.groups) {
      const p = picks[g.id];
      const single = g.min === 1 && g.max === 1;
      const satisfied = p.length >= g.min && p.length <= g.max;
      if (!satisfied) ok = false;
      const need = g.min === g.max ? `Choose ${g.min}` : g.min === 0 ? `Optional · up to ${g.max}` : `Choose ${g.min}–${g.max}`;
      const grp = el('div', { class: 'grp' },
        el('div', { class: 'grp-h' }, el('h3', { style: 'margin:0' }, g.label),
          el('small', { class: satisfied && p.length ? 'ok' : '' }, `${need}${g.max > 1 ? ` · ${p.length}/${g.max}` : ''}`)));
      for (const o of g.options) {
        const on = p.includes(o.name);
        if (on) extra += o.extra;
        const full = !single && !on && p.length >= g.max;
        grp.append(el('label', { class: 'opt' + (on ? ' on' : '') + (full ? ' dis' : '') },
          el('input', {
            type: single ? 'radio' : 'checkbox', name: g.id, checked: on, disabled: full,
            onchange: () => {
              if (single) picks[g.id] = [o.name];
              else if (on) picks[g.id] = p.filter(n => n !== o.name);
              else if (p.length < g.max) picks[g.id] = [...p, o.name];
              drawDialog();
            },
          }),
          o.name, o.extra ? el('span', { class: 'x' }, '+' + money(o.extra)) : null));
      }
      body.append(grp);
    }
    const okBtn = $('dlg-ok');
    okBtn.disabled = !ok;
    okBtn.textContent = (dlgState.existing ? 'Update' : 'Add') + (CFG.showPrices ? ' · ' + money(it.price + extra) : '');
  }
  $('dlg-ok').onclick = () => {
    const { it, rule, picks } = dlgState;
    add(rule, { item_id: it.id, options: picks });
    dlg.close(); render();
  };
  $('dlg-cancel').onclick = () => dlg.close();
  $('dlg-remove').onclick = () => {
    const { it, rule } = dlgState;
    sel[rule.kind] = sel[rule.kind].filter(x => x.item_id !== it.id);
    dlg.close(); render();
  };
  dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });

  // ── basket + save ──────────────────────────────────────────────────
  function allPicked() { return M.rules.flatMap(r => sel[r.kind]); }
  function renderBasket() {
    const picked = allPicked();
    $('bsum').textContent = picked.length
      ? picked.map(s => ITEMS[s.item_id].name.replace(/ Set$/, '')).join(' + ')
      : 'Nothing picked yet';
    const total = picked.reduce((t, s) => t + linePrice(s), 0);
    if ($('btotal')) $('btotal').textContent = money(total);
    if (M.budget && $('bbudget')) {
      const left = M.budget - total;
      $('bbudget').textContent = left >= 0 ? `Budget ${money(M.budget)} · ${money(left)} left` : `${money(-left)} over the ${money(M.budget)} budget`;
      $('bbudget').className = 'small ' + (left >= 0 ? 'muted' : 'err');
      $('save').disabled = left < 0;
    }
  }
  function showErr(m) { const e = $('berr'); e.textContent = m; e.hidden = false; }
  function hideErr() { $('berr').hidden = true; }

  $('save').onclick = async () => {
    hideErr();
    const name = $('pname').value.trim();
    if (!name) { showErr('Please enter a name for the label.'); $('pname').focus(); return; }
    for (const r of M.rules) {
      if (sel[r.kind].length < r.min) {
        showErr(`Please pick ${r.min} ${r.label.toLowerCase()}.`);
        $('sec-' + r.kind)?.scrollIntoView({ behavior: 'smooth' });
        return;
      }
    }
    const btn = $('save');
    btn.disabled = true;
    try {
      const res = await fetch(CFG.saveUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, note: $('pnote').value, lines: allPicked() }),
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || 'Could not save, please try again.');
      location.href = data.redirect;
    } catch (e) {
      showErr(e.message || 'Could not save, please try again.');
      btn.disabled = false;
    }
  };

  function menuTabs() {
    if (!BOTH_MENUS) return null;
    const b = (id, en, zh) => el('button', {
      type: 'button', class: menuTab === id ? 'on' : '', 'aria-pressed': menuTab === id ? 'true' : 'false',
      onclick: () => { menuTab = id; render(); window.scrollTo({ top: $('sections').offsetTop - 70, behavior: 'smooth' }); },
    }, el('b', {}, en), el('span', {}, zh));
    return el('div', { class: 'menutabs' }, b('catering', 'Catering menu', '到會菜單'), b('regular', 'Regular menu', '日常菜單'));
  }

  function render() {
    $('sections').replaceChildren(...[menuTabs(), ...M.rules.map(renderSection)].filter(Boolean));
    renderBasket();
  }
  render();
})();
