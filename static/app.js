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
          isbnInput.dispatchEvent(new Event('input')); 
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
 el('cover_image').value=d.cover_image||'__remove__';el('origin').value=['Yerli','Yabancı'].includes(d.origin)?d.origin:'Belirtilmemiş';updateCover();window.refreshArchiveCopies79?.();
 if(!d.local&&el('origin').value==='Belirtilmemiş'&&d.title&&d.author){try{const r=await fetch('/metadata/origin?'+new URLSearchParams({title:d.title,author:d.author,isbn:d.isbn||''}));const o=await r.json();if(el('title').value===d.title&&el('author').value===d.author&&el('origin').value==='Belirtilmemiş'&&['Yerli','Yabancı'].includes(o.origin))el('origin').value=o.origin;}catch(e){}}
}
if(lookup){
 const out=el('lookup-results'),form=lookup.closest('form');
 let pending=false,lastField='',previousCandidate=null;
 function clearPrevious(){if(!previousCandidate)return;for(const k of ['publisher','publication_year','page_count','genre','cover_url','notes'])if(el(k))el(k).value='';el('origin').value='Belirtilmemiş';el('cover_image').value='__remove__';updateCover();previousCandidate=null;}
 for(const id of ['isbn','title','author'])el(id).addEventListener('input',()=>{lastField=id;});
 form.addEventListener('keydown',e=>{if(e.key!=='Enter'||e.isComposing||e.target.tagName!=='INPUT')return;e.preventDefault();if(pending||lookup.disabled)return;if(e.target.id==='isbn')search(false);else if(['title','author'].includes(e.target.id))search(true);});
 form.addEventListener('submit',e=>{if(e.submitter!==el('save-book')||pending||lookup.disabled)e.preventDefault();},true);

 async function search(byTitle){
 if(pending||lookup.disabled)return;
 const title=el('title').value.trim();if(previousCandidate&&title!==previousCandidate.title&&byTitle){if(el('author').value===previousCandidate.author)el('author').value='';if(isbnInput.value===previousCandidate.isbn)isbnInput.value='';clearPrevious();window.refreshArchiveCopies79?.();}const isbn=isbnInput.value.trim(),author=el('author').value.trim();
 if(!isbn)byTitle=true;
 if(byTitle&&!title){out.textContent='Kitap adı giriniz.';el('title').focus();return;}
 lookup.disabled=true;out.textContent='Aranıyor…';
 try{let r=await fetch((byTitle?'/metadata/search':'/isbn/'+encodeURIComponent(isbn))+'?'+new URLSearchParams({title,author}));if(!r.ok)throw Error('Arama bağlantı hatası. Tekrar deneyin.');let d=await r.json();
 if(!byTitle&&!d.found&&title){r=await fetch('/metadata/search?'+new URLSearchParams({title,author}));if(r.ok){d=await r.json();byTitle=true;}}
 if(d.found){await applyCandidate(d);previousCandidate={title:el('title').value,author:el('author').value,isbn:isbnInput.value};out.textContent='ISBN bilgileri bulundu. Kaynak: '+(d.sources||[]).join(', ')+(d.copy_count?' · Arşivinizde '+d.copy_count+' nüsha kayıtlı':'')+'. Kaydetmeden önce kontrol edin.'+(d.missing?.length?' Eksik: '+d.missing.join(', '):'');}
 else if(d.candidates?.length){
 let page=0,selected=-1,busy=false;const rows=d.candidates;const originalIsbn=isbn;
 function render(){out.replaceChildren();const msg=document.createElement('div');msg.textContent=rows.length+' sonuç — doğru baskıyı seçin.';out.append(msg);
 const list=document.createElement('div');list.className='lookup50-list';
 for(const [offset,c] of rows.slice(page*5,page*5+5).entries()){
 const index=page*5+offset, row=document.createElement('div');row.className='lookup50-row'+(selected===index?' selected':'');
 const cover=document.createElement('div');cover.className='lookup50-cover';cover.textContent='▤';const src=c.cover_image||c.cover_url||c.cover_fallback||'';
 if(src.startsWith('https://')||src.startsWith('data:image/jpeg;base64,')){const img=document.createElement('img');img.src=src;img.alt='';img.loading='lazy';img.onerror=()=>img.remove();img.onload=()=>{if(img.naturalWidth<=1||img.naturalHeight<=1){img.remove();return;}if(!c.cover_url&&!c.cover_image)c.cover_url=src;};cover.append(img);}
 const cell=document.createElement('div');cell.className='lookup50-info';const strong=document.createElement('b');strong.textContent=c.title;cell.append(strong);for(const text of [c.author,[c.publisher,c.publication_year,c.page_count?c.page_count+' sayfa':''].filter(Boolean).join(' · '),c.isbn?'ISBN: '+c.isbn:'', (c.sources||[]).length?'Kaynak: '+c.sources.join(', '):'']){if(text){const line=document.createElement('div');line.textContent=text;cell.append(line);}}
 if(c.copy_count){const info=document.createElement('div');info.className='archive-copy79';info.textContent='Arşivinizde '+c.copy_count+' nüsha kayıtlı';cell.append(info);}
 const mark=document.createElement('span');mark.className='lookup55-mark';mark.textContent=selected===index?'✓':'';mark.setAttribute('aria-hidden','true');row.setAttribute('role','button');row.tabIndex=busy?-1:0;row.setAttribute('aria-pressed',String(selected===index));row.setAttribute('aria-disabled',String(busy));row.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();e.stopPropagation();row.click();}};row.onclick=async()=>{if(busy)return;if(selected===index){for(const k of ['title','author','isbn','publisher','publication_year','page_count','genre','cover_url','notes'])if(el(k))el(k).value='';el('origin').value='Belirtilmemiş';el('cover_image').value='__remove__';el('cover_dirty').value='1';updateCover();previousCandidate=null;lastField='title';selected=-1;window.refreshArchiveCopies79?.();render();return;}const different=originalIsbn&&(!c.isbn||c.isbn.replace(/[^0-9X]/gi,'')!==originalIsbn.replace(/[^0-9X]/gi,''));if(different&&!confirm('Seçilen baskının ISBN numarası farklı veya bilinmiyor. Girdiğiniz ISBN korunacak. Devam edilsin mi?'))return;busy=true;pending=true;selected=index;render();try{if(c.isbn&&(c.missing?.length??['publisher','genre','page_count','publication_year'].some(k=>!c[k]))){try{const r=await fetch('/metadata/complete?'+new URLSearchParams({isbn:c.isbn}));if(r.ok){const extra=await r.json();for(const k of ['cover_url','publisher','notes','genre','page_count','publication_year','origin'])if((!c[k]||(k==='origin'&&c[k]==='Belirtilmemiş'))&&extra[k])c[k]=extra[k];c.sources=[...new Set([...(c.sources||[]),...(extra.sources||[])])];}}catch(e){}}isbnInput.value=originalIsbn||c.isbn||'';for(const k of ['author','publisher','publication_year','page_count','genre','cover_url','notes'])if(el(k))el(k).value='';await applyCandidate(c);previousCandidate={title:el('title').value,author:el('author').value,isbn:isbnInput.value};}finally{busy=false;pending=false;render();}};
 row.append(cover,cell,mark);list.append(row);}
 out.append(list);const pages=document.createElement('div');pages.className='lookup50-pages';for(let i=0;i<Math.ceil(rows.length/5);i++){const b=document.createElement('button');b.type='button';b.textContent=i+1;b.disabled=i===page||busy;b.onclick=()=>{page=i;render();};pages.append(b);}if(rows.length>5)out.append(pages);
 if(selected>=0){const note=document.createElement('div');note.textContent='Kitap seçildi. Seçimi kaldırmak için aynı satıra tekrar dokunun.';out.append(note);}}
 render();}

 else {const errors=Object.values(d.diagnostics||{}).some(x=>/hata|HTTP|sınır|timeout|timed out|erişim|robots|connection/i.test(x));out.textContent=byTitle?(errors?'Bazı kitap kaynaklarına erişilemedi; kesin sonuç alınamadı.':'Kitap adıyla sonuç bulunamadı.'):errors?'Bazı ISBN kaynaklarına erişilemedi; kesin sonuç alınamadı. Kitap adıyla arama yapabilirsiniz.':'ISBN aramasında sonuç bulunamadı. Kitap adıyla arama yapabilirsiniz.';el('title').focus({preventScroll:true});}
 }catch(e){out.textContent='Arama tamamlanamadı: '+e.message;}finally{lookup.disabled=false;}
 }lookup.onclick=()=>search(lastField==='title'||lastField==='author');
}
window.addEventListener('pagehide',stopCamera);
el('cover_url')?.addEventListener('change',()=>{el('cover_dirty').value='1';el('cover_image').value='__remove__';updateCover();});
el('cover-remove')?.addEventListener('click',()=>{el('cover_dirty').value='1';el('cover_image').value='__remove__';el('cover_url').value='';updateCover();});
for(const id of ['cover-camera','cover-file'])el(id)?.addEventListener('change',async e=>{const file=e.target.files[0];e.target.value='';if(!file)return;try{const img=await createImageBitmap(file);openCoverCrop(img);}catch(err){alert('Fotoğraf açılamadı.');}});
function openCoverCrop(img){
 const d=document.createElement('dialog');d.style.cssText='width:min(94vw,480px);max-height:90vh;overflow:auto;padding:12px;border:1px solid #ccd5e1;border-radius:10px;background:white;color:#112540';
 d.innerHTML='<h3>Kapak fotoğrafını düzenle</h3><canvas style="width:100%;height:auto;touch-action:none;display:block;background:#333"></canvas><p style="font-size:12px">Çerçeveyi sürükleyin veya köşelerinden ayarlayın.</p><div style="display:flex;gap:5px;flex-wrap:wrap"><button type="button" data-act="left">↶</button><button type="button" data-act="right">↷</button><select aria-label="Kırpma oranı"><option value="free">Serbest</option><option value="fixed">3:4</option></select><button type="button" data-act="reset">Sıfırla</button></div><label>Yakınlaştır <input type="range" min="1" max="3" step="0.05" value="1"></label><div style="display:flex;justify-content:space-between"><button type="button" data-act="cancel">İptal</button><button type="button" data-act="save">Kırp ve Ekle</button></div>';
 document.body.append(d);const c=d.querySelector('canvas'),ctx=c.getContext('2d'),ratio=d.querySelector('select'),zoom=d.querySelector('input');let angle=0,src=document.createElement('canvas'),r,drag;
 function reset(){const swap=angle%180!==0,scale=Math.min(1,1200/Math.max(img.width,img.height));src.width=Math.round((swap?img.height:img.width)*scale);src.height=Math.round((swap?img.width:img.height)*scale);const x=src.getContext('2d');x.translate(src.width/2,src.height/2);x.rotate(angle*Math.PI/180);x.drawImage(img,-img.width*scale/2,-img.height*scale/2,img.width*scale,img.height*scale);c.width=src.width;c.height=src.height;zoom.value=1;fit();}
 function fit(){let w=src.width/Number(zoom.value),h=src.height/Number(zoom.value);if(ratio.value==='fixed'){w=Math.min(w,h*.75);h=w/.75;}r={x:(src.width-w)/2,y:(src.height-h)/2,w,h};draw();}
 function draw(){ctx.drawImage(src,0,0);ctx.fillStyle='rgba(0,0,0,.55)';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(src,r.x,r.y,r.w,r.h,r.x,r.y,r.w,r.h);ctx.strokeStyle='white';ctx.lineWidth=c.width/180;ctx.strokeRect(r.x,r.y,r.w,r.h);for(const x of [r.x,r.x+r.w])for(const y of [r.y,r.y+r.h]){ctx.fillStyle='white';ctx.fillRect(x-c.width/90,y-c.width/90,c.width/45,c.width/45);}}
 function pos(e){const b=c.getBoundingClientRect();return {x:(e.clientX-b.left)*c.width/b.width,y:(e.clientY-b.top)*c.height/b.height};}
 c.onpointerdown=e=>{const p=pos(e),tol=c.width/12;let hx=Math.abs(p.x-r.x)<tol?-1:Math.abs(p.x-r.x-r.w)<tol?1:0,hy=Math.abs(p.y-r.y)<tol?-1:Math.abs(p.y-r.y-r.h)<tol?1:0;drag={p,r:{...r},hx,hy};c.setPointerCapture(e.pointerId);};
 c.onpointermove=e=>{if(!drag)return;const p=pos(e),q=drag.r,dx=p.x-drag.p.x,dy=p.y-drag.p.y;const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));if(!drag.hx&&!drag.hy){r.x=clamp(q.x+dx,0,c.width-q.w);r.y=clamp(q.y+dy,0,c.height-q.h);}else{let x1=q.x,y1=q.y,x2=q.x+q.w,y2=q.y+q.h;if(drag.hx<0)x1=clamp(x1+dx,0,x2-20);if(drag.hx>0)x2=clamp(x2+dx,x1+20,c.width);if(drag.hy<0)y1=clamp(y1+dy,0,y2-20);if(drag.hy>0)y2=clamp(y2+dy,y1+20,c.height);if(ratio.value==='fixed'){let w=Math.min(x2-x1,(y2-y1)*.75),h=w/.75;if(drag.hx<0)x1=x2-w;else x2=x1+w;if(drag.hy<0)y1=y2-h;else y2=y1+h;}r={x:x1,y:y1,w:x2-x1,h:y2-y1};}draw();};c.onpointerup=c.onpointercancel=()=>drag=null;
 ratio.onchange=zoom.oninput=fit;d.onclick=e=>{const a=e.target.dataset.act;if(a==='left'||a==='right'){angle=(angle+(a==='left'?270:90))%360;reset();}if(a==='reset'){angle=0;ratio.value='free';reset();}if(a==='cancel')d.close();if(a==='save'){const out=document.createElement('canvas'),s=Math.min(1,900/Math.max(r.w,r.h));out.width=Math.max(1,Math.round(r.w*s));out.height=Math.max(1,Math.round(r.h*s));const x=out.getContext('2d');x.fillStyle='white';x.fillRect(0,0,out.width,out.height);x.drawImage(src,r.x,r.y,r.w,r.h,0,0,out.width,out.height);el('cover_dirty').value='1';el('cover_image').value=out.toDataURL('image/jpeg',.8);el('cover_url').value='';updateCover();d.close();}};d.addEventListener('close',()=>{img.close();d.remove();},{once:true});reset();d.showModal();
}
if(el('copy-count')){const count=el('copy-count'),mode=el('copy-mode'),container=el('copy-rows'),base=document.querySelector('[name=inventory_no]'),shelf=el('shelf');let saved=[];function render(){const old=[...container.querySelectorAll('.copy-row')].map(r=>[r.children[1].value,r.children[2].value]);if(old.length&&mode.value==='custom')saved=old;container.replaceChildren();const n=Math.min(200,Math.max(1,Math.floor(Number(count.value)||1)));el('save-book').textContent=n+' Nüshayı Kaydet';window.updateArchiveTotal79?.();for(let i=0;i<n;i++){const row=document.createElement('div');row.className='copy-row';const label=document.createElement('span');label.textContent=(i+1)+'. nüsha';const no=document.createElement('input');no.name='copy_no';no.type='number';no.min=1;no.required=true;no.setAttribute('aria-label','Envanter numarası '+(i+1));no.value=mode.value==='serial'?(base.value?Number(base.value)+i:''):(saved[i]?.[0]||'');no.readOnly=mode.value==='serial';const sh=document.createElement('input');sh.name='copy_shelf';sh.maxLength=40;sh.setAttribute('aria-label','Raf '+(i+1));sh.value=mode.value==='serial'?shelf.value:(saved[i]?.[1]??shelf.value);sh.readOnly=mode.value==='serial';row.append(label,no,sh);container.append(row);}}for(const [id,delta] of [['copy-minus',-1],['copy-plus',1]])el(id).onclick=()=>{count.value=Math.min(200,Math.max(1,Number(count.value)+delta));render();};for(const e of [count,mode,base,shelf])e.addEventListener('change',render);shelf.addEventListener('input',()=>{if(mode.value==='serial')render();});document.querySelector('.form-card').addEventListener('submit',()=>{if(mode.value==='serial')render();});window.restoreCopies=rows=>{container.replaceChildren();saved=rows;count.value=rows.length||1;mode.value='custom';render();updateCover();};render();}

