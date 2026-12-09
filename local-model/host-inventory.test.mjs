import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {test} from 'node:test';
import {hostInventory} from './runtime-profile.mjs';

function fixture(overrides={}) {
 const checked=[];
 return {
  checked,
  config:{
   cpuProfile:()=>({platform:'linux',architecture:'x64',nodeVersion:'24.22.3',
    availableParallelism:4,visibleCgroupV2CpuQuotaCores:1.5,hostMemoryBytes:8192,
    reportedProcessMemoryLimitBytes:4096,effectiveMemoryCapacityBytes:4096}),
   release:()=> '6.8.0',
   statfs:()=>({bsize:4096n,blocks:100n,bavail:35n}),
   list:path=>{checked.push(path);return path.endsWith('/drm')
    ?['card0','renderD128','card0-HDMI-A-1'] : ['lo','secretInterfaceName'];},
   read:path=>{checked.push(path);return path.endsWith('mem_info_vram_total')?'4096\n':'up\n';},
   ...overrides
  }
 };
}

test('reports distinct host and runtime limits plus observed disk, DRM and network',()=>{
 const {config,checked}=fixture();
 const report=hostInventory(config);
 assert.equal(report.cpu.visibleEffectiveCores,1.5);
 assert.equal(report.ram.hostBytes,8192);
 assert.equal(report.ram.runtimeCapacityBytes,4096);
 assert.deepEqual(report.disk,{status:'OBSERVED',totalBytes:409600,availableBytes:143360});
 assert.deepEqual(report.graphics,{status:'OBSERVED',drmCards:1,cardsWithVramReading:1,observedVramBytes:4096});
 assert.deepEqual(report.network,{status:'OBSERVED',interfaces:1,up:1,unknownState:0});
 assert.deepEqual(checked.sort(),['/sys/class/drm','/sys/class/drm/card0/device/mem_info_vram_total',
  '/sys/class/net','/sys/class/net/secretInterfaceName/operstate'].sort());
 assert.doesNotMatch(JSON.stringify(report),/secretInterfaceName|card0|HDMI/);
});

test('inaccessible sources remain unknown; a socket or subprocess is not a fallback',()=>{
 const denied=()=>{throw Object.assign(new Error('permission denied'),{code:'EACCES'});};
 const {config}=fixture({list:denied,statfs:denied});
 const report=hostInventory(config);
 for(const field of ['disk','graphics','network']) assert.equal(report[field].status,'UNAVAILABLE');
 assert.doesNotMatch(JSON.stringify(report),/permission denied/);
});
test('partial data never fabricates zero VRAM or internet connectivity',()=>{
 const {config}=fixture({list:p=>p.endsWith('/drm')?['card0','card1']:['lo','eth0'],
  read:p=>p.includes('/card0/')?'4096':p.includes('/card1/')?'bogus':'unknown'});
 const report=hostInventory(config);
 assert.equal(report.graphics.status,'PARTIAL');
 assert.equal(report.graphics.observedVramBytes,4096);
 assert.equal(report.graphics.cardsWithVramReading,1);
 assert.deepEqual(report.network,{status:'PARTIAL',interfaces:1,up:0,unknownState:1});
});
test('non-Linux platforms do not inspect Linux files',()=>{
 const {config,checked}=fixture();
 const linux=config.cpuProfile();
 config.cpuProfile=()=>({...linux,platform:'darwin'});
 const report=hostInventory(config);
 assert.equal(report.graphics.status,'UNSUPPORTED');
 assert.equal(report.network.status,'UNSUPPORTED');
 assert.deepEqual(checked.sort(),[]);
});
test('actual CLI emits a supported report with no host, paths or network identifiers',()=>{
 const stdout=execFileSync(process.execPath,['local-model/runtime-profile.mjs','--host-inventory'],{encoding:'utf8'});
 const report=JSON.parse(stdout);
 assert.equal(report.schema,'omega.host-inventory.v1');
 assert.equal(report.os.platform,process.platform);
 assert.ok(report.cpu.availableParallelism>=1);
 assert.ok(report.ram.hostBytes>0);
 assert.doesNotMatch(stdout,/"(?:hostname|cwd|mac|ip|addresses|username|environmentVariables)"/i);
});
test('no DRM cards is not a proof of zero VRAM',()=>{
 const {config}=fixture({list:()=>[],read:()=>{throw new Error('unexpected read');}});
 const report=hostInventory(config);
 assert.deepEqual(report.graphics,{status:'NOT_OBSERVED',drmCards:0,cardsWithVramReading:0,observedVramBytes:null});
 assert.deepEqual(report.network,{status:'OBSERVED',interfaces:0,up:0,unknownState:0});
});
