package cn.zhigeng.brief;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Keystore-backed, device-local credentials. No API exposes their plaintext to WebView. */
final class SecureKeys {
    private final SharedPreferences prefs;
    private static final String ALIAS = "cn.zhigeng.brief.credentials.v1";
    SecureKeys(Context context) { prefs = context.getSharedPreferences("credentials", Context.MODE_PRIVATE); }
    static void validateProvider(String provider) {
        if (!"openai".equals(provider) && !"deepseek".equals(provider)) throw new IllegalArgumentException("请选择 OpenAI 或 DeepSeek");
    }
    private SecretKey key() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore"); store.load(null);
        if (store.containsAlias(ALIAS)) return (SecretKey) store.getKey(ALIAS, null);
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true).build());
        return generator.generateKey();
    }
    String get(String provider) throws Exception {
        validateProvider(provider);
        String encrypted = prefs.getString(provider, "");
        if (encrypted.isEmpty()) return "";
        String[] parts = encrypted.split(":", -1);
        if (parts.length != 2) throw new IllegalStateException("密钥存储无法读取，请重新保存");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
        return new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
    }
    boolean has(String provider) { try { return !get(provider).isEmpty(); } catch (Exception error) { return false; } }
    void save(String provider, String value) throws Exception {
        validateProvider(provider);
        String secret = value.trim();
        if (!secret.matches("[!-~]{10,512}")) throw new IllegalArgumentException("请输入完整的 API 密钥，不含空格或换行");
        String old = prefs.getString(provider, null);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding"); cipher.init(Cipher.ENCRYPT_MODE, key());
        String encrypted = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + ":" +
                Base64.encodeToString(cipher.doFinal(secret.getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP);
        try {
            if (!prefs.edit().putString(provider, encrypted).commit() || !secret.equals(get(provider)))
                throw new IllegalStateException("密钥保存失败，请重试");
        } catch (Exception error) {
            if (old == null) prefs.edit().remove(provider).commit(); else prefs.edit().putString(provider, old).commit();
            throw new IllegalStateException("密钥保存失败，原设置已保留");
        }
    }
    void delete(String provider) {
        validateProvider(provider);
        if (!prefs.edit().remove(provider).commit()) throw new IllegalStateException("删除密钥失败，请重试");
    }
}
