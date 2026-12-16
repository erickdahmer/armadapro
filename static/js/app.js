const state = {
  rodeios: [],
  rodeioSelecionado: null,
  modalidades: [],
  inscricoes: [],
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

function alternarTelaAutenticacao() {
  const logado = Boolean(state.usuario);
  el('loginScreen')?.classList.toggle('hidden', logado);
  el('appShell')?.classList.toggle('hidden', !logado);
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
      if (target === 'inscricoes' && state.rodeioSelecionado) {
        carregarInscricoes(state.rodeioSelecionado.uuid);
      }
      if (target === 'sync') carregarSyncStatus();
    });
  });
}

function ativarAbaRodeiosEFocarCadastro() {
  document.querySelector('.tab-btn[data-tab="rodeios"]')?.click();
  const card = el('cardNovoRodeio');
  card?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  setTimeout(() => el('inputNomeRodeio')?.focus(), 250);
}

async function carregarSessao() {
  try {
    const data = await api('/api/auth/me');
    state.usuario = data.autenticado ? data.usuario : null;
  } catch (_) {
    state.usuario = null;
  }
  alternarTelaAutenticacao();
}

function configurarAuth() {
  const formLogin = el('formLoginInicial');
  const btnLogout = el('btnLogout');
  const btnCadRodeio = el('btnAbrirCadastrarRodeio');

  formLogin?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(formLogin);
    try {
      const res = await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: fd.get('email'),
          senha: fd.get('senha'),
        }),
      });
      state.usuario = res.usuario;
      formLogin.reset();
      alternarTelaAutenticacao();
      await carregarRodeios();
      await carregarSyncStatus();
    } catch (err) {
      alert(err.message);
    }
  });

  btnLogout?.addEventListener('click', async () => {
    try {
      await api('/api/auth/logout', { method: 'POST' });
    } catch (_) {}
    state.usuario = null;
    alternarTelaAutenticacao();
  });

  btnCadRodeio?.addEventListener('click', ativarAbaRodeiosEFocarCadastro);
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
    await carregarInscricoes(state.rodeioSelecionado.uuid);
  } else {
    renderModalidades([]);
    atualizarSelectsModalidadeInscricao([]);
    renderInscricoes([]);
  }
}

function atualizarCabecalhoRodeio() {
  const label = el('rodeioAtivoLabel');
  const sub = el('subtituloModalidades');
  const subInsc = el('subtituloInscricao');
  if (!state.rodeioSelecionado) {
    if (label) label.textContent = 'Nenhum rodeio cadastrado — clique em "+ Cadastrar Rodeio"';
    if (sub) sub.textContent = 'Cadastre ou selecione um rodeio para configurar as regras.';
    if (subInsc) subInsc.textContent = 'Cadastre ou selecione um rodeio para abrir as inscrições.';
    return;
  }
  const r = state.rodeioSelecionado;
  if (label) label.textContent = `${r.nome} • ${r.tipo_rodeio || 'Rodeio'} (${r.status})`;
  if (sub) {
    sub.textContent = `Configurando regras de "${r.nome}" — defina modalidades, armadas classificatórias, voltas de mata-mata e forças.`;
  }
  if (subInsc) {
    subInsc.textContent = `Secretaria ativa: "${r.nome}" — selecione a modalidade para preencher os laçadores.`;
  }
}

function renderRodeios() {
  const box = el('listaRodeios');
  if (!box) return;
  if (!state.rodeios.length) {
    box.innerHTML = '<p class="muted">Nenhum rodeio cadastrado ainda. Use o formulário ao lado para criar o primeiro.</p>';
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
      await carregarInscricoes(r.uuid);
    });
    box.appendChild(div);
  });
}

