const isbnInput = document.getElementById('isbn');
const video = document.getElementById('camera');
const statusEl = document.getElementById('scanStatus');
let cameraStream = null;
let scanFrame = null;

function stopCamera() {
  if (scanFrame) cancelAnimationFrame(scanFrame);
  scanFrame = null;
  if (cameraStream) cameraStream.getTracks().forEach(track => track.stop());
  cameraStream = null;
  if (video) { video.pause(); video.srcObject = null; video.classList.add('hidden'); }
  document.getElementById('cameraActions')?.classList.add('hidden');
}

async function startCamera() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('Kamera bu tarayıcıda kullanılamıyor.');
  stopCamera();
  cameraStream = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false});
  video.srcObject = cameraStream;
  video.classList.remove('hidden');
  document.getElementById('cameraActions')?.classList.remove('hidden');
  await video.play();
}

const scanBtn = document.getElementById('scanButton');
if (scanBtn) scanBtn.addEventListener('click', async () => {
  try {
    if (!('BarcodeDetector' in window)) { alert('Bu tarayıcı barkod taramayı desteklemiyor. ISBN numarasını elle girebilirsin.'); return; }
    await startCamera();
    statusEl.textContent = 'Barkodu kameranın içine al.';
    const detector = new BarcodeDetector({formats:['ean_13','ean_8','code_128']});
    const scan = async () => {
      if (!cameraStream) return;
      try {
        const codes = await detector.detect(video);
        const code = codes.find(x => /^\d{10,13}$/.test(x.rawValue));
        if (code) {
          isbnInput.value = code.rawValue;
          statusEl.textContent = 'Barkod okundu. Şimdi ISBN bilgilerini getirebilirsin.';
          stopCamera(); return;
        }
      } catch (e) { /* Bir sonraki video karesini dene. */ }
      if (cameraStream) scanFrame = requestAnimationFrame(scan);
    };
    scan();
  } catch (e) { stopCamera(); alert('Kamera açılamadı. Kamera iznini ve HTTPS bağlantısını kontrol et.'); }
});

document.getElementById('stopCameraButton')?.addEventListener('click', stopCamera);

