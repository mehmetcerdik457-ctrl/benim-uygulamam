import {readFileSync} from 'node:fs';
import {arch,availableParallelism,platform,totalmem} from 'node:os';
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
 console.log(JSON.stringify(cpuRuntimeProfile(),null,2));
}
