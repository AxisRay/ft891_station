/* Scope remote requests to the reverse proxy's dedicated path. */
(()=>{
  'use strict';
  const prefix=document.querySelector('meta[name="station-base"]')?.content||'';
  function stationURL(value){
    if(!prefix)return value;
    const url=new URL(value,location.href);
    if(url.host!==location.host||!['http:','https:','ws:','wss:'].includes(url.protocol))return value;
    if(url.pathname===prefix||url.pathname.startsWith(prefix+'/'))return value;
    url.pathname=prefix+url.pathname;
    return url.href;
  }
  window.StationURL=stationURL;
  window.StationBase=prefix;
  if(!prefix)return;
  const original=window.fetch.bind(window);
  window.fetch=(input,options)=>original(input instanceof Request?new Request(stationURL(input.url),input):stationURL(String(input)),options);
})();
