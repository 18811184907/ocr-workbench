/* 纯本地视觉演示：不上传文件，不调用模型，不写入存储。 */
const stateButtons = [...document.querySelectorAll('[data-state]')];
const tabs = [...document.querySelectorAll('[data-tab]')];
function selectTab(name) {
  const isHints = name === 'hints';
  document.querySelector('#text-panel').hidden = isHints;
  document.querySelector('#hints-panel').hidden = !isHints;
  document.querySelector('#panel-description').textContent = isHints ? '5 条核对提示 · 1 条需重点确认' : name === 'full' ? '全文 · 共 1 页' : '识别文本 · 可对照原件修正';
  tabs.forEach(button => {
    button.classList.toggle('active', button.dataset.tab === name);
    button.setAttribute('aria-selected', String(button.dataset.tab === name));
  });
  document.querySelector('.review-scroll').scrollTop = 0;
}
function selectState(state) {
  if (!['main', 'hints', 'empty', 'end'].includes(state)) state = 'main';
  const isEmpty = state === 'empty';
  document.querySelector('.workspace').hidden = isEmpty;
  document.querySelector('.empty-view').hidden = !isEmpty;
  document.querySelector('.modal-layer').hidden = state !== 'end';
  document.querySelector('[data-total]').textContent = isEmpty ? '0' : '6';
  document.querySelectorAll('[data-count]').forEach((el, index) => { el.textContent = isEmpty ? '0' : ['1', '1', '5', '1', '1'][index]; });
  document.querySelector('#end-button').disabled = isEmpty;
  stateButtons.forEach(button => button.classList.toggle('active', button.dataset.state === state));
  selectTab(state === 'hints' ? 'hints' : 'text');
}
stateButtons.forEach(button => button.addEventListener('click', () => selectState(button.dataset.state)));
tabs.forEach(button => button.addEventListener('click', () => selectTab(button.dataset.tab)));
['end-button'].forEach(id => document.getElementById(id).addEventListener('click', () => selectState('end')));
['close-dialog', 'continue-button'].forEach(id => document.getElementById(id).addEventListener('click', () => selectState('main')));
document.addEventListener('keydown', event => { if (event.key === 'Escape') selectState('main'); });
document.querySelectorAll('.check-items input').forEach(input => input.addEventListener('change', () => {
  document.querySelector('#check-count').textContent = `已勾选 ${document.querySelectorAll('.check-items input:checked').length}/6`;
}));
selectState(new URLSearchParams(location.search).get('state') || 'main');
