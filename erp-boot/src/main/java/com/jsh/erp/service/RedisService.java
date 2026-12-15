package com.jsh.erp.service;

import com.jsh.erp.constants.BusinessConstants;
import com.jsh.erp.utils.StringUtil;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.connection.DataType;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.ValueOperations;
import org.springframework.data.redis.serializer.RedisSerializer;
import org.springframework.data.redis.serializer.StringRedisSerializer;
import org.springframework.stereotype.Component;

import javax.servlet.http.HttpServletRequest;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import java.util.regex.Pattern;

/**
 * Dual-mode cache and session service (in-memory for Desktop, Redis for Server Web).
 */
@Component
public class RedisService {

    public RedisTemplate redisTemplate;

    public static final String ACCESS_TOKEN = "X-Access-Token";

    @Value("${erp.cache.type:memory}")
    private String cacheType;

    private static final class MemoryEntry {
        Object value;
        volatile long expireAtMillis; // -1 means never expires

        MemoryEntry(Object value, long expireAtMillis) {
            this.value = value;
            this.expireAtMillis = expireAtMillis;
        }

        boolean isExpired() {
            return expireAtMillis > 0 && System.currentTimeMillis() > expireAtMillis;
        }
    }

    private final ConcurrentHashMap<String, MemoryEntry> memoryStore = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, MemoryEntry> memoryHashStore = new ConcurrentHashMap<>();
    private final AtomicLong cleanupCounter = new AtomicLong(0);

    @Autowired(required = false)
    public void setRedisTemplate(RedisTemplate redisTemplate) {
        if (redisTemplate != null) {
            RedisSerializer stringSerializer = new StringRedisSerializer();
            redisTemplate.setKeySerializer(stringSerializer);
            redisTemplate.setValueSerializer(stringSerializer);
            redisTemplate.setHashKeySerializer(stringSerializer);
            redisTemplate.setHashValueSerializer(stringSerializer);
        }
        this.redisTemplate = redisTemplate;
    }

    private boolean useRedis() {
        return "redis".equalsIgnoreCase(cacheType) && redisTemplate != null;
    }

    private void maybeSweepExpired() {
        if (cleanupCounter.incrementAndGet() % 200 == 0) {
            long now = System.currentTimeMillis();
            memoryStore.entrySet().removeIf(e -> e.getValue().expireAtMillis > 0 && now > e.getValue().expireAtMillis);
            memoryHashStore.entrySet().removeIf(e -> e.getValue().expireAtMillis > 0 && now > e.getValue().expireAtMillis);
        }
    }

    private MemoryEntry getValidEntry(ConcurrentHashMap<String, MemoryEntry> store, String key) {
        MemoryEntry entry = store.get(key);
        if (entry == null) {
            return null;
        }
        if (entry.isExpired()) {
            store.remove(key, entry);
            return null;
        }
        return entry;
    }

    public Object getObjectFromSessionByKey(HttpServletRequest request, String key) {
        Object obj = null;
        if (request == null) {
            return null;
        }
        String token = request.getHeader(ACCESS_TOKEN);
        if (token != null) {
            if (useRedis()) {
                if (redisTemplate.opsForHash().hasKey(token, key)) {
                    obj = redisTemplate.opsForHash().get(token, key);
                    redisTemplate.expire(token, BusinessConstants.MAX_SESSION_IN_SECONDS, TimeUnit.SECONDS);
                }
            } else {
                maybeSweepExpired();
                MemoryEntry entry = getValidEntry(memoryHashStore, token);
                if (entry != null) {
                    @SuppressWarnings("unchecked")
                    Map<String, String> map = (Map<String, String>) entry.value;
                    if (map.containsKey(key)) {
                        obj = map.get(key);
                        entry.expireAtMillis = System.currentTimeMillis() + BusinessConstants.MAX_SESSION_IN_SECONDS * 1000L;
                    }
                }
            }
        }
        return obj;
    }