const lookup=document.getElementById('lookupButton');
const el=id=>document.getElementById(id);
function updateCover(){const img=el('cover-preview'),input=el('cover_url');if(!img||!input)return;const data=el('cover_image').value;const src=data.startsWith('data:image/jpeg;base64,')?data:input.value;img.hidden=!src.startsWith('https://')&&!src.startsWith('data:image/jpeg;base64,');if(!img.hidden)img.src=src;}
async function applyCandidate(d){
 for(const k of ['title','author','publisher','publication_year','page_count','genre','cover_url','notes'])if(el(k)&&d[k])el(k).value=d[k]; if(!isbnInput.value.trim()&&d.isbn)isbnInput.value=d.isbn;
 el('cover_image').value=d.cover_image||'__remove__';el('origin').value=['Yerli','Yabancı'].includes(d.origin)?d.origin:'Belirtilmemiş';updateCover();
 if(!d.local&&el('origin').value==='Belirtilmemiş'&&d.title&&d.author){try{const r=await fetch('/metadata/origin?'+new URLSearchParams({title:d.title,author:d.author,isbn:d.isbn||''}));const o=await r.json();if(el('title').value===d.title&&el('author').value===d.author&&el('origin').value==='Belirtilmemiş'&&['Yerli','Yabancı'].includes(o.origin))el('origin').value=o.origin;}catch(e){}}
}
if(lookup){
 const out=el('lookup-results'),titleButton=el('titleLookup');
 async function search(byTitle){
 const isbn=isbnInput.value.trim(),title=el('title').value.trim(),author=el('author').value.trim();
 if(!isbn)byTitle=true;
 if(byTitle&&!title){out.textContent='Kitap adı giriniz.';el('title').focus();return;}
 lookup.disabled=titleButton.disabled=true;out.textContent='Aranıyor…';
 try{const r=await fetch((byTitle?'/metadata/search':'/isbn/'+encodeURIComponent(isbn))+'?'+new URLSearchParams({title,author}));if(!r.ok)throw Error('Arama bağlantı hatası. Tekrar deneyin.');const d=await r.json();
 if(d.found){await applyCandidate(d);out.textContent='ISBN bilgileri bulundu. Kaydetmeden önce kontrol edin.'+(d.missing?.length?' Eksik: '+d.missing.join(', '):'');}
 else if(d.candidates?.length){let page=0;const rows=d.candidates;function render(){out.replaceChildren();const msg=document.createElement('div');msg.textContent=rows.length+' sonuç — doğru kitabı seçin.';out.append(msg);const table=document.createElement('table');table.className='lookup-table';for(const c of rows.slice(page*5,page*5+5)){const tr=table.insertRow();const cover=tr.insertCell();if(c.cover_url&&c.cover_url.startsWith('https://')){const img=document.createElement('img');img.src=c.cover_url;img.alt='';img.loading='lazy';cover.append(img);}const cell=tr.insertCell();const strong=document.createElement('b');strong.textContent=c.title;cell.append(strong,document.createElement('br'),document.createTextNode([c.author,c.publisher,c.isbn,c.page_count?c.page_count+' sayfa':''].filter(Boolean).join(' · ')));const button=document.createElement('button');button.type='button';button.className='small';button.textContent='Seç';button.onclick=async()=>{const different=isbn&&(!c.isbn||c.isbn.replace(/[^0-9X]/gi,'')!==isbn.replace(/[^0-9X]/gi,''));if(different&&!confirm('Seçilen baskının ISBN numarası farklı veya bilinmiyor. Girdiğiniz ISBN korunacak. Devam edilsin mi?'))return;out.textContent='Bilgiler aktarılıyor…';await applyCandidate(c);out.textContent=different?'Kitap seçildi. Baskı bilgilerini kontrol edin; ISBN korundu.':'Kitap seçildi. Bilgileri düzenleyebilirsiniz.';};tr.insertCell().append(button);}out.append(table);for(let i=0;i<Math.ceil(rows.length/5);i++){const b=document.createElement('button');b.type='button';b.className='small';b.textContent=i+1;b.disabled=i===page;b.onclick=()=>{page=i;render();};out.append(b);}}render();}
 else {const errors=Object.values(d.diagnostics||{}).some(x=>/hata|HTTP|sınır|timeout|timed out|erişim|robots|connection/i.test(x));out.textContent=byTitle?'Kitap adıyla sonuç bulunamadı.':errors?'Bazı ISBN kaynaklarına erişilemedi; kesin sonuç alınamadı. Kitap adıyla arama yapabilirsiniz.':'ISBN aramasında sonuç bulunamadı. Kitap adıyla arama yapabilirsiniz.';el('title').focus({preventScroll:true});}
 }catch(e){out.textContent='Arama tamamlanamadı: '+e.message;}finally{lookup.disabled=titleButton.disabled=false;}
 }lookup.onclick=()=>search(false);titleButton.onclick=()=>search(true);
}
window.addEventListener('pagehide',stopCamera);
el('cover_url')?.addEventListener('change',()=>{el('cover_dirty').value='1';el('cover_image').value='__remove__';updateCover();});
el('cover-remove')?.addEventListener('click',()=>{el('cover_dirty').value='1';el('cover_image').value='__remove__';el('cover_url').value='';updateCover();});
for(const id of ['cover-camera','cover-file'])el(id)?.addEventListener('change',async e=>{const file=e.target.files[0];if(!file)return;try{const img=await createImageBitmap(file);const scale=Math.min(1,900/Math.max(img.width,img.height));const c=document.createElement('canvas');c.width=Math.max(1,Math.round(img.width*scale));c.height=Math.max(1,Math.round(img.height*scale));const ctx=c.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(img,0,0,c.width,c.height);el('cover_dirty').value='1';el('cover_image').value=c.toDataURL('image/jpeg',.8);el('cover_url').value='';updateCover();img.close();}catch(e){alert('Fotoğraf açılamadı.');}});
if(el('copy-count')){const count=el('copy-count'),mode=el('copy-mode'),container=el('copy-rows'),base=document.querySelector('[name=inventory_no]'),shelf=el('shelf');let saved=[];function render(){const old=[...container.querySelectorAll('.copy-row')].map(r=>[r.children[1].value,r.children[2].value]);if(old.length&&mode.value==='custom')saved=old;container.replaceChildren();const n=Math.min(200,Math.max(1,Math.floor(Number(count.value)||1)));el('save-book').textContent=n+' Nüshayı Kaydet';for(let i=0;i<n;i++){const row=document.createElement('div');row.className='copy-row';const label=document.createElement('span');label.textContent=(i+1)+'. nüsha';const no=document.createElement('input');no.name='copy_no';no.type='number';no.min=1;no.required=true;no.setAttribute('aria-label','Envanter numarası '+(i+1));no.value=mode.value==='serial'?(base.value?Number(base.value)+i:''):(saved[i]?.[0]||'');no.readOnly=mode.value==='serial';const sh=document.createElement('input');sh.name='copy_shelf';sh.maxLength=40;sh.setAttribute('aria-label','Raf '+(i+1));sh.value=mode.value==='serial'?shelf.value:(saved[i]?.[1]??shelf.value);sh.readOnly=mode.value==='serial';row.append(label,no,sh);container.append(row);}}for(const [id,delta] of [['copy-minus',-1],['copy-plus',1]])el(id).onclick=()=>{count.value=Math.min(200,Math.max(1,Number(count.value)+delta));render();};for(const e of [count,mode,base,shelf])e.addEventListener('change',render);shelf.addEventListener('input',()=>{if(mode.value==='serial')render();});document.querySelector('.form-card').addEventListener('submit',()=>{if(mode.value==='serial')render();});window.restoreCopies=rows=>{container.replaceChildren();saved=rows;count.value=rows.length||1;mode.value='custom';render();updateCover();};render();}

