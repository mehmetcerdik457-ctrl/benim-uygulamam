import {test} from 'node:test';
import assert from 'node:assert/strict';
import {generateKeyPairSync,sign} from 'node:crypto';
import {verifyOwner} from './owner-account-gate.mjs';
const {privateKey,publicKey}=generateKeyPairSync('rsa',{modulusLength:2048});
const jwk={...publicKey.export({format:'jwk'}),kid:'fixture',alg:'RS256',use:'sig'};
const now=1800000000, issuer='https://appleid.apple.com', audience='example.omega', nonce='fixture-nonce-12345678901234567890';
const claims={iss:issuer,aud:audience,sub:'owner-fixture',nonce,iat:now-5,exp:now+300,email:'owner@example.invalid',email_verified:true};
const encode=x=>Buffer.from(JSON.stringify(x)).toString('base64url');
function token(changes={},header={}){const data=encode({alg:'RS256',kid:'fixture',...header})+'.'+encode({...claims,...changes});return data+'.'+sign('RSA-SHA256',Buffer.from(data),privateKey).toString('base64url');}
function config(changes={}){return {enabled:true,audience,ownerSubject:'owner-fixture',trustedKeys:[jwk],expectedNonce:nonce,consumeNonce:()=>true,now,...changes};}
test('verified account accepted regardless of device',()=>{for(const device of ['android','ios','pc','unknown'])assert.equal(verifyOwner(token({device}),config()).allowed,true);});
test('default disabled and unprovisioned fail closed',()=>{assert.equal(verifyOwner(token(),config({enabled:false})).allowed,false);assert.equal(verifyOwner(token(),config({ownerSubject:''})).allowed,false);});
test('same email does not grant another Apple subject access',()=>assert.equal(verifyOwner(token({sub:'intruder'}),config()).allowed,false));
test('other issuer denied',()=>assert.equal(verifyOwner(token({iss:'https://accounts.google.com'}),config()).allowed,false));
test('wrong audience denied',()=>assert.equal(verifyOwner(token({aud:'other.app'}),config()).allowed,false));
test('expired or future-issued token denied',()=>{assert.equal(verifyOwner(token({exp:now}),config()).allowed,false);assert.equal(verifyOwner(token({iat:now+120}),config()).allowed,false);});
test('wrong nonce denied',()=>assert.equal(verifyOwner(token({nonce:'bad'}),config()).allowed,false));
test('invalid signature denied',()=>{const [h,p]=token().split('.');assert.equal(verifyOwner(h+'.'+p+'.AAAA',config()).allowed,false);});
test('algorithm substitution or unknown key denied',()=>{assert.equal(verifyOwner(token({}, {alg:'none'}),config()).allowed,false);assert.equal(verifyOwner(token({}, {kid:'unknown'}),config()).allowed,false);});
test('nonce must be atomically consumed once',()=>{let used=false;const c=config({consumeNonce:()=>{if(used)return false;used=true;return true;}});assert.equal(verifyOwner(token(),c).allowed,true);assert.equal(verifyOwner(token(),c).allowed,false);});
test('nonce storage failure fails closed',()=>assert.equal(verifyOwner(token(),config({consumeNonce:()=>{throw Error('storage');}})).allowed,false));
test('untrusted key override denied',()=>assert.equal(verifyOwner(token({}, {jku:'https://example.invalid/keys'}),config()).allowed,false));
