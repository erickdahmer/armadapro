const state = {
  rodeios: [],
  rodeioSelecionado: null,
  modalidades: [],
  inscricoes: [],
  planilhas: [],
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

function atualizarVisibilidadeFluxoRodeio() {
  const temRodeio = Boolean(state.rodeioSelecionado);

  el('painelRodeioAtivo')?.classList.toggle('hidden', !temRodeio);
  el('tabBtnInscricoes')?.classList.toggle('hidden', !temRodeio);
  el('tabBtnMangueira')?.classList.toggle('hidden', !temRodeio);
  el('tabBtnAoVivo')?.classList.toggle('hidden', !temRodeio);

  if (!temRodeio) {
    const abaAtiva = document.querySelector('.tab-btn.active')?.dataset.tab;
    if (['inscricoes', 'mangueira', 'aovivo'].includes(abaAtiva)) {
      document.querySelector('.tab-btn[data-tab="rodeios"]')?.click();
    }
  }
}

function initTabs() {
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;
      if (['inscricoes', 'mangueira', 'aovivo'].includes(target) && !state.rodeioSelecionado) {
        alert('Cadastre ou selecione um rodeio primeiro.');
        return;
      }
      document.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.tab-panel').forEach((p) => p.classList.remove('active'));
      btn.classList.add('active');
      const panel = el(`tab-${target}`);
      if (panel) panel.classList.add('active');

      if (target === 'inscricoes' && state.rodeioSelecionado) {
        atualizarResumoRegraForcaInscricao();
        carregarInscricoes(state.rodeioSelecionado.uuid);
      }
      if (target === 'mangueira' && state.rodeioSelecionado) {
        sincronizarControleTamanhoPlanilha();
        carregarPlanilhas(state.rodeioSelecionado.uuid);
      }
      if (target === 'sync') carregarSyncStatus();
    });
  });
}

function ativarAbaRodeiosEFocarCadastro() {
  document.querySelector('.tab-btn[data-tab="rodeios"]')?.click();
  el('cardNovoRodeio')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  setTimeout(() => el('inputNomeRodeio')?.focus(), 200);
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
    state.rodeioSelecionado = null;
    atualizarVisibilidadeFluxoRodeio();
    alternarTelaAutenticacao();
  });

  btnCadRodeio?.addEventListener('click', ativarAbaRodeiosEFocarCadastro);
}

function extrairCancha(rodeio) {
  if (!rodeio) return '';
  if (rodeio.cancha) return rodeio.cancha;
  const obs = rodeio.observacoes_regulamento || '';
  if (obs.startsWith('Cancha:')) {
    return obs.split('|')[0].replace('Cancha:', '').trim();
  }
  return '';
}

async function carregarRodeios() {
  const data = await api('/api/rodeios');
  state.rodeios = data.rodeios || [];

  if (state.rodeioSelecionado) {
    const atual = state.rodeios.find((r) => r.uuid === state.rodeioSelecionado.uuid);
    state.rodeioSelecionado = atual || null;
  }

  atualizarVisibilidadeFluxoRodeio();
  renderRodeios();
  atualizarCabecalhoRodeio();

  if (state.rodeioSelecionado) {
    sincronizarControleTamanhoPlanilha();
    await carregarModalidades(state.rodeioSelecionado.uuid);
    await carregarInscricoes(state.rodeioSelecionado.uuid);
    await carregarPlanilhas(state.rodeioSelecionado.uuid);
  } else {
    renderModalidades([]);
    atualizarSelectsModalidadeInscricao([]);
    renderInscricoes([]);
    renderPlanilhas({ planilhas: [], total_inscricoes: 0, total_planilhas: 0, tamanho_planilha: 20 });
  }
}