// Inventory sorting moves existing rows, preserving checkbox state.
(()=>{const table=document.querySelector('.inventory-table table'),choice=el('sort-choice'),direction=el('sort-direction');if(!table||!choice)return;const storage='inventory-sort:'+location.pathname+':'+(document.querySelector('[name=library_id]')?.value||'');let state={key:'no',asc:true};try{state={...state,...JSON.parse(sessionStorage.getItem(storage)||'{}')};}catch(e){}const collator=new Intl.Collator('tr',{numeric:true,sensitivity:'base'});function sort(){const rows=[...table.tBodies[0].rows].filter(r=>r.dataset.no);rows.sort((a,b)=>{const x=a.dataset[state.key]||'',y=b.dataset[state.key]||'';return collator.compare(x,y)*(state.asc?1:-1);});rows.forEach(r=>table.tBodies[0].append(r));choice.value=state.key;direction.textContent=state.asc?'Artan ↑':'Azalan ↓';table.querySelectorAll('.sort-head').forEach(b=>{const active=b.dataset.sort===state.key;b.closest('th').setAttribute('aria-sort',active?(state.asc?'ascending':'descending'):'none');b.querySelector('span').textContent=active?(state.asc?'↑':'↓'):'↕';});try{sessionStorage.setItem(storage,JSON.stringify(state));}catch(e){}}table.querySelectorAll('.sort-head').forEach(b=>b.onclick=()=>{state={key:b.dataset.sort,asc:state.key===b.dataset.sort?!state.asc:true};sort();});choice.onchange=()=>{state={key:choice.value,asc:true};sort();};direction.onclick=()=>{state.asc=!state.asc;sort();};sort();})();

