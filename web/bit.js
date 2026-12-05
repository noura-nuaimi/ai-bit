// The Bit: the pixel character from the original AIbit prototype, unchanged.
// drawPet(canvas, stage, animated) draws stage 1 (Baby) to 6 (Master).
const PAL={1:{body:'#7c6af7',eye:'#fff',pupil:'#2a1a6a',accent:'#f76ac8',glow:'#c4bcfc'},2:{body:'#6af7c8',eye:'#fff',pupil:'#0a3a2a',accent:'#f7c86a',glow:'#b0fcee'},3:{body:'#f76ac8',eye:'#fff',pupil:'#5a0a3a',accent:'#6af7c8',glow:'#fcb0e0'},4:{body:'#f7c86a',eye:'#fff',pupil:'#4a2a00',accent:'#7c6af7',glow:'#fce4b0'},5:{body:'#6af7f7',eye:'#fff',pupil:'#003a4a',accent:'#f76ac8',glow:'#b0fcfc'},6:{body:'#f7d700',eye:'#fff',pupil:'#3a2a00',accent:'#7c6af7',glow:'#faf0a0'}};
function drawPet(canvas,stage,animated){
  const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height,s=Math.min(stage,6),p=PAL[s];
  const bob=animated?Math.sin(Date.now()/500)*1.5:0;
  ctx.clearRect(0,0,w,h);const px=w/16;
  const G=ctx.createRadialGradient(w/2,h*.85,0,w/2,h*.85,w*.4);G.addColorStop(0,p.glow+'55');G.addColorStop(1,'transparent');ctx.fillStyle=G;ctx.fillRect(0,0,w,h);
  function fp(x,y,c){if(!c)return;ctx.fillStyle=c;ctx.fillRect(Math.round(x*px),Math.round((y+bob/px)*px),Math.ceil(px),Math.ceil(px));}
  function gr(rows,ox,oy,c){rows.forEach((r,ry)=>r.forEach((v,rx)=>{if(v)fp(rx+ox,ry+oy,c);}));}
  if(s===1){gr([[0,0,1,1,1,1,0,0],[0,1,1,1,1,1,1,0],[1,1,1,1,1,1,1,1],[1,1,1,1,1,1,1,1],[1,1,1,1,1,1,1,1],[0,1,1,1,1,1,1,0],[0,0,1,1,1,1,0,0]],4,4,p.body);fp(6,6,p.eye);fp(6,6,p.pupil);fp(9,6,p.eye);fp(9,6,p.pupil);ctx.fillStyle=p.accent+'88';ctx.fillRect(5*px,(7+bob/px)*px,px,px);ctx.fillRect(10*px,(7+bob/px)*px,px,px);fp(7,3,p.accent);fp(7,2,p.accent);fp(7,1,p.glow);}
  else if(s===2){gr([[0,0,1,1,1,1,1,0,0],[0,1,1,1,1,1,1,1,0],[1,1,1,1,1,1,1,1,1],[0,1,1,1,1,1,1,1,0],[0,1,1,1,1,1,1,1,0],[0,0,1,1,1,1,1,0,0],[0,0,0,1,1,1,0,0,0]],3,4,p.body);fp(5,5,p.eye);fp(5,5,p.pupil);fp(8,5,p.eye);fp(8,5,p.pupil);fp(2,6,p.accent);fp(12,6,p.accent);fp(7,2,p.glow);fp(7,1,p.accent);}
  else if(s===3){gr([[0,0,1,1,1,1,0,0],[0,1,1,1,1,1,1,0],[1,1,1,1,1,1,1,1],[1,1,1,1,1,1,1,1],[0,1,1,1,1,1,1,0],[0,1,1,1,1,1,1,0]],4,2,p.body);fp(5,4,p.eye);fp(5,4,p.pupil);fp(8,4,p.eye);fp(8,4,p.pupil);fp(5,8,p.body);fp(8,8,p.body);fp(5,9,p.accent);fp(8,9,p.accent);fp(3,4,p.accent);fp(12,4,p.accent);fp(7,0,p.accent);fp(8,1,p.glow);}
  else if(s===4){gr([[0,1,1,1,1,1,0],[1,1,1,1,1,1,1],[1,1,1,1,1,1,1],[0,1,1,1,1,1,0]],4,1,p.body);gr([[0,1,1,1,1,1,0],[0,1,1,1,1,1,0],[0,1,1,1,1,1,0]],4,5,p.accent);fp(5,2,p.eye);fp(5,2,p.pupil);fp(8,2,p.eye);fp(8,2,p.pupil);fp(3,5,p.body);fp(3,6,p.body);fp(12,5,p.body);fp(12,6,p.body);fp(5,8,p.body);fp(8,8,p.body);fp(5,9,p.body);fp(8,9,p.body);[5,6,7,8,9].forEach(x=>fp(x,0,p.glow));}
  else if(s===5){gr([[0,1,1,1,1,1,0],[1,1,1,1,1,1,1],[1,1,1,1,1,1,1],[0,1,1,1,1,1,0]],4,0,p.body);gr([[1,1,1,1,1,1,1],[1,1,1,1,1,1,1],[1,1,1,1,1,1,1],[0,1,1,1,1,1,0]],4,4,p.accent);fp(5,1,p.glow);fp(8,1,p.glow);fp(3,4,p.body);fp(3,5,p.body);fp(2,6,p.body);fp(12,4,p.body);fp(12,5,p.body);fp(13,6,p.body);fp(5,8,p.body);fp(8,8,p.body);fp(4,9,p.body);fp(9,9,p.body);fp(4,10,p.glow);fp(9,10,p.glow);ctx.strokeStyle=p.glow+'cc';ctx.lineWidth=px*.4;ctx.beginPath();ctx.arc(w/2,.5*px+bob,w*.34,Math.PI*.8,Math.PI*.2);ctx.stroke();}
  else{ctx.fillStyle=p.glow+'30';ctx.beginPath();ctx.arc(w/2,h/2+bob,w*.45,0,Math.PI*2);ctx.fill();gr([[0,1,1,1,1,1,0],[1,1,1,1,1,1,1],[1,1,1,1,1,1,1],[0,1,1,1,1,1,0]],4,0,p.body);gr([[1,1,1,1,1,1,1],[1,1,1,1,1,1,1],[1,1,1,1,1,1,1]],4,4,p.glow);fp(5,1,p.accent);fp(8,1,p.accent);fp(3,4,p.glow);fp(3,5,p.glow);fp(2,6,p.glow);fp(1,7,p.glow);fp(12,4,p.glow);fp(12,5,p.glow);fp(13,6,p.glow);fp(14,7,p.glow);fp(4,8,p.body);fp(9,8,p.body);ctx.fillStyle=p.accent;ctx.fillRect(5*px,bob*px,px*5,.8*px);ctx.fillRect(5*px,(bob-1.1)*px,px*1.1,px*1.1);ctx.fillRect(7.2*px,(bob-1.6)*px,px*1.4,px*1.6);ctx.fillRect(9*px,(bob-1.1)*px,px*1.1,px*1.1);ctx.fillStyle=p.glow;ctx.fillRect(7.6*px,(bob-2)*px,px*.6,px*.6);}
}

// Keep one Bit bobbing on a canvas. getStage() is asked every frame so the
// character changes as soon as the reader's level changes.
function animateBit(canvas, getStage) {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  function frame() {
    drawPet(canvas, getStage(), !still);
    if (!still) requestAnimationFrame(frame);
  }
  frame();
}
