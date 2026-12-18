(() => {
  'use strict';

  const get = (id) => document.getElementById(id);
  const el = {
    status: get('status-bar'), reload: get('reload-state'), csv: get('import-csv'),
    file: get('import-file'), sample: get('import-sample'), importForm: get('import-form'),
    previewButton: get('preview-submit'), importButton: get('import-submit'),
    preview: get('import-preview'), importFeedback: get('import-feedback'),
    body: get('table-body'), table: get('table-region'), empty: get('empty-state'),
    search: get('filter-search'), filter: get('filter-status'), clear: get('filter-clear'),
    count: get('count-label'), selected: get('selection-count'), pager: get('table-pagination'),
    prev: get('table-prev'), next: get('table-next'), page: get('page-label'),
    export: get('export-csv'), editor: get('current-editor'), form: get('editor-form'),
    title: get('editor-title'), placeholder: get('editor-placeholder'), meta: get('editor-meta'),
    company: get('editor-company'), city: get('editor-city'), website: get('editor-website'),
    itemStatus: get('editor-status'), note: get('editor-note'), save: get('editor-save'),
    feedback: get('editor-feedback'), close: get('editor-close'), discard: get('editor-discard'),
    review: get('editor-review-conflict'), noteCount: get('note-count'),
    selectPage: get('select-page'), batchTools: get('batch-tools'), batchCount: get('batch-count'),
    batchStatus: get('batch-status'), batchPreview: get('batch-preview'), batchClear: get('batch-clear'),
    batchFeedback: get('batch-feedback'), batchDialog: get('batch-dialog'), batchForm: get('batch-confirm-form'),
    batchSummary: get('batch-summary'), batchCancel: get('batch-cancel'), batchApply: get('batch-apply'),
    batchDialogFeedback: get('batch-dialog-feedback'), selectedExport: get('export-selected-csv'),
    selectedExportFeedback: get('selected-export-feedback') || get('batch-feedback'), historyPanel: get('history-panel'),
    historyList: get('history-list'), historyEmpty: get('history-empty'), historyRefresh: get('history-refresh'),
    historyFeedback: get('history-feedback'), historyFilter: get('history-filter'),
    screenPanel: get('screen-panel'), screenForm: get('screen-form'), screenCity: get('screen-city'),
    screenStatus: get('screen-status'), screenWebsite: get('screen-website'), screenSearch: get('screen-search'),
    screenSubmit: get('screen-submit'), screenClear: get('screen-clear'), screenCancel: get('screen-cancel'),
    screenFeedback: get('screen-feedback'), screenResult: get('screen-result'), screenCount: get('screen-count'),
    screenQuery: get('screen-query'), screenReasons: get('screen-reasons'), screenList: get('screen-list'),
    screenEmpty: get('screen-empty'),
    backupPanel: get('backup-panel'), backupDownload: get('backup-download'),
    backupDownloadFeedback: get('backup-download-feedback'), backupForm: get('backup-form'),
    backupInput: get('backup-file'), backupFilename: get('backup-filename'),
    backupInspect: get('backup-inspect'), backupClear: get('backup-clear'), backupCancel: get('backup-cancel'),
    backupFeedback: get('backup-feedback'), backupResult: get('backup-result'),
    backupTitle: get('backup-result-title'), backupCount: get('backup-count'),
    backupRevision: get('backup-revision'), backupHistory: get('backup-history'),
    backupVersion: get('backup-version'), backupStatusCounts: get('backup-status-counts'),
    backupComparison: get('backup-comparison'), backupIdentity: get('backup-identity'),
    backupSnapshot: get('backup-snapshot'), backupProfiles: get('backup-profiles'),
    profilesPanel: get('profiles-panel'), profilesForm: get('profiles-form'),
    profilesSelect: get('profiles-select') || get('profile-select'), profilesName: get('profiles-name') || get('profile-name'),
    profilesLoad: get('profiles-load') || get('profile-load'), profilesCreate: get('profiles-create') || get('profile-save'),
    profilesRename: get('profiles-rename') || get('profile-rename'), profilesDelete: get('profiles-delete') || get('profile-remove'),
    profilesEmpty: get('profiles-empty'), profilesRefresh: get('profiles-refresh'), profilesFeedback: get('profiles-feedback'),
    profilesDialog: get('profiles-delete-dialog') || get('profile-dialog'),
    profilesDialogForm: get('profiles-delete-form') || get('profile-dialog-form'),
    profilesDialogTitle: get('profile-dialog-title'), profilesDialogName: get('profile-dialog-name'),
    profilesDialogNameField: get('profile-dialog-name-field'),
    profilesDialogSummary: get('profiles-delete-name') || get('profile-dialog-summary'),
    profilesDialogFeedback: get('profiles-dialog-feedback') || get('profile-dialog-feedback'),
    profilesCancel: get('profiles-cancel') || get('profile-dialog-cancel'),
    profilesConfirm: get('profiles-confirm') || get('profile-dialog-submit'),
    identityOpen: get('identity-open'), identityDialog: get('identity-dialog'), identityForm: get('identity-form'),
    identityCompany: get('identity-company'), identityCity: get('identity-city'), identityWebsite: get('identity-website'),
    identityFeedback: get('identity-feedback'), identityCancel: get('identity-cancel'),
    identitySave: get('identity-save'), identityReview: get('identity-review'),
    identityConflict: get('identity-conflict'), identityOutcome: get('identity-outcome')
  };

  const STATUS = { new: 'Новая', review: 'На проверке', ready: 'Готова', skipped: 'Пропущена' };
  const PAGE_SIZE = 25;
  const NOTE_LIMIT = 1000;
  const MAX_CSV = 4 * 1024 * 1024;
  const MAX_BACKUP = 32 * 1024 * 1024;
  const PROFILE_URL = '/api/screening/profiles';
  const PROFILE_LIMIT = 15;
  const PROFILE_NAME_LIMIT = 48;
  const IDENTITY_LIMITS = { company: 200, city: 160, website: 1024 };
  const IDENTITY_LABELS = { company: 'Компания', city: 'Город', website: 'Сайт' };
  const SAMPLE = [
    'company,city,website',
    'Кофейня «Маяк»,Казань,https://example.com/mayak',
    'Барбершоп «Север»,Пермь,https://example.com/sever',
    'Студия «Эскиз»,Томск,'
  ].join('\n');
  const app = {
    revision: null, stateEpoch: 0, items: [], byId: new Map(), searchIndex: new Map(), page: 0, selected: null, drafts: new Map(),
    preview: null, previewEpoch: 0, fileEpoch: 0, busy: '', exporting: false, fileReading: false,
    visibleIds: [], selection: new Set(), selectionEpoch: 0, batch: null, selectedExport: null,
    historyLoading: false, historyAgain: false, history: null,
    screenEpoch: 0, screenController: null, screenHasResult: false,
    backupEpoch: 0, backupController: null, backupHasResult: false, backupFile: null, backupDownloading: false,
    profiles: [], profilesRevision: null, profileBusy: '', profileOperation: null, identity: null
  };

  class APIError extends Error {
    constructor(status, message) { super(message); this.status = status; }
  }

  async function request(path, method = 'GET', body, signal) {
    const headers = { Accept: 'application/json' };
    const options = { method, headers, signal, credentials: 'same-origin', cache: 'no-store', redirect: 'error' };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new APIError(response.status, data?.error || `Ошибка сервера (${response.status}).`);
    if (data === null) throw new Error('Сервер вернул непонятный ответ.');
    return data;
  }

  function message(node, text, state = '') {
    if (!node) return;
    if (node.dataset.state !== state) node.dataset.state = state;
    if (node.textContent !== text) node.textContent = text;
  }

  function errorText(error) {
    return error instanceof TypeError
      ? 'Нет связи с локальным сервером. Проверьте, запущен ли он, и повторите.'
      : (error?.message || 'Не удалось выполнить действие.');
  }

  function visible(node, yes) { if (node) node.hidden = !yes; }
  function disabled(node, yes) { if (node) node.disabled = Boolean(yes); }
  function changed(draft) { return draft.status !== draft.base.status || draft.note !== draft.base.note; }
  function values(item) { return {status: item.status, note: item.note}; }
  function different(a, b) { return a.status !== b.status || a.note !== b.note; }
  function draftFor(item) {
    return app.drafts.get(item.id) || { ...values(item), base: values(item), conflict: null };
  }

  function clearPreview() {
    app.previewEpoch++;
    app.preview = null;
    if (el.preview) {
      el.preview.replaceChildren();
      el.preview.dataset.state = '';
      visible(el.preview, false);
    }
  }

  function applyState(data, allowRollback = false) {
    if (!Number.isInteger(data.revision) || !Array.isArray(data.items)) {
      throw new Error('Сервер не вернул ревизию и список компаний.');
    }
    if (!allowRollback && app.revision !== null && data.revision < app.revision) return;
    const replaced = data.revision === app.revision && data.items !== app.items
      && (data.items.length !== app.items.length || data.items.some((item, index) => {
        const previous = app.items[index];
        return ['id', 'company', 'city', 'website', 'status', 'note'].some(key => item[key] !== previous[key]);
      }));
    if (data.revision !== app.revision || replaced) {
      app.stateEpoch++;
      if (replaced) app.profilesRevision = null;
      if (app.revision !== null) {
        invalidateScreen('База обновилась. Проверьте критерии снова.');
        invalidateBackup('Текущая база обновилась. Проверьте копию снова для точного сравнения.');
      }
      const wasSelected = app.selection.size > 0;
      clearSelection();
      if (wasSelected && app.busy !== 'batch-save') {
        message(el.batchFeedback, 'База обновилась. Выделение сброшено, выберите карточки снова.', 'busy');
      }
      const wasChecked = app.preview !== null;
      clearPreview();
      if (wasChecked && app.busy !== 'import') {
        message(el.importFeedback, 'База обновилась. Проверьте CSV снова перед импортом.', 'busy');
      }
    }
    app.revision = data.revision;
    app.items = data.items;
    app.byId = new Map(app.items.map(item => [item.id, item]));
    app.searchIndex = new Map(app.items.map(item => [item.id, normalize([item.company, item.city, item.website, item.note].join(" "))]));
    for (const [id, draft] of app.drafts) {
      const current = app.byId.get(id);
      if (!current) {
        draft.conflict = { missing: true, reviewed: false };
      } else if (draft.conflict?.missing || different(draft.base, current)) {
        draft.conflict = { current: values(current), reviewed: false };
      }
    }
    renderTable();
    renderEditor();
    if (el.historyPanel?.open) refreshHistory();
    if (el.profilesPanel?.open && !app.profileBusy && app.profilesRevision !== app.revision) refreshProfiles(false);
  }

  function normalize(value) {
    return String(value ?? '').normalize('NFKC').toLocaleLowerCase('ru').replace(/ё/g, 'е');
  }

  function renderTable() {
    const search = normalize(el.search.value).trim().split(/\s+/).filter(Boolean);
    const status = el.filter.value;
    const matches = app.items.filter(item => {
      if (Object.hasOwn(STATUS, status) && item.status !== status) return false;
      if (!search.length) return true;
      const haystack = app.searchIndex.get(item.id);
      return search.every(token => haystack.includes(token));
    });
    const pages = Math.ceil(matches.length / PAGE_SIZE);
    app.page = Math.min(app.page, Math.max(0, pages - 1));
    const offset = app.page * PAGE_SIZE;
    const rows = new DocumentFragment();
    const shown = matches.slice(offset, offset + PAGE_SIZE);
    app.visibleIds = shown.map(item => item.id);
    for (const item of shown) {
      const row = document.createElement('tr');
      row.dataset.selected = String(item.id === app.selected);
      const appendCell = (value, css = '') => {
        const cell = document.createElement('td');
        cell.className = css;
        if (typeof value === 'string') cell.textContent = value;
        else cell.append(value);
        row.append(cell);
      };
      const badge = document.createElement('span');
      badge.className = 'status-pill';
      badge.dataset.status = item.status;
      badge.textContent = STATUS[item.status] || 'Неизвестный статус';
      const open = document.createElement('button');
      open.type = 'button';
      open.className = 'row-open';
      open.dataset.itemId = item.id;
      open.textContent = app.drafts.has(item.id) ? 'Черновик' : 'Открыть';
      open.setAttribute('aria-label', `Открыть ${item.company}${app.drafts.has(item.id) ? ', есть черновик' : ''}`);
      open.setAttribute('aria-controls', 'current-editor');
      if (el.selectPage) {
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.className = 'row-select';
        checkbox.dataset.selectId = item.id;
        checkbox.setAttribute('aria-label', [`Выбрать ${item.company}`, item.city].filter(Boolean).join(', '));
        appendCell(checkbox, 'cell-select');
      }
      appendCell(item.company, 'cell-company');
      appendCell(item.city || '—', 'cell-muted cell-city');
      appendCell(item.website || '—', 'cell-muted cell-website');
      appendCell(badge, 'cell-status');
      appendCell(open, 'cell-action');
      rows.append(row);
    }
    el.body.replaceChildren(rows);
    const loaded = app.revision !== null;
    el.count.textContent = loaded ? `${matches.length} из ${app.items.length}` : '—';
    visible(el.empty, loaded && !matches.length);
    if (loaded && !matches.length && el.empty) {
      const title = el.empty.querySelector('[data-empty-title], p');
      const detail = el.empty.querySelector('[data-empty-detail], small');
      const withItems = app.items.length > 0;
      if (title) title.textContent = withItems ? 'Ничего не найдено' : 'Здесь ещё нет компаний';
      if (detail) detail.textContent = withItems ? 'Смените запрос или сбросьте фильтр.' : 'Импортируйте CSV или начните с примера.';
      if (!title && !detail) el.empty.textContent = withItems
        ? 'Ничего не найдено. Смените запрос или сбросьте фильтр.'
        : 'Здесь ещё нет компаний. Импортируйте CSV или начните с примера.';
    }
    visible(el.pager, pages > 1);
    disabled(el.prev, app.page === 0);
    disabled(el.next, app.page >= pages - 1);
    if (el.page) el.page.textContent = pages > 1
      ? `${offset + 1}–${Math.min(offset + PAGE_SIZE, matches.length)} из ${matches.length}` : '';
    disabled(el.clear, !el.search.value && !Object.hasOwn(STATUS, status));
    renderSelection();
  }

  function renderEditor() {
    const item = app.byId.get(app.selected);
    const draft = app.drafts.get(app.selected);
    const open = Boolean(item || draft);
    visible(el.form, open);
    visible(el.meta, open);
    visible(el.close, open);
    visible(el.identityOpen, Boolean(item));
    visible(el.placeholder, !open);
    if (el.selected) el.selected.textContent = open ? '1 открыта' : 'Не выбрано';
    if (!open) {
      if (el.title) el.title.textContent = 'Карточка лида';
      message(el.feedback, '');
      updateControls();
      return;
    }
    if (el.title) el.title.textContent = 'Карточка лида';
    if (el.company) el.company.textContent = item?.company || 'Компания больше недоступна';
    if (el.city) el.city.textContent = item?.city || '—';
    if (el.website) el.website.textContent = item?.website || '—';
    const currentDraft = draft || draftFor(item);
    if (el.itemStatus.value !== currentDraft.status) el.itemStatus.value = currentDraft.status;
    if (el.note.value !== currentDraft.note) el.note.value = currentDraft.note;
    renderDraftFeedback();
    updateControls();
  }

  function renderDraftFeedback() {
    const draft = app.drafts.get(app.selected);
    const conflict = draft?.conflict;
    visible(el.discard, Boolean(draft));
    visible(el.review, Boolean(conflict && !conflict.missing && !conflict.reviewed));
    if (el.save) el.save.textContent = conflict?.reviewed ? 'Сохранить мои изменения' : 'Сохранить';
    if (!draft) return message(el.feedback, '');
    if (noteLength() > NOTE_LIMIT) {
      return message(el.feedback, 'В заметке больше 1000 символов. Сократите её, чтобы сохранить.', 'error');
    }
    if (conflict?.missing) return message(el.feedback,
      'Этой компании больше нет в базе. Ваш черновик сохранён здесь до закрытия страницы. Скопируйте заметку, если она нужна.', 'error');
    if (conflict && !conflict.reviewed) {
      const note = conflict.current.note ? `«${conflict.current.note}»` : 'пустая';
      return message(el.feedback,
        `База обновилась. В базе: ${STATUS[conflict.current.status] || conflict.current.status}; заметка: ${note}. Ваш черновик остался в форме. Сверьте обе версии перед повторным сохранением.`, 'error');
    }
    if (conflict?.reviewed) return message(el.feedback,
      'Версии сверены. Неизменённые вами поля обновлены из базы; ваши правки остались в форме.', 'busy');
    message(el.feedback, 'Есть несохранённые изменения.', 'busy');
  }

  function noteLength() { return Array.from(el.note.value).length; }

  function updateControls() {
    const busy = Boolean(app.busy);
    const loaded = app.revision !== null;
    const draft = app.drafts.get(app.selected);
    const previewReady = app.preview && app.preview.revision === app.revision && app.preview.added > 0;
    disabled(el.previewButton, busy || !loaded || !el.csv.value.trim() || app.fileReading);
    disabled(el.importButton, busy || !previewReady || app.fileReading);
    disabled(el.reload, busy);
    disabled(el.file, app.busy === 'import');
    disabled(el.csv, app.busy === 'import');
    disabled(el.sample, app.busy === 'import');
    const noteChars = noteLength();
    if (el.noteCount) {
      el.noteCount.textContent = `${noteChars} / ${NOTE_LIMIT}`;
      el.noteCount.dataset.state = noteChars > NOTE_LIMIT ? 'error' : '';
    }
    el.note.setAttribute('aria-invalid', String(noteChars > NOTE_LIMIT));
    disabled(el.save, busy || !loaded || !draft || noteChars > NOTE_LIMIT || (!changed(draft) && !draft.conflict)
      || draft.conflict?.missing || (draft.conflict && !draft.conflict.reviewed));
    disabled(el.discard, busy);
    disabled(el.review, busy);
    disabled(el.close, app.busy === 'save');
    disabled(el.note, app.busy === 'save');
    disabled(el.itemStatus, app.busy === 'save');
    el.form.setAttribute('aria-busy', String(app.busy === 'save'));
    el.importForm.setAttribute('aria-busy', String(app.busy === 'preview' || app.busy === 'import'));
    renderSelection();
    updateScreenControls();
    updateBackupControls();
    updateProfilesControls();
    updateIdentityControls();
    if (el.export) {
      el.export.setAttribute('aria-disabled', String(!loaded || !app.items.length || app.exporting));
    }
  }

  function begin(action) { app.busy = action; updateControls(); }
  function end() { app.busy = ''; updateControls(); }

  async function loadState(notify = true) {
    const startEpoch = app.stateEpoch;
    const data = await request('/api/state');
    // A delayed read may contain an older revision than an operation that
    // completed while it was waiting. Only an unopposed explicit reload can
    // accept a rollback after the operator starts the server with a backup.
    applyState(data, notify && startEpoch === app.stateEpoch);
    if (notify) message(el.status, `Локальная база открыта. Компаний: ${app.items.length}.`, 'success');
  }

  async function reload() {
    if (app.busy) return;
    begin('load');
    message(el.status, 'Загружаем локальную базу…', 'busy');
    try { await loadState(); }
    catch (error) { message(el.status, errorText(error), 'error'); }
    finally { end(); }
  }

  function markCsvDirty() {
    clearPreview();
    message(el.importFeedback, '');
    updateControls();
  }

  function validateCSV() {
    const text = el.csv.value;
    if (!text.trim()) throw new Error('Вставьте CSV или выберите файл.');
    if (new TextEncoder().encode(text).length > MAX_CSV) {
      throw new Error('CSV больше 4 МиБ. Разделите его на несколько файлов.');
    }
    return text;
  }

  function showPreview(preview) {
    if (!el.preview) return;
    const header = document.createElement('p');
    header.className = 'preview-summary';
    header.textContent = `Строк: ${preview.total}. Будет добавлено: ${preview.added}. Дубликатов: ${preview.duplicates}.`;
    const list = document.createElement('ol');
    list.className = 'preview-list';
    for (const row of preview.rows) {
      const line = document.createElement('li');
      line.textContent = [row.company, row.city, row.website].filter(Boolean).join(' · ');
      list.append(line);
    }
    el.preview.replaceChildren(header);
    if (list.childElementCount) el.preview.append(list);
    if (preview.total > list.childElementCount) {
      const meta = document.createElement('p');
      meta.textContent = `Первые ${list.childElementCount} строк из ${preview.total}.`;
      el.preview.append(meta);
    }
    el.preview.dataset.state = 'success';
    visible(el.preview, true);
  }

  async function preview() {
    if (app.busy || app.revision === null || app.fileReading) return;
    let csv;
    try { csv = validateCSV(); }
    catch (error) { message(el.importFeedback, errorText(error), 'error'); return; }
    clearPreview();
    const epoch = app.previewEpoch;
    const revision = app.revision;
    begin('preview');
    message(el.importFeedback, 'Проверяем CSV. База пока не меняется…', 'busy');
    try {
      const data = await request('/api/preview', 'POST', { revision, csv });
      if (epoch !== app.previewEpoch || el.csv.value !== csv || data.revision !== app.revision) return;
      if (!data.preview || !Array.isArray(data.preview.rows)) throw new Error('Не удалось прочитать предпросмотр.');
      app.preview = { ...data.preview, revision: data.revision, csv };
      showPreview(app.preview);
      message(el.importFeedback, app.preview.added
        ? 'Проверка пройдена. Нажмите «Импортировать», чтобы применить.'
        : 'Новых компаний нет. База не изменилась.', 'success');
    } catch (error) {
      if (epoch !== app.previewEpoch) return;
      if (error.status === 409) {
        try {
          await loadState(false);
          message(el.importFeedback, 'База обновилась. Проверьте CSV ещё раз.', 'error');
        } catch (reloadError) {
          message(el.importFeedback, errorText(reloadError), 'error');
        }
      } else message(el.importFeedback, errorText(error), 'error');
    } finally { end(); }
  }

  async function importCSV(event) {
    event.preventDefault();
    const checked = app.preview;
    if (app.busy || app.fileReading || !checked || !checked.added
      || checked.revision !== app.revision || checked.csv !== el.csv.value) return;
    begin('import');
    message(el.importFeedback, 'Сохраняем импорт…', 'busy');
    try {
      const data = await request('/api/import', 'POST', { revision: checked.revision, csv: checked.csv });
      applyState(data);
      el.csv.value = '';
      if (el.file) el.file.value = '';
      clearPreview();
      const report = data.report;
      message(el.importFeedback,
        `Добавлено: ${report.added}. Дубликатов пропущено: ${report.duplicates}.`, 'success');
      message(el.status, `Импорт завершён. Компаний в базе: ${app.items.length}.`, 'success');
    } catch (error) {
      clearPreview();
      if (error.status === 409) {
        try {
          await loadState(false);
          message(el.importFeedback, 'Пока CSV был открыт, база обновилась. Текст сохранён. Проверьте его ещё раз.', 'error');
        } catch (reloadError) {
          message(el.importFeedback, errorText(reloadError), 'error');
        }
      } else message(el.importFeedback, errorText(error), 'error');
    } finally { end(); }
  }

  function draftInput() {
    const item = app.byId.get(app.selected);
    if (!item && !app.drafts.has(app.selected)) return;
    const draft = app.drafts.get(app.selected) || draftFor(item);
    const hadDraft = app.drafts.has(app.selected);
    draft.status = el.itemStatus.value;
    draft.note = el.note.value;
    if (changed(draft) || draft.conflict) app.drafts.set(app.selected, draft);
    else app.drafts.delete(app.selected);
    if (hadDraft !== app.drafts.has(app.selected)) renderTable();
    renderDraftFeedback();
    updateControls();
  }

  function rowButton(id) {
    return Array.from(el.body.querySelectorAll('button[data-item-id]'))
      .find(button => button.dataset.itemId === id);
  }

  function openEditor(id) {
    if (app.busy === 'save' || !app.byId.has(id)) return;
    app.selected = id;
    renderTable();
    renderEditor();
    if (el.title) {
      el.title.tabIndex = -1;
      el.title.focus();
    } else el.itemStatus.focus();
  }

  function closeEditor() {
    if (app.selected === null || app.busy === 'save') return;
    const previous = app.selected;
    app.selected = null;
    renderTable();
    renderEditor();
    (rowButton(previous) || el.search).focus();
    if (app.drafts.has(previous)) message(el.status, 'Черновик сохранён до закрытия страницы. Откройте карточку, чтобы продолжить.', 'busy');
  }

  async function saveDraft(event) {
    event.preventDefault();
    draftInput();
    const id = app.selected;
    const draft = app.drafts.get(id);
    if (app.busy || !draft || noteLength() > NOTE_LIMIT || (draft.conflict && !draft.conflict.reviewed)) return;
    begin('save');
    message(el.feedback, 'Сохраняем карточку…', 'busy');
    try {
      const state = await request('/api/item', 'PATCH', {
        revision: app.revision, id, status: draft.status, note: draft.note
      });
      app.drafts.delete(id);
      try { applyState(state); }
      catch (error) { app.drafts.set(id, draft); throw error; }
      message(el.feedback, 'Карточка сохранена.', 'success');
      message(el.status, 'Изменения сохранены в локальной базе.', 'success');
    } catch (error) {
      if (error.status === 409) {
        try {
          await loadState(false);
          const current = app.byId.get(id);
          draft.conflict = current
            ? { current: values(current), reviewed: false }
            : { missing: true, reviewed: false };
          renderEditor();
          if (!draft.conflict.missing && el.review) {
            // Focus the review action once saving has released its busy state.
            requestAnimationFrame(() => { if (!el.review.hidden) el.review.focus(); });
          }
        } catch (reloadError) {
          message(el.feedback, `Черновик не потерян. ${errorText(reloadError)}`, 'error');
        }
      } else message(el.feedback, errorText(error), 'error');
    } finally { end(); }
  }

  function cancelSelectedExport() {
    if (!app.selectedExport) return;
    app.selectedExport.abort();
    app.selectedExport = null;
    message(el.selectedExportFeedback, 'Выбор изменился. Выгрузку нужно запустить снова.', 'busy');
  }

  function clearSelection() {
    cancelSelectedExport();
    app.selection.clear();
    app.selectionEpoch++;
    app.batch = null;
  }

  function renderSelection() {
    if (!el.selectPage) return;
    const count = app.selection.size;
    const busy = Boolean(app.busy);
    el.selectPage.checked = count > 0 && count === app.visibleIds.length;
    el.selectPage.indeterminate = count > 0 && count < app.visibleIds.length;
    disabled(el.selectPage, busy || !app.visibleIds.length);
    for (const checkbox of el.body.querySelectorAll('.row-select')) {
      checkbox.checked = app.selection.has(checkbox.dataset.selectId);
      checkbox.disabled = busy;
    }
    visible(el.batchTools, count > 0);
    if (el.batchCount) message(el.batchCount, `Выбрано на странице: ${count}`);
    disabled(el.selectedExport, busy || !count || Boolean(app.selectedExport));
    disabled(el.batchStatus, busy);
    disabled(el.batchClear, busy);
    disabled(el.batchPreview, busy || !count || !Object.hasOwn(STATUS, el.batchStatus?.value));
    disabled(el.batchApply, busy || !app.batch?.changed);
    disabled(el.batchCancel, app.busy === 'batch-save');
    el.batchForm?.setAttribute('aria-busy', String(app.busy === 'batch-save'));
  }

  function updateSelection() {
    const wasExporting = Boolean(app.selectedExport);
    cancelSelectedExport();
    if (!wasExporting) message(el.selectedExportFeedback, '');
    app.selectionEpoch++;
    app.batch = null;
    if (!wasExporting || el.batchFeedback !== el.selectedExportFeedback) message(el.batchFeedback, '');
    renderSelection();
  }

  function queueHeading() {
    const heading = get('list-title');
    if (!heading) return el.search;
    heading.tabIndex = -1;
    return heading;
  }

  async function prepareBatch() {
    const status = el.batchStatus?.value;
    if (app.busy || !app.selection.size || !Object.hasOwn(STATUS, status) || !el.batchDialog) return;
    if (typeof el.batchDialog.showModal !== 'function') {
      message(el.batchFeedback, 'Для группового изменения нужен современный браузер.', 'error');
      return;
    }
    const ids = [...app.selection];
    const epoch = app.selectionEpoch;
    const revision = app.revision;
    begin('batch-preview');
    message(el.batchFeedback, 'Готовим предварительный расчёт. База пока не меняется…', 'busy');
    try {
      const data = await request('/api/batch/preview', 'POST', { revision, ids, status });
      if (epoch !== app.selectionEpoch || data.revision !== app.revision || status !== el.batchStatus.value) return;
      if (!data.preview || typeof data.confirmation !== 'string') {
        throw new Error('Сервер не подтвердил предпросмотр группы.');
      }
      app.batch = { ...data.preview, revision, ids, status, confirmation: data.confirmation };
      message(el.batchSummary,
        `Выбрано: ${app.batch.selected}. Изменится: ${app.batch.changed}. Без изменений: ${app.batch.unchanged}. Новый статус: «${STATUS[status]}».`);
      message(el.batchDialogFeedback, app.batch.changed
        ? 'Изменятся только выбранные статусы. Заметки останутся без изменений.'
        : 'У всех выбранных карточек уже такой статус. Изменять ничего не нужно.', 'success');
      message(el.batchFeedback, '');
      // Cancel, not the destructive action, is the dialog's initial keyboard target.
      el.batchDialog.showModal();
      el.batchCancel?.focus();
    } catch (error) {
      if (epoch !== app.selectionEpoch) return;
      if (error.status === 409) {
        try {
          await loadState(false);
          message(el.batchFeedback, 'База обновилась. Снова выберите карточки, которые нужно изменить.', 'error');
        } catch (reloadError) {
          message(el.batchFeedback, errorText(reloadError), 'error');
        }
      } else message(el.batchFeedback, errorText(error), 'error');
    } finally { end(); }
  }

  async function applyBatch(event) {
    event.preventDefault();
    const planned = app.batch;
    if (app.busy || !planned?.changed || planned.revision !== app.revision) return;
    const { revision, ids, status, confirmation } = planned;
    begin('batch-save');
    message(el.batchDialogFeedback, 'Сохраняем статусы…', 'busy');
    try {
      const data = await request('/api/batch', 'PATCH', { revision, ids, status, confirmation });
      const result = data.batch;
      if (!result) throw new Error('Сервер не вернул результат изменения статусов.');
      clearSelection();
      applyState(data);
      el.batchDialog.close();
      message(el.batchFeedback, `Изменено: ${result.changed}. Без изменений: ${result.unchanged}.`, 'success');
      message(el.status, `Групповое изменение завершено. Обновлено карточек: ${result.changed}.`, 'success');
    } catch (error) {
      app.batch = null;
      if (error.status === 409) {
        try {
          await loadState(false);
          message(el.batchDialogFeedback,
            'База успела обновиться. Группа не изменена. Закройте окно и выберите нужные карточки заново.', 'error');
        } catch (reloadError) {
          message(el.batchDialogFeedback, `Группа не изменена. ${errorText(reloadError)}`, 'error');
        }
      } else message(el.batchDialogFeedback, `${errorText(error)} Закройте окно и проверьте состояние списка.`, 'error');
    } finally { end(); }
  }

  const HISTORY_CLOCK = new Intl.DateTimeFormat('ru', { dateStyle: 'medium', timeStyle: 'short' });
  function formatTime(value) {
    const date = new Date(value);
    if (!Number.isFinite(date.getTime())) return 'Время неизвестно';
    return HISTORY_CLOCK.format(date);
  }

  function renderHistory() {
    if (!app.history) return;
    const action = el.historyFilter?.value;
    const entries = action ? app.history.filter(entry => entry.action === action) : app.history;
    const list = new DocumentFragment();
    for (const entry of entries) {
      const item = document.createElement('li');
      item.className = 'history-entry';
      const title = document.createElement('strong');
      title.textContent = entry.action === 'batch_status'
        ? `Группа · карточек: ${entry.count}`
        : (entry.action === 'correction' ? 'Исправление сведений о компании' : 'Правка карточки');
      const timestamp = document.createElement('time');
      timestamp.dateTime = entry.at;
      timestamp.className = 'history-meta';
      timestamp.textContent = formatTime(entry.at);
      const revision = document.createElement('span');
      revision.className = 'history-meta';
      revision.textContent = `Ревизия ${entry.revision}`;
      const status = document.createElement('span');
      status.className = 'history-status';
      status.textContent = STATUS[entry.status] || 'Статус не указан';
      item.append(title, timestamp, status, revision);
      list.append(item);
    }
    el.historyList?.replaceChildren(list);
    if (el.historyEmpty) el.historyEmpty.textContent = action
      ? 'Среди последних 50 событий нет записей этого типа.'
      : 'Здесь появятся сохранённые правки и групповые изменения.';
    visible(el.historyEmpty, entries.length === 0);
    visible(el.historyList, entries.length > 0);
    message(el.historyFeedback, entries.length
      ? `Показано записей: ${entries.length} из ${app.history.length}.` : '', 'success');
  }

  async function refreshHistory() {
    if (!el.historyList) return;
    if (app.historyLoading) {
      app.historyAgain = true;
      return;
    }
    app.historyLoading = true;
    disabled(el.historyRefresh, true);
    el.historyPanel?.setAttribute('aria-busy', 'true');
    message(el.historyFeedback, 'Загружаем историю…', 'busy');
    const startEpoch = app.stateEpoch;
    try {
      const data = await request('/api/history?limit=50&offset=0');
      if (startEpoch !== app.stateEpoch && data.revision < app.revision) return;
      if (!Array.isArray(data.entries)) throw new Error('Сервер не вернул историю изменений.');
      app.history = data.entries;
      renderHistory();
    }
    catch (error) { message(el.historyFeedback, errorText(error), 'error'); }
    finally {
      app.historyLoading = false;
      disabled(el.historyRefresh, false);
      el.historyPanel?.setAttribute('aria-busy', 'false');
      if (app.historyAgain) {
        app.historyAgain = false;
        if (el.historyPanel?.open) refreshHistory();
    if (el.profilesPanel?.open && !app.profileBusy && app.profilesRevision !== app.revision) refreshProfiles(false);
      }
    }
  }

  function getScreenRules() {
    const city = el.screenCity.value.trim();
    const status = el.screenStatus.value;
    const website = el.screenWebsite.value;
    const query = el.screenSearch.value.trim();
    return {
      ...(city && { city }),
      ...(Object.hasOwn(STATUS, status) && { status }),
      ...(['present', 'absent'].includes(website) && { website }),
      ...(query && { query })
    };
  }

  function updateScreenControls() {
    if (!el.screenForm) return;
    const loading = app.screenController !== null;
    disabled(el.screenSubmit, loading || app.revision === null);
    visible(el.screenCancel, loading);
    el.screenForm.setAttribute('aria-busy', String(loading));
  }

  function invalidateScreen(reason = '') {
    const hadResult = app.screenHasResult || app.screenController !== null;
    app.screenEpoch++;
    app.screenController?.abort();
    app.screenController = null;
    app.screenHasResult = false;
    visible(el.screenResult, false);
    el.screenList?.replaceChildren();
    el.screenReasons?.replaceChildren();
    if (reason && hadResult) message(el.screenFeedback, reason, 'busy');
    else message(el.screenFeedback, '');
    updateScreenControls();
  }

  function describeScreenRules(rules) {
    return [
      rules.city && `Город: ${rules.city}`,
      rules.status && `Статус: ${STATUS[rules.status]}`,
      rules.website && (rules.website === 'present' ? 'Поле сайта заполнено' : 'Поле сайта пустое'),
      rules.query && `Поиск: «${rules.query}»`
    ].filter(Boolean);
  }

  function renderScreen(preview, rules) {
    if (!Number.isInteger(preview?.total) || !Array.isArray(preview.rows)) {
      throw new Error('Сервер не вернул результат проверки критериев.');
    }
    const rows = new DocumentFragment();
    for (const row of preview.rows) {
      const item = document.createElement('li');
      item.className = 'screen-entry';
      const title = document.createElement('strong');
      title.textContent = row.company;
      const meta = document.createElement('p');
      meta.className = 'screen-entry-meta';
      meta.textContent = [row.city, row.website, STATUS[row.status]].filter(Boolean).join(' · ');
      const reasons = document.createElement('p');
      reasons.className = 'screen-entry-reasons';
      reasons.textContent = row.reasons?.length
        ? row.reasons.join('; ')
        : 'Совпадение: условия не заданы.';
      item.append(title, meta, reasons);
      rows.append(item);
    }
    el.screenList?.replaceChildren(rows);
    if (el.screenCount) el.screenCount.textContent = `Совпадений: ${preview.total}`;
    const conditions = describeScreenRules(rules);
    if (el.screenQuery) el.screenQuery.textContent = preview.total > preview.rows.length
      ? `Первые ${preview.rows.length} карточек из ${preview.total}. Уточните критерии, чтобы сузить список.`
      : 'Проверены сохранённые карточки. База не изменена.';
    if (el.screenReasons) {
      const labels = new DocumentFragment();
      for (const text of conditions.length ? conditions : ['Все сохранённые карточки, условия не заданы']) {
        const label = document.createElement('li');
        label.textContent = text;
        labels.append(label);
      }
      el.screenReasons.replaceChildren(labels);
    }
    visible(el.screenEmpty, preview.total === 0);
    visible(el.screenList, preview.rows.length > 0);
    app.screenHasResult = true;
    visible(el.screenResult, true);
    message(el.screenFeedback, '');
  }

  async function screenPreview(event) {
    event.preventDefault();
    if (app.revision === null || app.screenController !== null) return;
    const rules = getScreenRules();
    if (Array.from(rules.city || '').length > 160 || Array.from(rules.query || '').length > 120) {
      message(el.screenFeedback, 'Город: до 160 символов. Поиск: до 120 символов.', 'error');
      return;
    }
    const hadFocus = el.screenForm.contains(document.activeElement);
    invalidateScreen();
    const epoch = app.screenEpoch;
    const revision = app.revision;
    const controller = new AbortController();
    app.screenController = controller;
    updateScreenControls();
    message(el.screenFeedback, 'Проверяем критерии. Карточки не меняются…', 'busy');
    try {
      const data = await request('/api/screening/preview', 'POST', { revision, rules, limit: 20 }, controller.signal);
      if (epoch !== app.screenEpoch || data.revision !== app.revision) return;
      renderScreen(data.preview, rules);
      const focus = document.activeElement;
      if (hadFocus && el.screenCount && (focus === document.body || focus === el.screenSubmit)) {
        el.screenCount.tabIndex = -1;
        el.screenCount.focus();
      }
    } catch (error) {
      if (epoch !== app.screenEpoch) return;
      if (error.status === 409) {
        try {
          await loadState(false);
          if (epoch === app.screenEpoch) message(el.screenFeedback, 'База обновилась. Запустите проверку снова.', 'error');
        } catch (reloadError) {
          if (epoch === app.screenEpoch) message(el.screenFeedback, errorText(reloadError), 'error');
        }
      } else message(el.screenFeedback, errorText(error), 'error');
    } finally {
      if (epoch === app.screenEpoch) {
        app.screenController = null;
        updateScreenControls();
      }
    }
  }

  function identityFields(item) {
    return { company: item.company, city: item.city, website: item.website };
  }

  function identityInputs() {
    return { company: el.identityCompany, city: el.identityCity, website: el.identityWebsite };
  }

  function identityValues() {
    return Object.fromEntries(Object.entries(identityInputs()).map(([key, input]) => [
      key, input.value.normalize('NFC').trim()
    ]));
  }

  function updateIdentityControls() {
    if (!el.identityForm) return;
    const editing = app.identity;
    const pending = app.busy === 'identity';
    disabled(el.identityOpen, Boolean(app.busy) || !app.byId.has(app.selected));
    disabled(el.identityCancel, pending);
    disabled(el.identityReview, pending);
    for (const input of Object.values(identityInputs())) disabled(input, pending);
    let valid = false;
    if (editing) {
      const current = identityValues();
      valid = Boolean(current.company && current.city)
        && Object.entries(current).every(([key, value]) => Array.from(value).length <= IDENTITY_LIMITS[key])
        && Object.keys(current).some(key => current[key] !== editing.base[key]);
    }
    disabled(el.identitySave, !valid || Boolean(app.busy) || editing?.missing || editing?.remote);
    visible(el.identityReview, Boolean(editing?.remote));
    visible(el.identityConflict, Boolean(editing?.remote));
    el.identityForm.setAttribute('aria-busy', String(pending));
  }

  function openIdentity() {
    const item = app.byId.get(app.selected);
    if (!item || app.busy || !el.identityDialog) return;
    if (typeof el.identityDialog.showModal !== 'function') {
      message(el.identityOutcome || el.feedback, 'Для исправления сведений нужен современный браузер.', 'error');
      return;
    }
    const base = identityFields(item);
    app.identity = { id: item.id, revision: app.revision, base, remote: null, missing: false };
    for (const [key, input] of Object.entries(identityInputs())) input.value = base[key];
    el.identityConflict?.replaceChildren();
    message(el.identityFeedback, '');
    message(el.identityOutcome, '');
    updateIdentityControls();
    el.identityDialog.showModal();
    el.identityCompany.focus();
  }

  function showIdentityConflict(item) {
    const operation = app.identity;
    if (!operation) return;
    if (!item) {
      operation.missing = true;
      message(el.identityFeedback, 'Эта карточка больше недоступна. Ваши поля остались в форме, но записать их нельзя.', 'error');
    } else {
      operation.remote = identityFields(item);
      if (el.identityConflict) {
        const list = document.createElement('dl');
        for (const [key, value] of Object.entries(operation.remote)) {
          const label = document.createElement('dt');
          label.textContent = IDENTITY_LABELS[key];
          const text = document.createElement('dd');
          text.textContent = value || '—';
          list.append(label, text);
        }
        const heading = document.createElement('p');
        heading.textContent = 'В базе сейчас';
        el.identityConflict.replaceChildren(heading, list);
      }
      message(el.identityFeedback,
        'База обновилась. В форме остались ваши правки. Сверьте их с текущими сведениями и подтвердите ещё раз.', 'error');
    }
    updateIdentityControls();
  }

  function reviewIdentityConflict() {
    const operation = app.identity;
    if (!operation?.remote || app.busy) return;
    const entered = identityValues();
    for (const [key, input] of Object.entries(identityInputs())) {
      if (entered[key] === operation.base[key]) input.value = operation.remote[key];
    }
    operation.base = operation.remote;
    operation.remote = null;
    operation.revision = app.revision;
    message(el.identityFeedback, 'Поля, которых вы не меняли, обновлены из базы. Ваши правки остались.', 'busy');
    updateIdentityControls();
    (el.identitySave.disabled ? el.identityCompany : el.identitySave).focus();
  }

  async function saveIdentity(event) {
    event.preventDefault();
    const operation = app.identity;
    if (!operation || app.busy || el.identitySave.disabled) return;
    const values = identityValues();
    begin('identity');
    message(el.identityFeedback, 'Сохраняем сведения…', 'busy');
    try {
      const state = await request('/api/item/identity', 'PATCH', {
        revision: operation.revision, id: operation.id, ...values
      });
      applyState(state);
      el.identityDialog.close();
      message(el.identityOutcome || el.feedback, 'Сведения сохранены. Статус и заметка не изменены.', 'success');
      message(el.status, 'Сведения о компании сохранены в локальной базе.', 'success');
    } catch (error) {
      if (error.status === 409) {
        try {
          await loadState(false);
          showIdentityConflict(app.byId.get(operation.id));
          requestAnimationFrame(() => { if (!el.identityReview?.hidden) el.identityReview?.focus(); });
        } catch (reloadError) {
          message(el.identityFeedback, `Ваши поля не потеряны. ${errorText(reloadError)}`, 'error');
        }
      } else message(el.identityFeedback, errorText(error), 'error');
    } finally { end(); }
  }

  function profileName(input) {
    return (input?.value || '').normalize('NFC').trim().replace(/\s+/gu, ' ');
  }

  function validProfileName(name) {
    const length = Array.from(name).length;
    return length > 0 && length <= PROFILE_NAME_LIMIT;
  }

  function chosenProfile() {
    return app.profiles.find(profile => profile.id === el.profilesSelect?.value);
  }

  function updateProfilesControls() {
    if (!el.profilesSelect) return;
    const busy = Boolean(app.profileBusy);
    const fresh = app.profilesRevision !== null && app.profilesRevision === app.revision;
    const chosen = chosenProfile();
    const named = validProfileName(profileName(el.profilesName));
    disabled(el.profilesRefresh, busy);
    disabled(el.profilesSelect, busy || !app.profiles.length);
    disabled(el.profilesLoad, busy || !fresh || !chosen);
    disabled(el.profilesCreate, busy || !fresh || !named || app.profiles.length >= PROFILE_LIMIT);
    disabled(el.profilesRename, busy || !fresh || !chosen || (!el.profilesDialogName && !named));
    disabled(el.profilesDelete, busy || !fresh || !chosen);
    disabled(el.profilesCancel, app.profileBusy === 'mutation');
    const operation = app.profileOperation;
    disabled(el.profilesConfirm, busy || !operation || operation.missing
      || (operation.action === 'rename' && !validProfileName(profileName(el.profilesDialogName))));
    el.profilesForm?.setAttribute('aria-busy', String(busy));
  }

  async function installProfiles(data, selectedId = el.profilesSelect?.value) {
    if (!Array.isArray(data.profiles) || !Number.isInteger(data.revision)) {
      throw new Error('Сервер не вернул сохранённые наборы.');
    }
    app.profiles = data.profiles;
    app.profilesRevision = data.revision;
    if (data.revision !== app.revision) await loadState(false);
    const options = new DocumentFragment();
    const empty = document.createElement('option');
    empty.value = '';
    empty.textContent = 'Выберите набор';
    options.append(empty);
    for (const profile of data.profiles) {
      const row = document.createElement('option');
      row.value = profile.id;
      row.textContent = profile.name;
      options.append(row);
    }
    el.profilesSelect.replaceChildren(options);
    if (data.profiles.some(profile => profile.id === selectedId)) el.profilesSelect.value = selectedId;
    visible(el.profilesEmpty, !data.profiles.length);
    updateProfilesControls();
  }

  async function refreshProfiles(notify = true) {
    if (!el.profilesSelect || app.profileBusy) return;
    app.profileBusy = 'load';
    updateProfilesControls();
    if (notify) message(el.profilesFeedback, 'Загружаем наборы…', 'busy');
    try {
      await installProfiles(await request(PROFILE_URL));
      if (app.profilesRevision !== app.revision) {
        message(el.profilesFeedback, 'База изменилась во время загрузки. Обновите наборы снова.', 'busy');
      } else if (notify) message(el.profilesFeedback, `Сохранено наборов: ${app.profiles.length} из ${PROFILE_LIMIT}.`, 'success');
    } catch (error) { message(el.profilesFeedback, errorText(error), 'error'); }
    finally { app.profileBusy = ''; updateProfilesControls(); }
  }

  function applyProfile() {
    const profile = chosenProfile();
    if (!profile || app.profileBusy || app.profilesRevision !== app.revision) return;
    const rules = profile.rules;
    el.screenCity.value = rules.city || '';
    el.screenStatus.value = rules.status || '';
    el.screenWebsite.value = rules.website || 'any';
    el.screenSearch.value = rules.query || '';
    invalidateScreen();
    message(el.profilesFeedback, `Набор «${profile.name}» открыт. Проверьте критерии вручную; поиск не запускался.`, 'success');
    el.screenCity.focus();
  }

  function populateProfileDialog(profile, action) {
    if (el.profilesDialogTitle) el.profilesDialogTitle.textContent = action === 'rename' ? 'Переименовать набор' : 'Удалить набор?';
    if (el.profilesDialogSummary) {
      el.profilesDialogSummary.textContent =
        action === 'rename' ? `Текущее название: «${profile.name}».` : `«${profile.name}»`;
    }
    if (el.profilesConfirm) el.profilesConfirm.textContent = action === 'rename' ? 'Сохранить название' : 'Удалить набор';
    visible(el.profilesDialogNameField, action === 'rename');
  }

  function openProfileDialog(action) {
    const profile = chosenProfile();
    if (!profile || app.profileBusy || app.profilesRevision !== app.revision) return;
    if (action === 'rename' && !el.profilesDialogName) {
      const name = profileName(el.profilesName);
      if (validProfileName(name)) {
        mutateProfile('PATCH', { id: profile.id, name }, app.profilesRevision);
      }
      return;
    }
    if (typeof el.profilesDialog?.showModal !== 'function') {
      message(el.profilesFeedback, 'Для подтверждения нужен современный браузер.', 'error');
      return;
    }
    app.profileOperation = { action, id: profile.id, revision: app.profilesRevision };
    if (el.profilesDialogName) el.profilesDialogName.value = profile.name;
    populateProfileDialog(profile, action);
    message(el.profilesDialogFeedback, '');
    updateProfilesControls();
    el.profilesDialog.showModal();
    if (action === 'rename') {
      el.profilesDialogName.focus();
      el.profilesDialogName.select();
    } else el.profilesCancel.focus();
  }

  async function mutateProfile(method, payload, revision, inDialog = false) {
    if (app.profileBusy || revision === null) return;
    const feedback = inDialog ? el.profilesDialogFeedback : el.profilesFeedback;
    app.profileBusy = 'mutation';
    updateProfilesControls();
    message(feedback, 'Сохраняем изменения набора…', 'busy');
    try {
      const data = await request(PROFILE_URL, method, { revision, ...payload });
      if (Array.isArray(data.profiles) && app.revision === revision && data.revision === revision + 1) {
        // This accepted, guarded mutation changed only presets. A read of
        // another client's revision must instead fetch the full lead state.
        applyState({ revision: data.revision, items: app.items });
      }
      await installProfiles(data, data.profile?.id);
      if (method === 'POST' && el.profilesName) el.profilesName.value = '';
      if (inDialog) el.profilesDialog.close();
      message(el.profilesFeedback, method === 'POST'
        ? 'Новый набор сохранён. Поиск не запускался.'
        : (method === 'PATCH' ? 'Название сохранено.' : 'Набор удалён. Карточки не изменены.'), 'success');
    } catch (error) {
      if (error.status === 409) {
        try {
          await installProfiles(await request(PROFILE_URL));
          const operation = app.profileOperation;
          if (inDialog && operation) {
            const profile = app.profiles.find(item => item.id === operation.id);
            if (profile) {
              operation.revision = app.profilesRevision;
              populateProfileDialog(profile, operation.action);
            } else operation.missing = true;
            message(feedback, profile
              ? 'База обновилась. Сверьте название и подтвердите ещё раз.'
              : 'Этот набор уже удалён. Закройте окно.', 'error');
          } else message(feedback, 'База обновилась. Ваши поля и критерии сохранены. Повторите действие.', 'error');
        } catch (reloadError) { message(feedback, errorText(reloadError), 'error'); }
      } else message(feedback, errorText(error), 'error');
    } finally { app.profileBusy = ''; updateProfilesControls(); }
  }

  function saveProfile(event) {
    event.preventDefault();
    const name = profileName(el.profilesName);
    if (app.profileBusy || app.profilesRevision !== app.revision || !validProfileName(name)
      || app.profiles.length >= PROFILE_LIMIT) return;
    mutateProfile('POST', { name, rules: getScreenRules() }, app.profilesRevision);
  }

  function confirmProfile(event) {
    event.preventDefault();
    const operation = app.profileOperation;
    if (!operation || operation.missing || app.profileBusy) return;
    if (operation.action === 'delete') mutateProfile('DELETE', { id: operation.id }, operation.revision, true);
    else {
      const name = profileName(el.profilesDialogName);
      if (validProfileName(name)) mutateProfile('PATCH', { id: operation.id, name }, operation.revision, true);
    }
  }

  function updateBackupControls() {
    if (!el.backupForm) return;
    const loading = app.backupController !== null;
    disabled(el.backupInspect, loading || !app.backupFile || app.revision === null);
    disabled(el.backupClear, !app.backupFile && !app.backupInput?.value);
    visible(el.backupCancel, loading);
    el.backupForm.setAttribute('aria-busy', String(loading));
    el.backupDownload?.setAttribute('aria-disabled', String(app.backupDownloading || app.revision === null));
  }

  function invalidateBackup(reason = '') {
    const hadResult = app.backupHasResult || app.backupController !== null;
    app.backupEpoch++;
    app.backupController?.abort();
    app.backupController = null;
    app.backupHasResult = false;
    visible(el.backupResult, false);
    message(el.backupFeedback, reason && hadResult ? reason : '', reason && hadResult ? 'busy' : '');
    updateBackupControls();
  }

  function selectBackup() {
    app.backupFile = el.backupInput.files?.[0] || null;
    invalidateBackup();
    if (app.backupFile && (!app.backupFile.size || app.backupFile.size > MAX_BACKUP)) {
      message(el.backupFeedback, app.backupFile.size
        ? 'JSON больше 32 МиБ. Проверьте, что выбрана локальная копия этой базы.'
        : 'Файл пуст. Выберите JSON-копию рабочей базы.', 'error');
      app.backupFile = null;
      el.backupInput.value = '';
    }
    if (el.backupFilename) el.backupFilename.textContent = app.backupFile?.name || 'Файл не выбран';
    updateBackupControls();
  }

  function renderBackup(backup) {
    if (![backup?.version, backup?.revision, backup?.total, backup?.historyCount].every(Number.isInteger)) {
      throw new Error('Сервер не вернул сведения о резервной копии.');
    }
    if (el.backupVersion) el.backupVersion.textContent = String(backup.version);
    if (el.backupRevision) el.backupRevision.textContent = String(backup.revision);
    if (el.backupCount) el.backupCount.textContent = String(backup.total);
    if (el.backupHistory) el.backupHistory.textContent = String(backup.historyCount);
    if (el.backupProfiles) el.backupProfiles.textContent = String(backup.profileCount ?? 0);
    if (el.backupStatusCounts) {
      const counts = new DocumentFragment();
      for (const [status, caption] of Object.entries(STATUS)) {
        const count = document.createElement('li');
        count.textContent = `${caption}: ${backup.statusCounts?.[status] ?? 0}`;
        counts.append(count);
      }
      el.backupStatusCounts.replaceChildren(counts);
    }
    const identity = backup.sameWorkspace === true
      ? 'Эта копия относится к текущей рабочей базе.'
      : (backup.sameWorkspace === false
        ? 'Копия относится к другой рабочей базе.'
        : 'По этому формату нельзя определить, относится ли файл к текущей базе.');
    const snapshot = backup.sameSnapshot
      ? 'Копия совпадает с текущей сохранённой базой.'
      : 'Содержимое отличается от текущей сохранённой базы.';
    if (el.backupIdentity) el.backupIdentity.textContent = identity;
    if (el.backupSnapshot) el.backupSnapshot.textContent = snapshot;
    if (el.backupComparison && !el.backupIdentity && !el.backupSnapshot) {
      el.backupComparison.textContent = `${identity} ${snapshot}`;
    }
    app.backupHasResult = true;
    visible(el.backupResult, true);
    message(el.backupFeedback, 'Проверка завершена. Рабочая база не изменена.', 'success');
  }

  async function inspectBackup(event) {
    event.preventDefault();
    if (app.revision === null || !app.backupFile || app.backupController) return;
    const hadFocus = el.backupForm.contains(document.activeElement);
    const file = app.backupFile;
    invalidateBackup();
    const epoch = app.backupEpoch;
    const revision = app.revision;
    const controller = new AbortController();
    app.backupController = controller;
    updateBackupControls();
    message(el.backupFeedback, 'Проверяем JSON. База не меняется…', 'busy');
    try {
      const response = await fetch(`/api/backup/inspect?revision=${revision}`, {
        method: 'POST', body: file, signal: controller.signal, credentials: 'same-origin',
        cache: 'no-store', redirect: 'error', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }
      });
      const data = await response.json().catch(() => null);
      if (epoch !== app.backupEpoch) return;
      if (!response.ok) throw new APIError(response.status, data?.error || `Не удалось проверить файл (${response.status}).`);
      if (data?.revision !== app.revision) throw new Error('Не удалось сверить текущую ревизию базы.');
      renderBackup(data.backup);
      const focus = document.activeElement;
      if (hadFocus && (focus === document.body || focus === el.backupInspect)) el.backupTitle?.focus();
    } catch (error) {
      if (epoch !== app.backupEpoch) return;
      if (error.status === 409) {
        try {
          await loadState(false);
          if (epoch === app.backupEpoch) message(el.backupFeedback, 'База обновилась. Проверьте копию снова.', 'error');
        } catch (reloadError) {
          if (epoch === app.backupEpoch) message(el.backupFeedback, errorText(reloadError), 'error');
        }
      } else message(el.backupFeedback, errorText(error), 'error');
    } finally {
      if (epoch === app.backupEpoch) {
        app.backupController = null;
        updateBackupControls();
      }
    }
  }

  async function downloadBackup(event) {
    event.preventDefault();
    if (app.backupDownloading || app.revision === null) return;
    app.backupDownloading = true;
    updateBackupControls();
    const notice = el.backupDownloadFeedback || el.backupFeedback;
    try {
      const response = await fetch('/api/backup', {
        headers: { Accept: 'application/json' }, credentials: 'same-origin', cache: 'no-store', redirect: 'error'
      });
      if (!response.ok || !response.headers.get('Content-Type')?.toLowerCase().startsWith('application/json')) {
        const data = await response.json().catch(() => null);
        throw new APIError(response.status, data?.error || 'Сервер не вернул резервную копию JSON.');
      }
      saveLocalCopy(await response.blob(), 'lead-review-workspace.json');
      message(notice, 'Копия JSON передана браузеру для скачивания.', 'success');
    } catch (error) { message(notice, errorText(error), 'error'); }
    finally { app.backupDownloading = false; updateBackupControls(); }
  }

  function saveLocalCopy(blob, filename) {
    const url = URL.createObjectURL(blob);
    const download = document.createElement('a');
    download.href = url;
    download.download = filename;
    try {
      document.body.append(download);
      download.click();
    } finally {
      download.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
    }
  }

  async function exportSelected() {
    if (app.busy || app.selectedExport || !app.selection.size || app.revision === null) return;
    const ids = [...app.selection];
    const revision = app.revision;
    const epoch = app.selectionEpoch;
    const controller = new AbortController();
    const notice = el.selectedExportFeedback;
    app.selectedExport = controller;
    renderSelection();
    message(notice, 'Готовим CSV выбранных карточек…', 'busy');
    try {
      const response = await fetch('/api/export/selected', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
        signal: controller.signal, body: JSON.stringify({ revision, ids }),
        headers: { Accept: 'text/csv', 'Content-Type': 'application/json' }
      });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new APIError(response.status, data?.error || `Не удалось выгрузить выбор (${response.status}).`);
      }
      if (!response.headers.get('Content-Type')?.toLowerCase().startsWith('text/csv')) {
        throw new Error('Вместо CSV сервер вернул неожиданный ответ.');
      }
      const blob = await response.blob();
      if (epoch !== app.selectionEpoch || revision !== app.revision || controller.signal.aborted) return;
      saveLocalCopy(blob, 'lead-review-selected.csv');
      message(notice, `Выбрано для выгрузки: ${ids.length}. CSV передан браузеру для скачивания.`, 'success');
    } catch (error) {
      if (epoch !== app.selectionEpoch || controller.signal.aborted) return;
      if (error.status === 409) {
        try {
          await loadState(false);
          message(notice, 'База обновилась. Файл не создан. Выберите карточки и запустите выгрузку снова.', 'error');
          message(el.status, 'Выбранный CSV не выгружен: список успел обновиться.', 'error');
        } catch (reloadError) {
          message(notice, `Файл не создан. ${errorText(reloadError)}`, 'error');
        }
      } else message(notice, errorText(error), 'error');
    } finally {
      if (app.selectedExport === controller) {
        app.selectedExport = null;
        renderSelection();
      }
    }
  }

  async function exportCSV(event) {
    event.preventDefault();
    if (app.exporting || app.revision === null || !app.items.length) return;
    app.exporting = true;
    updateControls();
    try {
      const response = await fetch('/api/export', { credentials: 'same-origin', cache: 'no-store', redirect: 'error' });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new APIError(response.status, data?.error || `Не удалось экспортировать (${response.status}).`);
      }
      if (!response.headers.get('Content-Type')?.toLowerCase().startsWith('text/csv')) {
        throw new Error('Вместо CSV сервер вернул неожиданный ответ.');
      }
      saveLocalCopy(await response.blob(), 'lead-review-studio.csv');
      message(el.status, 'CSV передан браузеру для скачивания.', 'success');
    } catch (error) { message(el.status, errorText(error), 'error'); }
    finally { app.exporting = false; updateControls(); }
  }

  async function selectFile() {
    const file = el.file.files?.[0];
    if (!file) return;
    const epoch = ++app.fileEpoch;
    clearPreview();
    if (file.size > MAX_CSV) {
      app.fileReading = false;
      el.file.value = '';
      message(el.importFeedback, 'Файл больше 4 МиБ. Разделите его на несколько CSV.', 'error');
      updateControls();
      return;
    }
    app.fileReading = true;
    updateControls();
    try {
      const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
      if (app.fileEpoch !== epoch) return;
      el.csv.value = text;
      markCsvDirty();
      message(el.importFeedback, 'Файл прочитан. Нажмите «Проверить CSV»; пока ничего не импортировано.', 'success');
    } catch {
      if (app.fileEpoch === epoch) message(el.importFeedback,
        'Не удалось прочитать файл как UTF-8. Сохраните CSV в этой кодировке или вставьте текст.', 'error');
    } finally {
      if (app.fileEpoch === epoch) {
        app.fileReading = false;
        el.file.value = '';
        updateControls();
      }
    }
  }

  el.reload?.addEventListener('click', reload);
  el.previewButton?.addEventListener('click', preview);
  el.importForm.addEventListener('submit', importCSV);
  el.csv.addEventListener('input', () => {
    app.fileEpoch++;
    app.fileReading = false;
    if (el.file) el.file.value = '';
    markCsvDirty();
  });
  el.file?.addEventListener('change', selectFile);
  el.sample?.addEventListener('click', () => {
    if (el.csv.value.trim()) {
      message(el.importFeedback, 'Поле уже заполнено. Очистите его, если хотите вставить пример.', 'busy');
    } else {
      app.fileEpoch++;
      app.fileReading = false;
      if (el.file) el.file.value = '';
      el.csv.value = SAMPLE;
      markCsvDirty();
      message(el.importFeedback, 'Вставлены вымышленные компании. Проверьте CSV перед импортом.', 'success');
    }
    el.csv.focus();
  });
  const resetPage = () => {
    clearSelection();
    app.page = 0;
    renderTable();
  };
  el.search.addEventListener('input', resetPage);
  el.filter.addEventListener('change', resetPage);
  el.clear?.addEventListener('click', () => {
    el.search.value = '';
    el.filter.selectedIndex = 0;
    resetPage();
    el.search.focus();
  });
  const movePage = (delta) => {
    const source = delta > 0 ? el.next : el.prev;
    const wasFocused = document.activeElement === source;
    clearSelection();
    app.page = Math.max(0, app.page + delta);
    renderTable();
    if (source?.disabled && wasFocused) {
      const target = delta > 0 ? el.prev : el.next;
      target?.focus();
    }
  };
  el.prev?.addEventListener('click', () => movePage(-1));
  el.next?.addEventListener('click', () => movePage(1));
  el.selectPage?.addEventListener('change', () => {
    app.selection = el.selectPage.checked ? new Set(app.visibleIds) : new Set();
    updateSelection();
  });
  el.body.addEventListener('change', event => {
    const checkbox = event.target.closest('.row-select');
    if (!checkbox || !app.visibleIds.includes(checkbox.dataset.selectId)) return;
    if (checkbox.checked) app.selection.add(checkbox.dataset.selectId);
    else app.selection.delete(checkbox.dataset.selectId);
    updateSelection();
  });
  el.batchStatus?.addEventListener('change', () => {
    app.batch = null;
    renderSelection();
  });
  el.selectedExport?.addEventListener('click', exportSelected);
  el.batchClear?.addEventListener('click', () => {
    clearSelection();
    message(el.batchFeedback, '');
    renderSelection();
    (el.selectPage?.disabled ? queueHeading() : el.selectPage)?.focus();
  });
  el.batchPreview?.addEventListener('click', prepareBatch);
  el.batchForm?.addEventListener('submit', applyBatch);
  el.batchCancel?.addEventListener('click', () => {
    if (app.busy !== 'batch-save') el.batchDialog.close();
  });
  el.batchDialog?.addEventListener('cancel', (event) => {
    if (app.busy === 'batch-save') event.preventDefault();
  });
  el.batchDialog?.addEventListener('close', () => {
    app.batch = null;
    renderSelection();
    (app.selection.size && !el.batchPreview.disabled ? el.batchPreview : queueHeading()).focus();
  });
  el.historyPanel?.addEventListener('toggle', () => { if (el.historyPanel.open) refreshHistory(); });
  el.historyRefresh?.addEventListener('click', refreshHistory);
  el.historyFilter?.addEventListener('change', renderHistory);
  el.body.addEventListener('click', event => {
    const button = event.target.closest('button[data-item-id]');
    if (button) openEditor(button.dataset.itemId);
  });
  el.close?.addEventListener('click', closeEditor);
  el.editor.addEventListener('keydown', event => {
    if (event.key === 'Escape' && app.selected !== null && app.busy !== 'save' && !event.defaultPrevented) {
      if (event.target === el.itemStatus) return;
      event.preventDefault();
      closeEditor();
    }
  });
  el.note.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !el.save.disabled) {
      event.preventDefault();
      el.form.requestSubmit(el.save);
    }
  });
  el.itemStatus.addEventListener('change', draftInput);
  el.note.addEventListener('input', draftInput);
  el.form.addEventListener('submit', saveDraft);
  el.discard?.addEventListener('click', () => {
    app.drafts.delete(app.selected);
    if (!app.byId.has(app.selected)) return closeEditor();
    renderTable();
    renderEditor();
    message(el.feedback, 'Черновик сброшен. В форме версия из базы.', 'success');
    el.note.focus();
  });
  el.review?.addEventListener('click', () => {
    const draft = app.drafts.get(app.selected);
    if (!draft?.conflict || draft.conflict.missing) return;
    const current = draft.conflict.current;
    for (const field of ['status', 'note']) {
      if (draft[field] === draft.base[field]) draft[field] = current[field];
    }
    draft.base = { ...current };
    draft.conflict.reviewed = true;
    renderEditor();
    el.save.focus();
  });
  const changeScreen = () => invalidateScreen('Критерии изменились. Запустите проверку снова.');
  el.screenForm?.addEventListener('submit', screenPreview);
  el.screenCity?.addEventListener('input', changeScreen);
  el.screenSearch?.addEventListener('input', changeScreen);
  el.screenStatus?.addEventListener('change', changeScreen);
  el.screenWebsite?.addEventListener('change', changeScreen);
  el.screenClear?.addEventListener('click', () => {
    el.screenForm.reset();
    invalidateScreen();
    el.screenCity.focus();
  });
  el.screenCancel?.addEventListener('click', () => {
    invalidateScreen('Проверка отменена. Карточки не изменились.');
    el.screenSubmit.focus();
  });
  el.screenPanel?.addEventListener('toggle', () => {
    if (!el.screenPanel.open && app.screenController) invalidateScreen();
  });
  el.identityOpen?.addEventListener('click', openIdentity);
  el.identityForm?.addEventListener('submit', saveIdentity);
  el.identityCancel?.addEventListener('click', () => { if (app.busy !== 'identity') el.identityDialog.close(); });
  el.identityReview?.addEventListener('click', reviewIdentityConflict);
  el.identityDialog?.addEventListener('cancel', (event) => {
    if (app.busy === 'identity') event.preventDefault();
  });
  el.identityDialog?.addEventListener('close', () => {
    app.identity = null;
    updateIdentityControls();
    (el.identityOpen?.hidden ? el.search : el.identityOpen)?.focus();
  });
  for (const input of Object.values(identityInputs())) input?.addEventListener('input', () => {
    if (!app.identity?.remote && !app.identity?.missing) message(el.identityFeedback, '');
    updateIdentityControls();
  });
  el.profilesPanel?.addEventListener('toggle', () => {
    if (el.profilesPanel.open && app.profilesRevision !== app.revision) refreshProfiles();
  });
  el.profilesRefresh?.addEventListener('click', () => refreshProfiles());
  el.profilesSelect?.addEventListener('change', updateProfilesControls);
  el.profilesName?.addEventListener('input', updateProfilesControls);
  el.profilesDialogName?.addEventListener('input', updateProfilesControls);
  el.profilesForm?.addEventListener('submit', saveProfile);
  el.profilesLoad?.addEventListener('click', applyProfile);
  el.profilesRename?.addEventListener('click', () => openProfileDialog('rename'));
  el.profilesDelete?.addEventListener('click', () => openProfileDialog('delete'));
  el.profilesDialogForm?.addEventListener('submit', confirmProfile);
  el.profilesCancel?.addEventListener('click', () => {
    if (app.profileBusy !== 'mutation') el.profilesDialog.close();
  });
  el.profilesDialog?.addEventListener('cancel', (event) => {
    if (app.profileBusy === 'mutation') event.preventDefault();
  });
  el.profilesDialog?.addEventListener('close', () => {
    const previous = app.profileOperation;
    app.profileOperation = null;
    updateProfilesControls();
    const opener = previous?.action === 'rename' ? el.profilesRename : el.profilesDelete;
    (opener?.disabled ? el.profilesName : opener)?.focus();
  });
  el.backupDownload?.addEventListener('click', downloadBackup);
  el.backupInput?.addEventListener('change', selectBackup);
  el.backupForm?.addEventListener('submit', inspectBackup);
  el.backupClear?.addEventListener('click', () => {
    el.backupInput.value = '';
    selectBackup();
    el.backupInput.focus();
  });
  el.backupCancel?.addEventListener('click', () => {
    invalidateBackup('Проверка отменена. Рабочая база не изменялась.');
    el.backupInspect.focus();
  });
  el.backupPanel?.addEventListener('toggle', () => {
    if (!el.backupPanel.open && app.backupController) invalidateBackup();
  });
  function revealPanel(id, focus) {
    if (!['import-panel', 'screen-panel', 'history-panel', 'backup-panel'].includes(id)) return;
    const panel = get(id);
    if (!panel) return;
    panel.open = true;
    if (focus) panel.querySelector('summary')?.focus({ preventScroll: true });
  }
  document.addEventListener('click', event => {
    const link = event.target.closest('a[data-open-panel]');
    if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey
      || event.shiftKey || event.altKey || link.getAttribute('href') !== `#${link.dataset.openPanel}`) return;
    revealPanel(link.dataset.openPanel, true);
  });
  window.addEventListener('hashchange', () => revealPanel(location.hash.slice(1), true));
  revealPanel(location.hash.slice(1), false);
  el.export?.addEventListener('click', exportCSV);
  window.addEventListener('beforeunload', event => {
    if (!app.drafts.size) return;
    event.preventDefault();
    event.returnValue = true;
  });
  visible(el.reload, true);
  reload();
})();
