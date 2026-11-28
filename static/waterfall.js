'use strict';
// Cache color-mapped rows. New frames rasterize one row; pointer moves reuse pixels.
class RadioWaterfallRaster {
  constructor(makeCanvas=()=>document.createElement('canvas')){
    this.canvas=makeCanvas();this.previous=null;this.signature='';this.rowCount=0;
  }
  render(history,width,height,start,span,floor,ceiling,palette){
    width=Math.max(1,Math.floor(width));height=Math.max(1,Math.floor(height));
    const signature=JSON.stringify([width,height,start,span,floor,ceiling]);
    const count=Math.min(history.length,height),same=signature===this.signature&&this.palette===palette;
    if(same&&history[0]===this.previous&&count===this.rowCount)return this.canvas;
    const incremental=same&&this.previous&&history[1]===this.previous;
    const ctx=this.canvas.getContext('2d');
    if(!same){this.canvas.width=width;this.canvas.height=height;}
    if(incremental){
      if(height>1)ctx.drawImage(this.canvas,0,0,width,height-1,0,1,width,height-1);
      this.paintRow(history[0],0,width,start,span,floor,ceiling,palette,ctx);
      if(count<height)ctx.clearRect(0,count,width,height-count);
    }else{
      ctx.clearRect(0,0,width,height);
      for(let y=0;y<count;y++)this.paintRow(history[y],y,width,start,span,floor,ceiling,palette,ctx);
    }
    this.signature=signature;this.palette=palette;this.previous=history[0];this.rowCount=count;
    return this.canvas;
  }
  paintRow(row,y,width,start,span,floor,ceiling,palette,ctx){
    const image=ctx.createImageData(width,1),base=row.center-row.sample_rate/2,range=Math.max(1,ceiling-floor);
    for(let x=0;x<width;x++){
      const first=Math.max(0,Math.floor((start+span*x/width-base)/row.sample_rate*row.bins.length));
      const last=Math.min(row.bins.length,Math.ceil((start+span*(x+1)/width-base)/row.sample_rate*row.bins.length));
      if(first>=last)continue;
      let peak=-180;for(let i=first;i<last;i++)peak=Math.max(peak,row.bins[i]);
      const color=palette[Math.round(Math.max(0,Math.min(1,(peak-floor)/range))*255)],p=x*4;
      image.data[p]=color[0];image.data[p+1]=color[1];image.data[p+2]=color[2];image.data[p+3]=255;
    }
    ctx.putImageData(image,0,y);
  }
}
if(typeof module!=='undefined')module.exports=RadioWaterfallRaster;
