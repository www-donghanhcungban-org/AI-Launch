'use strict';

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const svg = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  const clone = value => JSON.parse(JSON.stringify(value));
  const uid = prefix => `${prefix}-${crypto.randomUUID ? crypto.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`}`;
  const safeColor = value => /^#[0-9a-f]{6}$/i.test(value || '') ? value : '#a8f0c6';
  const iconNames = ['layers', 'cube', 'spark', 'terminal', 'code'];
  const colors = ['#a8f0c6', '#adbcff', '#ecc08d', '#ed9eaf', '#91cce6'];
  const themes = [
    {id: 'dark', name: 'Mint', description: 'Bạc hà', tone: 'dark'},
    {id: 'midnight', name: 'Midnight', description: 'Xanh đêm', tone: 'dark'},
    {id: 'ocean', name: 'Ocean', description: 'Biển sâu', tone: 'dark'},
    {id: 'forest', name: 'Forest', description: 'Rừng xanh', tone: 'dark'},
    {id: 'violet', name: 'Violet', description: 'Tím dịu', tone: 'dark'},
    {id: 'rose', name: 'Rose', description: 'Hồng trầm', tone: 'dark'},
    {id: 'ember', name: 'Ember', description: 'Lửa ấm', tone: 'dark'},
    {id: 'graphite', name: 'Graphite', description: 'Than chì', tone: 'dark'},
    {id: 'cloud', name: 'Cloud', description: 'Mây trắng', tone: 'light'},
    {id: 'pearl', name: 'Pearl', description: 'Ngọc trai', tone: 'light'},
    {id: 'sakura', name: 'Sakura', description: 'Hoa anh đào', tone: 'light'},
    {id: 'sand', name: 'Sand', description: 'Cát ấm', tone: 'light'}
  ];
  const themeFor = id => themes.find(theme => theme.id === id) || themes[0];
  const presets = {
    codex: {label: 'Codex', command: 'codex'},
    claude: {label: 'Claude Code', command: 'claude'},
    dev: {label: 'Dev server', command: 'npm run dev'},
    bash: {label: 'Bash', command: 'bash'}
  };
  const viewNames = {all: 'Tất cả dự án', favorites: 'Yêu thích', recent: 'Mở gần đây'};
  const titles = {all: 'Dự án của bạn', favorites: 'Dự án yêu thích', recent: 'Mở gần đây'};
  const examplePaths = {'x-templates': '~/projects/xtemplates', 'x-working': '~/projects/x-working', 'agent-desktop': '~/projects/agent-desktop'};
  const launcherModes = {terminal: 'Mở terminal', command: 'Chạy lệnh mặc định', editor: 'Mở bằng VS Code', folder: 'Mở thư mục'};
  // One of the six neighboring positions is reserved for Settings at the bottom.
  const launcherSlots = [[0, -.94], [.81, -.47], [-.81, -.47], [.81, .47], [-.81, .47]];
  const shortcutsPerPage = launcherSlots.length;
  const launcherOpenDuration = 10000;
  const params = new URLSearchParams(location.search);
  let token = params.get('token') || '';
  try {
    if (token) sessionStorage.setItem('ailaunch-token', token);
    else token = sessionStorage.getItem('ailaunch-token') || '';
  } catch (_) { /* Authentication remains available for this open window. */ }
  if (params.has('token')) {
    params.delete('token');
    history.replaceState({}, '', location.pathname + (params.toString() ? `?${params}` : '') + location.hash);
  }

  const state = {config: null, system: {}, version: '1.4.0', configPath: '', selectedId: '', chosenCommands: {}, view: 'all', query: '', busy: false, mutating: false, quitting: false};
  let editor = null;
  let confirmCallback = null;
  let heartbeatFailures = 0;
  let heartbeatTimer;
  let settingsTheme = null;
  let themeFilter = 'all';
  let noteDismissed = false;
  let launcherPage = 0;
  let launcherDeadline = 0;
  let launcherTimer;
  let clonePathEdited = false;
  let clonePending = false;
  const launcherHome = $('#launcher-home');
  const launcherCore = $('#launcher-core');
  const launcherCells = $('#launcher-cells');
  launcherHome.style.setProperty('--launcher-open-time', `${launcherOpenDuration}ms`);
  try { noteDismissed = localStorage.getItem('ailaunch-hide-setup') === '1'; } catch (_) {}
  $('#setup-note').hidden = noteDismissed;

  async function api(path, data, options = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), options.timeout || 30000);
    try {
      const headers = {'X-AILaunch-Token': token, ...(data === undefined ? {} : {'Content-Type': 'application/json'})};
      const response = await fetch(`/api/${path}`, {method: data === undefined ? 'GET' : 'POST', headers, body: data === undefined ? undefined : JSON.stringify(data), signal: controller.signal, cache: 'no-store'});
      if (options.blob) {
        if (!response.ok) throw new Error('Không thể xuất cấu hình. Vui lòng thử lại.');
        return response.blob();
      }
      const result = await response.json().catch(() => ({}));
      if (!response.ok || result.ok === false && result.error) {
        let message = typeof result.error === 'string' ? result.error : result.error?.message || result.message;
        if (!message) message = response.status === 401 || response.status === 403 ? 'Phiên kết nối đã hết hiệu lực. Hãy đóng cửa sổ và mở lại AI-Launch.exe.' : `Không thể hoàn tất thao tác (${response.status}).`;
        throw new Error(message);
      }
      return result;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('Thao tác mất nhiều thời gian hơn dự kiến. Hãy kiểm tra WSL rồi thử lại.');
      if (error instanceof TypeError) throw new Error('Mất kết nối với AI-Launch. Hãy kiểm tra ứng dụng đang mở rồi thử lại.');
      throw error;
    } finally { clearTimeout(timeout); }
  }

  function toast(message, type = 'success', duration = 4800) {
    const item = document.createElement('div');
    item.className = `toast${type === 'error' ? ' error' : ''}`;
    item.innerHTML = `${svg(type === 'error' ? 'warning' : 'check')}<span>${esc(message)}</span><button class="icon-button" aria-label="Đóng thông báo">${svg('close')}</button>`;
    $('button', item).addEventListener('click', () => item.remove());
    $('#toast-region').append(item);
    setTimeout(() => item.remove(), duration);
  }

  function iconFor(project) {
    const aliases = {template: 'layers', templates: 'layers', work: 'cube', working: 'cube', agent: 'spark', bot: 'spark', rocket: 'spark'};
    const value = aliases[project.icon] || project.icon;
    return iconNames.includes(value) ? value : 'terminal';
  }

  function selectedProject() { return state.config?.projects.find(p => p.id === state.selectedId); }
  function selectedCommand(project = selectedProject()) {
    if (!project) return null;
    return project.commands?.find(c => c.id === state.chosenCommands[project.id]) || project.commands?.find(c => c.id === project.defaultCommandId) || project.commands?.[0] || null;
  }

  function projectTimestamp(project) {
    if (!project.lastOpened) return 0;
    const number = typeof project.lastOpened === 'number' ? project.lastOpened : Date.parse(project.lastOpened);
    return Number.isFinite(number) ? number : 0;
  }

  function isExampleProject(project) { return examplePaths[project.id] === project.path; }

  function showOnLauncher(project) { return project.showOnLauncher ?? !isExampleProject(project); }

  function setLauncherExpanded(expanded) {
    clearTimeout(launcherTimer);
    if (!expanded && launcherCells.contains(document.activeElement)) launcherCore.focus({preventScroll: true});
    launcherHome.classList.toggle('is-expanded', expanded);
    launcherCore.setAttribute('aria-expanded', String(expanded));
    launcherCells.inert = !expanded;
    launcherDeadline = expanded ? performance.now() + launcherOpenDuration : 0;
    if (expanded) launcherTimer = setTimeout(collapseExpiredLauncher, launcherOpenDuration);
  }

  function collapseExpiredLauncher() {
    if (!launcherDeadline) return;
    const remaining = launcherDeadline - performance.now();
    if (remaining > 0) {
      clearTimeout(launcherTimer);
      launcherTimer = setTimeout(collapseExpiredLauncher, remaining);
      return;
    }
    const active = document.activeElement;
    if (launcherCells.contains(active) && active.matches(':focus-visible')) return;
    setLauncherExpanded(false);
  }

  function renderLauncher() {
    const shortcuts = state.config.projects.filter(showOnLauncher);
    const totalPages = Math.max(1, Math.ceil(shortcuts.length / shortcutsPerPage));
    launcherPage = Math.min(launcherPage, totalPages - 1);
    const start = launcherPage * shortcutsPerPage;
    const page = shortcuts.slice(start, start + shortcutsPerPage);
    const group = $('#launcher-projects');
    const focusedId = group.contains(document.activeElement) ? document.activeElement.dataset.shortcutId : null;
    const jewel = symbol => `<span class="hive-jewel" aria-hidden="true"><span class="hive-face"></span><span class="hive-facet"></span><span class="hive-sheen"></span>${svg(symbol)}</span>`;
    group.innerHTML = page.length ? page.map((project, index) => {
      const [x, y] = launcherSlots[index];
      const mode = launcherModes[project.launcherMode] || launcherModes.terminal;
      return `<button type="button" class="hive-cell repo-shortcut" data-shortcut-id="${esc(project.id)}" style="--x:${x};--y:${y};--tile-order:${index + 1};--jewel-color:${safeColor(project.color)}" aria-label="${mode} · ${esc(project.name)}" title="${mode} · ${esc(project.name)}\n${esc(project.path)}">${jewel(iconFor(project))}<span class="hive-label">${esc(project.name)}</span></button>`;
    }).join('') : `<button type="button" class="hive-cell repo-shortcut new-shortcut" data-add-shortcut style="--x:0;--y:-.94;--tile-order:1">${jewel('plus')}<span class="hive-label">Thêm repo</span></button>`;
    $('#launcher-pages').hidden = totalPages === 1;
    $('#launcher-prev').setAttribute('aria-disabled', String(launcherPage === 0));
    $('#launcher-next').setAttribute('aria-disabled', String(launcherPage === totalPages - 1));
    $('#launcher-page').textContent = `${launcherPage + 1} / ${totalPages}`;
    if (focusedId) ($(`[data-shortcut-id="${CSS.escape(focusedId)}"]`, group) || $('#launcher-core')).focus({preventScroll: true});
  }

  function showWorkspace(open) {
    closeMenus();
    if (open) setLauncherExpanded(false);
    launcherHome.hidden = open;
    $('#workspace').hidden = !open;
    $(open ? '#back-to-launcher' : '#launcher-core').focus({preventScroll: true});
  }

  function projectsForView() {
    const query = state.query.trim().toLocaleLowerCase('vi');
    let projects = (state.config?.projects || []).filter(p => {
      if (state.view === 'favorites' && !p.favorite) return false;
      if (state.view === 'recent' && !projectTimestamp(p)) return false;
      if (!query) return true;
      return [p.name, p.description, p.path, p.distro, ...(p.commands || []).flatMap(c => [c.label, c.command])].join(' ').toLocaleLowerCase('vi').includes(query);
    });
    if (state.view === 'recent') projects.sort((a, b) => projectTimestamp(b) - projectTimestamp(a));
    else projects.sort((a, b) => Number(!!b.favorite) - Number(!!a.favorite));
    return projects;
  }

  function render() {
    if (!state.config) return;
    applyTheme(settingsTheme || state.config.settings?.theme);
    const projects = state.config.projects || [];
    $('#setup-note').hidden = noteDismissed || !projects.some(isExampleProject);
    if (!projects.some(p => p.id === state.selectedId)) state.selectedId = projects[0]?.id || '';
    $('#all-count').textContent = projects.length;
    $('#favorite-count').textContent = projects.filter(p => p.favorite).length;
    $('#breadcrumb-view').textContent = viewNames[state.view];
    $('#view-title').textContent = titles[state.view];
    $$('.nav-item[data-view]').forEach(button => {
      button.classList.toggle('active', button.dataset.view === state.view);
      if (button.dataset.view === state.view) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
    $('#app-version').textContent = `AI-Launch · ${state.version}`;
    renderLauncher();
    renderGrid();
    renderPreview();
    renderSystem();
  }

  function renderGrid() {
    const projects = projectsForView();
    $('#project-count').textContent = projects.length;
    const grid = $('#project-grid');
    if (!projects.length) {
      const query = state.query.trim();
      let title = 'Không gian đang chờ ý tưởng đầu tiên.';
      let description = 'Thêm dự án, chọn thư mục và đặt lệnh bạn muốn chạy.';
      let iconName = 'plus';
      if (query) { title = 'Chưa tìm thấy dự án phù hợp'; description = `Thử tìm bằng tên, đường dẫn hoặc một phần của lệnh khác.`; iconName = 'search'; }
      else if (state.view === 'favorites') { title = 'Những dự án bạn muốn giữ gần bên'; description = 'Bấm ngôi sao trên thẻ dự án để thêm vào yêu thích.'; iconName = 'star'; }
      else if (state.view === 'recent') { title = 'Mỗi lần bắt đầu đều được ghi nhớ'; description = 'Dự án sẽ xuất hiện ở đây sau khi bạn khởi chạy từ AI-Launch.'; iconName = 'clock'; }
      grid.innerHTML = `<div class="empty-state">${svg(iconName)}<h3>${esc(title)}</h3><p>${esc(description)}</p>${state.view === 'all' && !query ? `<button class="button primary small" data-empty-add>${svg('plus')}Thêm dự án đầu tiên</button>` : ''}</div>`;
      $('[data-empty-add]', grid)?.addEventListener('click', () => openEditor());
      return;
    }
    // Columns represent command labels; repeated labels remain separate commands.
    const columns = [];
    const seenColumns = new Set();
    const keyedCommands = project => {
      const counts = new Map();
      return (project.commands || []).map(command => {
        const label = command.label.trim();
        const normalized = label.toLocaleLowerCase('vi');
        const occurrence = counts.get(normalized) || 0;
        counts.set(normalized, occurrence + 1);
        return {command, key: `${normalized}\u0000${occurrence}`, label, occurrence};
      });
    };
    projects.forEach(project => keyedCommands(project).forEach(item => {
      if (!seenColumns.has(item.key)) { seenColumns.add(item.key); columns.push(item); }
    }));
    const template = `minmax(220px, 1.5fr) repeat(${columns.length}, minmax(115px, 1fr)) 94px`;
    const commandIcon = label => {
      const text = label.toLocaleLowerCase('vi');
      return /codex|claude|ai/.test(text) ? 'spark' : /dev|code|server/.test(text) ? 'code' : 'terminal';
    };
    grid.innerHTML = `<div class="command-matrix" role="table" aria-label="Dự án và lệnh khởi chạy">
      <div class="matrix-row matrix-head" role="row" style="grid-template-columns:${template}">
        <div role="columnheader">Dự án</div>${columns.map(column => `<div role="columnheader" title="${esc(column.label)}">${esc(column.label)}${column.occurrence ? ` ${column.occurrence + 1}` : ''}</div>`).join('')}<div role="columnheader">Tùy chọn</div>
      </div>
      ${projects.map(project => {
        const commands = new Map(keyedCommands(project).map(item => [item.key, item.command]));
        return `<div class="matrix-row project-card${project.id === state.selectedId ? ' selected' : ''}" role="row" data-project-id="${esc(project.id)}" tabindex="0" aria-label="${esc(project.name)}" style="grid-template-columns:${template};--card-accent:${safeColor(project.color)}">
          <div class="matrix-project" role="rowheader"><span class="project-icon">${svg(iconFor(project))}</span><div><strong title="${esc(project.name)}">${esc(project.name)}</strong><small title="${esc(project.path)}">${esc(project.path)}</small></div></div>
          ${columns.map((column, index) => {
            const command = commands.get(column.key);
            if (!command) return '<div class="matrix-cell matrix-empty" role="cell" aria-label="Không có lệnh">—</div>';
            return `<div class="matrix-cell" role="cell"><button type="button" class="matrix-command tone-${index % 6}" data-action="launch-command" data-command-id="${esc(command.id)}" title="${esc(command.label)}: ${esc(command.command)}" aria-label="Khởi chạy ${esc(command.label)} trong ${esc(project.name)}">${svg(commandIcon(command.label))}</button></div>`;
          }).join('')}
          <div class="matrix-actions" role="cell"><button class="icon-button card-favorite${project.favorite ? ' is-favorite' : ''}" data-action="favorite" title="${project.favorite ? 'Bỏ yêu thích' : 'Thêm vào yêu thích'}" aria-label="${project.favorite ? 'Bỏ yêu thích' : 'Thêm vào yêu thích'} ${esc(project.name)}" aria-pressed="${!!project.favorite}">${svg('star')}</button><button class="icon-button card-menu-toggle" data-action="menu" title="Tùy chọn dự án" aria-label="Tùy chọn ${esc(project.name)}" aria-expanded="false">${svg('more')}</button></div>
        </div>`;
      }).join('')}
    </div>`;
  }

  function renderPreview() {
    const project = selectedProject();
    const command = selectedCommand(project);
    $('#preview-section').hidden = !project;
    if (!project) return;
    $('#terminal-title').textContent = `${project.distro || 'Tự động · Ưu tiên Ubuntu / WSL 2'} — ${state.config.settings?.terminal === 'console' ? 'Console' : 'Windows Terminal'}`;
    $('#preview-name').textContent = project.name;
    $('#preview-command-label').textContent = command?.label || 'Terminal';
    $('#preview-path').textContent = project.path;
    $('#preview-command').textContent = command?.command || 'Chưa có lệnh';
    $('#preview-footnote').textContent = state.config.settings?.keepOpen ? 'Giữ terminal mở sau khi lệnh kết thúc.' : 'Terminal có thể đóng khi lệnh kết thúc.';
    $('#selected-name').textContent = project.name;
    $('#selected-name').title = project.name;
    $('#selected-icon').innerHTML = svg(iconFor(project));
    $('#selected-icon').style.setProperty('--card-accent', safeColor(project.color));
    const commandSelect = $('#selected-command');
    commandSelect.replaceChildren();
    (project.commands || []).forEach(item => {
      const option = document.createElement('option');
      option.value = item.id;
      option.textContent = `${item.label}${item.id === project.defaultCommandId ? ' · Mặc định' : ''}`;
      option.selected = item.id === command?.id;
      commandSelect.append(option);
    });
    $('#launch-selected').disabled = !command || state.busy;
    $('#selected-path-meta span:last-child').textContent = project.distro ? `${project.distro} · Cấu hình do bạn kiểm soát` : 'Tự động · Ưu tiên Ubuntu / WSL 2';
  }

  function distros() {
    return (state.system.distros || []).map(item => typeof item === 'string' ? item : item.name || item.Name || '').filter(Boolean);
  }

  function renderSystem() {
    const isWindows = state.system.platform === 'windows';
    const setDot = (element, available, label) => {
      element.className = `status-dot${available ? '' : ' warning'}`;
      element.title = available ? `${label}: đã phát hiện` : isWindows ? `${label}: chưa phát hiện` : 'Kiểm tra môi trường khi chạy trên Windows';
    };
    setDot($('#wsl-dot'), state.system.wslAvailable, 'WSL');
    setDot($('#terminal-dot'), state.system.terminalAvailable, 'Windows Terminal');
    $('#config-path').textContent = state.configPath || 'Cấu hình cục bộ của AI-Launch';
    const items = [
      ['Hệ điều hành', isWindows ? 'Windows' : state.system.platform || 'Đang kiểm tra'],
      ['WSL', state.system.wslAvailable ? 'Đã phát hiện' : 'Chưa phát hiện'],
      ['Windows Terminal', state.system.terminalAvailable ? 'Đã phát hiện' : 'Chưa phát hiện'],
      ['Các bản Linux', distros().join(', ') || 'Chưa có thông tin']
    ];
    $('#system-details').innerHTML = items.map(([name, value]) => `<div class="system-detail-row"><span>${esc(name)}</span><span>${esc(value)}</span></div>`).join('') + (state.system.message ? `<p class="system-message">${esc(state.system.message)}</p>` : '');
    $('#distro-list').replaceChildren();
    distros().forEach(name => { const option = document.createElement('option'); option.value = name; $('#distro-list').append(option); });
  }

  async function loadState() {
    const data = await api('state');
    if (!data.config || !Array.isArray(data.config.projects)) throw new Error('Cấu hình chưa thể đọc được. Hãy mở lại ứng dụng.');
    state.config = data.config;
    state.config.settings ||= {terminal: 'auto', keepOpen: true, theme: 'dark'};
    state.system = data.system || {};
    state.version = data.version || '1.4.0';
    state.configPath = data.configPath || '';
    render();
    $('#connection-overlay').hidden = true;
  }

  async function saveConfig(config) {
    if (state.mutating) throw new Error('Đang lưu thay đổi trước đó. Vui lòng thử lại sau một chút.');
    state.mutating = true;
    try {
      const result = await api('config', config);
      state.config = result.config || config;
      render();
      return state.config;
    } finally { state.mutating = false; }
  }

  function selectProject(id) {
    state.selectedId = id;
    renderGrid();
    renderPreview();
  }

  function closeMenus() {
    $$('.card-menu').forEach(item => item.remove());
    $$('.card-menu-toggle').forEach(item => item.setAttribute('aria-expanded', 'false'));
  }

  function toggleMenu(card) {
    const open = !!$('.card-menu', card);
    closeMenus();
    if (open) return;
    const menu = document.createElement('div');
    menu.className = 'card-menu';
    menu.setAttribute('role', 'menu');
    menu.innerHTML = `<button data-action="edit" role="menuitem">${svg('edit')}Chỉnh sửa dự án</button><button data-action="duplicate" role="menuitem">${svg('copy')}Nhân bản dự án</button><button data-action="shortcut" role="menuitem">${svg('external')}Tạo shortcut Desktop</button><div class="card-menu-divider"></div><button data-action="delete" class="danger" role="menuitem">${svg('trash')}Xóa dự án</button>`;
    card.append(menu);
    $('.card-menu-toggle', card).setAttribute('aria-expanded', 'true');
    $('button', menu).focus();
  }

  async function toggleFavorite(id) {
    const config = clone(state.config);
    const project = config.projects.find(p => p.id === id);
    project.favorite = !project.favorite;
    await saveConfig(config);
  }

  async function runLaunch(mode = 'command', projectId = state.selectedId, targetButton = null, commandId = '') {
    if (state.busy || !state.config) return;
    const project = state.config.projects.find(p => p.id === projectId);
    const command = commandId ? project?.commands.find(item => item.id === commandId) : selectedCommand(project);
    if (!project || !command && mode === 'command') return;
    state.selectedId = projectId;
    state.busy = true;
    const launchButton = targetButton || $('#launch-selected');
    const original = launchButton.innerHTML;
    const homeShortcut = launchButton.classList.contains('repo-shortcut');
    if (homeShortcut) launchButton.setAttribute('aria-busy', 'true');
    else {
      launchButton.disabled = true;
      launchButton.innerHTML = '<span class="spinner"></span>Đang mở…';
    }
    $('#launch-selected').disabled = true;
    try {
      const result = await api('launch', {projectId: project.id, commandId: command?.id || '', mode}, {timeout: 45000});
      project.lastOpened = result.lastOpened || new Date().toISOString();
      toast(result.message || (mode === 'folder' ? 'Đã gửi yêu cầu mở thư mục.' : mode === 'editor' ? 'Đã gửi yêu cầu mở VS Code.' : 'Đã gửi lệnh mở terminal.'));
      await loadState().catch(() => render());
    } catch (error) { toast(error.message, 'error', 7500); }
    finally {
      state.busy = false;
      if (homeShortcut) launchButton.removeAttribute('aria-busy');
      else {
        launchButton.disabled = false;
        launchButton.innerHTML = original;
      }
      renderGrid();
      renderPreview();
    }
  }

  function openDialog(id) {
    closeMenus();
    const dialog = $(id);
    if (!dialog.open) dialog.showModal();
  }

  function openEditor(id, duplicate = false, clonedProject = null) {
    const existing = state.config?.projects.find(p => p.id === id);
    editor = existing ? clone(existing) : {id: uid('project'), name: '', description: '', path: state.config.settings?.defaultProjectPath || '~', distro: '', color: colors[0], icon: 'layers', favorite: false, commands: [{id: uid('cmd'), ...presets.codex}], defaultCommandId: '', lastOpened: '', ...clonedProject};
    if (duplicate) {
      editor.id = uid('project');
      editor.name = `${editor.name} · Bản sao`;
      editor.lastOpened = '';
      const oldDefault = editor.defaultCommandId;
      editor.commands.forEach(command => { const previous = command.id; command.id = uid('cmd'); if (previous === oldDefault) editor.defaultCommandId = command.id; });
    }
    editor.defaultCommandId ||= editor.commands[0]?.id;
    editor.icon = iconFor(editor);
    editor.color = safeColor(editor.color);
    editor.editingExisting = !!existing && !duplicate;
    $('#project-dialog-title').textContent = duplicate ? 'Nhân bản dự án' : existing ? 'Chỉnh sửa dự án' : 'Thêm dự án mới';
    $('#project-name').value = editor.name;
    $('#project-description').value = editor.description || '';
    $('#project-path').value = editor.path;
    $('#project-distro').value = editor.distro || '';
    $('#project-favorite').checked = !!editor.favorite;
    $('#project-launcher-visible').checked = !existing || duplicate || showOnLauncher(editor);
    $('#project-launcher-mode').value = editor.launcherMode || 'terminal';
    $('#delete-project').hidden = !editor.editingExisting;
    $('#project-clone-success').hidden = !clonedProject;
    $('#project-form-error').hidden = true;
    $('#save-project').disabled = false;
    renderIdentity();
    renderCommandRows();
    openDialog('#project-dialog');
    setTimeout(() => $('#project-name').focus(), 20);
  }

  function cloneRepoName(source) {
    if (/[\s\\?#\u0000-\u001f\u007f]|%(?:0[0-9a-f]|1[0-9a-f]|7f)/i.test(source)) return '';
    let remotePath;
    if (/^(?:https|ssh):\/\//i.test(source)) {
      try {
        const url = new URL(source);
        const authority = source.slice(source.indexOf('//') + 2).split('/')[0];
        if (!authority || !url.hostname || url.password) return '';
        if (url.protocol === 'https:' && (url.username || authority.includes('@'))) return '';
        remotePath = url.pathname;
      } catch (_) { return ''; }
    } else {
      const ssh = /^[a-z0-9][a-z0-9._-]*@(?:[a-z0-9][a-z0-9.-]*|\[[0-9a-f:]+\]):(.+)$/i.exec(source);
      if (!ssh) return '';
      remotePath = ssh[1];
    }
    const leaf = remotePath.replace(/\/+$/, '').split('/').at(-1);
    try {
      const name = decodeURIComponent(leaf).replace(/\.git$/i, '').replace(/[\/\\\u0000-\u001f\u007f]/g, '-').trim();
      return name === '.' || name === '..' ? '' : name.slice(0, 80);
    } catch (_) { return ''; }
  }

  function updateClonePath() {
    if (clonePathEdited) return;
    const name = cloneRepoName($('#clone-url').value.trim());
    const root = (state.config.settings?.defaultProjectPath || '~').replace(/\/+$/, '');
    $('#clone-path').value = name ? root + '/' + name : '';
  }

  function openCloneDialog() {
    if (!state.config || clonePending) return;
    $('#clone-form').reset();
    $('#clone-error').hidden = true;
    clonePathEdited = false;
    openDialog('#clone-dialog');
    $('#clone-url').focus();
  }

  function setClonePending(pending) {
    clonePending = pending;
    $('#clone-progress').hidden = !pending;
    $$('button, input', $('#clone-form')).forEach(control => { control.disabled = pending; });
  }

  async function submitClone(event) {
    event.preventDefault();
    if (clonePending) return;
    const url = $('#clone-url').value.trim();
    const path = $('#clone-path').value.trim();
    const distro = $('#clone-distro').value.trim();
    const name = cloneRepoName(url);
    const error = $('#clone-error');
    error.hidden = true;
    if (!name) {
      error.textContent = 'Nhập URL repo HTTPS hoặc SSH. Không thêm mật khẩu, token, tham số hoặc đoạn # vào URL.';
      error.hidden = false;
      $('#clone-url').focus();
      return;
    }
    const pathParts = path.split('/').filter(Boolean);
    const hasTarget = path.startsWith('/') ? pathParts.length > 0 : path.startsWith('~/') && pathParts.length > 1;
    if (!hasTarget || /[\u0000-\u001f\u007f]/.test(path) || pathParts.some(part => part === '.' || part === '..')) {
      error.textContent = 'Nhập đường dẫn đến thư mục mới, ví dụ ~/projects/du-an hoặc /home/ban/du-an.';
      error.hidden = false;
      $('#clone-path').focus();
      return;
    }
    setClonePending(true);
    let result;
    try {
      result = await api('clone', {url, path, distro}, {timeout: 135000});
      if (result.ok !== true || typeof result.path !== 'string' || !result.path.startsWith('/')) throw new Error('Không nhận được đường dẫn repo từ WSL. Kiểm tra thư mục đích trước khi thử lại.');
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      return;
    } finally {
      setClonePending(false);
      if (!error.hidden) $('#clone-submit').focus();
    }
    $('#clone-dialog').close();
    openEditor(undefined, false, {name, path: result.path, distro: result.distro || distro});
  }

  function renderIdentity() {
    const availableColors = colors.includes(editor.color) ? colors : [editor.color, ...colors];
    $('#color-choices').innerHTML = availableColors.map(color => `<button type="button" class="color-choice${editor.color === color ? ' selected' : ''}" data-color="${color}" style="--color:${color}" role="radio" aria-checked="${editor.color === color}" aria-label="Màu ${color}"></button>`).join('');
    $('#icon-choices').innerHTML = iconNames.map(name => `<button type="button" class="icon-choice${editor.icon === name ? ' selected' : ''}" data-icon="${name}" role="radio" aria-checked="${editor.icon === name}" aria-label="Biểu tượng ${name}">${svg(name)}</button>`).join('');
  }

  function syncCommandRows() {
    if (!editor) return;
    editor.commands = $$('.command-row').map(row => ({id: row.dataset.commandId, label: $('.command-label', row).value, command: $('textarea', row).value}));
    editor.defaultCommandId = $('input[name="default-command"]:checked')?.value || editor.commands[0]?.id || '';
  }

  function renderCommandRows() {
    $('#command-rows').innerHTML = editor.commands.map((command, index) => `<div class="command-row" data-command-id="${esc(command.id)}"><div class="command-row-head"><input class="command-label" value="${esc(command.label)}" placeholder="Tên lệnh, ví dụ: Codex" maxlength="60" required aria-label="Tên lệnh ${index + 1}"><label class="command-default"><input type="radio" name="default-command" value="${esc(command.id)}"${command.id === editor.defaultCommandId ? ' checked' : ''}>Mặc định</label><button type="button" class="icon-button remove-command" title="Xóa lệnh" aria-label="Xóa lệnh ${index + 1}"${editor.commands.length === 1 ? ' disabled' : ''}>${svg('trash')}</button></div><textarea spellcheck="false" required maxlength="8192" placeholder="codex" aria-label="Nội dung lệnh ${index + 1}">${esc(command.command)}</textarea></div>`).join('');
  }

  function addCommand(preset) {
    syncCommandRows();
    if (editor.commands.length >= 24) { toast('Mỗi dự án có thể lưu tối đa 24 lệnh.', 'error'); return; }
    editor.commands.push({id: uid('cmd'), label: preset?.label || '', command: preset?.command || ''});
    renderCommandRows();
    const lastRow = $$('.command-row').at(-1);
    (preset ? $('textarea', lastRow) : $('.command-label', lastRow)).focus();
    lastRow.scrollIntoView({behavior: 'smooth', block: 'nearest'});
  }

  async function submitProject(event) {
    event.preventDefault();
    if (!editor || state.mutating) return;
    syncCommandRows();
    const project = {...editor, name: $('#project-name').value.trim(), description: $('#project-description').value.trim(), path: $('#project-path').value.trim(), distro: $('#project-distro').value.trim(), favorite: $('#project-favorite').checked};
    project.showOnLauncher = $('#project-launcher-visible').checked;
    project.launcherMode = $('#project-launcher-mode').value;
    delete project.editingExisting;
    project.commands = project.commands.map(command => ({...command, label: command.label.trim(), command: command.command.trim()}));
    const formError = $('#project-form-error');
    let message = '';
    if (!project.name || !project.path) message = 'Hãy nhập tên dự án và đường dẫn thư mục.';
    else if (!(project.path.startsWith('/') || project.path === '~' || project.path.startsWith('~/'))) message = 'Hãy nhập đường dẫn Linux bắt đầu bằng / hoặc ~/. Ví dụ: ~/projects/app hoặc /mnt/c/projects/app.';
    else if (!project.commands.length || project.commands.some(c => !c.label || !c.command)) message = 'Mỗi lệnh cần có tên và nội dung thực thi.';
    else if (project.commands.some(c => new TextEncoder().encode(c.command).length > 8192)) message = 'Mỗi lệnh có thể dài tối đa 8 KB (UTF-8). Hãy rút ngắn lệnh hoặc lưu nội dung dài thành script trong dự án.';
    else if (/\0/.test(project.path) || project.commands.some(c => /\0/.test(c.command))) message = 'Đường dẫn hoặc lệnh chứa ký tự không hợp lệ.';
    if (message) { formError.textContent = message; formError.hidden = false; return; }
    formError.hidden = true;
    $('#save-project').disabled = true;
    try {
      const config = clone(state.config);
      const index = config.projects.findIndex(p => p.id === project.id);
      if (index >= 0) config.projects[index] = project;
      else config.projects.push(project);
      state.selectedId = project.id;
      state.chosenCommands[project.id] = project.defaultCommandId;
      await saveConfig(config);
      $('#project-dialog').close();
      toast(index >= 0 ? `Đã lưu ${project.name}.` : `Đã thêm ${project.name} vào không gian của bạn.`);
    } catch (error) { formError.textContent = error.message; formError.hidden = false; }
    finally { $('#save-project').disabled = false; }
  }

  function confirmAction({title, description, action = 'Tiếp tục', danger = false, extra = '', callback}) {
    $('#confirm-title').textContent = title;
    $('#confirm-description').textContent = description;
    $('#confirm-action').textContent = action;
    $('#confirm-action').className = `button ${danger ? 'danger' : 'primary'}`;
    $('#confirm-action').disabled = false;
    $('#confirm-extra').innerHTML = extra;
    confirmCallback = callback;
    openDialog('#confirm-dialog');
  }

  function deleteProject(id) {
    const project = state.config.projects.find(p => p.id === id);
    if (!project) return;
    confirmAction({title: `Xóa ${project.name}?`, description: 'Thao tác này xóa thẻ dự án và các lệnh đã lưu trong AI-Launch. Thư mục và mã nguồn của dự án vẫn được giữ nguyên.', action: 'Xóa dự án', danger: true, callback: async () => {
      const config = clone(state.config);
      config.projects = config.projects.filter(p => p.id !== id);
      await saveConfig(config);
      if ($('#project-dialog').open) $('#project-dialog').close();
      toast(`Đã xóa ${project.name} khỏi AI-Launch.`);
    }});
  }

  function applyTheme(id) {
    const theme = themeFor(id);
    document.documentElement.dataset.theme = theme.id;
    document.documentElement.style.colorScheme = theme.tone;
    $('meta[name="color-scheme"]').content = theme.tone;
    $('meta[name="theme-color"]').content = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
    $('#theme-quick-name').textContent = theme.name;
    $('#theme-button').title = `Đổi giao diện · ${theme.name}`;
    $('#theme-button').setAttribute('aria-label', `Đổi giao diện, đang dùng ${theme.name}`);
  }

  function createThemePicker() {
    $('#theme-grid').innerHTML = themes.map(theme => `<label class="theme-option" data-theme="${theme.id}" data-tone="${theme.tone}">
      <input type="radio" name="theme" value="${theme.id}" aria-label="${theme.name} — ${theme.description}, giao diện ${theme.tone === 'dark' ? 'tối' : 'sáng'}">
      <span class="theme-preview" aria-hidden="true"><span class="theme-preview-sidebar"><i></i><i></i><i></i></span><span class="theme-preview-main"><span class="theme-preview-lines"><i></i><i></i><i></i></span><span class="theme-preview-cards"><i></i><i></i><i></i></span></span></span>
      <span class="theme-option-meta"><span class="theme-option-name">${theme.name}</span><span class="theme-option-tone">${theme.tone === 'dark' ? 'Tối' : 'Sáng'} · ${theme.description}</span></span><span class="theme-option-check" aria-hidden="true">${svg('check')}</span>
    </label>`).join('');
  }

  function renderThemeSelection() {
    const selected = themeFor(settingsTheme || state.config?.settings?.theme);
    const saved = themeFor(state.config?.settings?.theme);
    $$('.theme-option').forEach(option => {
      const isSelected = option.dataset.theme === selected.id;
      option.classList.toggle('selected', isSelected);
      $('input', option).checked = isSelected;
      option.hidden = themeFilter !== 'all' && option.dataset.tone !== themeFilter;
    });
    $$('.theme-filter').forEach(button => {
      const isActive = button.dataset.filter === themeFilter;
      button.classList.toggle('active', isActive);
      button.setAttribute('aria-pressed', String(isActive));
    });
    $('#theme-current').textContent = `${selected.id === saved.id ? 'Đang dùng' : 'Xem trước'}: ${selected.name}`;
  }

  function openSettings() {
    if (!state.config) return;
    $('#setting-project-path').value = state.config.settings?.defaultProjectPath || '~';
    $('#setting-terminal').value = state.config.settings?.terminal || 'auto';
    $('#setting-keepopen').checked = state.config.settings?.keepOpen !== false;
    $('#settings-form-error').hidden = true;
    settingsTheme = themeFor(state.config.settings?.theme).id;
    themeFilter = 'all';
    renderThemeSelection();
    renderSystem();
    openDialog('#settings-dialog');
    $('#settings-dialog .modal-body').scrollTop = 0;
  }

  async function exportConfig() {
    try {
      const blob = await api('export', undefined, {blob: true});
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `AI-Launch-config-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 15000);
      toast('Đã xuất cấu hình. Bạn có thể dùng file này để chuyển sang máy khác.');
    } catch (error) { toast(error.message, 'error'); }
  }

  async function importConfig(file) {
    if (!file) return;
    try {
      if (file.size > 2 * 1024 * 1024) throw new Error('File cấu hình quá lớn. Hãy chọn file JSON dưới 2 MB.');
      let parsed;
      try { parsed = JSON.parse(await file.text()); } catch (_) { throw new Error('File chưa đúng định dạng JSON. Hãy chọn file cấu hình đã xuất từ AI-Launch.'); }
      const config = parsed?.config || parsed;
      if (!config || !Array.isArray(config.projects) || config.projects.length > 200 || config.projects.some(p => !p || typeof p.name !== 'string' || typeof p.path !== 'string' || !Array.isArray(p.commands))) throw new Error('File không có cấu trúc cấu hình AI-Launch hợp lệ.');
      const countCommands = config.projects.reduce((sum, p) => sum + p.commands.length, 0);
      const extra = `<div class="confirm-summary"><div><strong>${config.projects.length}</strong><span>dự án</span></div><div><strong>${countCommands}</strong><span>lệnh đã lưu</span></div></div><div class="confirm-project-list">${config.projects.slice(0, 20).map(p => esc(p.name)).join(' · ')}${config.projects.length > 20 ? '…' : ''}</div>`;
      confirmAction({title: 'Nhập không gian của bạn?', description: `File: ${file.name}\nCấu hình này sẽ thay thế danh sách dự án hiện tại. Bạn có thể xuất cấu hình hiện tại trước khi nhập. Các lệnh chỉ chạy khi bạn bấm Khởi chạy.`, action: 'Nhập cấu hình', extra, callback: async () => {
        await saveConfig(config);
        if ($('#settings-dialog').open) $('#settings-dialog').close();
        state.selectedId = state.config.projects[0]?.id || '';
        state.chosenCommands = {};
        render();
        toast(`Đã nhập ${state.config.projects.length} dự án.`);
      }});
    } catch (error) { toast(error.message, 'error', 7500); }
    finally { $('#import-file').value = ''; }
  }

  async function createShortcut(projectId = state.selectedId) {
    const project = state.config?.projects.find(p => p.id === projectId);
    if (!project) return;
    const command = selectedCommand(project);
    try {
      const result = await api('shortcut', {projectId, commandId: command?.id || ''}, {timeout: 45000});
      toast(result.message || `Đã tạo shortcut cho ${project.name} trên Desktop.`, 'success', 6000);
    } catch (error) { toast(error.message, 'error', 7500); }
  }

  async function diagnostics() {
    const project = selectedProject();
    if (!project) return;
    $('#diagnostics-title').textContent = `Kiểm tra ${project.name}`;
    $('#diagnostics-content').innerHTML = '<div class="loading-state"><span class="spinner"></span><span>Đang kiểm tra WSL, thư mục và lệnh…</span></div>';
    openDialog('#diagnostics-dialog');
    try {
      const data = await api('diagnostics', {projectId: project.id, commandId: selectedCommand(project)?.id || ''}, {timeout: 60000});
      const checks = data.checks || [];
      $('#diagnostics-content').innerHTML = `<div class="diagnostic-summary${data.ok ? '' : ' warning'}">${data.ok ? 'Các bước kiểm tra đã hoàn tất. Bạn có thể khởi chạy dự án.' : 'Hãy xem các mục bên dưới để hoàn tất thiết lập.'}</div>` + checks.map(check => `<div class="diagnostic-check ${['ok', 'warning', 'error'].includes(check.status) ? check.status : 'warning'}">${svg(check.status === 'ok' ? 'check' : check.status === 'error' ? 'close' : 'warning')}<div><h3>${esc(check.name)}</h3><p>${esc(check.detail)}</p></div></div>`).join('');
    } catch (error) { $('#diagnostics-content').innerHTML = `<div class="diagnostic-check error">${svg('warning')}<div><h3>Chưa hoàn tất kiểm tra</h3><p>${esc(error.message)}</p></div></div>`; }
  }

  async function copyCommand() {
    const project = selectedProject();
    if (!project) return;
    try {
      const result = await api('preview', {projectId: project.id, commandId: selectedCommand(project)?.id || ''});
      const text = result.display || result.script;
      if (!text) throw new Error('Chưa thể tạo lệnh để sao chép.');
      await navigator.clipboard.writeText(text);
      toast('Đã sao chép lệnh khởi chạy.');
    } catch (error) { toast(error.name === 'NotAllowedError' ? 'Hãy cho phép ứng dụng sao chép vào clipboard rồi thử lại.' : error.message, 'error'); }
  }

  async function heartbeat() {
    if (state.quitting) return;
    try { await api('heartbeat', {}, {timeout: 8000}); heartbeatFailures = 0; }
    catch (_) {
      heartbeatFailures += 1;
      if (heartbeatFailures === 3 && state.config) toast('Kết nối với AI-Launch đang bị gián đoạn. Hãy mở lại ứng dụng nếu thao tác không phản hồi.', 'error', 7000);
    }
  }

  function showConnectionError(message) {
    $('#connection-title').textContent = 'Chưa kết nối được AI-Launch';
    $('#connection-message').textContent = message;
    $('#retry-connection').hidden = false;
    $('#connection-overlay').hidden = false;
  }

  // Main navigation and project selection.
  launcherCore.addEventListener('click', () => setLauncherExpanded(!launcherDeadline));
  launcherCells.addEventListener('focusout', () => {
    if (launcherDeadline && performance.now() >= launcherDeadline) queueMicrotask(collapseExpiredLauncher);
  });
  $('#launcher-settings').addEventListener('click', () => showWorkspace(true));
  $('#back-to-launcher').addEventListener('click', () => showWorkspace(false));
  $('#launcher-projects').addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || !state.config) return;
    if (button.hasAttribute('data-add-shortcut')) {
      showWorkspace(true);
      openEditor();
      return;
    }
    const project = state.config.projects.find(item => item.id === button.dataset.shortcutId);
    if (project) runLaunch(project.launcherMode || 'terminal', project.id, button, project.defaultCommandId);
  });
  for (const [id, direction] of [['#launcher-prev', -1], ['#launcher-next', 1]]) {
    $(id).addEventListener('click', event => {
      if (event.currentTarget.getAttribute('aria-disabled') === 'true') return;
      launcherPage += direction;
      renderLauncher();
    });
  }
  $('.brand').addEventListener('click', event => { event.preventDefault(); state.view = 'all'; state.query = ''; $('#search').value = ''; render(); });
  $$('.nav-item[data-view]').forEach(button => button.addEventListener('click', () => { state.view = button.dataset.view; state.query = ''; $('#search').value = ''; render(); }));
  $('#search').addEventListener('input', event => { state.query = event.target.value; renderGrid(); });
  $('#new-project').addEventListener('click', () => state.config && openEditor());
  $('#clone-repo').addEventListener('click', openCloneDialog);
  $('#project-grid').addEventListener('click', async event => {
    const card = event.target.closest('.project-card');
    if (!card) return;
    const id = card.dataset.projectId;
    const button = event.target.closest('button[data-action]');
    try {
      if (!button) { selectProject(id); return; }
      const action = button.dataset.action;
      if (action !== 'menu') closeMenus();
      if (action === 'favorite') await toggleFavorite(id);
      else if (action === 'menu') toggleMenu(card);
      else if (action === 'launch-command') { state.chosenCommands[id] = button.dataset.commandId; await runLaunch('command', id, button); }
      else if (action === 'edit') openEditor(id);
      else if (action === 'duplicate') openEditor(id, true);
      else if (action === 'delete') deleteProject(id);
      else if (action === 'shortcut') await createShortcut(id);
    } catch (error) { toast(error.message, 'error'); }
  });
  $('#project-grid').addEventListener('keydown', event => {
    const card = event.target.closest('.project-card');
    if (!card || event.target !== card) return;
    if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); runLaunch('command', card.dataset.projectId); }
    if (event.key === ' ') { event.preventDefault(); selectProject(card.dataset.projectId); $(`[data-project-id="${CSS.escape(card.dataset.projectId)}"]`)?.focus(); }
  });
  document.addEventListener('click', event => { if (!event.target.closest('.card-menu') && !event.target.closest('.card-menu-toggle')) closeMenus(); });
  $('#selected-command').addEventListener('change', event => { state.chosenCommands[state.selectedId] = event.target.value; renderGrid(); renderPreview(); });
  $('#launch-selected').addEventListener('click', () => runLaunch('command'));
  $('#open-terminal').addEventListener('click', () => runLaunch('terminal', state.selectedId, $('#open-terminal')));
  $('#open-folder').addEventListener('click', () => runLaunch('folder', state.selectedId, $('#open-folder')));
  $('#open-editor').addEventListener('click', () => runLaunch('editor', state.selectedId, $('#open-editor')));
  $('#edit-selected').addEventListener('click', () => openEditor(state.selectedId));
  $('#copy-command').addEventListener('click', copyCommand);
  $('#shortcut-button').addEventListener('click', () => createShortcut());
  $('#diagnostics-button').addEventListener('click', diagnostics);

  // Dialog controls and forms.
  $$('.close-dialog').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
  $$('dialog').forEach(dialog => dialog.addEventListener('click', event => {
    if (event.target !== dialog || dialog.id === 'clone-dialog' && clonePending) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  }));
  $('#clone-dialog').addEventListener('cancel', event => { if (clonePending) event.preventDefault(); });
  $('#clone-url').addEventListener('input', updateClonePath);
  $('#clone-path').addEventListener('input', () => { clonePathEdited = true; });
  $('#clone-form').addEventListener('submit', submitClone);
  $('#project-form').addEventListener('submit', submitProject);
  $('#add-command').addEventListener('click', () => addCommand());
  $$('.preset-row button').forEach(button => button.addEventListener('click', () => addCommand(presets[button.dataset.preset])));
  $('#color-choices').addEventListener('click', event => { const button = event.target.closest('[data-color]'); if (button) { editor.color = button.dataset.color; renderIdentity(); } });
  $('#icon-choices').addEventListener('click', event => { const button = event.target.closest('[data-icon]'); if (button) { editor.icon = button.dataset.icon; renderIdentity(); } });
  $('#command-rows').addEventListener('click', event => {
    const button = event.target.closest('.remove-command');
    if (!button || editor.commands.length < 2) return;
    const id = button.closest('.command-row').dataset.commandId;
    syncCommandRows();
    editor.commands = editor.commands.filter(c => c.id !== id);
    if (editor.defaultCommandId === id) editor.defaultCommandId = editor.commands[0]?.id;
    renderCommandRows();
  });
  $('#delete-project').addEventListener('click', () => editor && deleteProject(editor.id));
  $('#confirm-action').addEventListener('click', async () => {
    if (!confirmCallback) return;
    const button = $('#confirm-action');
    button.disabled = true;
    try { await confirmCallback(); $('#confirm-dialog').close(); }
    catch (error) { toast(error.message, 'error', 7500); }
    finally { button.disabled = false; }
  });
  $('#confirm-dialog').addEventListener('close', () => { confirmCallback = null; });
  ['#settings-button', '#top-settings', '#environment-details'].forEach(id => $(id).addEventListener('click', openSettings));
  $('#theme-button').addEventListener('click', () => {
    openSettings();
    $('#theme-grid input:checked')?.focus({preventScroll: true});
  });
  createThemePicker();
  $('#theme-grid').addEventListener('change', event => {
    if (!event.target.matches('input[name="theme"]')) return;
    settingsTheme = themeFor(event.target.value).id;
    applyTheme(settingsTheme);
    renderThemeSelection();
  });
  $$('.theme-filter').forEach(button => button.addEventListener('click', () => {
    themeFilter = button.dataset.filter;
    renderThemeSelection();
  }));
  $('#settings-dialog').addEventListener('close', () => {
    settingsTheme = null;
    applyTheme(state.config?.settings?.theme);
  });
  ['#help-button', '#setup-help'].forEach(id => $(id).addEventListener('click', () => openDialog('#help-dialog')));
  $('#dismiss-note').addEventListener('click', () => { noteDismissed = true; $('#setup-note').hidden = true; try { localStorage.setItem('ailaunch-hide-setup', '1'); } catch (_) {} });
  $('#settings-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = $('#save-settings');
    button.disabled = true;
    $('#settings-form-error').hidden = true;
    try {
      const config = clone(state.config);
      config.settings = {...config.settings, defaultProjectPath: $('#setting-project-path').value.trim(), terminal: $('#setting-terminal').value, keepOpen: $('#setting-keepopen').checked, theme: themeFor(settingsTheme || config.settings?.theme).id};
      await saveConfig(config);
      $('#settings-dialog').close();
      toast('Đã lưu cài đặt không gian.');
    } catch (error) {
      $('#settings-form-error').textContent = error.message;
      $('#settings-form-error').hidden = false;
    }
    finally { button.disabled = false; }
  });
  $('#refresh-system').addEventListener('click', async () => {
    const button = $('#refresh-system');
    button.disabled = true;
    try { await api('refresh-system', {}); await loadState(); toast('Đã cập nhật thông tin môi trường.'); }
    catch (error) { toast(error.message, 'error'); }
    finally { button.disabled = false; }
  });
  ['#export-button', '#settings-export'].forEach(id => $(id).addEventListener('click', exportConfig));
  ['#import-button', '#settings-import'].forEach(id => $(id).addEventListener('click', () => $('#import-file').click()));
  $('#import-file').addEventListener('change', event => importConfig(event.target.files?.[0]));
  $('#quit-button').addEventListener('click', () => confirmAction({title: 'Kết thúc phiên AI-Launch?', description: 'Các terminal đã mở sẽ tiếp tục hoạt động. Cấu hình của bạn đã được lưu trên máy.', action: 'Thoát AI-Launch', callback: async () => {
    await api('quit', {});
    state.quitting = true;
    clearInterval(heartbeatTimer);
    $('#connection-title').textContent = 'Hẹn gặp ở ý tưởng tiếp theo.';
    $('#connection-message').textContent = 'AI-Launch đã đóng. Bạn có thể đóng cửa sổ này.';
    $('#retry-connection').hidden = true;
    $('#connection-overlay').hidden = false;
    setTimeout(() => window.close(), 300);
  }}));
  $('#retry-connection').addEventListener('click', async () => {
    const button = $('#retry-connection');
    button.disabled = true;
    try { await loadState(); }
    catch (error) { showConnectionError(error.message); }
    finally { button.disabled = false; }
  });

  document.addEventListener('keydown', event => {
    if (event.repeat) return;
    const editing = /INPUT|TEXTAREA|SELECT/.test(event.target.tagName) || event.target.isContentEditable;
    const dialogOpen = !!$('dialog[open]');
    if (event.key === 'Escape') {
      if ($('.card-menu')) closeMenus();
      else if (!dialogOpen && !$('#workspace').hidden) showWorkspace(false);
      else if (!dialogOpen && launcherDeadline) setLauncherExpanded(false);
      return;
    }
    if (dialogOpen || !state.config) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      if ($('#workspace').hidden) showWorkspace(true);
      $('#search').focus(); $('#search').select();
      return;
    }
    if (editing || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key.toLowerCase() === 'n') {
      event.preventDefault();
      if ($('#workspace').hidden) showWorkspace(true);
      openEditor();
    }
    if (!$('#workspace').hidden && event.key === 'Enter' && event.target.tagName !== 'BUTTON' && !event.target.closest('.project-card')) { event.preventDefault(); runLaunch('command'); }
  });

  heartbeat();
  heartbeatTimer = setInterval(heartbeat, 10000);
  loadState().catch(error => showConnectionError(error.message));
})();
