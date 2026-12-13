import {createPublicKey,verify} from 'node:crypto';
const ISSUER='https://appleid.apple.com';
const deny=()=>({allowed:false,status:'OWNER_DENIED'});
const nonempty=x=>typeof x==='string'&&x.length>0&&x.length<=512;
function decode(s){
 if(!/^[A-Za-z0-9_-]+$/.test(s))throw Error('encoding');
 const bytes=Buffer.from(s,'base64url');
 if(bytes.toString('base64url')!==s)throw Error('encoding');
 return bytes;
}
// All configuration is supplied by trusted server code, never by the client.
// trustedKeys must come from Apple's authenticated JWKS endpoint.
// consumeNonce must atomically consume a server-issued, session-bound nonce.
// This verifier does not implement OAuth, enrollment, sessions or nonce storage.
export function verifyOwner(token,{enabled=false,audience,ownerSubject,trustedKeys,expectedNonce,consumeNonce,now=Math.floor(Date.now()/1000)}={}){
 try{
  if(enabled!==true||!nonempty(audience)||!nonempty(ownerSubject)||!nonempty(expectedNonce)||expectedNonce.length<32||typeof consumeNonce!=='function'||!Number.isSafeInteger(now)||!Array.isArray(trustedKeys)||typeof token!=='string'||token.length>16384)return deny();
  const parts=token.split('.');if(parts.length!==3)return deny();
  const [h,p,s]=parts;
  const header=JSON.parse(decode(h));
  if(header.alg!=='RS256'||!nonempty(header.kid)||['jku','jwk','x5u','x5c','crit'].some(k=>Object.hasOwn(header,k)))return deny();
  const keys=trustedKeys.filter(k=>k.kid===header.kid&&k.kty==='RSA'&&k.alg==='RS256'&&k.use==='sig');
  if(keys.length!==1)return deny();
  const key=createPublicKey({key:keys[0],format:'jwk'});
  if(key.asymmetricKeyType!=='rsa'||key.asymmetricKeyDetails.modulusLength<2048||!verify('RSA-SHA256',Buffer.from(h+'.'+p),key,decode(s)))return deny();
  const c=JSON.parse(decode(p));
  if(c.iss!==ISSUER||c.aud!==audience||c.sub!==ownerSubject||c.nonce!==expectedNonce||!Number.isSafeInteger(c.exp)||!Number.isSafeInteger(c.iat)||c.exp<=now||c.iat>now+30||c.iat<now-600||c.exp<=c.iat||('nbf' in c&&(!Number.isSafeInteger(c.nbf)||c.nbf>now)))return deny();
  if(consumeNonce(expectedNonce)!==true)return deny();
  return {allowed:true,status:'OWNER_VERIFIED',issuer:ISSUER,subject:c.sub};
 }catch{return deny();}
}
