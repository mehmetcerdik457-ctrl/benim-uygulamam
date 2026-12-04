import assert from 'node:assert/strict';
import {test} from 'node:test';
import {beginCpuMeasurement,cpuRuntimeProfile,visibleCgroupCpuQuota} from './runtime-profile.mjs';

test('calculates the narrowest visible parent or child quota including fractions',()=>{
 const files=new Map([
  ['/proc/self/cgroup','0::/jobs/model\n'],
  ['/sys/fs/cgroup/jobs/model/cpu.max','200000 100000\n'],
  ['/sys/fs/cgroup/jobs/cpu.max','150000 100000\n'],
  ['/sys/fs/cgroup/cpu.max','max 100000\n']
 ]);
 assert.equal(visibleCgroupCpuQuota(file=>files.get(file)??''),1.5);
});

test('reports no finite quota for missing, invalid or unlimited cgroup data',()=>{
 for(const value of ['','max 100000','0 100000','200000 0','bad']){
  assert.equal(visibleCgroupCpuQuota(file=>file==='/proc/self/cgroup'?'0::/':value),null);
 }
 assert.equal(visibleCgroupCpuQuota(()=>''),null);
});

test('current machine profile and CPU measurements carry explicit units',()=>{
 const profile=cpuRuntimeProfile();
 assert.equal(profile.schema,'omega.local-cpu-profile.v1');
 assert.equal(profile.architecture,process.arch);
 assert.ok(profile.availableParallelism>=1);
 assert.ok(profile.effectiveMemoryCapacityBytes>0);
 assert.ok(profile.effectiveMemoryCapacityBytes<=profile.hostMemoryBytes);
 assert.equal(profile.gpuProbe,'not_run');
 const completed=beginCpuMeasurement();
 const measurement=completed();
 assert.ok(measurement.wallTimeMs>=0);
 assert.ok(measurement.processUserCpuMicros>=0);
 assert.ok(measurement.processSystemCpuMicros>=0);
 assert.ok(measurement.processLifetimePeakRssKiB>0);
});