function atualizarCabecalhoRodeio() {
  const label = el('rodeioAtivoLabel');
  const tituloDetalhe = el('tituloRodeioDetalhe');
  const sub = el('subtituloModalidades');
  const subInsc = el('subtituloInscricao');
  const chips = el('resumoRodeioChips');

  if (!state.rodeioSelecionado) {
    if (label) label.textContent = 'Nenhum rodeio selecionado • clique em "+ Cadastrar Rodeio"';
    if (chips) chips.innerHTML = '';
    return;
  }

  const r = state.rodeioSelecionado;
  const cancha = extrairCancha(r);
  const tamPlanilha = Number(r.tamanho_planilha || 20);
  const localStr = [r.parque, cancha, r.cidade ? `${r.cidade}/${r.uf || 'RS'}` : ''].filter(Boolean).join(' • ');

  if (label) label.textContent = `${r.nome} • ${localStr || (r.tipo_rodeio || 'Rodeio')}`;
  if (tituloDetalhe) tituloDetalhe.textContent = `Rodeio Ativo: ${r.nome}`;
  if (sub) {
    sub.textContent = 'Configure modalidades, forças (A–D), armadas exigidas e volta de mata-mata decisiva para a final.';
  }
  if (subInsc) {
    subInsc.textContent = `Rodeio: ${r.nome}${cancha ? ' • ' + cancha : ''} — escolha modalidade e força (A a D).`;
  }
  if (chips) {
    chips.innerHTML = `
      ${r.tipo_rodeio ? `<span class="forca-chip">${r.tipo_rodeio}</span>` : ''}
      ${cancha ? `<span class="forca-chip"><strong>Cancha:</strong> ${cancha}</span>` : ''}
      <span class="forca-chip"><strong>Planilhas:</strong> de ${tamPlanilha} em ${tamPlanilha}</span>
      ${r.cidade ? `<span class="forca-chip">${r.cidade}/${r.uf || 'RS'}</span>` : ''}
    `;
  }
}

function renderRodeios() {
  const box = el('listaRodeios');
  if (!box) return;
  if (!state.rodeios.length) {
    box.innerHTML = '<p class="muted">Nenhum rodeio cadastrado ainda. Crie um ao lado para abrir as opções do rodeio.</p>';
    return;
  }
  box.innerHTML = '';
  state.rodeios.forEach((r) => {
    const div = document.createElement('div');
    const selected = state.rodeioSelecionado && state.rodeioSelecionado.uuid === r.uuid;
    const cancha = extrairCancha(r);
    const tamPlanilha = Number(r.tamanho_planilha || 20);
    div.className = `item-box ${selected ? 'selected' : ''}`;
    div.innerHTML = `
      <div>
        <div class="item-title">${r.nome}</div>
        <div class="item-meta">
          ${r.tipo_rodeio || 'Rodeio'}
          ${cancha ? ' • ' + cancha : ''}
          ${r.cidade ? ' • ' + r.cidade + '/' + (r.uf || 'RS') : ''}
          • Planilhas de ${tamPlanilha} em ${tamPlanilha}
        </div>
      </div>
      <button class="btn ${selected ? 'btn-primary' : 'btn-secondary'} btn-sm" type="button">${selected ? 'Aberto' : 'Abrir'}</button>
    `;
    div.querySelector('button').addEventListener('click', async () => {
      state.rodeioSelecionado = r;
      atualizarVisibilidadeFluxoRodeio();
      renderRodeios();
      atualizarCabecalhoRodeio();
      sincronizarControleTamanhoPlanilha();
      await carregarModalidades(r.uuid);
      await carregarInscricoes(r.uuid);
      await carregarPlanilhas(r.uuid);
    });
    box.appendChild(div);
  });
}

function configurarPresetsModalidade() {
  const presets = {
    dupla: { nome: 'Dupla Oficial', integrantes: '2', classif: '5', mata: '1' },
    quarteto: { nome: 'Quarteto', integrantes: '4', classif: '5', mata: '1' },
    individual: { nome: 'Individual', integrantes: '1', classif: '5', mata: '1' },
    pai_filho: { nome: 'Pai e Filho', integrantes: '2', classif: '5', mata: '1' },
    prenda: { nome: 'Prenda', integrantes: '1', classif: '5', mata: '1' },
  };

  document.querySelectorAll('#presetsModalidade [data-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const p = presets[btn.dataset.preset];
      if (!p) return;
      if (el('inputNomeModalidade')) el('inputNomeModalidade').value = p.nome;
      if (el('selectIntegrantesModalidade')) el('selectIntegrantesModalidade').value = p.integrantes;
      if (el('selectArmadasClass')) el('selectArmadasClass').value = p.classif;
      if (el('selectVoltasMata')) el('selectVoltasMata').value = p.mata;
      el('inputValorModalidade')?.focus();
    });
  });
}

