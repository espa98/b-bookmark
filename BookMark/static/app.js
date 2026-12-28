const $ = s => document.querySelector(s)
const icons = {
  menu: 'M4 6h16M4 12h16M4 18h16',
  plus: 'M12 5v14M5 12h14',
  rss: 'M4 5a15 15 0 0115 15M4 11a9 9 0 019 9M5 18a1 1 0 100 2 1 1 0 000-2',
  save: 'M6 3h12a1 1 0 011 1v17l-7-5-7 5V4a1 1 0 011-1Z',
  list: 'M3 5h3v3H3zM10 6h11M10 12h11M10 18h11M3 11h3v3H3zM3 17h3v3H3z',
  search: 'M18 10a8 8 0 11-16 0 8 8 0 0116 0M16 16l6 6',
  arrow: 'M6 18L18 6M7 6h11v11'
}
const icon = k => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[k]}"/></svg>`
const esc = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const date = t => new Date(t * 1000).toLocaleDateString('ko-KR')
const dialog = $('dialog')
// 키는 store.py의 BOARDS와 같아야 한다.
const boards = {
  talk: ['북토크', '작가와 독자가 책을 두고 나눈 이야기와 다가오는 북토크 소식을 만나 보세요.', '아직 올라온 북토크가 없어요. 첫 북토크 소식이나 후기를 가져와 주세요.'],
  author: ['작가만남', '작가를 직접 만난 후기와 만남 일정을 만나 보세요.', '아직 올라온 작가만남이 없어요. 첫 만남 소식이나 후기를 가져와 주세요.'],
  club: ['독서모임', '함께 읽는 사람들의 모임 기록과 모집 소식을 만나 보세요.', '아직 올라온 독서모임이 없어요. 첫 모임 소식이나 기록을 가져와 주세요.'],
  curation: ['큐레이션', '주제를 정해 골라 담은 책 이야기를 만나 보세요.', '아직 올라온 큐레이션이 없어요. 첫 추천 목록을 가져와 주세요.'],
  craft: ['창작체험', '책 관련 체험 행사 소식을 만나 보세요.', '아직 올라온 창작체험이 없어요. 첫 체험 소식이나 후기를 가져와 주세요.']
}

// 저장한 글의 분류. 메뉴에 '기타'를 더한 것이다.
const folderNames = {...Object.fromEntries(Object.entries(boards).map(([k, [n]]) => [k, n])), etc: '기타'}
// 분류를 고르기 전에 저장한 글은 원래 속한 메뉴에 둔다.
function folderOf(p) { return folderNames[p.folder] ? p.folder : (p.boards || []).find(k => boards[k]) || 'etc' }

let account = {user: null, providers: [], blogs: []}
let tab = 'posts', manage = null, data = null, failed = false, current = []
// 로그인하면 내 서재를 먼저 보여준다.
let shelf = {posts: [], blogs: []}, scope = 'mine'
const onShelf = () => !!account.user && scope === 'mine'
// 로그인하지 않으면 저장한 글을 이 브라우저에 둔다.
let saved = {}
const savedKey = () => account.user ? 'bookmarkSaved:' + account.id : 'bookmarkSaved'
function loadSaved() {
  saved = {}
  try { saved = JSON.parse(localStorage[savedKey()] || '{}') } catch {}
  // 연결한 로그인으로 저장해 둔 글도 함께 보이게 옮긴다.
  for (const {id} of account.logins || []) {
    const key = 'bookmarkSaved:' + id
    if (id === account.id || !localStorage[key]) continue
    try {
      saved = {...JSON.parse(localStorage[key]), ...saved}
      localStorage[savedKey()] = JSON.stringify(saved)
      delete localStorage[key]
    } catch {}
  }
}
loadSaved()
// 이 기기에 남은 저장 글을 지운다.
function forget(link) {
  try {
    const kept = JSON.parse(localStorage[savedKey()] || '{}')
    delete kept[link]
    localStorage[savedKey()] = JSON.stringify(kept)
  } catch {}
}
// 로그인하면 저장한 글은 서버에 두어 어느 기기에서나 같게 보인다.
let synced = null, syncing = null
// 지금까지 저장·해제한 횟수와, 아직 서버의 답을 받지 못한 수.
let writes = 0, sending = 0
// 새로고침이 겹쳐도 같은 글을 두 번 올리지 않도록 한 번에 하나만 맞춘다.
const syncSaved = () => syncing ||= pullSaved().finally(() => syncing = null)
async function pullSaved() {
  const at = writes
  const r = await fetch('/api/saved').catch(() => ({}))
  const items = r.ok && (await r.json()).items
  // 잠깐 받지 못했으면 보던 목록을 그대로 둔다.
  if (!items && synced === account.id) return
  // 저장을 보내는 중에 받은 목록은 그 저장이 빠져 있을 수 있어 버린다.
  if (synced === account.id && (sending || at !== writes)) return
  loadSaved()
  if (!items) return
  const server = Object.fromEntries(items.map(p => [p.link, p]))
  // 서버에 두기 전에 이 기기에 저장해 둔 글을 옮긴다. 올리지 못한 글은 기기에 남겨 다음에 다시 올린다.
  for (const p of Object.values(saved)) {
    if (!server[p.link]) {
      const folder = folderOf(p)
      server[p.link] = {...p, folder}
      try { await post('/api/saved', {link: p.link, folder}) } catch { continue }
    }
    forget(p.link)
  }
  saved = server
  synced = account.id
}
// 화면을 켜 둔 채로도 다른 기기의 저장이 보이게 저장 글만 자주 확인한다.
async function poll() {
  if (!account.user || document.visibilityState === 'hidden') return
  const before = JSON.stringify(saved)
  await syncSaved()
  // 바뀐 것이 없으면 다시 그리지 않아, 보던 화면이 깜빡이지 않는다.
  if (JSON.stringify(saved) !== before) render()
}

