import {parseGdsLibrary} from "./gds";
import {skySizes,lefSizes} from "./footprints";

self.onmessage=(event:MessageEvent<{bytes:Uint8Array;top:string;lef:boolean}>)=>{
  try{
    const {bytes,top,lef}=event.data;
    if(lef){
      self.postMessage({sizes:lefSizes(new TextDecoder().decode(bytes))});
      return;
    }
    const lib=parseGdsLibrary(bytes);
    if(!lib.topCells.includes(top))throw Error("GDS / DEF top mismatch");
    self.postMessage({sizes:skySizes(lib),truncated:lib.truncated});
  }catch(error){self.postMessage({error:String(error)})}
};