// Inventory sorting is applied to the complete filtered catalog on the server.
(()=>{const f=document.querySelector('form.filters'),choice=el('sort-choice'),direction=el('sort-direction');if(!f||!choice)return;const k=f.elements.sort,d=f.elements.dir;choice.value=k.value;direction.textContent=d.value==='desc'?'↓':'↑';function go(key,dir){k.value=key;d.value=dir;f.requestSubmit();}choice.onchange=()=>go(choice.value,'asc');direction.onclick=()=>go(k.value,d.value==='asc'?'desc':'asc');document.querySelectorAll('.inventory-table .sort-head').forEach(b=>{const active=b.dataset.sort===k.value;b.querySelector('span').textContent=active?(d.value==='desc'?'↓':'↑'):'↕';b.onclick=()=>go(b.dataset.sort,active&&d.value==='asc'?'desc':'asc');});})();
// Shared table header and sorting convention; inventory retains its own mobile sorter.
(()=>{
 const collator=new Intl.Collator('tr',{numeric:true,sensitivity:'base'});
 const excluded=/^(seç|seçim|aktar|silme|bilgi|işlem|işlemler|hesap|işlemler|parola sıfırlama|rol ve kütüphane yetkileri)$/i;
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
(()=>{const f=document.querySelector('form.filters');if(!f||!['/books','/loans','/personnel','/loan/select'].includes(location.pathname))return;let timer,controller;async function refresh(){controller?.abort();controller=new AbortController();const url=new URL(location.href);url.search=new URLSearchParams(new FormData(f));try{const r=await fetch(url,{signal:controller.signal});if(!r.ok)throw Error();const doc=new DOMParser().parseFromString(await r.text(),'text/html');const old=document.querySelector('.table-wrap tbody'),next=doc.querySelector('.table-wrap tbody');if(!old||!next)return;const checked=new Set([...old.querySelectorAll('input:checked')].map(x=>x.className+':'+x.value));old.replaceChildren(...next.children);old.querySelectorAll('input[type=checkbox]').forEach(x=>{if(!x.disabled&&checked.has(x.className+':'+x.value))x.checked=true;});for(const sel of ['.pagination','.loan-tabs','.loan-counts','.list-summary']){const a=document.querySelector(sel),b=doc.querySelector(sel);if(a&&b)a.replaceWith(b);}old.querySelectorAll('[name=next]').forEach(x=>x.value=url.pathname+url.search);history.replaceState(null,'',url); }catch(e){if(e.name!=='AbortError')f.requestSubmit();}}f.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(refresh,300);});f.addEventListener('change',()=>{clearTimeout(timer);refresh();});})();