document.querySelectorAll('[data-icon]').forEach(e => e.outerHTML = icon(e.dataset.icon))

// 저장해 둔 예전 글에는 boards가 없을 수 있다.
const menuTags = list => (list || []).filter(k => boards[k]).map(k => `<span class="tag">${boards[k][0]}</span>`).join('')
function postRow(p, i) {
  return `<article class="row"><a target="_blank" rel="noopener" data-post href="${esc(p.link)}">
    <div class="meta"><span class="avatar" aria-hidden="true">${esc([...p.name][0] || '책')}</span>${esc(p.name)}<small>· ${date(p.published)}</small>${p.sponsored ? '<span class="tag">협찬 표시 있음</span>' : ''}${menuTags(p.boards)}</div>
    <h2>${esc(p.title)}${icon('arrow')}</h2><p>${esc(p.summary)}</p></a>
    ${tab === 'saved' ? `<button type="button" class="line refile" data-refile="${i}">${folderNames[folderOf(p)]} ▾</button>` : ''}<button data-save="${i}" class="save ${saved[p.link] ? 'saved' : ''}" aria-pressed="${!!saved[p.link]}" aria-label="글 저장">${icon('save')}</button></article>`
}
function keepButton(b) {
  if (!account.user || !b.id) return ''
  return shelf.blogs.some(k => k.id === b.id)
    ? `<button class="line" data-drop="${b.id}">서재에서 빼기</button>` : `<button class="solid" data-keep="${b.id}">서재에 담기</button>`
}
function blogRow(b) {
  return `<article class="row blog"><a target="_blank" rel="noopener" href="${esc(b.home)}"><b>${esc(b.name)}</b></a>${menuTags(b.boards)}<span class="meta"><small>${b.total}편${b.latest ? ` · 최근 글 ${date(b.latest)}` : ''}${b.held ? ' · 운영자가 내림' : b.status === 'pending' ? ' · 내 서재에만' : ''}</small></span>${b.id && b.status === 'public' ? `<button class="line" data-hide="${b.id}">내리기</button>` : ''}${b.id && b.held ? `<button class="line" data-show="${b.id}">다시 공개</button>` : ''}${b.id && b.status ? `<button class="line" data-edit="${b.id}">메뉴 수정</button>` : ''}${b.status && b.status !== 'public' ? '' : keepButton(b)}${b.id && b.status ? `<button class="line" data-block="${b.id}">차단</button>` : ''}</article>`
}
const providers = {google: '구글', kakao: '카카오', naver: '네이버'}
// 로그인 창의 내용. 로그인 전에는 쓸 수 있는 로그인 단추만 보여준다.
// 로그인한 곳마다 둥근 아이콘 하나. 누르면 연결하고, 연결된 것을 다시 누르면 해제한다.
function connectView(me) {
  const logins = me.logins || []
  const icon = p => `<img src="/static/${p}.svg" alt="${providers[p]}">`
  const cell = (button, state) => `<div class="link">${button}<small>${state}</small></div>`
  const cells = Object.keys(providers).flatMap(p => {
    const mine = logins.filter(i => i.provider === p)
    if (mine.length) return mine.map(i => i.main ? cell(`<span class="sns">${icon(p)}</span>`, '기본')
      : cell(`<button class="sns" data-unlink="${i.id}" title="${providers[p]} 연결 해제">${icon(p)}</button>`, '연결'))
    if (p === me.user) return [cell(`<span class="sns">${icon(p)}</span>`, '기본')]
    return me.providers.includes(p) ? [cell(`<a class="sns" href="/login/${p}?link=1" title="${providers[p]} 연결">${icon(p)}</a>`, '')] : []
  })
  return `<div class="link-head"><h3>로그인 연결</h3><p>아이콘을 누르면 연결되고, 연결된 아이콘을 다시 누르면 해제돼요.</p></div>
    <div class="links">${cells.join('')}</div>`
}
function accountView(me) {
  if (me.pending) {
    const {provider, shelf, blogs, feedback} = me.pending
    return `<p><b>${providers[provider]} 계정을 지금 계정에 연결할까요?</b></p>
    <p>그 계정의 서재 ${shelf}곳, 내 블로그 ${blogs}곳, 의견 ${feedback}건이 지금 계정으로 합쳐져요. 연결을 해제해도 다시 나뉘지 않아요.</p>
    <p>여럿이 쓰는 PC라면 내 계정이 맞는지 꼭 확인해 주세요.</p>
    <button class="solid wide" data-link="confirm">연결하기</button><button class="line" data-link="cancel">취소</button>`
  }
  const add = '<button type="button" class="solid" data-pop="add">블로그 추가</button>'
  if (me.user) return `<p>${providers[me.user]} 계정으로 로그인했어요.</p>
    ${me.blogs.map(b => `<div class="mine"><a target="_blank" rel="noopener" href="${esc(b.home)}"><b>${esc(b.name)}</b> (${esc(b.home)})</a>${b.status === 'pending' ? '<small>내 서재에만</small>' : ''}<button class="line push" data-mine-edit="${b.id}">메뉴 수정</button><button class="line" data-mine-delete="${b.id}">내리기</button></div>`).join('')}
    ${(me.unverified || []).map(b => `<div class="mine"><a target="_blank" rel="noopener" href="${esc(b.home)}"><b>${esc(b.name)}</b> (${esc(b.home)})</a><small>확인 전</small><button class="line push" data-claim="${b.id}">주인 확인</button></div><p id="claim-${b.id}" role="status"></p>`).join('')}
    <form id="claim"><p>등록한 블로그의 주인임을 확인하면 여기서 관리할 수 있어요.</p>${me.blogs.length ? '' : '<p>아직 등록하지 않았다면 먼저 등록해 주세요.</p>'}<div class="address"><label><input name="url" required maxlength="2048" placeholder="내 블로그 주소" aria-label="내 블로그 주소"></label>${add}</div><p id="phrase" role="status"></p><button class="solid wide">확인 문구 받기</button></form>
    ${connectView(me)}
    <div class="pair"><button class="line wide" id="user-logout">로그아웃</button><button type="button" class="line wide" data-pop="feedback">${me.news ? '의견 · 새 답변' : '의견'}</button></div>
    <button type="button" class="leave" data-leave="ask">회원 탈퇴</button>`
  return me.providers.map(p => `<a class="login ${p}" href="/login/${p}">${providers[p]}로 로그인</a>`).join('')
}
// 탈퇴는 되돌릴 수 없으므로 지워지는 것을 보여주고 한 번 더 누르게 한다.
function leaveView(me) {
  return `<p><b>정말 탈퇴할까요? 되돌릴 수 없어요.</b></p>
    <p>내 서재, 남긴 의견과 답변, 로그인 연결, 저장한 글이 지워져요.</p>
    ${me.blogs.length ? '<label class="choice"><input type="checkbox" id="leave-blogs">내 블로그도 모음에서 내리기</label><p>체크하지 않으면 블로그와 글은 모음에 남고, 내 계정과의 관계만 지워져요.</p>' : ''}
    <button class="solid wide" data-leave="do">탈퇴하기</button><button class="line wide" data-leave="cancel">취소</button>`
}
const kinds = {request: '요청', bug: '오류', etc: '기타'}
const states = {new: '접수', reviewing: '검토 중', done: '반영', hold: '보류'}
// 작성자에게는 답변과 삭제를, 운영자에게는 답변 칸을 보여준다.
function feedbackList(items, operator) {
  return items.map(i => `<article class="note"><p class="meta"><span class="tag">${kinds[i.kind]}</span><span class="tag">${states[i.status]}</span><small>${date(i.created)}${operator ? ` · ${providers[i.from]}` : ''}</small></p>
    <p class="text">${esc(i.body)}</p>${operator
    ? `<select aria-label="처리 상태">${Object.entries(states).map(([k, n]) => `<option value="${k}"${k === i.status ? ' selected' : ''}>${n}</option>`).join('')}</select>
      <textarea maxlength="1000" rows="3" placeholder="답변" aria-label="답변">${esc(i.reply)}</textarea><button class="line" data-feedback-answer="${i.id}">답변 저장</button>`
    : `${i.reply ? `<p class="text answer"><b>답변</b> ${esc(i.reply)}</p>` : ''}<button class="line" data-feedback-delete="${i.id}">삭제</button>`}</article>`).join('')
}
// p가 있으면 저장하고 없으면 뺀다.
function setSaved(link, p) {
  const before = saved[link]
  if (p) saved[link] = p
  else delete saved[link]
  render()
  if (account.user && !p) forget(link)
  if (account.user) writes++, sending++
  if (account.user) return post(p ? '/api/saved' : '/api/saved/delete', p ? {link, folder: p.folder} : {link}).catch(e => {
    // 서버에 남기지 못하면 화면도 되돌려, 다른 기기와 다르게 보이지 않게 한다.
    if (before) saved[link] = before
    else delete saved[link]
    $('#notice').textContent = e.message
    render()
  }).finally(() => sending--)
  try { localStorage[savedKey()] = JSON.stringify(saved) } catch {}
}
// 분류를 고르고 있는 글.
let filing = null
// 저장한 글에서 보고 있는 분류. 빈 값은 전체.
let folder = ''
function openFolder(p) {
  filing = p
  open('folder')
  // 지금 분류(저장 전이면 글이 속한 메뉴)를 맨 앞에 둔다.
  const now = folderOf(p)
  $('#folder-choices').innerHTML = [now, ...Object.keys(folderNames).filter(k => k !== now)]
    .map(k => `<button type="button" class="${k === now ? 'solid' : 'line'} wide" data-file="${k}" aria-pressed="${k === now}">${folderNames[k]}</button>`).join('')
}
function file(name) {
  dialog.close()
  setSaved(filing.link, {...filing, folder: name})
}
function render() {
  const q = $('#query').value.trim().toLowerCase()
  document.querySelectorAll('[data-tab]').forEach(e => e.classList.toggle('on', e.dataset.tab === tab))
  const board = boards[tab]
  $('#board').hidden = !board
  $('#intro').textContent = board ? `${board[0]} 글을 한곳에 모았어요.` : '책을 읽고 쓴 개인 블로그의 글을 한곳에 모았어요.'
  document.querySelectorAll('[data-caption]').forEach(e => e.textContent = board ? e.dataset.caption.replace('{}', board[0]) : e.dataset.default)
  if (board) { $('#board h2').textContent = board[0]; $('#board p').textContent = board[1] }
  document.querySelectorAll('[data-scope]').forEach(e => e.classList.toggle('on', e.dataset.scope === scope))
  const view = onShelf() ? shelf : data
  $('#folders').hidden = tab !== 'saved'
  $('#folders').innerHTML = [['', '전체'], ...Object.entries(folderNames)]
    .map(([k, n]) => `<button type="button" class="line${k === folder ? ' on' : ''}" aria-pressed="${k === folder}" data-filter="${k}">${n}</button>`).join('')
  const source = tab === 'saved' ? Object.values(saved).reverse().filter(p => !folder || folderOf(p) === folder) : !data ? []
    : board ? view.posts.filter(p => p.boards.includes(tab)) : tab === 'blogs' && manage && !onShelf() ? manage : view[tab]
  current = source.filter(p => [p.name, p.title, p.summary].join(' ').toLowerCase().includes(q))
  const empty = tab !== 'saved' && !data ? (failed ? '글을 불러오지 못했어요. 잠시 후 다시 열어 주세요.' : '불러오는 중…')
    : q ? '검색 결과가 없어요.'
    : tab === 'saved' && folder ? '이 분류에 저장한 글이 없어요.'
    : tab === 'saved' ? '글 오른쪽의 저장 단추를 누르면 여기에 모여요.'
    : onShelf() ? '내 서재에 아직 글이 없어요. 전체 모음에서 블로그를 담거나 주소로 추가해 주세요.'
    : board ? board[2]
    : '아직 등록된 블로그가 없어요. 첫 블로그를 등록해 주세요.'
  $('#list').innerHTML = current.map(tab === 'blogs' ? blogRow : postRow).join('') || `<p class="empty">${empty}</p>`
}
async function refresh() {
  try {
    const r = await fetch('/api/feed')
    if (r.status === 401) return location.reload?.()
    if (!r.ok) throw Error()
    data = await r.json(); failed = false
    // 운영자가 아니면 401(로그인 가능) 또는 403이 오고, 그때는 수정 단추를 보이지 않는다.
    const m = await fetch('/api/manage').catch(() => ({}))
    const mine = m.ok ? await m.json() : null
    manage = mine && mine.blogs
    const button = $('#operator')
    button.hidden = !(m.status === 401 || mine?.session)
    button.textContent = mine ? '로그아웃' : '운영자 로그인'
    $('#members').hidden = !manage
    const who = await fetch('/api/me').catch(() => ({}))
    if (who.ok) account = {user: null, providers: [], blogs: [], ...await who.json()}
    $('#account').hidden = !(account.user || account.providers.length)
    if (account.user) await syncSaved()
    else loadSaved()
    $('#scope').hidden = !account.user
    // 의견은 내 블로그 창 안에 있으므로, 새 답변은 메뉴의 내 블로그에 알린다.
    $('#account').textContent = account.news ? '내 블로그 · 새 답변' : '내 블로그'
    if (account.user) {
      const kept = await fetch('/api/shelf')
      if (kept.ok) shelf = await kept.json()
    }
  } catch { failed = true }
  render()
}
async function post(url, body) {
  let r
  try {
    r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
  } catch { throw Error('서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.') }
  const result = await r.json().catch(() => ({}))
  if (!r.ok) throw Error(result.error || '요청을 처리하지 못했어요.')
  return result
}
function openLogin() {
  open('login')
  const form = $('#login-form')
  form.onsubmit = e => {
    e.preventDefault()
    submit(form, '확인하는 중…', async () => {
      await post('/api/login', {password: form.password.value})
      dialog.close()
      await refresh()
    })
  }
}
async function operatorClick() {
  if (!manage) return openLogin()
  try { await post('/api/logout', {}); await refresh() } catch (e) { $('#notice').textContent = e.message }
}
function openAccount() {
  open('account-view')
  $('#account-body').innerHTML = accountView(account)
  const form = $('#claim')
  if (!form) return
  let found = null
  form.onsubmit = e => {
    e.preventDefault()
    submit(form, '확인하는 중…', async () => {
      if (!found) {
        found = await post('/api/my/claim', {url: form.url.value})
        // 단추의 원래 글자는 submit이 되돌리므로 끝난 뒤에 바꾼다.
        $('#phrase').textContent = `${found.name}에 '${found.phrase}'를 제목이나 첫 줄에 넣은 글을 발행한 뒤 확인을 눌러 주세요. 확인되면 그 글은 지워도 돼요.`
        setTimeout(() => form.querySelector('button').textContent = '글을 올렸어요. 확인')
        return
      }
      await post(`/api/my/${found.id}/verify`, {})
      await refresh(); openAccount()
    })
  }
}
async function change(url, button) {
  button.disabled = true
  $('#notice').textContent = ''
  try { await post(url, {}); await refresh() } catch (e) { $('#notice').textContent = e.message }
  button.disabled = false
}
function openShelfAdd() {
  open('shelf-add')
  const form = $('#shelf-form')
  form.onsubmit = e => {
    e.preventDefault()
    submit(form, 'RSS를 찾는 중…', async () => {
      const r = await post('/api/shelf', {url: form.url.value})
      if (form.isConnected) dialog.close()
      $('#notice').textContent = `${r.name} 블로그를 내 서재에 담았어요.`
      scope = 'mine'; await refresh()
    })
  }
}
async function showFeedback() {
  const load = async url => {
    const r = await fetch(url)
    if (!r.ok) throw Error('의견을 불러오지 못했어요.')
    return (await r.json()).items
  }
  try {
    $('#feedback-list').innerHTML = feedbackList(await load('/api/feedback')) || '<p class="empty">아직 남긴 의견이 없어요.</p>'
    // manage는 운영자에게만 있다.
    $('#feedback-operator').hidden = !manage
    if (!manage) return
    const all = await load('/api/manage/feedback')
    $('#feedback-operator h3').textContent = `받은 의견 · 답변 전 ${all.filter(i => !i.reply).length}건`
    $('#feedback-all').innerHTML = feedbackList(all, true)
  } catch (e) { $('#status').textContent = e.message }
}
async function removeFeedback(id, button) {
  // 되돌릴 수 없으므로 한 번 더 눌러야 지운다.
  if (!button.dataset.sure) {
    button.dataset.sure = '1'
    return button.textContent = '정말 지울까요?'
  }
  button.disabled = true
  try { await post(`/api/feedback/${id}/delete`, {}); await showFeedback() }
  catch (e) { $('#status').textContent = e.message; button.disabled = false }
}
async function answerFeedback(id, button) {
  const note = button.closest('.note')
  button.disabled = true
  try {
    await post(`/api/manage/feedback/${id}`, {status: note.querySelector('select').value, reply: note.querySelector('textarea').value})
    await showFeedback()
  } catch (e) { $('#status').textContent = e.message; button.disabled = false }
}
async function openFeedback() {
  open('feedback')
  const form = $('#feedback-form')
  form.onsubmit = e => {
    e.preventDefault()
    submit(form, '보내는 중…', async () => {
      await post('/api/feedback', {kind: form.kind.value, body: form.body.value})
      form.reset()
      await showFeedback()
    })
  }
  await showFeedback()
  if (!account.news) return
  try { await post('/api/feedback/seen', {}) } catch { return }
  account.news = false
  $('#account').textContent = '내 블로그'
}
// 연결하기, 취소, 연결 해제. 끝나면 로그인 창을 다시 그린다.
async function changeLink(url, body, button) {
  button.disabled = true
  try { await post(url, body); await refresh(); openAccount() }
  catch (e) { $('#status').textContent = e.message; button.disabled = false }
}
// 목록의 블로그는 주소를 넣지 않고 확인한다. 첫 번째는 문구를 받고, 두 번째는 글을 확인한다.
async function claimListed(id, button) {
  button.disabled = true
  $('#status').textContent = ''
  try {
    if (!button.dataset.ready) {
      const found = await post(`/api/my/${id}/claim`, {})
      $(`#claim-${id}`).textContent = `${found.name}에 '${found.phrase}'를 제목이나 첫 줄에 넣은 글을 발행한 뒤 확인을 눌러 주세요. 확인되면 그 글은 지워도 돼요.`
      button.dataset.ready = '1'
      button.textContent = '글을 올렸어요. 확인'
    } else {
      await post(`/api/my/${id}/verify`, {})
      await refresh(); openAccount()
    }
  } catch (e) { $('#status').textContent = e.message }
  button.disabled = false
}
async function removeMine(id, button) {
  // 되돌릴 수 없으므로 한 번 더 눌러야 지운다.
  if (!button.dataset.sure) {
    button.dataset.sure = '1'
    return button.textContent = '정말 내릴까요? 모은 글이 지워져요'
  }
  button.disabled = true
  try {
    await post(`/api/my/${id}/delete`, {})
    await refresh(); openAccount()
  } catch (e) { $('#status').textContent = e.message; button.disabled = false }
}
async function leave(step, button) {
  if (step === 'ask') return $('#account-body').innerHTML = leaveView(account)
  if (step === 'cancel') return openAccount()
  button.disabled = true
  try {
    await post('/api/user/leave', {confirm: true, blogs: !!$('#leave-blogs')?.checked})
    for (const id of [account.id, ...(account.logins || []).map(i => i.id)]) delete localStorage['bookmarkSaved:' + id]
    location.reload?.()
  } catch (e) { $('#status').textContent = e.message; button.disabled = false }
}
async function logout() {
  try {
    await post('/api/user/logout', {})
    // 서버가 로그인 화면을 주도록 새로 연다.
    location.reload?.()
  } catch (e) { $('#status').textContent = e.message }
}
function countClick(link) {
  // 원본으로 바로 이동하고, 한 번 방문한 동안 글마다 한 번만 센다.
  const key = 'clicked:' + link
  try { if (sessionStorage[key]) return; sessionStorage[key] = 1 } catch {}
  fetch('/api/click', {method: 'POST', keepalive: true, headers: {'Content-Type': 'application/json'}, body: JSON.stringify({link})}).catch(() => {})
}
// 원본이 삭제된 글은 알리고 최신 글과 저장한 글에서 지운다.
async function checkGone(link) {
  try { if (!(await post('/api/check', {link})).gone) return } catch { return }
  const all = [...(data?.posts || []), ...shelf.posts, ...Object.values(saved)]
  const title = all.find(p => p.link === link)?.title
  open('gone')
  $('#gone-message').textContent = `${title ? `‘${title}’ 글은` : '이 글은'} 원 블로그에서 삭제되었어요. BookMark에서도 삭제됩니다!`
  for (const view of [data, shelf]) if (view?.posts) view.posts = view.posts.filter(p => p.link !== link)
  setSaved(link)
}
function open(name) {
  $('#status').textContent = ''
  $('#content').replaceChildren($('#' + name).content.cloneNode(true))
  if (!dialog.open) dialog.showModal()
}
async function submit(form, busy, work) {
  const button = form.querySelector('button:not([type])'), label = button.textContent
  $('#status').textContent = ''
  button.disabled = true; button.textContent = busy
  try { await work() } catch (e) { if (form.isConnected) $('#status').textContent = e.message }
  button.disabled = false; button.textContent = label
}
function openRss() {
  const board = boards[tab] ? tab : ''
  open('rss')
  if (board) {
    $('#content h2').textContent = boards[board][0] + ' RSS 구독'
    $('#content p').textContent = boards[board][0] + ' 새 글을 RSS 리더나 팀 채널에서 받아 보세요.'
  }
  const url = location.origin + '/rss.xml' + (board ? '?board=' + board : '')
  $('#rss-url').value = url
  $('#slack').textContent = '/feed subscribe ' + url
  $('#copy').onclick = async () => {
    try { await navigator.clipboard.writeText(url); $('#copy').textContent = '복사했어요' }
    catch { $('#rss-url').select(); $('#status').textContent = '선택한 주소를 복사해 주세요.' }
  }
}
function openAdd(caption) {
  const board = boards[tab] ? tab : ''
  open('add')
  if (board) $('#content h2').textContent = caption
  const form = $('#find')
  form.onsubmit = e => {
    e.preventDefault()
    submit(form, 'RSS를 찾는 중…', async () => {
      const found = await post('/api/preview', {url: form.url.value})
      if (form.isConnected && dialog.open) openPick(found, board)
    })
  }
}
async function openEdit(id, button, base = '/api/manage') {
  button.disabled = true; button.textContent = '읽는 중…'
  $('#notice').textContent = ''
  try {
    const found = await post(`${base}/${id}/preview`, {})
    openPick(found, found.board, id, base)
  } catch (e) { $('#notice').textContent = e.message; if (dialog.open) $('#status').textContent = e.message }
  button.disabled = false; button.textContent = '메뉴 수정'
}
// 운영자가 보는 사용자 목록. 회원은 로그인한 곳과 알아볼 수 없게 바꾼 값으로만 구분한다.
function memberList(items) {
  return items.map(u => `<article class="note"><p class="meta"><span class="tag">${providers[u.provider] || esc(u.provider)} ${esc(u.id.slice(0, 6))}</span>${u.suspended ? '<span class="tag">정지</span>' : ''}<small>서재 ${u.shelf} / ${u.limit}곳</small></p>
    <p class="text">등록한 블로그: ${u.blogs.map(esc).join(', ') || '없음'}</p>
    <div class="actions"><input id="limit-${u.id}" type="number" min="0" max="100000" placeholder="${u.limit}" aria-label="개인 한도(비우면 기본값)"><button class="line" data-limit="${u.id}">한도 저장</button>${u.suspended
    ? `<button class="line" data-resume="${u.id}">정지 해제</button>` : `<button class="line" data-suspend="${u.id}">이용 정지</button>`}</div></article>`).join('') || '<p class="empty">아직 블로그를 담은 사용자가 없어요.</p>'
}
async function showMembers() {
  try {
    const r = await fetch('/api/manage/users')
    if (!r.ok) throw Error('사용자 목록을 불러오지 못했어요.')
    $('#member-list').innerHTML = memberList((await r.json()).items)
  } catch (e) { $('#status').textContent = e.message }
}
function openMembers() {
  open('members')
  showMembers()
}
async function changeMember(id, change) {
  try {
    await post(`/api/manage/users/${id}`, change)
    await showMembers()
  } catch (e) { $('#status').textContent = e.message }
}
async function block(id, button) {
  // 되돌릴 수 없으므로 한 번 더 눌러야 차단한다.
  if (!button.dataset.sure) {
    button.dataset.sure = '1'
    return button.textContent = '정말 차단할까요? 모은 글이 지워져요'
  }
  button.disabled = true
  $('#notice').textContent = ''
  try {
    await post(`/api/manage/${id}/block`, {})
    $('#notice').textContent = '블로그를 차단했어요. 다시 등록되지 않아요.'
    await refresh()
  } catch (e) { $('#notice').textContent = e.message; button.disabled = false }
}
function openPick(found, board, editing, base) {
  open('pick')
  const form = $('#register')
  $('#content h2').textContent = editing ? found.name + ' 메뉴 수정' : found.name
  const menus = Object.entries(boards).map(([key, [name]]) => [key, name])
  menus.forEach(([key, name]) => form.board.add(new Option(name, key)))
  form.board.value = board
  const counts = {}
  found.posts.forEach(p => p.categories.forEach(c => counts[c] = (counts[c] || 0) + 1))
  const sorted = Object.keys(counts).sort((a, b) => counts[b] - counts[a]).slice(0, 40)
  // 저장해 둔 분류는 지금 글이 없어도 보여야 저장할 때 빠지지 않는다.
  const kept = editing && found.mode === 'category' ? found.terms : []
  const names = [...new Set([...sorted, ...kept.map(([t]) => t)])]
  $('#by-category').hidden = !names.length
  // '-'는 올리지 않음, 빈 값은 피드에만 올림.
  const options = [['-', '올리지 않음'], ['', '피드만'], ...menus].map(([k, n]) => `<option value="${k}">${n}</option>`).join('')
  $('#categories').innerHTML = names.map(c => `<label><span>${esc(c)} ${counts[c] || 0}</span><select data-term="${esc(c)}">${options}</select></label>`).join('')
  $('#words').innerHTML = [['', '피드만'], ...menus].map(([k, n]) =>
    `<label><span>${n}</span><input data-menu="${k}" maxlength="300" placeholder="${k ? n : '서평, 독후감'}" aria-label="${n}에 올릴 제목 단어. 쉼표로 구분"></label>`).join('')

  if (editing) {
    form.mode.value = found.mode
    form.querySelectorAll('[data-term]').forEach(s => { const hit = kept.find(([t]) => t === s.dataset.term); if (hit) s.value = hit[1] })
    if (found.mode === 'keyword') form.querySelectorAll('[data-menu]').forEach(i => i.value = found.terms.filter(([, m]) => m === i.dataset.menu).map(([t]) => t).join(', '))
    form.owner.required = false
    form.owner.closest('label').hidden = true
    form.querySelector('button:not([type])').textContent = '저장하기'
  }

  const terms = () => form.mode.value === 'category'
    ? [...form.querySelectorAll('[data-term]')].filter(s => s.value !== '-').map(s => [s.dataset.term, s.value])
    : form.mode.value === 'keyword'
      ? [...form.querySelectorAll('[data-menu]')].flatMap(i => i.value.split(',').map(w => w.trim()).filter(Boolean).map(w => [w, i.dataset.menu]))
      : []
  // 글이 올라갈 메뉴. 올라가지 않으면 null.
  const targets = (p, list) => {
    const mode = form.mode.value
    if (mode === 'all') return [form.board.value].filter(Boolean)
    const hit = list.filter(([t]) => mode === 'category' ? p.categories.includes(t) : p.title.toLowerCase().includes(t.toLowerCase()))
    return hit.length ? [...new Set(hit.map(([, m]) => m).filter(Boolean))] : null
  }
  const update = () => {
    const mode = form.mode.value, list = terms()
    $('#all-menu').hidden = mode !== 'all'
    $('#categories').hidden = mode !== 'category'
    $('#words').hidden = mode !== 'keyword'
    // 북토크처럼 모임이나 행사를 알리는 메뉴는 개인 블로그가 아니어도 된다.
    const uses = mode === 'all' ? form.board.value : list.some(([, m]) => m)
    $('#owner-label').textContent = `제가 운영하는 ${uses ? '' : '개인 '}블로그이고, 제목과 짧은 발췌를 소개하는 데 동의해요.`
    $('#all-label').textContent = '모든 글을 올려요'
    if (!mode) return $('#preview').replaceChildren()
    const rows = found.posts.map(p => [p, targets(p, list)])
    const n = rows.filter(([, t]) => t).length
    $('#preview').innerHTML = `<b>${editing ? '' : '최근 '}글 ${found.posts.length}편 중 ${n}편이 올라가요.</b>${!editing && n < 4 ? ' 4편보다 적으면 내 서재에만 보여요.' : ''}
      <ul tabindex="0" aria-label="올라갈 글과 빠질 글">${rows.map(([p, t]) => t ? `<li><b>올림</b><span>${esc(p.title)} ${menuTags(t)}</span></li>` : `<li class="out"><b>빠짐</b><span>${esc(p.title)}</span></li>`).join('')}</ul>`
  }
  form.oninput = update
  update()
  form.onsubmit = e => {
    e.preventDefault()
    if (!form.mode.value) return $('#status').textContent = '어떤 글을 올릴지 골라 주세요.'
    if (editing) return submit(form, '저장하는 중…', async () => {
      const r = await post(`${base}/${editing}`, {mode: form.mode.value, terms: terms(), board: form.board.value})
      if (form.isConnected) dialog.close()
      $('#notice').textContent = `${r.name} 블로그의 메뉴를 고쳤어요.`
      await refresh()
    })
    submit(form, '등록하는 중…', async () => {
      const r = await post('/api/blogs', {feed: found.feed, mode: form.mode.value, terms: terms(), board: form.board.value, owner: form.owner.checked})
      if (form.isConnected) dialog.close()
      $('#notice').textContent = r.status === 'public' ? `${r.name} 블로그를 등록했어요. 이제 새 글이 자동으로 올라와요.`
        : `${r.name} 블로그를 등록했어요. 글이 4편이 되기 전에는 내 서재에만 보여요.`
      const first = form.mode.value === 'all' ? form.board.value : terms().map(([, m]) => m).find(Boolean)
      select(first || 'posts'); await refresh()
    })
  }
}
// 휴대전화 폭에서 햄버거 단추로 여닫는 메뉴.
function toggleMenu(open) {
  $('nav').classList.toggle('open', open)
  $('.burger').setAttribute('aria-expanded', open)
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && $('nav').classList.contains('open')) { toggleMenu(false); $('.burger').focus() }
})
function select(name) { tab = name; $('#query').value = ''; render() }
// 로그인한 곳에서 돌아왔을 때.
function arrive(search) {
  const query = new URLSearchParams(search)
  if (query.get('login') === 'failed') $('#notice').textContent = '로그인하지 못했어요. 다시 시도해 주세요.'
  if (query.get('link') === 'same') $('#notice').textContent = '이미 연결되어 있는 계정이에요.'
  if (query.get('link') === 'confirm') return openAccount()
  if (query.get('tab') !== 'blogs') return
  select('blogs')
  openAccount()
}

