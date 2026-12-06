(() => {
  const get = id => document.getElementById(id);
  const effects = window.MOTION_EFFECTS;
  const frame = get('preview');
  const duration = get('duration');
  const ease = get('ease');
  const accent = get('accent');
  const source = get('source');
  const list = get('effects');
  const defaultAccent = '#c4afff';
  let effect = effects[0];
  let manualColor = false;

  function updateSource() {
    const color = manualColor ? '; --wm-accent: ' + accent.value : '';
    const style = ' style="--wm-duration: ' + duration.value + 'ms; --wm-ease: ' + ease.value + color + '"';
    source.value = effect.snippet.replace('<section data-wm="' + effect.key + '"', '<section data-wm="' + effect.key + '"' + style);
    get('duration-label').value = duration.value + ' ms';
    get('color-label').value = manualColor ? accent.value.toUpperCase() : '跟随页面主题';
    get('copy-state').textContent = '';
  }

  function renderPreview() {
    const snippets = get('reduce').checked
      ? source.value.replaceAll('@media (prefers-reduced-motion: reduce)', '@media all')
      : source.value;
    frame.title = effect.name + ' · 实时预览';
    frame.srcdoc = window.MOTION_DOCUMENT.replace('<!-- COMPONENT -->', () => snippets);
  }

  function applyParameters(event) {
    if (event.target === accent) manualColor = true;
    updateSource();
    frame.contentWindow.postMessage({
      type: 'motion-parameters',
      duration: duration.value + 'ms',
      ease: ease.value,
      color: manualColor ? accent.value : '',
      replay: event.type === 'change' && event.target !== accent
    }, '*');
  }

  function reset() {
    duration.value = effect.duration;
    ease.selectedIndex = 0;
    accent.value = defaultAccent;
    manualColor = false;
    updateSource();
    renderPreview();
  }

  function choose(next) {
    effect = next;
    for (const button of list.children) button.setAttribute('aria-pressed', String(button.dataset.key === effect.key));
    get('effect-name').textContent = effect.name;
    get('category').textContent = effect.group + ' / ' + effect.kind;
    get('hint').textContent = effect.hint;
    get('sample').href = effect.path;
    reset();
  }

  function filter() {
    const visible = effects.filter(item => !get('group').value || item.group === get('group').value);
    list.replaceChildren();
    for (const item of visible) {
      const button = document.createElement('button');
      const icon = document.createElement('span');
      button.type = 'button';
      button.dataset.key = item.key;
      button.setAttribute('aria-pressed', String(item === effect));
      icon.className = 'effect-icon';
      icon.setAttribute('aria-hidden', 'true');
      icon.textContent = item.icon;
      button.append(icon, item.name);
      button.addEventListener('click', () => choose(item));
      list.append(button);
    }
    list.scrollTop = 0;
    get('count').textContent = visible.length + ' 款可选';
    if (!visible.includes(effect)) choose(visible[0]);
  }

  function showCode(open) {
    get('source-block').hidden = !open;
    get('show-code').setAttribute('aria-expanded', String(open));
    get('show-code').textContent = open ? '收起代码' : '查看代码';
  }

  async function copyCode() {
    const status = get('copy-state');
    const code = source.value;
    try {
      await navigator.clipboard.writeText(code);
      status.textContent = '已复制，可粘贴到页面。';
      return;
    } catch {
      showCode(true);
      source.focus();
      source.select();
      try {
        if (document.execCommand('copy')) {
          status.textContent = '已复制，可粘贴到页面。';
          return;
        }
      } catch {
        // 浏览器停用自动复制时，保留选区供用户手动操作。
      }
      status.textContent = '代码已选中，请按 Ctrl+C 或 ⌘C 复制。';
      source.scrollIntoView({ block: 'nearest' });
    }
  }

  get('total').textContent = effects.length;
  for (const group of new Set(effects.map(item => item.group))) get('group').add(new Option(group, group));
  get('group').addEventListener('change', filter);
  get('reset').addEventListener('click', reset);
  get('replay').addEventListener('click', renderPreview);
  get('reduce').addEventListener('change', renderPreview);
  get('show-code').addEventListener('click', () => showCode(get('source-block').hidden));
  get('copy').addEventListener('click', copyCode);
  duration.addEventListener('input', applyParameters);
  duration.addEventListener('change', applyParameters);
  accent.addEventListener('input', applyParameters);
  ease.addEventListener('change', applyParameters);

  filter();
  choose(effect);
})();