    public Map<String, String> getTokenSessionMap(String token) {
        if (StringUtil.isEmpty(token)) {
            return Collections.emptyMap();
        }
        if (useRedis()) {
            Map<Object, Object> entries = redisTemplate.opsForHash().entries(token);
            if (entries == null || entries.isEmpty()) {
                return Collections.emptyMap();
            }
            Map<String, String> out = new HashMap<>();
            for (Map.Entry<Object, Object> e : entries.entrySet()) {
                out.put(String.valueOf(e.getKey()), String.valueOf(e.getValue()));
            }
            redisTemplate.expire(token, BusinessConstants.MAX_SESSION_IN_SECONDS, TimeUnit.SECONDS);
            return out;
        } else {
            MemoryEntry entry = getValidEntry(memoryHashStore, token);
            if (entry == null) {
                return Collections.emptyMap();
            }
            @SuppressWarnings("unchecked")
            Map<String, String> map = (Map<String, String>) entry.value;
            entry.expireAtMillis = System.currentTimeMillis() + BusinessConstants.MAX_SESSION_IN_SECONDS * 1000L;
            return new HashMap<>(map);
        }
    }

    public <T> void setCacheObject(final String key, final T value) {
        if (useRedis()) {
            redisTemplate.opsForValue().set(key, value);
        } else {
            maybeSweepExpired();
            memoryStore.put(key, new MemoryEntry(value, -1L));
        }
    }

    @SuppressWarnings("unchecked")
    public <T> T getCacheObject(final String key) {
        if (useRedis()) {
            ValueOperations<String, T> operation = redisTemplate.opsForValue();
            return operation.get(key);
        } else {
            MemoryEntry entry = getValidEntry(memoryStore, key);
            return entry == null ? null : (T) entry.value;
        }
    }

    public void storageObjectBySession(String token, String key, Object obj) {
        if (obj == null) {
            return;
        }
        if (useRedis()) {
            redisTemplate.opsForHash().put(token, key, obj.toString());
            redisTemplate.expire(token, BusinessConstants.MAX_SESSION_IN_SECONDS, TimeUnit.SECONDS);
        } else {
            maybeSweepExpired();
            long expireAt = System.currentTimeMillis() + BusinessConstants.MAX_SESSION_IN_SECONDS * 1000L;
            memoryHashStore.compute(token, (k, existing) -> {
                if (existing == null || existing.isExpired()) {
                    ConcurrentHashMap<String, String> m = new ConcurrentHashMap<>();
                    m.put(key, obj.toString());
                    return new MemoryEntry(m, expireAt);
                }
                @SuppressWarnings("unchecked")
                Map<String, String> m = (Map<String, String>) existing.value;
                m.put(key, obj.toString());
                existing.expireAtMillis = expireAt;
                return existing;
            });
        }
    }

    public void storageCaptchaObject(String verifyKey, String codeNum) {
        if (useRedis()) {
            redisTemplate.opsForValue().set(verifyKey, codeNum, BusinessConstants.CAPTCHA_EXPIRATION, TimeUnit.MINUTES);
        } else {
            maybeSweepExpired();
            long expireAt = System.currentTimeMillis() + BusinessConstants.CAPTCHA_EXPIRATION * 60_000L;
            memoryStore.put(verifyKey, new MemoryEntry(codeNum, expireAt));
        }
    }

    public void storageKeyWithTime(String key, String value, Long time) {
        if (useRedis()) {
            redisTemplate.opsForValue().set(key, value, time, TimeUnit.SECONDS);
        } else {
            maybeSweepExpired();
            long expireAt = System.currentTimeMillis() + time * 1000L;
            memoryStore.put(key, new MemoryEntry(value, expireAt));
        }
    }

    public long incrementWithExpire(String key, long windowSeconds) {
        if (useRedis()) {
            Long val = redisTemplate.opsForValue().increment(key, 1L);
            if (val != null && val == 1L) {
                redisTemplate.expire(key, windowSeconds, TimeUnit.SECONDS);
            }
            return val == null ? 1L : val;
        } else {
            maybeSweepExpired();
            long now = System.currentTimeMillis();
            long expireAt = now + windowSeconds * 1000L;
            MemoryEntry updated = memoryStore.compute(key, (k, existing) -> {
                if (existing == null || existing.isExpired()) {
                    return new MemoryEntry(1L, expireAt);
                }
                long current = Long.parseLong(String.valueOf(existing.value));
                existing.value = current + 1L;
                return existing;
            });
            return Long.parseLong(String.valueOf(updated.value));
        }
    }