async function carregarModalidades(rodeioUuid) {
  const data = await api(`/api/rodeios/${rodeioUuid}/modalidades`);
  state.modalidades = data.modalidades || [];
  renderModalidades(state.modalidades);
  atualizarSelectsModalidadeInscricao(state.modalidades);
  atualizarResumoRegraForcaInscricao();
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

    const forcas = m.regras_forca || [];
    const forcasHtml = forcas.length
      ? forcas
          .map((f) => {
            const exigidas = f.armadas_exigidas || f.armadas_min || m.armadas_classificatoria;
            const totalArm = f.armadas_max || m.armadas_classificatoria;
            const voltas = f.voltas_mata_mata || m.voltas_mata_mata || 1;
            return `
              <div class="item-box" style="margin-top:8px;flex-wrap:wrap;gap:12px;">
                <div>
                  <div class="item-title">${f.nome_forca}</div>
                  <div class="item-meta">
                    Classificatória: <strong>${exigidas} de ${totalArm} armadas</strong> •
                    Volta de mata: <strong>${voltas} volta(s)</strong> (acertar classifica p/ final)
                  </div>
                </div>
                <form class="form-grid form-edit-forca" data-forca-uuid="${f.uuid}" style="grid-template-columns:repeat(3,minmax(90px,1fr)) auto;align-items:end;gap:8px;">
                  <label>
                    Armadas Exigidas
                    <input type="number" name="armadas_exigidas" min="1" max="30" required value="${exigidas}" />
                  </label>
                  <label>
                    Total Armadas
                    <input type="number" name="armadas_max" min="1" max="30" required value="${totalArm}" />
                  </label>
                  <label>
                    Voltas Mata
                    <input type="number" name="voltas_mata_mata" min="1" max="10" required value="${voltas}" />
                  </label>
                  <button class="btn btn-secondary btn-sm" type="submit">Salvar</button>
                </form>
              </div>
            `;
          })
          .join('')
      : '<p class="muted">Sem forças cadastradas.</p>';

    div.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
        <div>
          <div class="item-title">${m.nome} (${m.integrantes_por_equipe} por equipe)</div>
          <div class="item-meta">
            Base: <strong>${m.armadas_classificatoria} armadas</strong> •
            Volta de mata: <strong>${m.voltas_mata_mata} volta(s) p/ final</strong> •
            Valor: R$ ${Number(m.valor_inscricao || 0).toFixed(2)}
          </div>
        </div>
      </div>
      <div class="mt-12">${forcasHtml}</div>
    `;

    div.querySelectorAll('.form-edit-forca').forEach((formForca) => {
      formForca.addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(formForca);
        try {
          await api(`/api/forcas/${formForca.dataset.forcaUuid}`, {
            method: 'PATCH',
            body: JSON.stringify({
              armadas_exigidas: Number(fd.get('armadas_exigidas')),
              armadas_max: Number(fd.get('armadas_max')),
              voltas_mata_mata: Number(fd.get('voltas_mata_mata')),
            }),
          });
          await carregarModalidades(state.rodeioSelecionado.uuid);
          await carregarPlanilhas(state.rodeioSelecionado.uuid);
          await carregarSyncStatus();
        } catch (err) {
          alert(err.message);
        }
      });
    });

    box.appendChild(div);
  });
}

function atualizarSelectsModalidadeInscricao(modalidades) {
  const selForm = el('selectModalidadeInscricao');
  const selFiltro = el('filtroModalidadeInscricoes');
  const selFiltroPlan = el('filtroModalidadePlanilhas');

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

  [selFiltro, selFiltroPlan].forEach((sel) => {
    if (!sel) return;
    const atualFiltro = sel.value;
    sel.innerHTML = '<option value="">Todas modalidades</option>';
    modalidades.forEach((m) => {
      const opt = document.createElement('option');
      opt.value = m.uuid;
      opt.textContent = m.nome;
      sel.appendChild(opt);
    });
    if (atualFiltro && modalidades.some((m) => m.uuid === atualFiltro)) {
      sel.value = atualFiltro;
    }
  });
}

function atualizarResumoRegraForcaInscricao() {
  const infoBox = el('infoRegraForcaInscricao');
  const selMod = el('selectModalidadeInscricao');
  const selForca = el('selectForcaInscricao');
  if (!infoBox || !selMod || !selForca) return;

  const mod = state.modalidades.find((m) => m.uuid === selMod.value);
  const letra = (selForca.value || 'A').toUpperCase();

  if (!mod) {
    infoBox.innerHTML = '<span class="muted">Cadastre uma modalidade na aba Rodeios para ver as armadas da força.</span>';
    return;
  }

  const regra = (mod.regras_forca || []).find(
    (f) => (f.nome_forca || '').toUpperCase().includes(`FORÇA ${letra}`) || (f.nome_forca || '').toUpperCase() === letra
  );

  const exigidas = regra?.armadas_exigidas || regra?.armadas_min || mod.armadas_classificatoria || 5;
  const totalArm = regra?.armadas_max || mod.armadas_classificatoria || 5;
  const voltasMata = regra?.voltas_mata_mata || mod.voltas_mata_mata || 1;

  infoBox.innerHTML = `
    <div class="item-title">Força ${letra} — ${mod.nome}</div>
    <div class="item-meta mt-12">
      Meta na classificatória: <strong>${exigidas} de ${totalArm} armadas</strong> •
      Volta de mata: <strong>${voltasMata} volta(s)</strong> (acertar a volta de mata classifica para a final).
    </div>
  `;
}

function renderCamposIntegrantes() {
  const sel = el('selectModalidadeInscricao');
  const container = el('camposIntegrantes');
  const inputValor = el('inputValorPago');
  const selStatus = el('selectStatusPagamento');
  if (!sel || !container) return;

  const mod = state.modalidades.find((m) => m.uuid === sel.value);
  if (!mod) {
    container.innerHTML = '<p class="muted">Cadastre uma modalidade na aba Rodeios para inscrever equipes.</p>';
    if (inputValor) inputValor.value = '0.00';
    atualizarResumoRegraForcaInscricao();
    return;
  }

  if (inputValor && selStatus) {
    const val = Number(mod.valor_inscricao || 0);
    inputValor.value = selStatus.value === 'pago' ? val.toFixed(2) : '0.00';
  }

  atualizarResumoRegraForcaInscricao();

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
          Cidade (RS)
          <input type="text" data-comp-idx="${i}" data-field="cidade" list="listaCidadesRS" placeholder="Ex.: Guaíba" />
        </label>
        <label>
          CTG / Piquete
          <input type="text" data-comp-idx="${i}" data-field="ctg_piquete" placeholder="Ex.: CTG Estância Nova" />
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
  const filtroMod = el('filtroModalidadeInscricoes')?.value || '';
  const filtroForca = el('filtroForcaInscricoes')?.value || '';
  const params = new URLSearchParams();
  if (filtroMod) params.set('modalidade_uuid', filtroMod);
  if (filtroForca) params.set('forca', filtroForca);
  const query = params.toString() ? `?${params.toString()}` : '';

  const data = await api(`/api/rodeios/${rodeioUuid}/inscricoes${query}`);
  state.inscricoes = data.inscricoes || [];
  renderInscricoes(state.inscricoes);
}

function renderInscricoes(inscricoes) {
  const box = el('listaInscricoes');
  const resumo = el('resumoFinanceiroInscricoes');
  if (!box) return;

  const tamPlanilha = Number(state.rodeioSelecionado?.tamanho_planilha || 20);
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
  inscricoes.forEach((insc, index) => {
    const div = document.createElement('div');
    div.className = 'item-box';
    div.style.flexWrap = 'wrap';

    const nomesIntegrantes = (insc.integrantes || [])
      .map((c) => `${c.nome}${c.ctg_piquete ? ' (' + c.ctg_piquete + ')' : ''}`)
      .join(' • ');

    const numeroPlanilha = Math.floor(index / tamPlanilha) + 1;
    const forcaLetra = (insc.forca || 'A').toUpperCase();
    const isPago = insc.status_pagamento === 'pago';
    const badgePgto = isPago
      ? `<span class="forca-chip" style="border-color:var(--ok);color:#6ee799;">PAGO • R$ ${Number(insc.valor_pago || 0).toFixed(2)}${insc.forma_pagamento ? ' (' + insc.forma_pagamento + ')' : ''}</span>`
      : insc.status_pagamento === 'isento'
      ? '<span class="forca-chip">ISENTO</span>'
      : `<span class="forca-chip" style="border-color:var(--warn);color:var(--warn);">PENDENTE • R$ ${Number(insc.valor_inscricao || 0).toFixed(2)}</span>`;

    div.innerHTML = `
      <div>
        <div class="item-title">#${insc.numero_ordem} — ${insc.nome_equipe}</div>
        <div class="item-meta"><strong>${insc.modalidade_nome}</strong> • <strong>Força ${forcaLetra}</strong> • Planilha ${String(numeroPlanilha).padStart(2, '0')} • ${nomesIntegrantes}</div>
        <div class="forcas-list">
          <span class="forca-chip">Planilha ${String(numeroPlanilha).padStart(2, '0')}</span>
          <span class="forca-chip">Força ${forcaLetra}</span>
          ${badgePgto}
        </div>
      </div>
      <div>
        ${
          !isPago && insc.status_pagamento !== 'isento'
            ? '<button class="btn btn-ok btn-sm btn-quitar" type="button">Quitar Pagamento</button>'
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
          await carregarPlanilhas(state.rodeioSelecionado.uuid);
          await carregarSyncStatus();
        } catch (err) {
          alert(err.message);
        }
      });
    }

    box.appendChild(div);
  });
}

