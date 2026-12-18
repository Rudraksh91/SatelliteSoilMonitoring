/* TERRA-CORE · DOOMSDAY theme runtime (see doom.css).
   Drifting embers, plus swapping the app icon / favicon. Idle unless
   <html data-theme="doom"> is set, and off for prefers-reduced-motion. */
(function(){
  'use strict';
  var root=document.documentElement;
  var reduce=window.matchMedia&&matchMedia('(prefers-reduced-motion:reduce)').matches;
  var cv=null,ctx=null,raf=0,last=0,W=0,H=0,P=[];
  var N=44;                         // few, small, slow: it must stay cheap beside the map and charts

  function isDoom(){return root.getAttribute('data-theme')==='doom';}

  // ── icons ────────────────────────────────────────────────────
  var ORIG=new WeakMap();
  function swapIcons(on){
    var imgs=document.querySelectorAll('img[src$="icons/icon.svg"],img[src$="icons/warden-icon.svg"]');
    imgs.forEach(function(im){
      if(on){ if(!ORIG.has(im))ORIG.set(im,im.getAttribute('src')); im.setAttribute('src','icons/warden-icon.svg'); }
      else if(ORIG.has(im)){ im.setAttribute('src',ORIG.get(im)); ORIG.delete(im); }
    });
    var fav=document.querySelector('link[rel="icon"][type="image/svg+xml"]');
    if(fav){ if(on){ if(!fav.dataset.orig)fav.dataset.orig=fav.getAttribute('href'); fav.setAttribute('href','icons/warden-icon.svg'); }
             else if(fav.dataset.orig){ fav.setAttribute('href',fav.dataset.orig); } }
    var tc=document.querySelector('meta[name="theme-color"]');
    if(tc)tc.setAttribute('content',on?'#040706':'#060a09');
  }

  // ── embers ───────────────────────────────────────────────────
  function spawn(p,initial){
    p.x=Math.random()*W;
    p.y=initial?Math.random()*H:H+10;
    p.r=.6+Math.random()*1.7;
    p.vy=-(14+Math.random()*30);         // px / second, drifting up
    p.vx=(Math.random()-.5)*10;
    p.ph=Math.random()*6.28;
    p.hue=Math.random()<.7?'green':'ember';
    p.a=.25+Math.random()*.55;
    return p;
  }
  function size(){
    if(!cv)return;
    var d=Math.min(window.devicePixelRatio||1,2);
    W=window.innerWidth;H=window.innerHeight;
    cv.width=W*d;cv.height=H*d;ctx.setTransform(d,0,0,d,0,0);
  }
  function frame(t){
    raf=requestAnimationFrame(frame);
    if(t-last<33)return;                 // ~30 fps is plenty for ash
    var dt=Math.min((t-last)/1000,.1);last=t;
    ctx.clearRect(0,0,W,H);
    for(var i=0;i<P.length;i++){
      var p=P[i];
      p.y+=p.vy*dt;p.x+=(p.vx+Math.sin(t/900+p.ph)*8)*dt;
      if(p.y<-12||p.x<-12||p.x>W+12)spawn(p,false);
      var fade=Math.min(1,Math.max(0,p.y/(H*.35)));   // dim as they rise out of view
      ctx.globalAlpha=p.a*fade;
      ctx.fillStyle=p.hue==='green'?'#43ff8f':'#ff7a45';
      ctx.shadowColor=ctx.fillStyle;ctx.shadowBlur=p.r*5;
      ctx.beginPath();ctx.arc(p.x,p.y,p.r,0,6.2832);ctx.fill();
    }
    ctx.globalAlpha=1;ctx.shadowBlur=0;
  }
  function start(){
    if(reduce||raf)return;
    if(!cv){
      cv=document.createElement('canvas');cv.id='doom-embers';cv.setAttribute('aria-hidden','true');
      document.body.appendChild(cv);ctx=cv.getContext('2d');
      window.addEventListener('resize',size);
    }
    size();
    P=[];for(var i=0;i<N;i++)P.push(spawn({},true));
    last=0;raf=requestAnimationFrame(frame);
  }
  function stop(){ if(raf){cancelAnimationFrame(raf);raf=0;} if(ctx)ctx.clearRect(0,0,W,H); }

  function sync(){
    var on=isDoom();
    swapIcons(on);
    if(on&&!document.hidden)start();else stop();
  }
  document.addEventListener('visibilitychange',sync);
  new MutationObserver(sync).observe(root,{attributes:true,attributeFilter:['data-theme']});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',sync);else sync();
})();
