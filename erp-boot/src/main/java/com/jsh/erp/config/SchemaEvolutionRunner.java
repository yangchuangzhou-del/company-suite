package com.jsh.erp.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import javax.annotation.Resource;
import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.Statement;

/**
 * 启动期自动演进表结构与私有化交付基线（Scenario A）
 */
@Component
public class SchemaEvolutionRunner implements ApplicationRunner {

    private static final Logger logger = LoggerFactory.getLogger(SchemaEvolutionRunner.class);

    @Resource
    private DataSource dataSource;

    @Value("${erp.tenant.self-register.enabled:false}")
    private boolean selfRegisterEnabled;

    @Value("${erp.tenant.max-users:15}")
    private int tenantMaxUsers;

    @Value("${erp.tenant.type:1}")
    private String tenantType;

    @Value("${erp.tenant.expire-time:2099-12-31 23:59:59}")
    private String tenantExpireTime;

    @Override
    public void run(ApplicationArguments args) {
        try (Connection conn = dataSource.getConnection()) {
            String schema = conn.getCatalog();
            String checkSql = "SELECT CHARACTER_MAXIMUM_LENGTH FROM INFORMATION_SCHEMA.COLUMNS " +
                    "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = 'jsh_user' AND COLUMN_NAME = 'password'";
            try (PreparedStatement ps = conn.prepareStatement(checkSql)) {
                ps.setString(1, schema);
                try (ResultSet rs = ps.executeQuery()) {
                    if (rs.next()) {
                        long maxLen = rs.getLong(1);
                        if (maxLen > 0 && maxLen < 120) {
                            try (Statement st = conn.createStatement()) {
                                st.execute("ALTER TABLE jsh_user MODIFY COLUMN password VARCHAR(120) CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci NULL DEFAULT NULL COMMENT '登陆密码'");
                                logger.info("Schema evolution: expanded jsh_user.password from {} to VARCHAR(120) for BCrypt", maxLen);
                            }
                        }
                    }
                }
            }

            try (Statement st = conn.createStatement()) {
                // 1. 私有化交付默认关闭公开租户自助注册
                if (!selfRegisterEnabled) {
                    st.executeUpdate("UPDATE jsh_platform_config SET platform_value = '0' WHERE platform_key = 'register_flag'");
                }
                // 2. 与外部 Ed25519 授权状态单源同步 jsh_tenant 租户类型、到期时间与授权人数
                String normalizedType = "0".equals(tenantType) ? "0" : "1";
                String normalizedExpire = (tenantExpireTime != null && tenantExpireTime.matches("\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}"))
                        ? tenantExpireTime
                        : "2099-12-31 23:59:59";
                int normalizedMaxUsers = tenantMaxUsers > 0 ? tenantMaxUsers : 15;
                try (PreparedStatement psTenant = conn.prepareStatement(
                        "UPDATE jsh_tenant SET enabled = b'1', type = ?, expire_time = ?, user_num_limit = ? WHERE login_name = 'jsh'")) {
                    psTenant.setString(1, normalizedType);
                    psTenant.setString(2, normalizedExpire);
                    psTenant.setInt(3, normalizedMaxUsers);
                    psTenant.executeUpdate();
                }
                // 3. 自动禁用仍使用出厂默认密码的冗余测试账号 test123
                st.executeUpdate("UPDATE jsh_user SET status = 2 WHERE login_name = 'test123' AND password = 'e10adc3949ba59abbe56e057f20f883e'");
                // 4. 品牌更名与演示残留清理（管伊佳ERP -> 景芯智ERP，去除公司test，jsh 提升为企业管理员）
                st.executeUpdate("UPDATE jsh_platform_config SET platform_value = '景芯智ERP' WHERE platform_key = 'platform_name' AND platform_value = '管伊佳ERP'");
                st.executeUpdate("UPDATE jsh_platform_config SET platform_value = '' WHERE platform_key = 'platform_url' AND platform_value LIKE '%gyjerp.com%'");
                st.executeUpdate("UPDATE jsh_system_config SET company_name = '' WHERE company_name = '公司test'");
                st.executeUpdate("UPDATE jsh_user SET username = '企业管理员', position = '企业管理员', ismanager = 0 WHERE login_name = 'jsh' AND username = '测试用户'");
                st.executeUpdate("UPDATE jsh_user SET email = '' WHERE login_name = 'jsh' AND email = '666666@qq.com'");
                st.executeUpdate("UPDATE jsh_user SET phonenum = '' WHERE login_name = 'jsh' AND phonenum = '1123123123132'");
            }
        } catch (Exception e) {
            logger.warn("Schema evolution check skipped: {}", e.getMessage());
        }
    }
}
