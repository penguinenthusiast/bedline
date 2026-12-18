/* Ambient painting and reading tools. The complete study remains ordinary HTML. */
(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const project = document.body.dataset.room;
  const bar = $('.bh-bar'), home = $('.bh-home'), cover = $('.bh-cover');
  // Keep the controls in front of the reading column even after leaving the painting.
  document.body.prepend(bar);
  // On the published site the portfolio repository is the domain root, so the room is /v25d/.
  const live = location.hostname.endsWith('.github.io');
  const portfolio = new URL(live ? '/v25d/' : '../../prototypes/v25d/', location.href);
  portfolio.hash = '/work/' + project;
  const room = home.textContent.trim();
  function linkRoom() {
    home.href = portfolio.href;
    home.setAttribute('aria-label', 'Back to ' + room.toLowerCase());
  }
  if (location.protocol === 'file:') {
    // The Three.js portfolio needs its local HTTP server.
    home.href = 'http://127.0.0.1:8126/prototypes/v25d/' + portfolio.hash;
  } else if (live) linkRoom();
  else if (location.pathname.endsWith('/' + (project === 'cohort' ? 'cohort_atlas' : project) + '/docs/case-study.html')
      && ['localhost','127.0.0.1','[::1]'].includes(location.hostname)) linkRoom();
  else if (document.referrer.split('#')[0].split('?')[0] === portfolio.href.split('#')[0]) linkRoom();
  else {
    home.querySelector('span').textContent = 'Back to top';
    home.querySelector('svg').style.transform = 'rotate(90deg)';
  }

  const menu = $('#chapters'), guide = $('#guide');
  const aside = $('nav.toc,nav.rail');
  const rail = document.createElement('nav');
  rail.className = 'toc';
  rail.setAttribute('aria-label','Study chapters');
  const head = document.createElement('div');
  head.className = 'bh-index-head';
  head.append($('.bh-seal').cloneNode(true), $('.bh-title').textContent.trim());
  rail.append(head,menu.querySelector('ol').cloneNode(true),menu.querySelector('.bh-ask').cloneNode(true));
  if (project === 'cohort') {
    aside.remove();
    $('.wrap').prepend(rail);
  } else aside.replaceWith(rail);
  const end = document.createElement('div');
  end.className = 'bh-exit';
  const back = home.cloneNode(true);
  const top = document.createElement('a');
  top.href = '#study-start';top.textContent = 'Back to top ↑';
  if (back.hash !== '#study-start') end.append(back);
  end.append(top);
  $('.page, .bh-pages').append(end);
  // Scroll only the graphic. Its title and interpretation stay within the page.
  document.querySelectorAll('.sect figure > svg').forEach(svg=>{
    const frame = document.createElement('div');
    frame.className = 'bh-plot';
    svg.replaceWith(frame);
    frame.append(svg);
  });
  const frames = [...document.querySelectorAll('.bh-plot,.chart,.panel,.tablewrap,.scroller')];
  function scrollHints() {
    for (const frame of frames) {
      const wide = frame.scrollWidth > frame.clientWidth + 2;
      frame.classList.toggle('bh-wide',wide);
      if (wide && !frame.hasAttribute('tabindex')) {
        frame.tabIndex = 0;
        frame.dataset.scrollFocus = 'true';
      } else if (!wide && frame.dataset.scrollFocus) {
        frame.removeAttribute('tabindex');
        delete frame.dataset.scrollFocus;
      }
    }
  }
  addEventListener('resize',scrollHints);
  document.fonts?.ready.then(scrollHints);
  scrollHints();
  let opener;
  document.addEventListener('click', event => {
    const trigger = event.target.closest('[data-open]');
    if (trigger) {
      const current = $('dialog.bh-dialog[open]');
      if (current) current.close();
      else opener = trigger;
      const dlg = document.getElementById(trigger.dataset.open);
      dlg.showModal();
      dlg.scrollTop = 0;
      return;
    }
    const dlg = event.target.closest('dialog.bh-dialog');
    if (!dlg) return;
    if (event.target.closest('a')) {
      const target = document.getElementById(event.target.closest('a').hash.slice(1));
      opener = null;dlg.close();
      if (target) { target.tabIndex = -1; target.focus({preventScroll:true}); }
    } else if (event.target === dlg) {
      const r = dlg.getBoundingClientRect();
      if (event.clientX<r.left || event.clientX>r.right || event.clientY<r.top || event.clientY>r.bottom) dlg.close();
    }
  });
  for (const dlg of [menu,guide]) dlg.addEventListener('close',()=>{
    if (opener && !$('dialog.bh-dialog[open]')) { opener.focus({preventScroll:true});opener=null; }
  });
  const links = [...rail.querySelectorAll('ol a')], list = [...menu.querySelectorAll('ol a')];
  const stops = links.map(a=>document.getElementById(a.hash.slice(1)));
  const progress = $('.bh-progress');
  let current = -1, pending = false;
  function read() {
    pending = false;
    bar.classList.toggle('bh-solid', scrollY > 34);
    const max = Math.max(1,document.documentElement.scrollHeight-innerHeight);
    progress.style.transform = 'scaleX('+Math.min(1,Math.max(0,scrollY/max))+')';
    let n = 0;
    stops.forEach((el,i)=>{ if (el && el.getBoundingClientRect().top <= innerHeight * 0.32) n=i; });
    if (scrollY>=max-2) n=stops.length-1;
    if (current === n) return;
    current = n;
    links.forEach((a,i)=>[a,list[i]].forEach(el=>el.setAttribute('aria-current',String(i===n))));
    const active = links[n];
    if (active.offsetTop < rail.scrollTop || active.offsetTop+active.offsetHeight > rail.scrollTop+rail.clientHeight)
      rail.scrollTop = Math.max(0,active.offsetTop-rail.clientHeight*.4);
  }
  function track(){ if (!pending) { pending=true;requestAnimationFrame(read); } }
  addEventListener('scroll',track,{passive:true});addEventListener('resize',track);
  document.fonts?.ready.then(track);read();

  const button = $('.bh-quiet'), pref = matchMedia('(prefers-reduced-motion: reduce)');
  let quiet=pref.matches, visible=true, raf=0, time=0, last=0;
  try {quiet = quiet || localStorage.getItem('study-quiet')==='1';}catch {}
  function motion(value) {
    quiet=value;
    document.documentElement.classList.toggle('bh-still',quiet);
    button.setAttribute('aria-pressed',String(quiet));
    button.querySelector('span').textContent=quiet?'Resume motion':'Quiet mode';
    button.title=quiet?'Resume motion':'Quiet mode';
    window.dispatchEvent(new CustomEvent('study-motion',{detail:{quiet}}));
    run();
  }
  button.addEventListener('click',()=>{
    motion(!quiet);
    try {localStorage.setItem('study-quiet',quiet?'1':'0');}catch {}
  });
  pref.addEventListener('change',e=>motion(e.matches));

  // The canvas shares the painted room's 16:9 coordinates, even when a phone crops it.
  const canvas=$('.bh-air'), ctx=canvas.getContext('2d');
  const W=canvas.width,H=canvas.height;
  const {sin,cos,PI}=Math;
  const motes=Array.from({length:project==='cohort'?64:34},()=>({
    x:Math.random(),y:Math.random(),phase:Math.random()*PI*2,speed:0.5+Math.random(),r:1+Math.random()*1.5
  }));
  function glow(x,y,r,col,a) {
    const grad=ctx.createRadialGradient(x,y,0,x,y,r);
    grad.addColorStop(0,'rgba('+col+','+a+')');grad.addColorStop(1,'rgba('+col+',0)');
    ctx.fillStyle=grad;ctx.fillRect(x-r,y-r,2*r,2*r);
  }
  function steam(x,y,height,width,phase) {
    for(let i=0;i<22;i++){
      const f=(i/22+time*.135+phase)%1;
      const sway=sin(6*f+time*.62+phase*7)*width*f + sin(11*f-time*.4)*8*f;
      glow(x+sway,y-height*f,6+f*width,'255,245,220',.088*sin(PI*f));
    }
  }
  function ripples(x,y,r) {
    for(let i=0;i<3;i++){
      const f=(i/3+time*.17)%1;
      ctx.beginPath();ctx.strokeStyle='rgba(202,236,255,'+.5*sin(PI*f)+')';ctx.lineWidth=1.3;
      ctx.ellipse(x,y,r*f,r*f*.15,0,0,PI*2);ctx.stroke();
    }
  }
  // A pair of little folded-wing moths banking around the lights.
  function moth(x,y,s,p) {
    const a=p+time*.47;
    ctx.save();ctx.translate(x+sin(a)*67+sin(2.1*a)*9,y+cos(1.6*a)*28+sin(a*4)*5);
    ctx.rotate(.4*sin(a)+.19*cos(2.4*a));ctx.scale(s,s);
    glow(0,0,19,'255,220,130',.35);
    const flap=.25+.75*(.5+.5*sin(time*11+p+sin(a)));
    for(const sign of [-1,1]){
      ctx.save();ctx.scale(sign*flap,1);
      ctx.fillStyle='#ffeba8';ctx.beginPath();ctx.moveTo(0,1);ctx.bezierCurveTo(2,-8,13,-11,10,-3);
      ctx.bezierCurveTo(9,1,6,2,4,2);ctx.quadraticCurveTo(8,9,0,4);ctx.fill();ctx.restore();
    }
    ctx.restore();
  }
  function paint(){
    if (!ctx) return;
    ctx.clearRect(0,0,W,H);ctx.globalCompositeOperation='screen';
    const pulse=.55+.18*sin(time*1.7)+.12*sin(time*.83);
    if(project==='variant'){
      glow(661,399,104,'255,180,71',pulse*.69);glow(499,258,58,'255,163,83',pulse*.6);
      moth(714,323,.73,1);moth(976,236,.52,2);
    }else if(project==='ligand'){
      steam(460,369,144,27,0);steam(461,376,108,22,.6);
      for(let i=0;i<4;i++)glow(609+i*68,451,44,['255,184,63','69,250,184','255,87,43','129,201,255'][i],.38+.17*sin(i*2+time*1.45));
      glow(791,197,83,'255,178,73',pulse*.48);moth(807,244,.8,1);moth(376,286,.6,4);
    }else if(project==='cohort'){
      glow(745,103,112,'233,238,255',pulse*.38);steam(781,518,168,38,.15);steam(584,515,142,48,.5);
      ripples(674,552,96);ripples(792,530,49);
    }else{
      glow(854,381,82,'255,187,83',pulse*.65);glow(298,375,56,'247,193,107',pulse*.61);
      ripples(898,608,66);ripples(510,622,85);
      for(let i=0;i<6;i++){
        const f=(time*.052+i*.168)%1,x=532+i*103+55*sin(time*.42+i*2.2),y=H*f;
        ctx.save();ctx.translate(x,y);ctx.rotate(.7*sin(time+i)+f*5);
        ctx.fillStyle='rgba(239,105,40,'+sin(f*PI)*.82+')';ctx.beginPath();ctx.moveTo(-9,0);ctx.quadraticCurveTo(1,-7,9,1);ctx.quadraticCurveTo(-3,5,-9,0);ctx.fill();ctx.restore();
      }
    }
    for(const m of motes) {
      const star=project==='cohort',a=m.phase+time*m.speed*.49;
      const x=W*m.x+(star?0:18*sin(a)),y=star?m.y*H*.35:H*((m.y+1-(time*m.speed*.013)%1)%1)+9*cos(a);
      const d=(.5+.5*sin(a*2.4))*(star?.85:Math.max(0,sin(y/H*PI)));
      const col=star?'192,221,255':project==='folio'?'153,241,216':'255,207,108';
      glow(x,y,m.r*(star?2:5),col,d*.52);
      ctx.fillStyle='rgba(255,250,216,'+d+')';ctx.beginPath();ctx.arc(x,y,m.r*(star?.54:.78),0,2*PI);ctx.fill();
    }
  }
  function tick(now){
    raf=0;
    if (quiet || !visible || document.hidden) return;
    if (!last || now-last>=32){time+=Math.min(.07,(now-last)/1000);last=now;paint();}
    raf=requestAnimationFrame(tick);
  }
  function run(){
    if (raf) cancelAnimationFrame(raf);
    raf=0;last=0;
    if (!visible || document.hidden) return;
    if (quiet) paint();else raf=requestAnimationFrame(tick);
  }
  if ('IntersectionObserver' in window) new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;run();}).observe(cover);
  document.addEventListener('visibilitychange',run);
  motion(quiet);
})();
