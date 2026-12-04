'use strict';
const $ = id => document.getElementById(id);
const KEY = 'deutsch-flashcards-v1';
let cards = [], editing = null, queue = [], flipped = false, total = 0, mastered = 0;
const notify = message => { $('status').textContent = message; };
function validCard(card) { return card && typeof card.front === 'string' && typeof card.back === 'string' && card.front.trim() && card.back.trim() && card.front.length <= 2000 && card.back.length <= 2000; }
try {
  const saved = JSON.parse(localStorage.getItem(KEY) || '[]');
  if (!Array.isArray(saved) || !saved.every(validCard)) throw new Error('Invalid saved cards');
  cards = saved.map(c => ({id: makeId(), front:c.front, back:c.back}));
} catch { notify('Saved cards could not be loaded. Your browser may block storage, or the saved data may be damaged.'); }
function makeId() { return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`; }
function save(next) {
  try { localStorage.setItem(KEY, JSON.stringify(next)); cards = next; render(); return true; }
  catch { notify('Could not save: browser storage is unavailable or full. Export your current cards before closing.'); return false; }
}
function render() {
  $('count').textContent = cards.length;
  $('cards').replaceChildren();
  const query = $('search').value.toLocaleLowerCase();
  const filtered = cards.filter(c => `${c.front}\n${c.back}`.toLocaleLowerCase().includes(query));
  if (!filtered.length) {
    const empty = document.createElement('p'); empty.className = 'empty';
    empty.textContent = cards.length ? 'No matching cards. Try another search.' : 'Your first word is the beginning. Add a card to start your collection.';
    $('cards').append(empty);
  }
  for (const card of filtered) {
    const entry = document.createElement('article'); entry.className = 'entry';
    const front = document.createElement('h3'); front.textContent = card.front;
    const back = document.createElement('p'); back.textContent = card.back;
    const actions = document.createElement('div'); actions.className = 'entry-actions';
    const edit = document.createElement('button'); edit.textContent = 'Edit';
    edit.onclick = () => { editing = card.id; $('front').value = card.front; $('back').value = card.back; $('formHeading').textContent = 'Edit flashcard'; $('saveButton').textContent = 'Save changes'; $('cancelEdit').hidden = false; $('front').focus(); };
    const remove = document.createElement('button'); remove.textContent = 'Delete';
    remove.onclick = () => { if (confirm('Delete this flashcard?') && save(cards.filter(c => c.id !== card.id))) { if(editing === card.id) resetForm(); notify('Card deleted.'); } };
    actions.append(edit, remove); entry.append(front,back,actions); $('cards').append(entry);
  }
}
function resetForm() { editing = null; $('cardForm').reset(); $('formHeading').textContent = 'Add a flashcard'; $('saveButton').textContent = '+ Add card'; $('cancelEdit').hidden = true; }
$('cardForm').onsubmit = event => {
  event.preventDefault(); const front = $('front').value.trim(), back = $('back').value.trim();
  if (!front || !back) { notify('Please enter both sides of your card.'); return; }
  const card = {id:editing || makeId(),front,back};
  if (save(editing ? cards.map(c => c.id === editing ? card : c) : [...cards,card])) { notify(editing ? 'Card updated.' : 'Card added. Keep going!'); resetForm(); $('front').focus(); }
};
$('cancelEdit').onclick = resetForm;
$('search').oninput = render;
function showTab(review) {
  $('library').hidden = review; $('review').hidden = !review;
  $('libraryTab').classList.toggle('active',!review); $('reviewTab').classList.toggle('active',review);
  notify(''); if (review) startReview();
}
$('libraryTab').onclick = () => showTab(false);
$('reviewTab').onclick = $('startReview').onclick = () => showTab(true);
function startReview() {
  queue = [...cards]; for (let i=queue.length-1;i>0;i--) { const j=Math.floor(Math.random()*(i+1)); [queue[i],queue[j]]=[queue[j],queue[i]]; }
  total = queue.length; mastered = 0; flipped = false; renderReview();
}
function renderReview() {
  const card = queue[0];
  $('progress').textContent = `${mastered} / ${total} learned`;
  $('reviewActions').hidden = !card; $('flashcard').disabled = !card;
  $('sideLabel').textContent = card ? (flipped ? 'BACK · ANSWER' : 'FRONT · QUESTION') : 'ALL SET';
  $('cardText').textContent = card ? (flipped ? card.back : card.front) : total ? 'Session complete. Schön gemacht!' : 'Add your first card to begin.';
  $('reviewHint').textContent = card ? 'Recall the answer, then flip the card. Cards marked “Practice again” return later in this session.' : total ? 'Restart whenever you want another round.' : 'Go to My cards to build your collection.';
  document.querySelector('.flipHint').hidden = !card;
  $('again').disabled = $('known').disabled = !flipped;
}
$('flashcard').onclick = () => { if(queue.length) { flipped = !flipped; renderReview(); } };
$('again').onclick = () => { if (!flipped || !queue.length) return; queue.push(queue.shift()); flipped=false; renderReview(); };
$('known').onclick = () => { if (!flipped || !queue.length) return; queue.shift(); mastered++; flipped=false; renderReview(); };
$('restart').onclick = startReview;
$('export').onclick = () => {
  const blob = new Blob([JSON.stringify({version:1,cards},null,2)],{type:'application/json'});
  const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href=url; link.download='deutsch-flashcards.json'; link.click(); setTimeout(()=>URL.revokeObjectURL(url),1000); notify('Cards exported. Keep the file as your backup.');
};
$('import').onclick = () => $('importFile').click();
$('importFile').onchange = async event => {
  const file = event.target.files[0]; if (!file) return;
  try {
    if (file.size > 5*1024*1024) throw new Error('File is too large (maximum 5 MB).');
    const data = JSON.parse(await file.text()); const incoming = Array.isArray(data) ? data : data.cards;
    if (!Array.isArray(incoming) || !incoming.every(validCard)) throw new Error('Choose a flashcard JSON export with valid front and back text.');
    const seen = new Set(cards.map(c=>JSON.stringify([c.front,c.back]))); const additions=[];
    for (const c of incoming) { const front=c.front.trim(),back=c.back.trim(), key=JSON.stringify([front,back]); if (!seen.has(key)) { seen.add(key); additions.push({id:makeId(),front,back}); } }
    if(save([...cards,...additions])) notify(`Imported ${additions.length} cards. Duplicates skipped; existing cards kept.`);
  } catch(error) { notify(`Import failed: ${error.message}`); }
  event.target.value='';
};
render();
