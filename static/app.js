
let currentSession=null, previewData=null;
const $=id=>document.getElementById(id);
$("bankFile").addEventListener("change",e=>$("bankName").textContent=e.target.files[0]?.name||"هنوز فایلی انتخاب نشده");
$("booksFile").addEventListener("change",e=>$("booksName").textContent=e.target.files[0]?.name||"هنوز فایلی انتخاب نشده");
function msg(t){$("message").textContent=t;$("message").classList.remove("hidden")}
function clearMsg(){$("message").classList.add("hidden")}
$("uploadForm").addEventListener("submit",async e=>{
 e.preventDefault();clearMsg();
 const b=$("bankFile").files[0], a=$("booksFile").files[0]; if(!b||!a)return msg("هر دو فایل را انتخاب کنید.");
 const fd=new FormData();fd.append("bank_file",b);fd.append("books_file",a);
 $("previewBtn").disabled=true;$("previewBtn").textContent="در حال بررسی فایل‌ها...";
 try{const r=await fetch("/api/preview",{method:"POST",body:fd});const d=await r.json();if(!r.ok)throw Error(d.detail||"خطا در خواندن فایل‌ها");previewData=d;currentSession=d.session_id;renderMappings();$("mappingPanel").classList.remove("hidden");$("mappingPanel").scrollIntoView({behavior:"smooth"});}
 catch(err){msg(err.message)}finally{$("previewBtn").disabled=false;$("previewBtn").textContent="بررسی فایل‌ها و تشخیص ستون‌ها　 ←"}
});
function fieldSelect(id,label,cols,value){
 return `<div class="field"><label>${label}</label><select id="${id}"><option value="">-- انتخاب نشده --</option>${cols.map(c=>`<option value="${esc(c)}" ${c===value?"selected":""}>${esc(c)}</option>`).join("")}</select></div>`;
}
function esc(s){return String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
const labels={date:"تاریخ",description:"شرح",reference:"شماره پیگیری / مرجع",debit:"بدهکار / برداشت",credit:"بستانکار / واریز",amount:"مبلغ خالص (در صورت وجود)",balance:"مانده"};
function renderMappings(){
 let html="";
 for(const [key,title] of [["bank","صورت‌حساب بانکی"],["books","صورت‌حساب حسابداری"]]){
  const obj=previewData[key], map=obj.mapping;
  html+=`<div class="mapping-block"><h3>${title} · ${esc(obj.filename)} · ${obj.rows} ردیف</h3><div class="mapping-grid">`;
  for(const [f,l] of Object.entries(labels))html+=fieldSelect(`${key}_${f}`,l,obj.columns,map[f]||"");
  html+="</div></div>";
 }
 $("mappingArea").innerHTML=html;
}
$("runBtn").addEventListener("click",async()=>{
 clearMsg();const mapping={bank_mapping:{},books_mapping:{}};
 for(const k of ["bank","books"])for(const f of Object.keys(labels))mapping[k+"_mapping"][f]=$(`${k}_${f}`).value;
 if(!mapping.bank_mapping.amount&&!mapping.bank_mapping.debit&&!mapping.bank_mapping.credit)return msg("برای فایل بانک، ستون مبلغ یا بدهکار/بستانکار را مشخص کنید.");
 if(!mapping.books_mapping.amount&&!mapping.books_mapping.debit&&!mapping.books_mapping.credit)return msg("برای فایل حسابداری، ستون مبلغ یا بدهکار/بستانکار را مشخص کنید.");
 $("runBtn").disabled=true;$("runBtn").textContent="در حال مغایرت‌گیری...";
 try{const r=await fetch("/api/reconcile",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({session_id:currentSession,...mapping})});const d=await r.json();if(!r.ok)throw Error(d.detail||"خطا در مغایرت‌گیری");renderResults(d);$("resultsPanel").classList.remove("hidden");$("resultsPanel").scrollIntoView({behavior:"smooth"});}
 catch(err){msg(err.message)}finally{$("runBtn").disabled=false;$("runBtn").textContent="تأیید و اجرای مغایرت‌گیری　 ←"}
});
function renderResults(d){
 const s=d.summary;
 $("resultStats").innerHTML=[["تطبیق‌شده",s.matched],["فقط در بانک",s.bank_only],["فقط در دفاتر",s.books_only],["کل ردیف‌ها",d.results.length]].map(x=>`<div class="mini-stat"><span>${x[0]}</span><b>${x[1]}</b></div>`).join("");
 $("resultBody").innerHTML=d.results.map(x=>`<tr><td><span class="pill ${x.status==="تطبیق‌شده"?"matched":"only"}">${x.status}</span></td><td>${esc(x.bank_date)}</td><td>${esc(x.bank_desc)}</td><td>${x.bank_amount??"—"}</td><td>${esc(x.book_date)}</td><td>${esc(x.book_desc)}</td><td>${x.book_amount??"—"}</td><td>${esc(x.reason)}</td></tr>`).join("");
 $("exportLink").href=`/api/export/${currentSession}`;
}
