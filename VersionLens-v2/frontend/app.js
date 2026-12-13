(() => {
  'use strict';

  /**
   * VersionLens 前端主逻辑（原生 JS，无构建依赖）
   * 严格遵循 F:\VersionLens\docs\API_CONTRACT.md
   * 所有用户输入与后端返回文本均使用 textContent 渲染，不拼接 HTML。
   */

  const state = {
    view: 'qa',
    health: null,
    products: [],
    documents: [],
    selectedProduct: '',
    selectedVersion: '', // 空字符串表示 null（不指定版本）
    turns: [],
    lastAskPayload: null,
    isAsking: false,
    isLoadingDocs: false,
    lastEvidenceId: null,
  };

  const els = {
    tabQa: document.getElementById('tab-qa'),
    tabDocs: document.getElementById('tab-docs'),
    viewQa: document.getElementById('view-qa'),
    viewDocs: document.getElementById('view-docs'),
    docsCountPill: document.getElementById('docs-count-pill'),

    healthDot: document.getElementById('health-dot'),
    healthStatusText: document.getElementById('health-status-text'),
    healthRetrievalChip: document.getElementById('health-retrieval-chip'),
    healthModelChip: document.getElementById('health-model-chip'),
    btnRefreshAll: document.getElementById('btn-refresh-all'),
    extractiveBanner: document.getElementById('extractive-banner'),
    extractiveBannerText: document.getElementById('extractive-banner-text'),
    globalErrorBanner: document.getElementById('global-error-banner'),
    globalErrorText: document.getElementById('global-error-text'),
    btnRetryInit: document.getElementById('btn-retry-init'),

    productSelect: document.getElementById('product-select'),
    versionSelect: document.getElementById('version-select'),
    scopeSummaryBadge: document.getElementById('scope-summary-badge'),
    quickVersionWrap: document.getElementById('quick-version-wrap'),
    quickVersionChips: document.getElementById('quick-version-chips'),
    scopeNote: document.getElementById('scope-note'),
    sampleQuestions: document.getElementById('sample-questions'),
    corpusOverviewBody: document.getElementById('corpus-overview-body'),
    btnJumpDocs: document.getElementById('btn-jump-docs'),

    askForm: document.getElementById('ask-form'),
    questionInput: document.getElementById('question-input'),
    askScopePreview: document.getElementById('ask-scope-preview'),
    btnAskSubmit: document.getElementById('btn-ask-submit'),
    btnClearHistory: document.getElementById('btn-clear-history'),
    askErrorAlert: document.getElementById('ask-error-alert'),
    askErrorText: document.getElementById('ask-error-text'),
    btnRetryAsk: document.getElementById('btn-retry-ask'),
    askLoadingCard: document.getElementById('ask-loading-card'),
    askLoadingDetail: document.getElementById('ask-loading-detail'),
    qaStream: document.getElementById('qa-stream'),
    qaEmptyState: document.getElementById('qa-empty-state'),

    docForm: document.getElementById('doc-form'),
    docProduct: document.getElementById('doc-product'),
    docVersion: document.getElementById('doc-version'),
    docTitle: document.getElementById('doc-title'),
    docSourceUrl: document.getElementById('doc-source-url'),
    docText: document.getElementById('doc-text'),
    productDatalist: document.getElementById('product-datalist'),
    docFormFeedback: document.getElementById('doc-form-feedback'),
    btnDocSubmit: document.getElementById('btn-doc-submit'),

    docsListSummary: document.getElementById('docs-list-summary'),
    btnReloadDocs: document.getElementById('btn-reload-docs'),
    filterProduct: document.getElementById('filter-product'),
    filterVersion: document.getElementById('filter-version'),
    filterKind: document.getElementById('filter-kind'),
    filterKeyword: document.getElementById('filter-keyword'),
    docsErrorAlert: document.getElementById('docs-error-alert'),
    docsErrorText: document.getElementById('docs-error-text'),
    btnRetryDocs: document.getElementById('btn-retry-docs'),
    docsLoading: document.getElementById('docs-loading'),
    docsListContainer: document.getElementById('docs-list-container'),

    evidenceDialog: document.getElementById('evidence-dialog'),
    evidenceDialogTitle: document.getElementById('evidence-dialog-title'),
    evidenceDialogLoading: document.getElementById('evidence-dialog-loading'),
    evidenceDialogError: document.getElementById('evidence-dialog-error'),
    evidenceDialogErrorText: document.getElementById('evidence-dialog-error-text'),
    btnRetryEvidence: document.getElementById('btn-retry-evidence'),
    evidenceDialogContent: document.getElementById('evidence-dialog-content'),
    evidenceDialogMeta: document.getElementById('evidence-dialog-meta'),
    evidenceDialogSource: document.getElementById('evidence-dialog-source'),
    evidenceDialogText: document.getElementById('evidence-dialog-text'),
  };

  /* -------------------- 工具函数 -------------------- */

  function createEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function safeHttpUrl(raw) {
    if (!raw || typeof raw !== 'string') return null;
    try {
      const parsed = new URL(raw.trim());
      if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
        return parsed.href;
      }
      return null;
    } catch {
      return null;
    }
  }

  function isExtractiveMode(modeText) {
    if (!modeText || typeof modeText !== 'string') return false;
    const lowered = modeText.toLowerCase();
    return (
      lowered.includes('extractive') ||
      lowered.includes('no-model') ||
      lowered.includes('no_model') ||
      lowered.includes('none') ||
      lowered.includes('offline') ||
      lowered.includes('rule') ||
      lowered.includes('stub') ||
      lowered.includes('mock')
    );
  }

  function formatStatusLabel(status) {
    switch (status) {
      case 'answered':
        return { text: '已基于版本证据回答', cls: 'badge badge-brand' };
      case 'clarify':
        return { text: '需要明确版本', cls: 'badge badge-warn' };
      case 'insufficient':
        return { text: '证据不足 · 无法确认', cls: 'badge badge-danger' };
      default:
        return { text: status || '未知状态', cls: 'badge badge-neutral' };
    }
  }

  function formatConflictType(type) {
    const raw = String(type || 'conflict');
    const lowered = raw.toLowerCase();
    if (lowered.includes('numeric') || lowered.includes('number') || lowered.includes('value')) {
      return `数值差异 (${raw})`;
    }
    if (lowered.includes('config') || lowered.includes('option') || lowered.includes('param')) {
      return `配置项差异 (${raw})`;
    }
    if (lowered.includes('support') || lowered.includes('remov') || lowered.includes('deprecat') || lowered.includes('feature')) {
      return `功能支持差异 (${raw})`;
    }
    return `文档冲突 (${raw})`;
  }

  function formatKindLabel(kind) {
    const raw = String(kind || 'unknown');
    const lowered = raw.toLowerCase();
    if (lowered === 'user') return { text: '用户导入 (user)', cls: 'badge badge-info' };
    if (lowered.includes('official') || lowered.includes('public') || lowered.includes('real')) {
      return { text: `公开官方 (${raw})`, cls: 'badge badge-brand' };
    }
    if (lowered.includes('synthetic')) {
      return { text: `合成数据 (${raw})`, cls: 'badge badge-warn' };
    }
    return { text: raw, cls: 'badge badge-neutral' };
  }

  /* -------------------- 统一 API 请求层 -------------------- */

  async function apiRequest(path, options = {}) {
    const fetchOpts = {
      method: options.method || 'GET',
      headers: {
        Accept: 'application/json',
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      },
      ...(options.body ? { body: JSON.stringify(options.body) } : {}),
    };

    let response;
    try {
      response = await fetch(path, fetchOpts);
    } catch {
      throw new Error('无法连接到后端服务，请确认本地 FastAPI 服务已启动。');
    }

    let payload = null;
    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
    }

    if (!response.ok) {
      const detail =
        payload && typeof payload.detail === 'string' && payload.detail.trim()
          ? payload.detail.trim()
          : `请求失败（HTTP ${response.status}）`;
      const err = new Error(detail);
      err.status = response.status;
      throw err;
    }

    return payload;
  }

  /* -------------------- 表单交互后校验（Modern Web Guidance） -------------------- */

  function setupAccessibleValidation() {
    const linkError = (el, shown) => {
      const errorId = el.dataset.error;
      if (!errorId) return;
      const ids = (el.getAttribute('aria-describedby') || '')
        .split(/\s+/)
        .filter((id) => id && id !== errorId);
      if (shown) ids.push(errorId);
      if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
      else el.removeAttribute('aria-describedby');
    };

    const announcer = document.createElement('div');
    announcer.setAttribute('aria-live', 'polite');
    announcer.classList.add('visually-hidden');
    document.body.append(announcer);

    let announceTimer;
    let announcedField;

    const spokenText = (node) => {
      const copy = node.cloneNode(true);
      copy.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
      copy.querySelectorAll('[role="img"][aria-label]').forEach((n) => {
        n.replaceWith(`${n.getAttribute('aria-label')}：`);
      });
      return copy.textContent.replace(/\s+/g, ' ').trim();
    };

    const announceError = (el) => {
      const error = document.getElementById(el.dataset.error);
      if (!error) return;
      const label = el.labels?.[0] ? `${spokenText(el.labels[0])}：` : '';
      clearTimeout(announceTimer);
      announcer.textContent = '';
      announcedField = el;
      announceTimer = setTimeout(() => {
        announcer.textContent = label + spokenText(error);
      }, 450);
    };

    const supportsUserInvalid = CSS.supports('selector(:user-invalid)');
    const dirtyState = new WeakMap();
    const flagged = new WeakSet();
    const announced = new WeakSet();

    const syncAria = (el, announce = false) => {
      if (!el || !el.matches?.('input, select, textarea')) return;
      let invalid = false;
      if (supportsUserInvalid) {
        invalid = el.matches(':user-invalid');
      } else {
        const st = dirtyState.get(el);
        invalid = Boolean(st && st.hasBlurred && !el.validity.valid);
        el.classList.toggle('user-invalid-fallback', invalid);
      }

      if (invalid) {
        if (announce && !announced.has(el)) {
          announceError(el);
          announced.add(el);
        }
        el.setAttribute('aria-invalid', 'true');
        linkError(el, true);
        flagged.add(el);
      } else if (flagged.has(el) || el.getAttribute('aria-invalid') !== 'true') {
        el.setAttribute('aria-invalid', 'false');
        linkError(el, false);
        flagged.delete(el);
        announced.delete(el);
        if (announcedField === el) {
          clearTimeout(announceTimer);
          announcer.textContent = '';
        }
      }
    };

    document.querySelectorAll('input, select, textarea').forEach((el) => {
      el.setAttribute('aria-invalid', 'false');
    });

    document.addEventListener(
      'blur',
      (e) => {
        const el = e.target;
        if (!el?.matches?.('input, select, textarea')) return;
        const st = dirtyState.get(el) || { hasInteracted: false, hasBlurred: false };
        st.hasBlurred = true;
        dirtyState.set(el, st);
        syncAria(el, true);
      },
      true
    );

    document.addEventListener('input', (e) => {
      const el = e.target;
      if (!el?.matches?.('input, select, textarea')) return;
      const st = dirtyState.get(el) || { hasInteracted: false, hasBlurred: false };
      st.hasInteracted = true;
      dirtyState.set(el, st);
      if (el.hasAttribute('aria-invalid')) syncAria(el);
    });

    document.addEventListener(
      'change',
      (e) => {
        const el = e.target;
        if (!el?.matches?.('input, select, textarea')) return;
        syncAria(el, true);
      },
      true
    );

    document.addEventListener(
      'invalid',
      (e) => {
        const el = e.target;
        if (!el?.matches?.('input, select, textarea')) return;
        dirtyState.set(el, { hasInteracted: true, hasBlurred: true });
        announced.add(el);
        syncAria(el);
      },
      true
    );

    document.addEventListener(
      'reset',
      (e) => {
        const form = e.target;
        setTimeout(() => {
          for (const control of form.elements || []) {
            dirtyState.delete(control);
            control.classList.remove('user-invalid-fallback');
            syncAria(control);
          }
        });
      },
      true
    );

    return {
      validateForm(form) {
        let firstInvalid = null;
        for (const control of form.elements || []) {
          if (!control.matches?.('input, select, textarea')) continue;
          if (!control.validity.valid) {
            dirtyState.set(control, { hasInteracted: true, hasBlurred: true });
            control.classList.add('user-invalid-fallback');
            control.setAttribute('aria-invalid', 'true');
            linkError(control, true);
            flagged.add(control);
            if (!firstInvalid) firstInvalid = control;
          } else {
            control.classList.remove('user-invalid-fallback');
            syncAria(control);
          }
        }
        if (firstInvalid) {
          firstInvalid.focus();
          announceError(firstInvalid);
          return false;
        }
        return true;
      },
    };
  }

  /* -------------------- 原生 <dialog> 回退支持 -------------------- */

  function setupDialogBehavior() {
    const dialog = els.evidenceDialog;
    dialog.addEventListener('close', () => {
      dialog.returnValue = '';
    });

    if (!('closedBy' in HTMLDialogElement.prototype)) {
      const outside = (e) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      let pressedOutside = false;
      dialog.addEventListener('pointerdown', (e) => {
        pressedOutside = outside(e);
      });
      dialog.addEventListener('pointerup', (e) => {
        if (pressedOutside && outside(e)) dialog.close();
      });
    }
  }

  /* -------------------- 视图切换 -------------------- */

  function switchView(nextView) {
    state.view = nextView === 'docs' ? 'docs' : 'qa';
    const isQa = state.view === 'qa';

    els.viewQa.hidden = !isQa;
    els.viewDocs.hidden = isQa;

    els.tabQa.classList.toggle('is-active', isQa);
    els.tabDocs.classList.toggle('is-active', !isQa);
    els.tabQa.setAttribute('aria-pressed', String(isQa));
    els.tabDocs.setAttribute('aria-pressed', String(!isQa));
  }

  /* -------------------- 健康检查渲染 -------------------- */

  function renderHealth(health, errorMessage) {
    if (errorMessage) {
      els.healthDot.className = 'status-dot is-error';
      els.healthStatusText.textContent = '后端未连接';
      els.healthRetrievalChip.hidden = true;
      els.healthModelChip.hidden = true;
      els.extractiveBanner.hidden = true;
      els.globalErrorText.textContent = errorMessage;
      els.globalErrorBanner.hidden = false;
      return;
    }

    els.globalErrorBanner.hidden = true;
    const isOk = health && health.status === 'ok';
    els.healthDot.className = `status-dot ${isOk ? 'is-ok' : 'is-error'}`;
    els.healthStatusText.textContent = isOk ? '服务正常' : `状态：${health?.status || '异常'}`;

    const retrievalMode = health?.retrieval_mode || 'unknown';
    const modelMode = health?.model_mode || 'unknown';

    els.healthRetrievalChip.textContent = `检索: ${retrievalMode}`;
    els.healthRetrievalChip.hidden = false;

    const extractive = isExtractiveMode(modelMode);
    els.healthModelChip.textContent = `模式: ${modelMode}`;
    els.healthModelChip.classList.toggle('is-extractive', extractive);
    els.healthModelChip.hidden = false;

    if (extractive) {
      els.extractiveBannerText.textContent = `当前服务处于抽取式无模型模式（model_mode: ${modelMode}，retrieval_mode: ${retrievalMode}），回答由版本隔离检索原文直接组织，未调用大语言模型。`;
      els.extractiveBanner.hidden = false;
    } else {
      els.extractiveBanner.hidden = true;
    }
  }

  /* -------------------- 产品目录与版本范围渲染 -------------------- */

  function getSelectedProductObj() {
    return state.products.find((p) => p.id === state.selectedProduct) || null;
  }

  function renderCatalogControls() {
    clearNode(els.productSelect);
    clearNode(els.productDatalist);

    if (!state.products.length) {
      const opt = createEl('option', '', '暂无已导入产品');
      opt.value = '';
      els.productSelect.append(opt);
      els.productSelect.disabled = true;
      els.versionSelect.disabled = true;
      els.quickVersionWrap.hidden = true;
      els.scopeSummaryBadge.textContent = '空目录';
      els.scopeSummaryBadge.className = 'badge badge-warn';
      els.scopeNote.textContent = '尚未导入任何产品文档，请先前往“文档管理”导入至少一个产品的版本文档。';
      els.scopeNote.className = 'scope-note';
      els.askScopePreview.textContent = '检索范围：暂无可用产品';
      return;
    }

    els.productSelect.disabled = false;
    for (const prod of state.products) {
      const opt = createEl('option', '', prod.name ? `${prod.name} (${prod.id})` : prod.id);
      opt.value = prod.id;
      els.productSelect.append(opt);

      const dlOpt = document.createElement('option');
      dlOpt.value = prod.id;
      els.productDatalist.append(dlOpt);
    }

    if (!state.products.some((p) => p.id === state.selectedProduct)) {
      state.selectedProduct = state.products[0].id;
    }
    els.productSelect.value = state.selectedProduct;

    renderVersionControls();
  }

  function renderVersionControls() {
    const prod = getSelectedProductObj();
    const versions = prod && Array.isArray(prod.versions) ? prod.versions : [];

    clearNode(els.versionSelect);
    const autoOpt = createEl('option', '', '不指定版本（自动检测 / 差异时追问）');
    autoOpt.value = '';
    els.versionSelect.append(autoOpt);

    for (const ver of versions) {
      const opt = createEl('option', '', ver);
      opt.value = ver;
      els.versionSelect.append(opt);
    }

    if (state.selectedVersion && !versions.includes(state.selectedVersion)) {
      state.selectedVersion = '';
    }
    els.versionSelect.disabled = !prod;
    els.versionSelect.value = state.selectedVersion;

    // 快速切换芯片
    clearNode(els.quickVersionChips);
    if (prod && versions.length) {
      els.quickVersionWrap.hidden = false;

      const anyChip = createEl(
        'button',
        `version-chip${state.selectedVersion === '' ? ' is-selected' : ''}`,
        '不指定'
      );
      anyChip.type = 'button';
      anyChip.addEventListener('click', () => {
        state.selectedVersion = '';
        renderVersionControls();
      });
      els.quickVersionChips.append(anyChip);

      for (const ver of versions) {
        const chip = createEl(
          'button',
          `version-chip${state.selectedVersion === ver ? ' is-selected' : ''}`,
          ver
        );
        chip.type = 'button';
        chip.addEventListener('click', () => {
          state.selectedVersion = ver;
          renderVersionControls();
        });
        els.quickVersionChips.append(chip);
      }
    } else {
      els.quickVersionWrap.hidden = true;
    }

    // 范围说明与提问预览
    const prodLabel = prod ? prod.name || prod.id : '未选择';
    if (!prod) {
      els.scopeSummaryBadge.textContent = '未选择';
      els.scopeSummaryBadge.className = 'badge badge-neutral';
      els.scopeNote.textContent = '请先选择目标产品。';
      els.scopeNote.className = 'scope-note';
      els.askScopePreview.textContent = '检索范围：未选择产品';
    } else if (state.selectedVersion) {
      els.scopeSummaryBadge.textContent = `${prod.id} ${state.selectedVersion}`;
      els.scopeSummaryBadge.className = 'badge badge-brand badge-mono';
      els.scopeNote.textContent = `严格版本隔离：仅检索 ${prodLabel} ${state.selectedVersion} 对应文档，绝不混入其他版本内容。`;
      els.scopeNote.className = 'scope-note is-strict';
      els.askScopePreview.textContent = `当前检索范围：${prodLabel} · 版本 ${state.selectedVersion}（严格隔离）`;
    } else {
      els.scopeSummaryBadge.textContent = `${prod.id} · 自动`;
      els.scopeSummaryBadge.className = 'badge badge-warn badge-mono';
      els.scopeNote.textContent = `未指定版本：若 ${prodLabel} 不同版本（${versions.join(' / ') || '无'}）存在事实差异，系统会主动追问版本。`;
      els.scopeNote.className = 'scope-note is-auto';
      els.askScopePreview.textContent = `当前检索范围：${prodLabel} · 未指定版本（存在差异时追问）`;
    }
  }

  /* -------------------- 文档概况与文档列表渲染 -------------------- */

  function renderCorpusOverview() {
    clearNode(els.corpusOverviewBody);
    els.docsCountPill.textContent = String(state.documents.length);

    if (!state.documents.length) {
      els.corpusOverviewBody.append(createEl('div', '', '当前暂无已导入文档。'));
      return;
    }

    const grouped = new Map();
    for (const doc of state.documents) {
      const key = `${doc.product} · ${doc.version}`;
      grouped.set(key, (grouped.get(key) || 0) + 1);
    }

    for (const [label, count] of grouped.entries()) {
      const row = createEl('div', 'overview-row');
      row.append(createEl('span', 'badge-mono', label));
      row.append(createEl('strong', '', `${count} 篇`));
      els.corpusOverviewBody.append(row);
    }
  }

  function populateDocFilters() {
    const prevProduct = els.filterProduct.value;
    const prevVersion = els.filterVersion.value;
    const prevKind = els.filterKind.value;

    const products = [...new Set(state.documents.map((d) => d.product).filter(Boolean))].sort();
    const versions = [...new Set(state.documents.map((d) => d.version).filter(Boolean))].sort();
    const kinds = [...new Set(state.documents.map((d) => d.kind).filter(Boolean))].sort();

    const fillSelect = (select, defaultLabel, items, prev) => {
      clearNode(select);
      const first = createEl('option', '', defaultLabel);
      first.value = '';
      select.append(first);
      for (const item of items) {
        const opt = createEl('option', '', item);
        opt.value = item;
        select.append(opt);
      }
      if (items.includes(prev)) select.value = prev;
    };

    fillSelect(els.filterProduct, '全部产品', products, prevProduct);
    fillSelect(els.filterVersion, '全部版本', versions, prevVersion);
    fillSelect(els.filterKind, '全部类型', kinds, prevKind);
  }

  function renderDocumentsList() {
    clearNode(els.docsListContainer);

    const fp = els.filterProduct.value;
    const fv = els.filterVersion.value;
    const fk = els.filterKind.value;
    const kw = els.filterKeyword.value.trim().toLowerCase();

    const filtered = state.documents.filter((doc) => {
      if (fp && doc.product !== fp) return false;
      if (fv && doc.version !== fv) return false;
      if (fk && doc.kind !== fk) return false;
      if (kw) {
        const haystack = `${doc.title || ''} ${doc.product || ''} ${doc.version || ''} ${doc.source_url || ''} ${doc.id || ''}`.toLowerCase();
        if (!haystack.includes(kw)) return false;
      }
      return true;
    });

    els.docsListSummary.textContent = `共 ${state.documents.length} 篇已入库文档，当前筛选显示 ${filtered.length} 篇`;

    if (!filtered.length) {
      const empty = createEl('div', 'empty-state');
      empty.append(createEl('h3', '', state.documents.length ? '没有匹配的文档' : '知识库为空'));
      empty.append(
        createEl(
          'p',
          '',
          state.documents.length
            ? '请调整上方筛选条件或清空搜索关键词。'
            : '可在左侧表单导入文档，导入后即可在问答工作台选择对应版本提问。'
        )
      );
      els.docsListContainer.append(empty);
      return;
    }

    for (const doc of filtered) {
      const card = createEl('article', 'doc-item');

      const top = createEl('div', 'doc-item-top');
      top.append(createEl('h3', 'doc-item-title', doc.title || '(无标题文档)'));

      const badges = createEl('div', 'turn-badges');
      badges.append(createEl('span', 'badge badge-brand badge-mono', `${doc.product} ${doc.version}`));
      const kindInfo = formatKindLabel(doc.kind);
      badges.append(createEl('span', kindInfo.cls, kindInfo.text));
      top.append(badges);
      card.append(top);

      const meta = createEl('div', 'doc-item-meta');
      meta.append(createEl('span', 'badge-mono', `ID: ${doc.id}`));

      const safeUrl = safeHttpUrl(doc.source_url);
      if (safeUrl) {
        const link = createEl('a', 'source-link', safeUrl);
        link.href = safeUrl;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        meta.append(link);
      } else if (doc.source_url) {
        meta.append(createEl('span', '', `来源：${doc.source_url}`));
      }

      card.append(meta);
      els.docsListContainer.append(card);
    }
  }

  /* -------------------- 问答记录渲染 -------------------- */

  function renderTurnCard(turn) {
    const res = turn.response;
    const card = createEl('article', 'card turn-card');

    // 1. 头部：问题 + 状态/版本/模式徽章
    const header = createEl('div', 'turn-header');
    header.append(createEl('h3', 'turn-question', turn.question));

    const badges = createEl('div', 'turn-badges');
    const statusInfo = formatStatusLabel(res.status);
    badges.append(createEl('span', statusInfo.cls, statusInfo.text));

    const scopeText = res.version
      ? `${res.product || turn.product} ${res.version}`
      : `${res.product || turn.product} · 未指定版本`;
    badges.append(createEl('span', 'badge badge-neutral badge-mono', scopeText));

    if (res.mode) {
      const extractive = isExtractiveMode(res.mode);
      badges.append(
        createEl(
          'span',
          extractive ? 'badge badge-warn badge-mono' : 'badge badge-info badge-mono',
          extractive ? `无模型抽取 (${res.mode})` : `模式: ${res.mode}`
        )
      );
    }

    if (res.request_id) {
      badges.append(createEl('span', 'badge badge-neutral badge-mono', `#${res.request_id}`));
    }

    header.append(badges);
    card.append(header);

    // 2. 追问交互（status === 'clarify'）
    if (res.status === 'clarify') {
      const clarifyBox = createEl('div', 'clarify-box');
      clarifyBox.append(
        createEl(
          'div',
          'clarify-title',
          '不同版本存在差异，请选择你要查询的具体版本以重新检索：'
        )
      );

      const prod = state.products.find((p) => p.id === (res.product || turn.product));
      const versions =
        Array.isArray(res.available_versions) && res.available_versions.length
          ? res.available_versions
          : prod?.versions || [];

      const actionRow = createEl('div', 'clarify-actions');
      if (versions.length) {
        for (const ver of versions) {
          const btn = createEl('button', 'clarify-btn', `使用 ${res.product || turn.product} ${ver} 重新提问`);
          btn.type = 'button';
          btn.addEventListener('click', () => {
            state.selectedProduct = res.product || turn.product;
            state.selectedVersion = ver;
            renderCatalogControls();
            submitQuestion({
              question: turn.question,
              product: state.selectedProduct,
              version: ver,
            });
          });
          actionRow.append(btn);
        }
      } else {
        actionRow.append(createEl('span', '', '当前未返回可选版本列表，请在左侧手动指定版本后重试。'));
      }
      clarifyBox.append(actionRow);
      card.append(clarifyBox);
    }

    // 3. 回答正文
    const answerClass =
      res.status === 'insufficient'
        ? 'turn-answer is-insufficient'
        : res.status === 'clarify'
          ? 'turn-answer is-clarify'
          : 'turn-answer';
    const answerText =
      res.answer && res.answer.trim()
        ? res.answer
        : res.status === 'insufficient'
          ? '当前版本文档中未找到足够证据支持回答该问题。'
          : '（后端未返回正文内容）';
    card.append(createEl('div', answerClass, answerText));

    // 4. 冲突提示模块
    const conflicts = Array.isArray(res.conflicts) ? res.conflicts : [];
    const evidenceCardMap = new Map();

    if (conflicts.length) {
      const conflictPanel = createEl('section', 'conflict-panel');
      conflictPanel.append(
        createEl('h4', 'conflict-heading', `检测到 ${conflicts.length} 项文档冲突 / 版本差异提示`)
      );

      const list = createEl('div', 'conflict-list');
      for (const conflict of conflicts) {
        const item = createEl('div', 'conflict-item');

        const top = createEl('div', 'conflict-item-top');
        top.append(createEl('span', 'badge badge-warn', formatConflictType(conflict.type)));
        item.append(top);

        item.append(createEl('p', 'conflict-desc', conflict.description || '发现冲突事实，请核对关联原文证据。'));

        const evIds = Array.isArray(conflict.evidence_ids) ? conflict.evidence_ids : [];
        if (evIds.length) {
          const refRow = createEl('div', 'evidence-ref-row');
          refRow.append(createEl('span', '', '关联证据：'));
          for (const evId of evIds) {
            const btn = createEl('button', 'evidence-id-btn', evId);
            btn.type = 'button';
            btn.addEventListener('click', () => {
              const targetCard = evidenceCardMap.get(evId);
              if (targetCard) {
                targetCard.classList.add('is-highlighted');
                targetCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                setTimeout(() => targetCard.classList.remove('is-highlighted'), 2200);
              }
              openEvidenceModal(evId);
            });
            refRow.append(btn);
          }
          item.append(refRow);
        }

        list.append(item);
      }
      conflictPanel.append(list);
      card.append(conflictPanel);
    }

    // 5. 原文证据列表
    const evSection = createEl('section', 'evidence-section');
    const evList = Array.isArray(res.evidence) ? res.evidence : [];

    const evHeader = createEl('div', 'section-subhead');
    evHeader.append(createEl('h4', '', `原文证据（${evList.length} 条）`));
    evSection.append(evHeader);

    if (!evList.length) {
      evSection.append(
        createEl(
          'div',
          'no-evidence-note',
          '本次回答未附带匹配原文片段；当知识库中缺少对应版本资料时，系统不会编造引用。'
        )
      );
    } else {
      const grid = createEl('div', 'evidence-grid');
      for (const ev of evList) {
        const evCard = createEl('article', 'evidence-card');
        if (ev.id) evidenceCardMap.set(ev.id, evCard);

        const evTop = createEl('div', 'evidence-card-top');
        evTop.append(
          createEl('span', 'badge badge-brand badge-mono', `${ev.product || ''} ${ev.version || ''}`.trim())
        );
        if (ev.id) {
          evTop.append(createEl('span', 'badge badge-neutral badge-mono', ev.id));
        }
        evCard.append(evTop);

        evCard.append(createEl('h5', 'evidence-title', ev.title || '未命名文档片段'));
        evCard.append(createEl('p', 'evidence-excerpt', ev.text || ''));

        const evFooter = createEl('div', 'evidence-card-footer');
        const safeUrl = safeHttpUrl(ev.source_url);
        if (safeUrl) {
          const link = createEl('a', 'source-link', '原始出处');
          link.href = safeUrl;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          evFooter.append(link);
        } else {
          evFooter.append(createEl('span', '', ev.document_id ? `文档 ${ev.document_id}` : '本地入库文档'));
        }

        if (ev.id) {
          const inspectBtn = createEl('button', 'btn-ghost btn-sm', '查看原文详情');
          inspectBtn.type = 'button';
          inspectBtn.addEventListener('click', () => openEvidenceModal(ev.id));
          evFooter.append(inspectBtn);
        }

        evCard.append(evFooter);
        grid.append(evCard);
      }
      evSection.append(grid);
    }
    card.append(evSection);

    // 6. 反馈交互（POST /api/feedback）
    if (res.request_id) {
      const fbBox = createEl('div', 'feedback-box');
      const fbRow = createEl('div', 'feedback-row');
      fbRow.append(createEl('span', 'feedback-label', '这条回答是否准确？'));

      const btnHelpful = createEl('button', 'rate-btn', '有帮助');
      btnHelpful.type = 'button';
      const btnUnhelpful = createEl('button', 'rate-btn', '有误 / 漏检');
      btnUnhelpful.type = 'button';

      const commentRow = createEl('div', 'feedback-comment-row');
      commentRow.hidden = !turn.feedback.rating;

      const commentInput = document.createElement('input');
      commentInput.type = 'text';
      commentInput.placeholder = '可选：补充说明（例如引用版本有误、未识别冲突等）';
      commentInput.value = turn.feedback.comment || '';
      commentInput.setAttribute('aria-label', '反馈补充说明');

      const btnSaveFb = createEl('button', 'btn-primary btn-sm', '提交反馈');
      btnSaveFb.type = 'button';

      const fbStatus = createEl('div', 'feedback-status');

      const syncFeedbackUi = () => {
        btnHelpful.classList.toggle('is-active-helpful', turn.feedback.rating === 'helpful');
        btnUnhelpful.classList.toggle('is-active-unhelpful', turn.feedback.rating === 'unhelpful');
        commentRow.hidden = !turn.feedback.rating || turn.feedback.saved;
        btnHelpful.disabled = turn.feedback.saving || turn.feedback.saved;
        btnUnhelpful.disabled = turn.feedback.saving || turn.feedback.saved;
        btnSaveFb.disabled = turn.feedback.saving || !turn.feedback.rating;
        btnSaveFb.textContent = turn.feedback.saving ? '提交中...' : '提交反馈';

        if (turn.feedback.saved) {
          fbStatus.className = 'feedback-status is-saved';
          fbStatus.textContent = `反馈已保存（${turn.feedback.rating === 'helpful' ? '有帮助' : '有误 / 漏检'}），可用于后续错误定位。`;
        } else if (turn.feedback.error) {
          fbStatus.className = 'feedback-status is-error';
          fbStatus.textContent = `反馈提交失败：${turn.feedback.error}`;
        } else {
          fbStatus.className = 'feedback-status';
          fbStatus.textContent = '';
        }
      };

      btnHelpful.addEventListener('click', () => {
        turn.feedback.rating = 'helpful';
        turn.feedback.error = '';
        syncFeedbackUi();
      });

      btnUnhelpful.addEventListener('click', () => {
        turn.feedback.rating = 'unhelpful';
        turn.feedback.error = '';
        syncFeedbackUi();
        commentInput.focus();
      });

      commentInput.addEventListener('input', () => {
        turn.feedback.comment = commentInput.value;
      });

      btnSaveFb.addEventListener('click', async () => {
        if (!turn.feedback.rating) return;
        turn.feedback.saving = true;
        turn.feedback.error = '';
        syncFeedbackUi();
        try {
          await apiRequest('/api/feedback', {
            method: 'POST',
            body: {
              request_id: res.request_id,
              rating: turn.feedback.rating,
              comment: turn.feedback.comment.trim(),
            },
          });
          turn.feedback.saved = true;
        } catch (err) {
          turn.feedback.error = err.message;
        } finally {
          turn.feedback.saving = false;
          syncFeedbackUi();
        }
      });

      fbRow.append(btnHelpful, btnUnhelpful);
      commentRow.append(commentInput, btnSaveFb);
      fbBox.append(fbRow, commentRow, fbStatus);
      syncFeedbackUi();
      card.append(fbBox);
    }

    return card;
  }

  function renderQaStream() {
    clearNode(els.qaStream);
    els.btnClearHistory.hidden = state.turns.length === 0;

    if (!state.turns.length) {
      els.qaStream.append(els.qaEmptyState);
      return;
    }

    for (const turn of state.turns) {
      els.qaStream.append(renderTurnCard(turn));
    }
  }

  /* -------------------- 原文证据详情弹窗（GET /api/evidence/{id}） -------------------- */

  async function openEvidenceModal(evidenceId) {
    state.lastEvidenceId = evidenceId;
    els.evidenceDialogTitle.textContent = `原文证据详情 · ${evidenceId}`;
    els.evidenceDialogLoading.hidden = false;
    els.evidenceDialogError.hidden = true;
    els.evidenceDialogContent.hidden = true;

    if (!els.evidenceDialog.open) {
      els.evidenceDialog.showModal();
    }

    try {
      const ev = await apiRequest(`/api/evidence/${encodeURIComponent(evidenceId)}`);
      renderEvidenceModalContent(ev);
    } catch (err) {
      els.evidenceDialogLoading.hidden = true;
      els.evidenceDialogErrorText.textContent = err.message;
      els.evidenceDialogError.hidden = false;
    }
  }

  function renderEvidenceModalContent(ev) {
    els.evidenceDialogLoading.hidden = true;
    els.evidenceDialogError.hidden = true;
    els.evidenceDialogContent.hidden = false;

    els.evidenceDialogTitle.textContent = ev.title || `原文证据 · ${ev.id}`;

    clearNode(els.evidenceDialogMeta);
    els.evidenceDialogMeta.append(
      createEl('span', 'badge badge-brand badge-mono', `${ev.product || ''} ${ev.version || ''}`.trim())
    );
    if (ev.id) {
      els.evidenceDialogMeta.append(createEl('span', 'badge badge-neutral badge-mono', `证据 ID: ${ev.id}`));
    }
    if (ev.document_id) {
      els.evidenceDialogMeta.append(
        createEl('span', 'badge badge-neutral badge-mono', `文档 ID: ${ev.document_id}`)
      );
    }

    clearNode(els.evidenceDialogSource);
    const safeUrl = safeHttpUrl(ev.source_url);
    if (safeUrl) {
      els.evidenceDialogSource.hidden = false;
      els.evidenceDialogSource.append(createEl('span', '', '原始来源：'));
      const link = createEl('a', 'source-link', safeUrl);
      link.href = safeUrl;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      els.evidenceDialogSource.append(link);
    } else if (ev.source_url) {
      els.evidenceDialogSource.hidden = false;
      els.evidenceDialogSource.textContent = `原始来源：${ev.source_url}`;
    } else {
      els.evidenceDialogSource.hidden = true;
    }

    els.evidenceDialogText.textContent = ev.text || '（该证据正文为空）';
  }

  /* -------------------- 数据加载与业务动作 -------------------- */

  async function loadHealth() {
    els.healthDot.className = 'status-dot is-loading';
    els.healthStatusText.textContent = '正在检查服务...';
    try {
      const data = await apiRequest('/api/health');
      state.health = data;
      renderHealth(data, null);
      return true;
    } catch (err) {
      state.health = null;
      renderHealth(null, err.message);
      return false;
    }
  }

  async function loadCatalog() {
    const data = await apiRequest('/api/catalog');
    state.products = Array.isArray(data?.products) ? data.products : [];
    renderCatalogControls();
  }

  async function loadDocuments() {
    state.isLoadingDocs = true;
    els.docsLoading.hidden = false;
    els.docsErrorAlert.hidden = true;
    try {
      const data = await apiRequest('/api/documents');
      state.documents = Array.isArray(data?.documents) ? data.documents : [];
      populateDocFilters();
      renderCorpusOverview();
      renderDocumentsList();
    } catch (err) {
      els.docsErrorText.textContent = err.message;
      els.docsErrorAlert.hidden = false;
      els.docsListSummary.textContent = '文档加载失败';
    } finally {
      state.isLoadingDocs = false;
      els.docsLoading.hidden = true;
    }
  }

  async function refreshAll() {
    els.btnRefreshAll.disabled = true;
    try {
      const ok = await loadHealth();
      if (!ok) {
        renderCatalogControls();
        renderCorpusOverview();
        return;
      }
      await Promise.all([
        loadCatalog().catch((err) => {
          els.globalErrorText.textContent = `目录读取失败：${err.message}`;
          els.globalErrorBanner.hidden = false;
        }),
        loadDocuments(),
      ]);
    } finally {
      els.btnRefreshAll.disabled = false;
    }
  }

  async function submitQuestion(payload) {
    if (state.isAsking) return;
    if (!payload.product) {
      els.askErrorText.textContent = '请先选择目标产品（若目录为空，请先导入文档）。';
      els.askErrorAlert.hidden = false;
      return;
    }

    state.lastAskPayload = payload;
    state.isAsking = true;
    els.btnAskSubmit.disabled = true;
    els.askErrorAlert.hidden = true;
    els.askLoadingDetail.textContent = payload.version
      ? `正在仅检索 ${payload.product} ${payload.version} 的隔离文档片段...`
      : `正在跨版本检查 ${payload.product} 文档差异与证据...`;
    els.askLoadingCard.hidden = false;

    try {
      const res = await apiRequest('/api/ask', {
        method: 'POST',
        body: {
          question: payload.question,
          product: payload.product,
          version: payload.version || null,
        },
      });

      state.turns.unshift({
        question: payload.question,
        product: payload.product,
        requestedVersion: payload.version || null,
        response: res,
        feedback: {
          rating: '',
          comment: '',
          saving: false,
          saved: false,
          error: '',
        },
      });

      renderQaStream();
    } catch (err) {
      els.askErrorText.textContent = err.message;
      els.askErrorAlert.hidden = false;
    } finally {
      state.isAsking = false;
      els.btnAskSubmit.disabled = false;
      els.askLoadingCard.hidden = true;
    }
  }

  async function handleDocumentImport(validator) {
    els.docFormFeedback.hidden = true;
    if (!validator.validateForm(els.docForm)) return;

    const sourceUrlRaw = els.docSourceUrl.value.trim();
    if (sourceUrlRaw && !safeHttpUrl(sourceUrlRaw)) {
      els.docFormFeedback.className = 'form-feedback is-error';
      els.docFormFeedback.textContent = '来源链接仅支持 http:// 或 https:// 协议。';
      els.docFormFeedback.hidden = false;
      els.docSourceUrl.focus();
      return;
    }

    const payload = {
      product: els.docProduct.value.trim(),
      version: els.docVersion.value.trim(),
      title: els.docTitle.value.trim(),
      source_url: sourceUrlRaw,
      text: els.docText.value.trim(),
      kind: 'user',
    };

    els.btnDocSubmit.disabled = true;
    els.btnDocSubmit.textContent = '正在导入...';
    try {
      const res = await apiRequest('/api/documents', {
        method: 'POST',
        body: payload,
      });

      els.docFormFeedback.className = 'form-feedback is-success';
      els.docFormFeedback.textContent = `导入成功：文档 ID ${res.document_id}，已切分为 ${res.chunks} 个证据片段。`;
      els.docFormFeedback.hidden = false;
      els.docForm.reset();

      await Promise.all([loadCatalog(), loadDocuments()]);
    } catch (err) {
      els.docFormFeedback.className = 'form-feedback is-error';
      els.docFormFeedback.textContent = `导入失败：${err.message}`;
      els.docFormFeedback.hidden = false;
    } finally {
      els.btnDocSubmit.disabled = false;
      els.btnDocSubmit.textContent = '导入文档';
    }
  }

  /* -------------------- 事件绑定与初始化 -------------------- */

  function bindEvents(validator) {
    els.tabQa.addEventListener('click', () => switchView('qa'));
    els.tabDocs.addEventListener('click', () => switchView('docs'));
    els.btnJumpDocs.addEventListener('click', () => switchView('docs'));

    els.btnRefreshAll.addEventListener('click', refreshAll);
    els.btnRetryInit.addEventListener('click', refreshAll);
    els.btnReloadDocs.addEventListener('click', loadDocuments);
    els.btnRetryDocs.addEventListener('click', loadDocuments);

    els.productSelect.addEventListener('change', () => {
      state.selectedProduct = els.productSelect.value;
      state.selectedVersion = '';
      renderVersionControls();
    });

    els.versionSelect.addEventListener('change', () => {
      state.selectedVersion = els.versionSelect.value;
      renderVersionControls();
    });

    els.sampleQuestions.addEventListener('click', (e) => {
      const btn = e.target.closest('.sample-btn');
      if (!btn) return;
      const q = btn.dataset.question || '';
      if (btn.dataset.clearVersion === 'true') {
        state.selectedVersion = '';
        renderVersionControls();
      }
      els.questionInput.value = q;
      els.questionInput.focus();
    });

    els.askForm.addEventListener('submit', (e) => {
      e.preventDefault();
      if (!validator.validateForm(els.askForm)) return;
      const q = els.questionInput.value.trim();
      if (!q) return;
      submitQuestion({
        question: q,
        product: state.selectedProduct,
        version: state.selectedVersion || null,
      });
    });

    els.questionInput.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        els.askForm.requestSubmit();
      }
    });

    els.btnRetryAsk.addEventListener('click', () => {
      if (state.lastAskPayload) submitQuestion(state.lastAskPayload);
    });

    els.btnClearHistory.addEventListener('click', () => {
      state.turns = [];
      renderQaStream();
    });

    els.docForm.addEventListener('submit', (e) => {
      e.preventDefault();
      handleDocumentImport(validator);
    });

    els.filterProduct.addEventListener('change', renderDocumentsList);
    els.filterVersion.addEventListener('change', renderDocumentsList);
    els.filterKind.addEventListener('change', renderDocumentsList);
    els.filterKeyword.addEventListener('input', renderDocumentsList);

    els.btnRetryEvidence.addEventListener('click', () => {
      if (state.lastEvidenceId) openEvidenceModal(state.lastEvidenceId);
    });
  }

  function init() {
    const validator = setupAccessibleValidation();
    setupDialogBehavior();
    bindEvents(validator);
    renderQaStream();
    refreshAll();
  }

  init();
})();