function sincronizarControleTamanhoPlanilha() {
  const sel = el('selectTamanhoPlanilha');
  const boxCustom = el('boxTamanhoPlanilhaCustom');
  const inpCustom = el('inputTamanhoPlanilhaCustom');
  if (!sel || !state.rodeioSelecionado) return;

  const tam = String(state.rodeioSelecionado.tamanho_planilha || 20);
  const opcoesPadrao = ['10', '15', '20', '25', '30', '40', '50'];
  if (opcoesPadrao.includes(tam)) {
    sel.value = tam;
    boxCustom?.classList.add('hidden');
  } else {
    sel.value = 'custom';
    boxCustom?.classList.remove('hidden');
    if (inpCustom) inpCustom.value = tam;
  }
}

async function carregarPlanilhas(rodeioUuid) {
  const modUuid = el('filtroModalidadePlanilhas')?.value || '';
  const selTam = el('selectTamanhoPlanilha')?.value || '20';
  const tam =
    selTam === 'custom'
      ? Number(el('inputTamanhoPlanilhaCustom')?.value || 20)
      : Number(selTam || state.rodeioSelecionado?.tamanho_planilha || 20);

  const params = new URLSearchParams();
  params.set('tamanho', String(Math.max(1, tam)));
  if (modUuid) params.set('modalidade_uuid', modUuid);

  const data = await api(`/api/rodeios/${rodeioUuid}/planilhas?${params.toString()}`);
  state.planilhas = data.planilhas || [];
  renderPlanilhas(data);
}