for(const [id,selector] of [['delete-all','.bulk-check:not(:disabled)'],['metadata-all','.metadata-check']]){const h=document.getElementById(id);if(h)h.addEventListener('change',()=>document.querySelectorAll(selector).forEach(x=>x.checked=h.checked));}
// Test47: keep all three institutional titles on one line each on mobile.
(()=>{const heading=document.querySelector('.institution-heading');if(!heading)return;const fit=()=>{for(const [node,max] of [[heading.querySelector('strong'),10],[heading.querySelector('span'),8],[heading.querySelector('b'),9]]){if(!node)continue;node.style.removeProperty('font-size');if(innerWidth>760)continue;node.style.setProperty('font-size',max+'px','important');const available=heading.clientWidth;if(available>0&&node.scrollWidth>available)node.style.setProperty('font-size',(max*available/node.scrollWidth*.98)+'px','important');}};fit();window.addEventListener('resize',fit);if(document.fonts)document.fonts.ready.then(fit);})();

if(el('archive-copy-info79')){
 const info=el('archive-copy-info79'),total=el('archive-copy-total79'),count=el('copy-count');let existing=0,seq=0,timer;
 window.updateArchiveTotal79=()=>{info.hidden=!existing;total.hidden=!existing;info.textContent=existing?'(Arşivinizde '+existing+' nüsha kayıtlı)':'';total.textContent=existing?'Kayıt sonrası toplam nüsha: '+(existing+Math.min(200,Math.max(1,Math.floor(Number(count.value)||1)))):'';};
 window.refreshArchiveCopies79=()=>{clearTimeout(timer);const token=++seq;existing=0;window.updateArchiveTotal79();const isbn=isbnInput.value.trim();if(![10,13].includes(isbn.replace(/[^0-9X]/gi,'').length))return;timer=setTimeout(async()=>{try{const r=await fetch('/metadata/copy-count?'+new URLSearchParams({isbn}),{cache:'no-store'});if(!r.ok)return;const d=await r.json();if(token===seq&&isbn===isbnInput.value.trim()){existing=Number(d.count)||0;window.updateArchiveTotal79();}}catch(e){}},180);};
 isbnInput.addEventListener('input',window.refreshArchiveCopies79);count.addEventListener('input',window.updateArchiveTotal79);window.addEventListener('DOMContentLoaded',window.refreshArchiveCopies79);window.refreshArchiveCopies79();
}
