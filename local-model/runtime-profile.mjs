import {readdirSync,readFileSync,statfsSync} from 'node:fs';
import {arch,availableParallelism,platform,release,totalmem} from 'node:os';
import {dirname,join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const cgroupRoot='/sys/fs/cgroup';

function readText(file){
 try{return readFileSync(file,'utf8');}
 catch(error){
  if(['ENOENT','ENOTDIR','EACCES','EPERM'].includes(error.code))return '';
  throw error;
 }
}

export function visibleCgroupCpuQuota(read=readText){
 const group=read('/proc/self/cgroup').split('\n').find(line=>line.startsWith('0::/'))?.slice(3);
 if(!group)return null;
 const segments=group.split('/');
 if(segments.some(part=>part==='.'||part==='..'))return null;

 let directory=resolve(cgroupRoot,'.'+group);
 let limit=null;
 while(true){
  const [quota,period]=read(join(directory,'cpu.max')).trim().split(/\s+/).map(Number);
  if(Number.isSafeInteger(quota)&&quota>0&&Number.isSafeInteger(period)&&period>0){
   const current=quota/period;
   limit=limit===null?current:Math.min(limit,current);
  }
  if(directory===cgroupRoot)return limit;
  directory=dirname(directory);
 }
}

export function cpuRuntimeProfile(){
 const system=platform();
 const hostMemoryBytes=totalmem();
 const constrainedMemoryBytes=process.constrainedMemory?.()||null;
 return {
  schema:'omega.local-cpu-profile.v1',
  platform:system,
  architecture:arch(),
  nodeVersion:process.versions.node,
  availableParallelism:availableParallelism(),
  visibleCgroupV2CpuQuotaCores:system==='linux'||system==='android'?visibleCgroupCpuQuota():null,
  hostMemoryBytes,
  reportedProcessMemoryLimitBytes:constrainedMemoryBytes,
  effectiveMemoryCapacityBytes:Math.min(hostMemoryBytes,constrainedMemoryBytes??hostMemoryBytes),
  availableProcessMemoryBytes:process.availableMemory?.()??null,
  gpuProbe:'not_run'
 };
}

function observe(operation){
 try { return operation(); }
 catch(error){
  if(['ENOENT','ENOTDIR','EACCES','EPERM','EIO','ENOSYS'].includes(error.code))return null;
  throw error;
 }
}

function safeBytes(value){
 return typeof value==='bigint'&&value>=0n&&value<=BigInt(Number.MAX_SAFE_INTEGER)?Number(value):null;
}

export function hostInventory({
 cpuProfile=cpuRuntimeProfile,release:kernelRelease=release,statfs=statfsSync,
 list=readdirSync,read=readText
}={}){
 const cpu=cpuProfile();
 const linux=['linux','android'].includes(cpu.platform);
 const volume=observe(()=>statfs('.', {bigint:true}));
 const totalBytes=volume?safeBytes(volume.blocks*volume.bsize):null;
 const availableBytes=volume?safeBytes(volume.bavail*volume.bsize):null;
 const cards=linux?observe(()=>list('/sys/class/drm').filter(name=>/^card[0-9]+$/.test(name))):null;
 const names=linux?observe(()=>list('/sys/class/net').filter(name=>name!=='lo')):null;
 const vram=[];
 for(const name of cards??[]){
  const value=observe(()=>read('/sys/class/drm/'+name+'/device/mem_info_vram_total').trim());
  if(value&&/^[1-9][0-9]{0,19}$/.test(value))vram.push(BigInt(value));
 }
 const observedVramBytes=vram.length?safeBytes(vram.reduce((a,b)=>a+b,0n)):null;
 let up=0,unknownState=0;
 for(const name of names??[]){
  const state=observe(()=>read(join('/sys/class/net',name,'operstate')).trim());
  if(state==='up')up++;
  else if(!['down','dormant','notpresent','lowerlayerdown','testing'].includes(state))unknownState++;
 }
 return {
  schema:'omega.host-inventory.v1',
  requirement:'OMEGA-002',
  os:{platform:cpu.platform,architecture:cpu.architecture,kernelRelease:kernelRelease()},
  runtime:{engine:'node',version:cpu.nodeVersion},
  cpu:{availableParallelism:cpu.availableParallelism,cgroupV2QuotaCores:cpu.visibleCgroupV2CpuQuotaCores,
   visibleEffectiveCores:Math.min(cpu.availableParallelism,cpu.visibleCgroupV2CpuQuotaCores??Infinity)},
  ram:{hostBytes:cpu.hostMemoryBytes,reportedRuntimeLimitBytes:cpu.reportedProcessMemoryLimitBytes,
   runtimeCapacityBytes:cpu.effectiveMemoryCapacityBytes,
   limitStatus:cpu.reportedProcessMemoryLimitBytes===null?'NOT_REPORTED':'OBSERVED'},
  disk:{status:totalBytes!==null&&availableBytes!==null?'OBSERVED':'UNAVAILABLE',totalBytes,availableBytes},
  graphics:{status:!linux?'UNSUPPORTED':!cards?'UNAVAILABLE':!cards.length?'NOT_OBSERVED':
   vram.length===cards.length&&observedVramBytes!==null?'OBSERVED':'PARTIAL',
   drmCards:cards?.length??null,cardsWithVramReading:cards?vram.length:null,observedVramBytes},
  network:{status:!linux?'UNSUPPORTED':!names?'UNAVAILABLE':unknownState?'PARTIAL':'OBSERVED',
   interfaces:names?.length??null,up:names?up:null,unknownState:names?unknownState:null}
 };
}

export function beginCpuMeasurement(){
 const started=performance.now();
 const initialCpu=process.cpuUsage();
 return ()=>{
  const elapsedMs=performance.now()-started;
  const {user,system}=process.cpuUsage(initialCpu);
  return {
   wallTimeMs:Math.round(elapsedMs*100)/100,
   processUserCpuMicros:user,
   processSystemCpuMicros:system,
   processLifetimePeakRssKiB:process.resourceUsage().maxRSS
  };
 };
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 console.log(JSON.stringify(process.argv.includes('--host-inventory')?hostInventory():cpuRuntimeProfile(),null,2));
}
