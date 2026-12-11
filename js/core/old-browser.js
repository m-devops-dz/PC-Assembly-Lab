/* Internet Explorer, a very old browser, or Windows 7 / 8: suggest Firefox ESR (Mozilla's browser for companies).
   The links are the full offline installers: download once, copy to the other PCs on a USB stick.
   Windows 7 / 8 / 8.1 get Firefox ESR 115, the last one that runs there.
   Loaded first and written in old JavaScript (var, no arrows, no classList) so IE can run it: i18n.js can't load there,
   so the text is kept here. IE / old browser: a card over the whole page (the app can't run). Windows 7 with a newer
   browser that isn't Firefox: a small bar that can be closed (remembered in localStorage "pcLabOldOs"). */
(function(){
  var ua=navigator.userAgent||"";
  var ie=/MSIE |Trident\//.test(ua);
  var oldOs=/Windows NT 6\.[0-3]/.test(ua);            // Vista, 7, 8, 8.1
  var old=ie;
  if(!old){ try{ (new Function("class A{}; let f=(x=1)=>x; return `${f()}`"))(); }catch(e){ old=true; } }
  if(!old&&!(oldOs&&!/Firefox\//.test(ua))) return;
  var lang="ar"; try{ var s=JSON.parse(sessionStorage.getItem("pclab")||"{}"); if(s&&s.lang==="en") lang="en"; }catch(e){}
  var x64=/Win64|WOW64|x64/.test(ua)?"win64":"win";
  var prod=oldOs?"firefox-esr115-latest-ssl":"firefox-esr-latest-ssl";
  function link(l){ return "https://download.mozilla.org/?product="+prod+"&os="+x64+"&lang="+(l==="ar"?"ar":"en-US"); }
  var ENT="https://www.mozilla.org/firefox/enterprise/";
  var T={
    ar:{h:old?"هذا المتصفح قديم جدًا":"ويندوز 7 / 8: ننصح بفايرفوكس",
      p:(old?"لا يعمل مختبر تجميع الحاسوب على إنترنت إكسبلورر ولا على المتصفحات القديمة جدًا.":"متصفحك يعمل الآن، لكن المتصفحات الأخرى لم تعد تُحدَّث على هذا الإصدار من ويندوز.")+
        (oldOs?" ثبّت Firefox ESR 115، آخر إصدار من فايرفوكس يعمل على ويندوز 7 و 8.":" ثبّت Firefox ESR، نسخة فايرفوكس الخاصة بالشركات."),
      off:"الرابط هو المثبّت الكامل الذي يعمل دون إنترنت: نزّله مرة واحدة ثم انسخه على فلاشة إلى بقية الحواسيب.",
      dl:"تنزيل Firefox ESR (مثبّت كامل)", ent:"صفحة فايرفوكس للشركات", close:"إغلاق"},
    en:{h:old?"This browser is too old":"Windows 7 / 8: we suggest Firefox",
      p:(old?"PC Assembly Lab doesn't run in Internet Explorer or in very old browsers.":"Your browser works now, but other browsers no longer get updates on this version of Windows.")+
        (oldOs?" Install Firefox ESR 115, the last Firefox that runs on Windows 7 and 8.":" Install Firefox ESR, Firefox for companies."),
      off:"The link is the full installer that works offline: download it once, then copy it to the other PCs on a USB stick.",
      dl:"Download Firefox ESR (full installer)", ent:"Firefox for enterprise page", close:"Close"}};
  function block(l){ var t=T[l];
    return '<div dir="'+(l==="ar"?"rtl":"ltr")+'" style="margin:0 0 18px">'+
      '<h2 style="margin:0 0 8px;font-size:22px">'+t.h+'</h2><p style="margin:0 0 8px;line-height:1.6">'+t.p+'</p>'+
      '<p style="margin:0 0 12px;line-height:1.6;color:#b9c0c8">'+t.off+'</p>'+
      '<a href="'+link(l)+'" style="display:inline-block;background:#e8b33a;color:#1b1c1f;padding:10px 16px;border-radius:6px;font-weight:bold;text-decoration:none">'+t.dl+'</a> '+
      '<a href="'+ENT+'" target="_blank" style="color:#8fc3ff;margin:0 12px">'+t.ent+'</a></div>'; }
  function show(){
    var d=document.createElement("div");
    if(old){
      d.style.cssText="position:fixed;left:0;top:0;right:0;bottom:0;z-index:2147483647;background:#16171a;color:#eef0f2;overflow:auto;font:16px Tahoma,Arial,sans-serif";
      d.innerHTML='<div style="max-width:640px;margin:40px auto;padding:0 16px">'+block(lang)+'<hr style="border:0;border-top:1px solid #333;margin:8px 0 18px">'+block(lang==="ar"?"en":"ar")+'</div>';
    } else {
      try{ if(localStorage.getItem("pcLabOldOs")) return; }catch(e){}
      d.style.cssText="position:fixed;left:12px;right:12px;bottom:12px;z-index:2147483647;max-width:560px;margin:0 auto;background:#1f2125;color:#eef0f2;border:1px solid #e8b33a;border-radius:10px;padding:16px 16px 4px;box-shadow:0 8px 30px rgba(0,0,0,.5);font:15px Tahoma,Arial,sans-serif";
      d.innerHTML=block(lang)+'<button type="button" style="position:absolute;top:8px;'+(lang==="ar"?"left":"right")+':8px;background:none;border:0;color:#eef0f2;font-size:20px;cursor:pointer" aria-label="'+T[lang].close+'">×</button>';
      d.getElementsByTagName("button")[0].onclick=function(){ try{ localStorage.setItem("pcLabOldOs","1"); }catch(e){} d.parentNode.removeChild(d); };
    }
    document.body.appendChild(d);
  }
  if(document.body) show(); else window.attachEvent?window.attachEvent("onload",show):window.addEventListener("load",show);
})();
