(()=>{
  'use strict';
  const originalFetch=window.fetch.bind(window);
  window.fetch=async(...args)=>{
    const response=await originalFetch(...args);
    if(response.status===401)location.replace((window.StationBase||'')+'/login');
    return response;
  };
  window.StationAuth={async check(){
    try{return (await window.fetch('/api/auth/me',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(5000)})).ok;}
    catch{return false;}
  }};
  // Streams can stay open for days; an HTTP response also renews the browser
  // cookie, which a WebSocket cannot update after its handshake.
  let renewing=false,loggingOut=false;
  async function renew(){
    if(renewing||loggingOut||document.querySelector('.receiver:not(.remote)'))return;
    renewing=true;
    try{await window.StationAuth.check();}finally{renewing=false;}
  }
  setInterval(renew,5*60*1000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)renew();});
  document.getElementById('logout')?.addEventListener('click',async()=>{
    loggingOut=true;
    try{await window.fetch('/api/auth/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}',signal:AbortSignal.timeout(5000)});location.replace((window.StationBase||'')+'/login');}
    catch{loggingOut=false;alert('退出失败，请重试');}
  });
})();