    public boolean deleteObject(final String key) {
        if (useRedis()) {
            return Boolean.TRUE.equals(redisTemplate.delete(key));
        } else {
            boolean r1 = memoryStore.remove(key) != null;
            boolean r2 = memoryHashStore.remove(key) != null;
            return r1 || r2;
        }
    }

    public boolean deleteObject(final Collection collection) {
        if (useRedis()) {
            Long cnt = redisTemplate.delete(collection);
            return cnt != null && cnt > 0;
        } else {
            boolean removed = false;
            if (collection != null) {
                for (Object k : collection) {
                    if (k != null && deleteObject(k.toString())) {
                        removed = true;
                    }
                }
            }
            return removed;
        }
    }

    public void deleteObjectBySession(HttpServletRequest request, String key) {
        if (request != null) {
            String token = request.getHeader(ACCESS_TOKEN);
            if (StringUtil.isNotEmpty(token)) {
                if (useRedis()) {
                    redisTemplate.opsForHash().delete(token, key);
                } else {
                    MemoryEntry entry = getValidEntry(memoryHashStore, token);
                    if (entry != null) {
                        @SuppressWarnings("unchecked")
                        Map<String, String> m = (Map<String, String>) entry.value;
                        m.remove(key);
                    }
                }
            }
        }
    }

    public void deleteObjectByUserAndIp(Long userId, String clientIp) {
        if (useRedis()) {
            Set<String> tokens = redisTemplate.keys("*");
            if (tokens == null) return;
            for (String token : tokens) {
                if (Boolean.TRUE.equals(redisTemplate.hasKey(token)) && redisTemplate.type(token) == DataType.HASH) {
                    Object userIdValue = redisTemplate.opsForHash().get(token, "userId");
                    Object clientIpValue = redisTemplate.opsForHash().get(token, "clientIp");
                    if (userIdValue != null && clientIpValue != null && userIdValue.equals(userId.toString()) && clientIpValue.equals(clientIp)) {
                        redisTemplate.opsForHash().delete(token, "userId");
                    }
                }
            }
        } else {
            for (MemoryEntry entry : memoryHashStore.values()) {
                if (!entry.isExpired()) {
                    @SuppressWarnings("unchecked")
                    Map<String, String> m = (Map<String, String>) entry.value;
                    if (userId.toString().equals(m.get("userId")) && String.valueOf(clientIp).equals(m.get("clientIp"))) {
                        m.remove("userId");
                    }
                }
            }
        }
    }

    public void deleteObjectByUser(Long userId) {
        if (useRedis()) {
            Set<String> tokens = redisTemplate.keys("*");
            if (tokens == null) return;
            for (String token : tokens) {
                if (Boolean.TRUE.equals(redisTemplate.hasKey(token)) && redisTemplate.type(token) == DataType.HASH) {
                    Object userIdValue = redisTemplate.opsForHash().get(token, "userId");
                    if (userIdValue != null && userIdValue.equals(userId.toString())) {
                        redisTemplate.opsForHash().delete(token, "userId");
                    }
                }
            }
        } else {
            for (MemoryEntry entry : memoryHashStore.values()) {
                if (!entry.isExpired()) {
                    @SuppressWarnings("unchecked")
                    Map<String, String> m = (Map<String, String>) entry.value;
                    if (userId.toString().equals(m.get("userId"))) {
                        m.remove("userId");
                    }
                }
            }
        }
    }

    public Collection<String> keys(final String pattern) {
        if (useRedis()) {
            return redisTemplate.keys(pattern);
        } else {
            maybeSweepExpired();
            String regex = "^" + Pattern.quote(pattern).replace("*", "\\E.*\\Q").replace("?", "\\E.\\Q") + "$";
            Pattern p = Pattern.compile(regex);
            List<String> matched = new ArrayList<>();
            for (String k : memoryStore.keySet()) {
                if (p.matcher(k).matches() && getValidEntry(memoryStore, k) != null) {
                    matched.add(k);
                }
            }
            return matched;
        }
    }
}