async function carregarModalidades(rodeioUuid) {
  const data = await api(`/api/rodeios/${rodeioUuid}/modalidades`);
  state.modalidades = data.modalidades || [];
  renderModalidades(state.modalidades);
  atualizarSelectsModalidadeInscricao(state.modalidades);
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

function atualizarSelectsModalidadeInscricao(modalidades) {
  const selForm = el('selectModalidadeInscricao');
  const selFiltro = el('filtroModalidadeInscricoes');
  if (selForm) {
    const atual = selForm.value;
    selForm.innerHTML = '<option value="">Selecione uma modalidade...</option>';
    modalidades.forEach((m) => {
      const opt = document.createElement('option');
      opt.value = m.uuid;
      opt.textContent = `${m.nome} (${m.integrantes_por_equipe} laç. • R$ ${Number(m.valor_inscricao || 0).toFixed(2)})`;
      selForm.appendChild(opt);
    });
    if (atual && modalidades.some((m) => m.uuid === atual)) {
      selForm.value = atual;
    } else if (modalidades.length > 0) {
      selForm.value = modalidades[0].uuid;
    }
    renderCamposIntegrantes();
  }

  if (selFiltro) {
    const atualFiltro = selFiltro.value;
    selFiltro.innerHTML = '<option value="">Todas as modalidades</option>';
    modalidades.forEach((m) => {
      const opt = document.createElement('option');
      opt.value = m.uuid;
      opt.textContent = m.nome;
      selFiltro.appendChild(opt);
    });
    if (atualFiltro && modalidades.some((m) => m.uuid === atualFiltro)) {
      selFiltro.value = atualFiltro;
    }
  }
}

function renderCamposIntegrantes() {
  const sel = el('selectModalidadeInscricao');
  const container = el('camposIntegrantes');
  const inputValor = el('inputValorPago');
  const selStatus = el('selectStatusPagamento');
  if (!sel || !container) return;

  const mod = state.modalidades.find((m) => m.uuid === sel.value);
  if (!mod) {
    container.innerHTML = '<p class="muted">Cadastre ou selecione uma modalidade acima.</p>';
    if (inputValor) inputValor.value = '0.00';
    return;
  }

  if (inputValor && selStatus) {
    const val = Number(mod.valor_inscricao || 0);
    inputValor.value = selStatus.value === 'pago' ? val.toFixed(2) : '0.00';
  }

  const qtd = Math.max(1, Number(mod.integrantes_por_equipe || 1));
  container.innerHTML = '';
  for (let i = 1; i <= qtd; i += 1) {
    const card = document.createElement('div');
    card.className = 'item-box';
    card.style.flexDirection = 'column';
    card.style.alignItems = 'stretch';
    card.innerHTML = `
      <div class="item-title">Laçador #${i}</div>
      <div class="form-grid mt-12">
        <label class="full">
          Nome Completo *
          <input type="text" data-comp-idx="${i}" data-field="nome" required placeholder="Nome do laçador #${i}" />
        </label>
        <label>
          CTG / Piquete
          <input type="text" data-comp-idx="${i}" data-field="ctg_piquete" placeholder="Ex.: CTG Estância Nova" />
        </label>
        <label>
          Cidade
          <input type="text" data-comp-idx="${i}" data-field="cidade" placeholder="Ex.: Guaíba" />
        </label>
        <label class="full">
          Telefone / WhatsApp
          <input type="text" data-comp-idx="${i}" data-field="telefone" placeholder="(51) 99999-9999" />
        </label>
      </div>
    `;
    container.appendChild(card);
  }
}

async function carregarInscricoes(rodeioUuid) {
  const filtro = el('filtroModalidadeInscricoes')?.value || '';
  const query = filtro ? `?modalidade_uuid=${encodeURIComponent(filtro)}` : '';
  const data = await api(`/api/rodeios/${rodeioUuid}/inscricoes${query}`);
  state.inscricoes = data.inscricoes || [];
  renderInscricoes(state.inscricoes);
}

function renderInscricoes(inscricoes) {
  const box = el('listaInscricoes');
  const resumo = el('resumoFinanceiroInscricoes');
  if (!box) return;

  const totalArrecadado = inscricoes.reduce((acc, item) => acc + Number(item.valor_pago || 0), 0);
  const qtdPagas = inscricoes.filter((i) => i.status_pagamento === 'pago').length;
  if (resumo) {
    resumo.textContent = `${inscricoes.length} inscrição(ões) • ${qtdPagas} paga(s) • R$ ${totalArrecadado.toFixed(2)} arrecadado`;
  }

  if (!state.rodeioSelecionado) {
    box.innerHTML = '';
    return;
  }

  if (!inscricoes.length) {
    box.innerHTML = '<p class="muted">Nenhuma inscrição registrada ainda.</p>';
    return;
  }

  box.innerHTML = '';
  inscricoes.forEach((insc) => {
    const div = document.createElement('div');
    div.className = 'item-box';
    div.style.flexWrap = 'wrap';

    const nomesIntegrantes = (insc.integrantes || [])
      .map((c) => `${c.nome}${c.ctg_piquete ? ' (' + c.ctg_piquete + ')' : ''}`)
      .join(' • ');

    const isPago = insc.status_pagamento === 'pago';
    const badgePgto = isPago
      ? `<span class="forca-chip" style="border-color:var(--ok);color:var(--ok);">PAGO • R$ ${Number(insc.valor_pago || 0).toFixed(2)}${insc.forma_pagamento ? ' (' + insc.forma_pagamento + ')' : ''}</span>`
      : insc.status_pagamento === 'isento'
      ? '<span class="forca-chip">ISENTO</span>'
      : `<span class="forca-chip" style="border-color:var(--warn);color:var(--warn);">PENDENTE • R$ ${Number(insc.valor_inscricao || 0).toFixed(2)}</span>`;

    div.innerHTML = `
      <div>
        <div class="item-title">#${insc.numero_ordem} — ${insc.nome_equipe}</div>
        <div class="item-meta"><strong>${insc.modalidade_nome}</strong> • ${nomesIntegrantes}</div>
        <div class="forcas-list">${badgePgto}</div>
      </div>
      <div>
        ${
          !isPago && insc.status_pagamento !== 'isento'
            ? '<button class="btn btn-primary btn-sm btn-quitar" type="button">Quitar Pagamento</button>'
            : ''
        }
      </div>
    `;

    const btnQuitar = div.querySelector('.btn-quitar');
    if (btnQuitar) {
      btnQuitar.addEventListener('click', async () => {
        try {
          await api(`/api/inscricoes/${insc.uuid}/pagamento`, {
            method: 'PATCH',
            body: JSON.stringify({
              status_pagamento: 'pago',
              forma_pagamento: insc.forma_pagamento || 'PIX',
              valor_pago: Number(insc.valor_inscricao || 0),
            }),
          });
          await carregarInscricoes(state.rodeioSelecionado.uuid);
          await carregarSyncStatus();
        } catch (err) {
          alert(err.message);
        }
      });
    }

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
      await carregarSyncStatus();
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
      await carregarSyncStatus();
    } catch (err) {
      alert(err.message);
    }
  });

  el('selectModalidadeInscricao')?.addEventListener('change', renderCamposIntegrantes);

  el('selectStatusPagamento')?.addEventListener('change', () => {
    const selMod = el('selectModalidadeInscricao');
    const selStatus = el('selectStatusPagamento');
    const inputValor = el('inputValorPago');
    if (!selMod || !selStatus || !inputValor) return;
    const mod = state.modalidades.find((m) => m.uuid === selMod.value);
    const val = mod ? Number(mod.valor_inscricao || 0) : 0;
    inputValor.value = selStatus.value === 'pago' ? val.toFixed(2) : '0.00';
  });

  el('filtroModalidadeInscricoes')?.addEventListener('change', async () => {
    if (state.rodeioSelecionado) {
      await carregarInscricoes(state.rodeioSelecionado.uuid);
    }
  });

  el('formNovaInscricao')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!state.rodeioSelecionado) {
      alert('Cadastre ou selecione um rodeio primeiro.');
      return;
    }
    const formEl = e.currentTarget;
    const fd = new FormData(formEl);
    const modalidadeUuid = fd.get('modalidade_uuid');
    const mod = state.modalidades.find((m) => m.uuid === modalidadeUuid);
    if (!mod) {
      alert('Selecione uma modalidade válida.');
      return;
    }

    const integrantes = [];
    for (let i = 1; i <= mod.integrantes_por_equipe; i += 1) {
      const getVal = (field) =>
        formEl.querySelector(`[data-comp-idx="${i}"][data-field="${field}"]`)?.value || '';
      integrantes.push({
        nome: getVal('nome'),
        ctg_piquete: getVal('ctg_piquete'),
        cidade: getVal('cidade'),
        telefone: getVal('telefone'),
      });
    }

    try {
      await api(`/api/rodeios/${state.rodeioSelecionado.uuid}/inscricoes`, {
        method: 'POST',
        body: JSON.stringify({
          modalidade_uuid: modalidadeUuid,
          nome_equipe: fd.get('nome_equipe'),
          integrantes,
          status_pagamento: fd.get('status_pagamento'),
          forma_pagamento: fd.get('forma_pagamento'),
          valor_pago: Number(fd.get('valor_pago') || 0),
        }),
      });
      formEl.reset();
      if (el('selectModalidadeInscricao')) {
        el('selectModalidadeInscricao').value = modalidadeUuid;
      }
      renderCamposIntegrantes();
      await carregarInscricoes(state.rodeioSelecionado.uuid);
      await carregarSyncStatus();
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
  configurarAuth();
  configurarForms();
  await carregarSessao();
  if (state.usuario) {
    await carregarRodeios();
    await carregarSyncStatus();
  }

  el('btnSyncNow')?.addEventListener('click', carregarSyncStatus);
});