const state = {
  rodeios: [],
  rodeioSelecionado: null,
  modalidades: [],
  usuario: null,
};

function el(id) {
  return document.getElementById(id);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.erro || `Erro HTTP ${res.status}`);
  }
  return data;
}

function initTabs() {
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;
      document.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.tab-panel').forEach((p) => p.classList.remove('active'));
      btn.classList.add('active');
      const panel = el(`tab-${target}`);
      if (panel) panel.classList.add('active');
      if (target === 'sync') carregarSyncStatus();
    });
  });
}

async function carregarSessao() {
  try {
    const data = await api('/api/auth/me');
    state.usuario = data.autenticado ? data.usuario : null;
    const btn = el('btnAuthModal');
    if (btn) {
      btn.textContent = state.usuario ? `${state.usuario.nome} (Sair)` : 'Entrar';
    }
  } catch (_) {}
}

function configurarAuthModal() {
  const modal = el('modalLogin');
  const btnOpen = el('btnAuthModal');
  const btnClose = el('btnFecharLogin');
  const form = el('formLogin');

  btnOpen?.addEventListener('click', async () => {
    if (state.usuario) {
      await api('/api/auth/logout', { method: 'POST' });
      state.usuario = null;
      await carregarSessao();
      return;
    }
    modal?.classList.remove('hidden');
  });

  btnClose?.addEventListener('click', () => {
    modal?.classList.add('hidden');
  });

  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    try {
      await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: fd.get('email'),
          senha: fd.get('senha'),
        }),
      });
      modal?.classList.add('hidden');
      await carregarSessao();
    } catch (err) {
      alert(err.message);
    }
  });
}

async function carregarRodeios() {
  const data = await api('/api/rodeios');
  state.rodeios = data.rodeios || [];
  if (!state.rodeioSelecionado && state.rodeios.length > 0) {
    state.rodeioSelecionado = state.rodeios[0];
  } else if (state.rodeioSelecionado) {
    const atual = state.rodeios.find((r) => r.uuid === state.rodeioSelecionado.uuid);
    state.rodeioSelecionado = atual || state.rodeios[0] || null;
  }
  renderRodeios();
  atualizarCabecalhoRodeio();
  if (state.rodeioSelecionado) {
    await carregarModalidades(state.rodeioSelecionado.uuid);
  } else {
    renderModalidades([]);
  }
}

function atualizarCabecalhoRodeio() {
  const label = el('rodeioAtivoLabel');
  const sub = el('subtituloModalidades');
  if (!state.rodeioSelecionado) {
    if (label) label.textContent = 'Nenhum rodeio selecionado';
    if (sub) sub.textContent = 'Selecione ou cadastre um rodeio para configurar as regras.';
    return;
  }
  const r = state.rodeioSelecionado;
  if (label) label.textContent = `${r.nome} • ${r.tipo_rodeio || 'Rodeio'} (${r.status})`;
  if (sub) {
    sub.textContent = `Configurando regras de "${r.nome}" — defina modalidades, armadas classificatórias, voltas de mata-mata e forças.`;
  }
}

function renderRodeios() {
  const box = el('listaRodeios');
  if (!box) return;
  if (!state.rodeios.length) {
    box.innerHTML = '<p class="muted">Nenhum rodeio cadastrado ainda.</p>';
    return;
  }
  box.innerHTML = '';
  state.rodeios.forEach((r) => {
    const div = document.createElement('div');
    const selected = state.rodeioSelecionado && state.rodeioSelecionado.uuid === r.uuid;
    div.className = `item-box ${selected ? 'selected' : ''}`;
    div.innerHTML = `
      <div>
        <div class="item-title">${r.nome}</div>
        <div class="item-meta">${r.tipo_rodeio || ''} ${r.parque ? '• ' + r.parque : ''} ${r.cidade ? '• ' + r.cidade + '/' + (r.uf || '') : ''}</div>
      </div>
      <button class="btn btn-secondary btn-sm" type="button">${selected ? 'Ativo' : 'Selecionar'}</button>
    `;
    div.querySelector('button').addEventListener('click', async () => {
      state.rodeioSelecionado = r;
      renderRodeios();
      atualizarCabecalhoRodeio();
      await carregarModalidades(r.uuid);
    });
    box.appendChild(div);
  });
}

async function carregarModalidades(rodeioUuid) {
  const data = await api(`/api/rodeios/${rodeioUuid}/modalidades`);
  state.modalidades = data.modalidades || [];
  renderModalidades(state.modalidades);
}

