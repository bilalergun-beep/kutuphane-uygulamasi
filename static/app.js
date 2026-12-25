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

const lookup = document.getElementById('lookupButton');
if (lookup) lookup.addEventListener('click', async () => {
  const isbn = isbnInput.value.trim().replace(/[^0-9Xx]/g, '').toUpperCase();
  const title = document.getElementById('title').value.trim(), author = document.getElementById('author').value.trim();
  if (!isbn && !(title && author)) { alert('ISBN veya kitap adı ve yazar gir.'); return; }
  lookup.disabled = true; lookup.textContent = 'Kaynaklar aranıyor...';
  try {
    const r = await fetch((isbn ? '/isbn/' + encodeURIComponent(isbn) : '/metadata/search') + '?' + new URLSearchParams({title,author}));
    const d = await r.json();
    if (!r.ok) throw new Error(d.message || 'ISBN sorgusu başarısız.');
    const diagnostic = Object.entries(d.diagnostics || {}).map(([k,v]) => k + ': ' + v).join('\n');
    if (!d.found) { alert('Bu ISBN için kaynaklarda kitap bilgisi bulunamadı. Alanları elle doldurabilirsin.\n' + diagnostic); }
    else {
      for (const k of ['title','author','publisher','publication_year','page_count','isbn','genre','cover_url','notes']) {
        const el = document.getElementById(k);
        // Var olan kullanıcı girişini ezme; yalnızca boş alanı doldur.
        if (el && d[k] && !el.value.trim()) el.value = d[k];
      }
      const origin = document.getElementById("origin");
      if (origin && origin.value === "Belirtilmemiş" && ["Yerli","Yabancı"].includes(d.origin)) origin.value=d.origin;
      updateCover();
      const names = (d.sources || []).join(', ') || 'kataloglar';
      const missing = ['title','author','publisher','publication_year','page_count','genre','cover_url','notes','origin'].filter(k => !d[k]);
      alert(`Bilgiler bulundu. Kaynaklar: ${names}.` + (missing.length ? ` Bulunamayan alanlar: ${missing.map(k => ({origin:'Yerli / Yabancı',notes:'Kitap açıklaması',genre:'Kategori',cover_url:'Kapak resmi',title:'Kitap adı',author:'Yazar',publisher:'Yayınevi',publication_year:'Basım yılı',page_count:'Sayfa sayısı'}[k] || k)).join(', ')}.` : '') + ' Kaydetmeden önce kontrol et.');
    }
  } catch (e) { alert(e.message || 'ISBN sorgusu yapılamadı. Bilgileri elle girebilirsin.'); }
  finally { lookup.disabled = false; lookup.textContent = 'ISBN / ad ve yazar ile bilgileri getir'; }
});

window.addEventListener('pagehide', stopCamera);

function updateCover(){const input=document.getElementById('cover_url'), img=document.getElementById('cover-preview');if(!input||!img)return;img.hidden=!input.value.startsWith('https://');if(!img.hidden)img.src=input.value;}
document.getElementById('cover_url')?.addEventListener('change',updateCover);