// Shared table header and sorting convention; inventory retains its own mobile sorter.
(()=>{
 const collator=new Intl.Collator('tr',{numeric:true,sensitivity:'base'});
 const excluded=/^(seç|seçim|aktar|silme|bilgi|işlem|hesap|parola sıfırlama|rol ve kütüphane yetkileri)$/i;
 function value(cell){
  const raw=(cell?.dataset.sortValue??cell?.textContent??'').trim().replace(/\s+/g,' ');
  const date=raw.match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s|$)/);
  return date?`${date[3]}-${date[2].padStart(2,'0')}-${date[1].padStart(2,'0')}`:raw;
 }
 document.querySelectorAll('table').forEach(table=>{
  const headers=[...(table.tHead?.rows[0]?.cells||[])];if(!headers.length)return;
  table.classList.add('standard-table');
  if(table.closest('.inventory-table'))return;
  let active=-1,asc=true;
  headers.forEach((th,i)=>{
   const label=th.textContent.trim();
   if(th.querySelector('input,button,select')||excluded.test(label.toLocaleLowerCase('tr'))){th.classList.add('static-table-head');return;}
   const button=document.createElement('button');button.type='button';button.className='sort-head';
   const title=document.createElement('span');title.className='sort-label';title.textContent=label;
   const arrow=document.createElement('span');arrow.className='sort-arrow';arrow.textContent='↕';arrow.setAttribute('aria-hidden','true');
   button.append(title,arrow);th.replaceChildren(button);th.setAttribute('aria-sort','none');
   button.addEventListener('click',()=>{
    asc=active===i?!asc:true;active=i;
    for(const body of table.tBodies){const rows=[...body.rows].filter(r=>r.cells.length===headers.length&&[...r.cells].every(c=>c.colSpan===1));
     rows.sort((a,b)=>{const x=value(a.cells[i]),y=value(b.cells[i]);const empty=v=>!v||v==='—'||v==='-'||v==='Belirtilmedi';if(empty(x)!==empty(y))return empty(x)?1:-1;return collator.compare(x,y)*(asc?1:-1);});
     const fragment=document.createDocumentFragment();rows.forEach(r=>fragment.append(r));body.append(fragment);
    }
    headers.forEach((h,j)=>{const a=h.querySelector('.sort-arrow');if(a){a.textContent=j===i?(asc?'↑':'↓'):'↕';h.setAttribute('aria-sort',j===i?(asc?'ascending':'descending'):'none');}});
   });
  });
 });
})();
// Mobile sorting uses the same desktop header handlers; no duplicate rows or controls.
(()=>{document.querySelectorAll('.table-wrap:not(.inventory-table) table').forEach(table=>{const headers=[...(table.tHead?.rows[0]?.cells||[])];if(!headers.length)return;const names=headers.map(h=>h.querySelector('.sort-label')?.textContent||h.textContent.trim());for(const body of table.tBodies)for(const row of body.rows){if(row.cells.length!==headers.length)continue;[...row.cells].forEach((cell,i)=>{if(!cell.querySelector('input,form,button,.catalog-book')&&!/^(Seç|İşlem|Aktar)$/i.test(names[i]))cell.dataset.mobileLabel=names[i];});}const choices=headers.map((h,i)=>({i,button:h.querySelector('.sort-head')})).filter(x=>x.button);if(!choices.length)return;const bar=document.createElement('div');bar.className='mobile-table-sort';const select=document.createElement('select');select.setAttribute('aria-label','Sıralama sütunu');for(const x of choices)select.add(new Option(names[x.i],x.i));const button=document.createElement('button');button.type='button';button.className='btn secondary';button.textContent='Sırala ↕';button.onclick=()=>{const h=headers[Number(select.value)];h.querySelector('.sort-head').click();button.textContent=h.getAttribute('aria-sort')==='ascending'?'Artan ↑':'Azalan ↓';};select.onchange=()=>{const h=headers[Number(select.value)];if(h.getAttribute('aria-sort')!=='ascending')h.querySelector('.sort-head').click();button.textContent='Artan ↑';};bar.append(select,button);table.closest('.table-wrap').before(bar);});})();

// Confirm every destructive form, including keyboard submission.
document.addEventListener('submit',e=>{const f=e.target;if(!(f instanceof HTMLFormElement)||!/(\/delete(?:\/|$)|\/delete-selected|\/delete_selected)/.test(new URL(f.action,location.href).pathname))return;if(f.onsubmit)return;const ids=[...new FormData(f).getAll('ids')];if(!confirm((ids.length?ids.length+' seçili kaydı':'Bu kaydı')+' silmek istediğinizden emin misiniz?'))e.preventDefault();},true);
// Debounced filters; fetch only results, preserving current input and scroll.
(()=>{const f=document.querySelector('form.filters');if(!f||!['/books','/loans','/personnel','/loan/select'].includes(location.pathname))return;let timer,controller;async function refresh(){controller?.abort();controller=new AbortController();const url=new URL(location.href);url.search=new URLSearchParams(new FormData(f));try{const r=await fetch(url,{signal:controller.signal});if(!r.ok)throw Error();const doc=new DOMParser().parseFromString(await r.text(),'text/html');const old=document.querySelector('.table-wrap tbody'),next=doc.querySelector('.table-wrap tbody');if(!old||!next)return;const checked=new Set([...old.querySelectorAll('input:checked')].map(x=>x.className+':'+x.value));old.replaceChildren(...next.children);if(location.pathname==='/books'){document.getElementById('sort-choice')?.dispatchEvent(new Event('change'));}old.querySelectorAll('input[type=checkbox]').forEach(x=>{if(!x.disabled&&checked.has(x.className+':'+x.value))x.checked=true;});for(const sel of ['.pagination','.loan-tabs','.loan-counts']){const a=document.querySelector(sel),b=doc.querySelector(sel);if(a&&b)a.replaceWith(b);}old.querySelectorAll('[name=next]').forEach(x=>x.value=url.pathname+url.search);history.replaceState(null,'',url); }catch(e){if(e.name!=='AbortError')f.requestSubmit();}}f.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(refresh,300);});f.addEventListener('change',()=>{clearTimeout(timer);refresh();});})();

for(const [id,selector] of [['delete-all','.bulk-check:not(:disabled)'],['metadata-all','.metadata-check']]){const h=document.getElementById(id);if(h)h.addEventListener('change',()=>document.querySelectorAll(selector).forEach(x=>x.checked=h.checked));}