function renderModalidades(modalidades) {
  const box = el('listaModalidades');
  if (!box) return;
  if (!state.rodeioSelecionado) {
    box.innerHTML = '';
    return;
  }
  if (!modalidades.length) {
    box.innerHTML = '<p class="muted">Nenhuma modalidade cadastrada neste rodeio ainda.</p>';
    return;
  }
  box.innerHTML = '';
  modalidades.forEach((m) => {
    const div = document.createElement('div');
    div.className = 'item-box';
    div.style.flexDirection = 'column';
    div.style.alignItems = 'stretch';

    const forcasHtml = (m.regras_forca || []).length
      ? (m.regras_forca || [])
          .map(
            (f) =>
              `<span class="forca-chip"><strong>${f.nome_forca}</strong>: ${f.armadas_min} a ${f.armadas_max} armadas • Mata: ${f.voltas_mata_mata ?? m.voltas_mata_mata} volta(s)</span>`
          )
          .join('')
      : '<span class="muted">Nenhuma força cadastrada nesta modalidade.</span>';

    div.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
        <div>
          <div class="item-title">${m.nome} (${m.integrantes_por_equipe} por equipe)</div>
          <div class="item-meta">
            Classificatória: <strong>${m.armadas_classificatoria} armadas</strong> •
            Mata-mata: <strong>${m.voltas_mata_mata} volta(s)</strong> •
            Desempate: ${m.criterio_desempate} •
            Valor: R$ ${Number(m.valor_inscricao || 0).toFixed(2)}
          </div>
        </div>
      </div>
      <div class="forcas-list">${forcasHtml}</div>
      <form class="form-grid form-add-forca mt-12" data-mod-uuid="${m.uuid}">
        <label>
          Força (ex.: Força A, B, C)
          <input type="text" name="nome_forca" required placeholder="Ex.: Força A" />
        </label>
        <label>
          Armadas Mín.
          <input type="number" name="armadas_min" min="0" max="30" required value="${m.armadas_classificatoria}" />
        </label>
        <label>
          Armadas Máx.
          <input type="number" name="armadas_max" min="0" max="30" required value="${m.armadas_classificatoria}" />
        </label>
        <label>
          Voltas Mata-Mata (opcional)
          <input type="number" name="voltas_mata_mata" min="0" max="20" placeholder="${m.voltas_mata_mata}" />
        </label>
        <div class="full">
          <button class="btn btn-secondary btn-sm" type="submit">+ Adicionar Regra de Força</button>
        </div>
      </form>
    `;

    div.querySelector('.form-add-forca').addEventListener('submit', async (e) => {
      e.preventDefault();
      const formEl = e.currentTarget;
      const fd = new FormData(formEl);
      try {
        await api(`/api/modalidades/${formEl.dataset.modUuid}/forcas`, {
          method: 'POST',
          body: JSON.stringify({
            nome_forca: fd.get('nome_forca'),
            armadas_min: Number(fd.get('armadas_min')),
            armadas_max: Number(fd.get('armadas_max')),
            voltas_mata_mata: fd.get('voltas_mata_mata') === '' ? null : Number(fd.get('voltas_mata_mata')),
          }),
        });
        formEl.reset();
        await carregarModalidades(state.rodeioSelecionado.uuid);
      } catch (err) {
        alert(err.message);
      }
    });

    box.appendChild(div);
  });
}

function configurarForms() {
  el('formNovoRodeio')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const formEl = e.currentTarget;
    const fd = new FormData(formEl);
    try {
      const res = await api('/api/rodeios', {
        method: 'POST',
        body: JSON.stringify(Object.fromEntries(fd.entries())),
      });
      formEl.reset();
      state.rodeioSelecionado = res.rodeio;
      await carregarRodeios();
    } catch (err) {
      alert(err.message);
    }
  });

  el('formNovaModalidade')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!state.rodeioSelecionado) {
      alert('Cadastre ou selecione um rodeio primeiro.');
      return;
    }
    const formEl = e.currentTarget;
    const fd = new FormData(formEl);
    try {
      await api(`/api/rodeios/${state.rodeioSelecionado.uuid}/modalidades`, {
        method: 'POST',
        body: JSON.stringify({
          nome: fd.get('nome'),
          integrantes_por_equipe: Number(fd.get('integrantes_por_equipe')),
          valor_inscricao: Number(fd.get('valor_inscricao')),
          armadas_classificatoria: Number(fd.get('armadas_classificatoria')),
          voltas_mata_mata: Number(fd.get('voltas_mata_mata')),
          criterio_desempate: fd.get('criterio_desempate'),
        }),
      });
      formEl.reset();
      await carregarModalidades(state.rodeioSelecionado.uuid);
    } catch (err) {
      alert(err.message);
    }
  });
}

async function carregarSyncStatus() {
  try {
    const data = await api('/api/sync/status');
    const pill = el('syncPill');
    const text = el('syncStatusText');
    const isPg = data.engine === 'postgresql';
    if (pill) {
      pill.className = `sync-pill ${isPg ? 'online' : 'offline'}`;
    }
    if (text) {
      text.textContent = isPg
        ? `Cloud PG • ${data.total_pendentes} pendente(s)`
        : `Local SQLite • ${data.total_pendentes} pendente(s)`;
    }
    const detalhes = el('detalhesSync');
    if (detalhes) {
      detalhes.innerHTML = `
        <p class="muted">Banco ativo: <strong>${data.engine}</strong> • Registros pendentes de sync: <strong>${data.total_pendentes}</strong></p>
        <pre class="mt-12" style="background:var(--surface-2);padding:12px;border-radius:8px;overflow:auto;">${JSON.stringify(data, null, 2)}</pre>
      `;
    }
  } catch (_) {}
}

document.addEventListener('DOMContentLoaded', async () => {
  initTabs();
  configurarAuthModal();
  configurarForms();
  await carregarSessao();
  await carregarRodeios();
  await carregarSyncStatus();

  el('btnSyncNow')?.addEventListener('click', carregarSyncStatus);
});