document.addEventListener('click', e => {
  const link = e.target.closest('[data-post]')
  if (link) {
    countClick(link.getAttribute('href'))
    return checkGone(link.getAttribute('href'))
  }
  const b = e.target.closest('button')
  // 메뉴를 고르거나 바깥을 누르면 닫는다.
  if (b?.classList.contains('burger')) return toggleMenu(!$('nav').classList.contains('open'))
  if (b || !e.target.closest('.menu') || e.target.closest('a')) toggleMenu(false)
  if (!b) return
  if (b.classList.contains('close') || b.dataset.dismiss !== undefined) dialog.close()
  if (b.dataset.edit) openEdit(b.dataset.edit, b)
  if (b.dataset.block) block(b.dataset.block, b)
  if (b.dataset.hide) change(`/api/manage/${b.dataset.hide}/hide`, b)
  if (b.dataset.show) change(`/api/manage/${b.dataset.show}/show`, b)
  if (b.dataset.suspend) changeMember(b.dataset.suspend, {suspended: true})
  if (b.dataset.resume) changeMember(b.dataset.resume, {suspended: false})
  if (b.dataset.limit) changeMember(b.dataset.limit, {limit: $(`#limit-${b.dataset.limit}`).value ? Number($(`#limit-${b.dataset.limit}`).value) : null})
  if (b.dataset.mineEdit) openEdit(b.dataset.mineEdit, b, '/api/my')
  if (b.dataset.mineDelete) removeMine(b.dataset.mineDelete, b)
  if (b.dataset.claim) claimListed(b.dataset.claim, b)
  if (b.dataset.link) changeLink(b.dataset.link === 'confirm' ? '/api/link' : '/api/link/cancel', {}, b)
  if (b.dataset.unlink) changeLink('/api/unlink', {id: b.dataset.unlink}, b)
  if (b.dataset.feedbackDelete) removeFeedback(b.dataset.feedbackDelete, b)
  if (b.dataset.feedbackAnswer) answerFeedback(b.dataset.feedbackAnswer, b)
  if (b.dataset.scope) { scope = b.dataset.scope; render() }
  if (b.dataset.keep) change(`/api/shelf/${b.dataset.keep}`, b)
  if (b.dataset.drop) change(`/api/shelf/${b.dataset.drop}/delete`, b)
  if (b.id === 'operator') operatorClick()
  if (b.id === 'user-logout') logout()
  if (b.dataset.leave) leave(b.dataset.leave, b)
  if (b.id === 'account') openAccount()
  if (b.dataset.tab) { select(b.dataset.tab); $('.tools').scrollIntoView({behavior: 'smooth'}) }
  if (b.dataset.save !== undefined) {
    const p = current[b.dataset.save]
    if (!saved[p.link]) return openFolder(p)
    setSaved(p.link)
  }
  if (b.dataset.file) file(b.dataset.file)
  if (b.dataset.filter !== undefined) { folder = b.dataset.filter; render() }
  if (b.dataset.refile !== undefined) openFolder(current[b.dataset.refile])
  if (b.dataset.pop === 'rss') openRss()
  else if (b.dataset.pop === 'add') openAdd(b.textContent.trim())
  else if (b.dataset.pop === 'shelf-add') openShelfAdd()
  else if (b.dataset.pop === 'feedback') openFeedback()
  else if (b.dataset.pop === 'members') openMembers()
  else if (b.dataset.pop) open(b.dataset.pop)
})
document.addEventListener('auxclick', e => {
  const link = e.button === 1 && e.target.closest('[data-post]')
  if (link) {
    countClick(link.getAttribute('href'))
    checkGone(link.getAttribute('href'))
  }
})
$('#query').addEventListener('input', render)
render(); setInterval(refresh, 180000)
setInterval(poll, 10000)
// 다른 기기에서 저장한 글이 앱으로 돌아오면 바로 보이게 한다.
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') refresh() })
// 로그인 상태를 받은 뒤에 내 블로그 창을 연다.
refresh().then(() => {
  if (!location.search) return
  arrive(location.search)
  history.replaceState(null, '', '/')
})
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js')
