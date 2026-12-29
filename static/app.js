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
 for(const k of ['title','author','publisher','publication_year','page_count','isbn','genre','cover_url','notes'])if(el(k))el(k).value=d[k]||'';
 el('cover_image').value=d.cover_image||'__remove__';el('origin').value=['Yerli','Yabancı'].includes(d.origin)?d.origin:'Belirtilmemiş';updateCover();
 if(el('origin').value==='Belirtilmemiş'&&d.title&&d.author){try{const r=await fetch('/metadata/origin?'+new URLSearchParams({title:d.title,author:d.author,isbn:d.isbn||''}));const o=await r.json();if(el('title').value===d.title&&el('author').value===d.author&&el('origin').value==='Belirtilmemiş'&&['Yerli','Yabancı'].includes(o.origin))el('origin').value=o.origin;}catch(e){}}
}
if(lookup)lookup.onclick=async()=>{const isbn=isbnInput.value.trim(),title=el('title').value.trim(),author=el('author').value.trim();if(!isbn&&!title){alert('ISBN veya kitap adı girin.');return;}lookup.disabled=true;lookup.textContent='Aranıyor…';const out=el('lookup-results');out.replaceChildren();try{const r=await fetch((isbn?'/isbn/'+encodeURIComponent(isbn):'/metadata/search')+'?'+new URLSearchParams({title,author}));const d=await r.json();if(!r.ok)throw Error(d.message||'Arama başarısız');if(d.found){await applyCandidate(d);out.textContent='Bilgiler bulundu. Kaydetmeden önce kontrol edin.';}else if(d.candidates?.length){out.textContent='Doğru kitabı seçin:';for(const c of d.candidates){const b=document.createElement('button');b.type='button';b.className='btn secondary lookup-result';b.textContent=[c.title,c.author,c.publisher,c.isbn,(c.sources||[]).join(', ')].filter(Boolean).join(' · ');b.onclick=async()=>{if(c.isbn&&!(c.sources||[]).includes('Mevcut envanter')){try{const r=await fetch('/isbn/'+encodeURIComponent(c.isbn));const d=await r.json();if(d.found)c={...c,...d};}catch(e){}}await applyCandidate(c);out.textContent='Kitap seçildi.';};out.append(b);}}else out.textContent='Sonuç bulunamadı. Kitap adıyla tekrar arayın veya elle doldurun.';}catch(e){out.textContent=e.message;}finally{lookup.disabled=false;lookup.textContent='Kitap bilgilerini getir';}};
window.addEventListener('pagehide',stopCamera);
el('cover_url')?.addEventListener('change',()=>{el('cover_image').value='__remove__';updateCover();});
el('cover-remove')?.addEventListener('click',()=>{el('cover_image').value='__remove__';el('cover_url').value='';updateCover();});
for(const id of ['cover-camera','cover-file'])el(id)?.addEventListener('change',async e=>{const file=e.target.files[0];if(!file)return;try{const img=await createImageBitmap(file);const scale=Math.min(1,900/Math.max(img.width,img.height));const c=document.createElement('canvas');c.width=Math.max(1,Math.round(img.width*scale));c.height=Math.max(1,Math.round(img.height*scale));const ctx=c.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(img,0,0,c.width,c.height);el('cover_image').value=c.toDataURL('image/jpeg',.8);el('cover_url').value='';updateCover();img.close();}catch(e){alert('Fotoğraf açılamadı.');}});
if(el('copy-count')){const count=el('copy-count'),mode=el('copy-mode'),container=el('copy-rows'),base=document.querySelector('[name=inventory_no]'),shelf=el('shelf');let saved=[];function render(){const old=[...container.querySelectorAll('.copy-row')].map(r=>[r.children[1].value,r.children[2].value]);if(old.length)saved=old;container.replaceChildren();const n=Math.min(200,Math.max(1,Number(count.value)||1));for(let i=0;i<n;i++){const row=document.createElement('div');row.className='copy-row';const label=document.createElement('span');label.textContent=(i+1)+'. nüsha';const no=document.createElement('input');no.name='copy_no';no.type='number';no.min=1;no.required=true;no.setAttribute('aria-label','Envanter numarası '+(i+1));no.value=mode.value==='serial'?Number(base.value)+i:(saved[i]?.[0]||'');no.readOnly=mode.value==='serial';const sh=document.createElement('input');sh.name='copy_shelf';sh.maxLength=40;sh.setAttribute('aria-label','Raf '+(i+1));sh.value=mode.value==='serial'?shelf.value:(saved[i]?.[1]??shelf.value);sh.readOnly=mode.value==='serial';row.append(label,no,sh);container.append(row);}}for(const e of [count,mode,base,shelf])e.addEventListener('change',render);shelf.addEventListener('input',()=>{if(mode.value==='serial')render();});document.querySelector('.form-card').addEventListener('submit',()=>{if(mode.value==='serial')render();});window.restoreCopies=rows=>{container.replaceChildren();saved=rows;count.value=rows.length||1;mode.value='custom';render();updateCover();};render();}
