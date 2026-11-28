/* Application WebSocket payload rate; excludes TCP/TLS framing and other tabs. */
(()=>{
  const encoder=new TextEncoder();
  let received=0,sent=0,last=performance.now();
  function bytes(data){return typeof data==='string'?encoder.encode(data).byteLength:(data?.byteLength??data?.size??0);}
  const tracked=new WeakSet();
  window.RadioTraffic={watch(socket){
    if(tracked.has(socket))return socket;
    tracked.add(socket);
    socket.addEventListener('message',event=>{received+=bytes(event.data);});
    const send=socket.send;
    socket.send=function(data){send.call(this,data);sent+=bytes(data);};
    return socket;
  }};
  function format(rate){return rate>=1048576?(rate/1048576).toFixed(1)+' MB/s':rate>=1024?(rate/1024).toFixed(1)+' KB/s':Math.round(rate)+' B/s';}
  setInterval(()=>{
    const now=performance.now(),seconds=Math.max(.001,(now-last)/1000);last=now;
    const down=document.getElementById('trafficDown'),up=document.getElementById('trafficUp');
    if(down)down.textContent='↓ '+format(received/seconds);
    if(up)up.textContent='↑ '+format(sent/seconds);
    received=0;sent=0;
  },1000);
})();
