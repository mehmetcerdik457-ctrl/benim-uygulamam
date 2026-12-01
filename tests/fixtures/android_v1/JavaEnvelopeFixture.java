package com.mehmetcerdik.ownerai;
import java.security.KeyPairGenerator;
import java.security.KeyPair;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.util.Base64;
import java.nio.charset.StandardCharsets;

public class JavaEnvelopeFixture {
    private static String b64(byte[] bytes) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }
    private static String sign(KeyPair kp, byte[] msg) throws Exception {
        Signature s=Signature.getInstance("SHA256withECDSA");
        s.initSign(kp.getPrivate()); s.update(msg);
        return b64(s.sign());
    }
    public static void main(String[] args) throws Exception {
        KeyPairGenerator g=KeyPairGenerator.getInstance("EC");
        g.initialize(new ECGenParameterSpec("secp256r1"));
        KeyPair owner=g.generateKeyPair(), device=g.generateKeyPair();
        String id=OmegaV1Envelope.sha256Hex(device.getPublic().getEncoded());
        byte[] raw="{\"message\":\"Merhaba\"}".getBytes(StandardCharsets.UTF_8);
        byte[] msg=OmegaV1Envelope.canonical(raw,"1700000000","0123456789abcdef0123456789abcdef","fixture-owner",id);
        System.out.println(b64(owner.getPublic().getEncoded()));
        System.out.println(b64(device.getPublic().getEncoded()));
        System.out.println(id);
        System.out.println(sign(owner,msg));
        System.out.println(sign(device,msg));
        System.out.println(b64(msg));
    }
}
