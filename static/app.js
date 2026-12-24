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
    if (!('BarcodeDetector' in window)) { alert('Bu tarayıcı barkod taramayı desteklemiyor. “Numarayı oku” seçeneğini deneyebilirsin.'); return; }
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

const ocrBtn = document.getElementById('ocrButton');
if (ocrBtn) ocrBtn.addEventListener('click', async () => {
  try { await startCamera(); statusEl.textContent = 'ISBN numarasını ekranda net ve büyük görünecek şekilde tut, sonra “Kameradaki numarayı tanı” düğmesine bas.'; }
  catch (e) { stopCamera(); alert('Kamera açılamadı. Kamera iznini ve HTTPS bağlantısını kontrol et.'); }
});

document.getElementById('stopCameraButton')?.addEventListener('click', stopCamera);
document.getElementById('readNumberButton')?.addEventListener('click', async () => {
  const button = document.getElementById('readNumberButton');
  if (!cameraStream || !video.videoWidth) return;
  if (!window.Tesseract) { alert('Rakam tanıma kütüphanesi yüklenemedi. İnternet bağlantısını kontrol et.'); return; }
  button.disabled = true; button.textContent = 'Rakamlar tanınıyor...';
  try {
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth; canvas.height = video.videoHeight;
    const ctx = canvas.getContext('2d', {willReadFrequently:true});
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const result = await Tesseract.recognize(canvas, 'eng', {logger: m => { if (m.status === 'recognizing text') statusEl.textContent = `Rakamlar okunuyor: %${Math.round((m.progress || 0)*100)}`; }});
    const text = result.data.text.replace(/[^0-9Xx]/g, '');
    const match = text.match(/(?:97[89]\d{10}|\d{9}[\dXx])/);
    if (match) { isbnInput.value = match[0].toUpperCase(); statusEl.textContent = 'ISBN numarası okundu. Şimdi bilgileri getirebilirsin.'; stopCamera(); }
    else { statusEl.textContent = 'Numara net okunamadı. Kamerayı yaklaştırıp tekrar dene veya elle yaz.'; }
  } catch (e) { statusEl.textContent = 'Rakam tanıma başarısız oldu. Tekrar deneyebilirsin.'; }
  finally { button.disabled = false; button.textContent = 'Kameradaki numarayı tanı'; }
});

const lookup = document.getElementById('lookupButton');
if (lookup) lookup.addEventListener('click', async () => {
  const isbn = isbnInput.value.trim().replace(/[^0-9Xx]/g, '').toUpperCase();
  if (!isbn) { alert('Önce ISBN gir veya kamerayla okut.'); return; }
  lookup.disabled = true; lookup.textContent = 'Kaynaklar aranıyor...';
  try {
    const r = await fetch('/isbn/' + encodeURIComponent(isbn));
    const d = await r.json();
    if (!r.ok) throw new Error(d.message || 'ISBN sorgusu başarısız.');
    if (!d.found) { alert('Bu ISBN için kaynaklarda kitap bilgisi bulunamadı. Alanları elle doldurabilirsin.'); }
    else {
      for (const k of ['title','author','publisher','publication_year','language','page_count','isbn']) {
        const el = document.getElementById(k);
        // Var olan kullanıcı girişini ezme; yalnızca boş alanı doldur.
        if (el && d[k] && !el.value.trim()) el.value = d[k];
      }
      const names = (d.sources || []).join(', ') || 'kataloglar';
      const missing = ['title','author','publisher','publication_year','page_count'].filter(k => !d[k]);
      alert(`Bilgiler bulundu. Kaynaklar: ${names}.` + (missing.length ? ` Bulunamayan alanlar: ${missing.join(', ')}.` : '') + ' Kaydetmeden önce kontrol et.');
    }
  } catch (e) { alert(e.message || 'ISBN sorgusu yapılamadı. Bilgileri elle girebilirsin.'); }
  finally { lookup.disabled = false; lookup.textContent = 'ISBN ile bilgileri getir'; }
});

window.addEventListener('pagehide', stopCamera);