function renderPlanilhas(data) {
  const box = el('listaPlanilhas');
  const resumo = el('resumoPlanilhasGeradas');
  if (!box) return;

  const totalInsc = Number(data.total_inscricoes || 0);
  const totalPlan = Number(data.total_planilhas || 0);
  const tam = Number(data.tamanho_planilha || 20);

  if (resumo) {
    resumo.textContent = `${totalInsc} inscrição(ões) • ${totalPlan} planilha(s) gerada(s) no padrão de ${tam} em ${tam}`;
  }

  if (!data.planilhas || !data.planilhas.length) {
    box.innerHTML = '<p class="muted">Nenhuma inscrição cadastrada ainda para gerar planilhas.</p>';
    return;
  }

  box.innerHTML = '';
  data.planilhas.forEach((plan) => {
    const cardPlan = document.createElement('div');
    cardPlan.className = 'item-box';
    cardPlan.style.flexDirection = 'column';
    cardPlan.style.alignItems = 'stretch';

    const linhasHtml = (plan.inscricoes || [])
      .map((insc, idxNaPlanilha) => {
        const lacadores = (insc.integrantes || [])
          .map((c) => `${c.nome}${c.ctg_piquete ? ' (' + c.ctg_piquete + ')' : ''}`)
          .join(' / ');
        return `
          <div class="item-box" style="margin-top:8px;flex-wrap:wrap;gap:10px;">
            <div>
              <div class="item-title">Pos. ${idxNaPlanilha + 1} (Ordem #${insc.numero_ordem}) — ${insc.nome_equipe}</div>
              <div class="item-meta">
                <strong>${insc.modalidade_nome}</strong> • <strong>Força ${insc.forca}</strong> •
                Meta: <strong>${insc.armadas_exigidas}/${insc.armadas_total} armadas</strong> + ${insc.voltas_mata_mata} volta de mata •
                ${lacadores}
              </div>
            </div>
            <div class="forcas-list">
              <span class="forca-chip">Força ${insc.forca}</span>
              <span class="forca-chip">${insc.status_pagamento === 'pago' ? 'PAGO' : 'PENDENTE'}</span>
            </div>
          </div>
        `;
      })
      .join('');

    cardPlan.innerHTML = `
      <div class="section-head-flex">
        <div>
          <div class="item-title">${plan.titulo} (${plan.faixa_ordem})</div>
          <div class="item-meta">${plan.quantidade_equipes} de ${plan.capacidade_maxima} vagas preenchidas nesta planilha</div>
        </div>
        <span class="forca-chip"><strong>${plan.titulo}</strong> • ${plan.quantidade_equipes}/${plan.capacidade_maxima}</span>
      </div>
      <div class="mt-12">${linhasHtml}</div>
    `;

    box.appendChild(cardPlan);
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
      if (formEl.querySelector('input[name="uf"]')) {
        formEl.querySelector('input[name="uf"]').value = 'RS';
      }
      state.rodeioSelecionado = res.rodeio;
      await carregarRodeios();
      await carregarSyncStatus();
      el('painelRodeioAtivo')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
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
    const armClass = Number(fd.get('armadas_classificatoria') || 5);
    const voltasMata = Number(fd.get('voltas_mata_mata') || 1);

    try {
      await api(`/api/rodeios/${state.rodeioSelecionado.uuid}/modalidades`, {
        method: 'POST',
        body: JSON.stringify({
          nome: fd.get('nome'),
          integrantes_por_equipe: Number(fd.get('integrantes_por_equipe')),
          valor_inscricao: Number(fd.get('valor_inscricao')),
          armadas_classificatoria: armClass,
          voltas_mata_mata: voltasMata,
          criterio_desempate: fd.get('criterio_desempate'),
        }),
      });
      formEl.reset();
      if (el('selectIntegrantesModalidade')) el('selectIntegrantesModalidade').value = '2';
      if (el('selectArmadasClass')) el('selectArmadasClass').value = '5';
      if (el('selectVoltasMata')) el('selectVoltasMata').value = '1';
      if (el('inputValorModalidade')) el('inputValorModalidade').value = '0.00';
      await carregarModalidades(state.rodeioSelecionado.uuid);
      await carregarPlanilhas(state.rodeioSelecionado.uuid);
      await carregarSyncStatus();
    } catch (err) {
      alert(err.message);
    }
  });

  el('selectModalidadeInscricao')?.addEventListener('change', renderCamposIntegrantes);
  el('selectForcaInscricao')?.addEventListener('change', atualizarResumoRegraForcaInscricao);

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

  el('filtroForcaInscricoes')?.addEventListener('change', async () => {
    if (state.rodeioSelecionado) {
      await carregarInscricoes(state.rodeioSelecionado.uuid);
    }
  });

  el('btnIrParaPlanilhas')?.addEventListener('click', () => {
    document.querySelector('.tab-btn[data-tab="mangueira"]')?.click();
  });

  el('selectTamanhoPlanilha')?.addEventListener('change', async (e) => {
    const isCustom = e.target.value === 'custom';
    el('boxTamanhoPlanilhaCustom')?.classList.toggle('hidden', !isCustom);
    if (!isCustom && state.rodeioSelecionado) {
      await carregarPlanilhas(state.rodeioSelecionado.uuid);
    }
  });

  el('filtroModalidadePlanilhas')?.addEventListener('change', async () => {
    if (state.rodeioSelecionado) {
      await carregarPlanilhas(state.rodeioSelecionado.uuid);
    }
  });

  el('btnSalvarTamanhoPlanilha')?.addEventListener('click', async () => {
    if (!state.rodeioSelecionado) return;
    const selVal = el('selectTamanhoPlanilha')?.value || '20';
    const novoTamanho =
      selVal === 'custom'
        ? Math.max(1, Number(el('inputTamanhoPlanilhaCustom')?.value || 20))
        : Number(selVal);

    try {
      await api(`/api/rodeios/${state.rodeioSelecionado.uuid}/planilha-config`, {
        method: 'PATCH',
        body: JSON.stringify({ tamanho_planilha: novoTamanho }),
      });
      state.rodeioSelecionado.tamanho_planilha = novoTamanho;
      atualizarCabecalhoRodeio();
      renderRodeios();
      await carregarInscricoes(state.rodeioSelecionado.uuid);
      await carregarPlanilhas(state.rodeioSelecionado.uuid);
      await carregarSyncStatus();
    } catch (err) {
      alert(err.message);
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
    const forcaSelecionada = (fd.get('forca') || 'A').toUpperCase();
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
          forca: forcaSelecionada,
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
      if (el('selectForcaInscricao')) {
        el('selectForcaInscricao').value = forcaSelecionada;
      }
      renderCamposIntegrantes();
      await carregarInscricoes(state.rodeioSelecionado.uuid);
      await carregarPlanilhas(state.rodeioSelecionado.uuid);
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
  configurarPresetsModalidade();
  configurarForms();
  await carregarSessao();
  if (state.usuario) {
    await carregarRodeios();
    await carregarSyncStatus();
  }

  el('btnSyncNow')?.addEventListener('click', carregarSyncStatus);
});