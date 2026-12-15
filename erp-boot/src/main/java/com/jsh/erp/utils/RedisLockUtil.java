package com.jsh.erp.utils;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.stereotype.Component;

import java.util.Collections;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;

@Slf4j
@Component
public class RedisLockUtil {

    @Autowired(required = false)
    private RedisTemplate<String, String> redisTemplate;

    @Value("${erp.cache.type:memory}")
    private String cacheType;

    private final ConcurrentHashMap<String, ReentrantLock> localLocks = new ConcurrentHashMap<>();

    private static final String UNLOCK_LUA_SCRIPT =
            "if redis.call('get', KEYS[1]) == ARGV[1] then " +
                    "    return redis.call('del', KEYS[1]) " +
                    "else " +
                    "    return 0 " +
                    "end";

    private static final String LOCK_LUA_SCRIPT =
            "local key = KEYS[1] " +
                    "local value = ARGV[1] " +
                    "local expire = ARGV[2] " +
                    "local result = redis.call('setnx', key, value) " +
                    "if result == 1 then " +
                    "    redis.call('pexpire', key, expire) " +
                    "    return 1 " +
                    "else " +
                    "    local currentValue = redis.call('get', key) " +
                    "    if currentValue == value then " +
                    "        redis.call('pexpire', key, expire) " +
                    "        return 1 " +
                    "    else " +
                    "        return 0 " +
                    "    end " +
                    "end";

    private boolean useRedis() {
        return "redis".equalsIgnoreCase(cacheType) && redisTemplate != null;
    }

    public boolean tryLock(String lockKey, String requestId,
                           long expireMillis, long waitMillis)
            throws InterruptedException {
        if (!useRedis()) {
            ReentrantLock lock = localLocks.computeIfAbsent(lockKey, k -> new ReentrantLock());
            return lock.tryLock(waitMillis, TimeUnit.MILLISECONDS);
        }

        long startTime = System.currentTimeMillis();
        while (System.currentTimeMillis() - startTime < waitMillis) {
            DefaultRedisScript<Long> script = new DefaultRedisScript<>();
            script.setScriptText(LOCK_LUA_SCRIPT);
            script.setResultType(Long.class);

            Long result = redisTemplate.execute(
                    script,
                    Collections.singletonList(lockKey),
                    requestId,
                    String.valueOf(expireMillis)
            );

            if (result != null && result == 1L) {
                return true;
            }
            Thread.sleep(10);
        }
        return false;
    }

    public boolean unlock(String lockKey, String requestId) {
        if (!useRedis()) {
            ReentrantLock lock = localLocks.get(lockKey);
            if (lock != null && lock.isHeldByCurrentThread()) {
                lock.unlock();
                return true;
            }
            return false;
        }
        try {
            DefaultRedisScript<Long> script = new DefaultRedisScript<>();
            script.setScriptText(UNLOCK_LUA_SCRIPT);
            script.setResultType(Long.class);

            Long result = redisTemplate.execute(
                    script,
                    Collections.singletonList(lockKey),
                    requestId
            );

            return result != null && result == 1L;
        } catch (Exception e) {
            log.error("释放锁失败, lockKey: {}", lockKey, e);
            return false;
        }
    }

    public boolean lockFast(String lockKey, String requestId, long expireMillis) {
        if (!useRedis()) {
            ReentrantLock lock = localLocks.computeIfAbsent(lockKey, k -> new ReentrantLock());
            return lock.tryLock();
        }
        DefaultRedisScript<Long> script = new DefaultRedisScript<>();
        script.setScriptText(LOCK_LUA_SCRIPT);
        script.setResultType(Long.class);

        Long result = redisTemplate.execute(
                script,
                Collections.singletonList(lockKey),
                requestId,
                String.valueOf(expireMillis)
        );

        return result != null && result == 1L;
    }
}
