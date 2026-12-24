const scanBtn=document.getElementById('scanButton');
if(scanBtn){
 let stream=null;
 scanBtn.addEventListener('click',async()=>{
  const video=document.getElementById('camera');
  if(!('BarcodeDetector' in window)){alert('Bu tarayıcı barkod taramayı desteklemiyor. ISBN numarasını elle girebilirsiniz.');return;}
  try{
   stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}}});
   video.srcObject=stream;video.classList.remove('hidden');await video.play();
   const detector=new BarcodeDetector({formats:['ean_13','ean_8','code_128']});
   const scan=async()=>{if(!stream)return;try{const codes=await detector.detect(video);if(codes.length){document.getElementById('isbn').value=codes[0].rawValue;stream.getTracks().forEach(t=>t.stop());stream=null;video.classList.add('hidden');}}catch(e){}if(stream)requestAnimationFrame(scan);};
   scan();
  }catch(e){alert('Kamera açılamadı. Tarayıcı kamera iznini ve HTTPS bağlantısını kontrol edin.');}
 });
}
const lookup=document.getElementById('lookupButton');
if(lookup)lookup.addEventListener('click',async()=>{
 const isbn=document.getElementById('isbn').value.trim();if(!isbn){alert('Önce ISBN girin veya barkod okutun.');return;}
 lookup.disabled=true;lookup.textContent='Aranıyor...';
 try{const r=await fetch('/isbn/'+encodeURIComponent(isbn));const d=await r.json();if(!d.found){alert('ISBN ile kitap bilgisi bulunamadı. Alanları elle doldurabilirsiniz.');}
 else{for(const k of ['title','author','publisher','publication_year','language','isbn']){const el=document.getElementById(k);if(el&&d[k])el.value=d[k];}alert('Kitap bilgileri getirildi. Kaydetmeden önce kontrol edin.');}}
 catch(e){alert('ISBN sorgusu yapılamadı. Bilgileri elle girebilirsiniz.');}
 lookup.disabled=false;lookup.textContent='ISBN ile bilgileri getir';
});
