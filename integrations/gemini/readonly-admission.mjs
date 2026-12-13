// OMEGA Gemini proposed read-only admission gate; no network, no execution.
// enabled must come from trusted server-side configuration, never model input.
// A permit is not authentication: the host must enforce owner identity and scope first.
export function authorize(request, enabled=false) {
 const deny={allowed:false,reason:"DENY"};
 if(enabled!==true||!request||typeof request!=="object"||Object.getPrototypeOf(request)!==Object.prototype)return deny;
 if(Object.keys(request).sort().join(",")!=="arguments,name")return deny;
 if(!["omega_health","omega_acceptance_summary","device_connection_count"].includes(request.name))return deny;
 const a=request.arguments;
 if(!a||typeof a!=="object"||Object.getPrototypeOf(a)!==Object.prototype||Object.keys(a).length!==0)return deny;
 return {allowed:true,tool:request.name};
}

// Deterministic policy regression tests. Does not prove device, OAuth, or provider access.
function cases(gate) {
 const empty={name:"omega_health",arguments:{}};
 const tests=[
 ["disabled by default",empty,undefined,false],
 ["disabled explicitly",empty,false,false],
 ["health permitted",empty,true,true],
 ["acceptance summary permitted",{name:"omega_acceptance_summary",arguments:{}},true,true],
 ["connection count permitted",{name:"device_connection_count",arguments:{}},true,true],
 ["shell denied",{name:"run_shell",arguments:{cmd:"getprop"}},true,false],
 ["unknown denied",{name:"unknown",arguments:{}},true,false],
 ["arguments denied",{name:"omega_health",arguments:{url:"https://example.com"}},true,false],
 ["model approval denied",{...empty,approved:true},true,false],
 ["missing arguments denied",{name:"omega_health"},true,false],
 ["null arguments denied",{name:"omega_health",arguments:null},true,false],
 ["array arguments denied",{name:"omega_health",arguments:[]},true,false],
 ["invalid request denied",null,true,false],
 ["nonboolean enable denied",empty,"true",false],
 ["prototype tool denied",{name:"constructor",arguments:{}},true,false]
 ];
 return tests.map(([name,request,enabled,want])=>({name,pass:gate(request,enabled).allowed===want}));
}
export function selfTest(){const results=cases(authorize);if(results.some(x=>!x.pass))throw new Error("Policy test failure");return results;}
