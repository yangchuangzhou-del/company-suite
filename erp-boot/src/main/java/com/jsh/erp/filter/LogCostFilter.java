package com.jsh.erp.filter;

import com.jsh.erp.service.RedisService;
import com.jsh.erp.utils.Tools;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.util.StringUtils;

import javax.annotation.Resource;
import javax.servlet.*;
import javax.servlet.annotation.WebFilter;
import javax.servlet.annotation.WebInitParam;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.Locale;

@WebFilter(filterName = "LogCostFilter", urlPatterns = {"/*"},
        initParams = {@WebInitParam(name = "filterPath",
                      value = "/jshERP-boot/platformConfig/getPlatform#/jshERP-boot/systemConfig/static#" +
                              "/jshERP-boot/api/plugin/wechat/weChat/share#/jshERP-boot/api/plugin/general-ledger/pdf/voucher#" +
                              "/jshERP-boot/api/plugin/tenant-statistics/tenantClean")})
public class LogCostFilter implements Filter {

    private static final String FILTER_PATH = "filterPath";

    private String[] allowUrls;
    @Resource
    private RedisService redisService;

    @Value("${erp.swagger.enabled:false}")
    private boolean swaggerEnabled;

    @Value("${erp.internal.secret:}")
    private String internalSecret;

    @Value("${erp.security.max-page-size:200}")
    private int maxPageSize;

    @Value("${erp.security.rate-limit-per-10s:180}")
    private int rateLimitPer10s;

    @Override
    public void init(FilterConfig filterConfig) throws ServletException {
        String filterPath = filterConfig.getInitParameter(FILTER_PATH);
        if (!StringUtils.isEmpty(filterPath)) {
            allowUrls = filterPath.contains("#") ? filterPath.split("#") : new String[]{filterPath};
        }
    }

    private boolean isBlockedSourceOrProbe(String lowerUrl) {
        if (lowerUrl.contains("..") || lowerUrl.contains("%2e")) {
            return true;
        }
        String[] blockedExts = {".map", ".class", ".yml", ".yaml", ".properties", ".sql", ".xml", ".bak", ".git", ".env", ".py", ".pyc"};
        for (String ext : blockedExts) {
            if (lowerUrl.endsWith(ext) || lowerUrl.contains(ext + "?")) {
                return true;
            }
        }
        if (!swaggerEnabled) {
            if (lowerUrl.equals("/jsherp-boot/doc.html")
                    || lowerUrl.startsWith("/jsherp-boot/v2/api-docs")
                    || lowerUrl.startsWith("/jsherp-boot/swagger")
                    || lowerUrl.startsWith("/jsherp-boot/webjars")) {
                return true;
            }
        }
        return false;
    }

    private boolean isStaticAsset(String requestUrl) {
        return requestUrl.equals("/jshERP-boot")
                || requestUrl.equals("/jshERP-boot/")
                || requestUrl.equals("/jshERP-boot/index.html")
                || requestUrl.equals("/jshERP-boot/favicon.ico")
                || requestUrl.startsWith("/jshERP-boot/static/")
                || requestUrl.startsWith("/jshERP-boot/js/")
                || requestUrl.startsWith("/jshERP-boot/css/")
                || requestUrl.startsWith("/jshERP-boot/img/")
                || requestUrl.startsWith("/jshERP-boot/fonts/");
    }

    private boolean exceedsMaxPageSize(HttpServletRequest req) {
        String ps = req.getParameter("pageSize");
        String rows = req.getParameter("rows");
        try {
            if (!StringUtils.isEmpty(ps) && Integer.parseInt(ps) > maxPageSize) {
                return true;
            }
            if (!StringUtils.isEmpty(rows) && Integer.parseInt(rows) > maxPageSize) {
                return true;
            }
        } catch (NumberFormatException ignored) {
        }
        return false;
    }

    @Override
    public void doFilter(ServletRequest request, ServletResponse response,
                         FilterChain chain) throws IOException, ServletException {
        HttpServletRequest servletRequest = (HttpServletRequest) request;
        HttpServletResponse servletResponse = (HttpServletResponse) response;
        String requestUrl = servletRequest.getRequestURI();
        String lowerUrl = requestUrl.toLowerCase(Locale.ROOT);

        if (isBlockedSourceOrProbe(lowerUrl)) {
            servletResponse.setStatus(403);
            servletResponse.setContentType("application/json;charset=UTF-8");
            servletResponse.getWriter().write("{\"code\":403,\"data\":\"Forbidden\"}");
            return;
        }

        // Static embedded frontend resources
        if (isStaticAsset(requestUrl)) {
            chain.doFilter(request, response);
            return;
        }

        // Internal cross-service bridge calls require X-Internal-Secret
        if (requestUrl.startsWith("/jshERP-boot/bridge/")) {
            String providedSecret = servletRequest.getHeader("X-Internal-Secret");
            if (StringUtils.isEmpty(internalSecret) || !internalSecret.equals(providedSecret)) {
                servletResponse.setStatus(403);
                servletResponse.setContentType("application/json;charset=UTF-8");
                servletResponse.getWriter().write("{\"code\":403,\"data\":\"Invalid internal secret\"}");
                return;
            }
            chain.doFilter(request, response);
            return;
        }

        // Per-IP sliding window rate limiting for API requests (defend against automated scraping)
        String clientIp = Tools.getLocalIp(servletRequest);
        if (StringUtils.isEmpty(clientIp)) {
            clientIp = servletRequest.getRemoteAddr();
        }
        long reqCount = redisService.incrementWithExpire("rl:api:" + clientIp, 10L);
        if (reqCount > rateLimitPer10s) {
            servletResponse.setStatus(429);
            servletResponse.setContentType("application/json;charset=UTF-8");
            servletResponse.getWriter().write("{\"code\":429,\"data\":\"请求过于频繁，请稍后再试\"}");
            return;
        }

        // Prevent automated agents from bulk-dumping large tables via oversized pageSize
        if (exceedsMaxPageSize(servletRequest)) {
            servletResponse.setStatus(400);
            servletResponse.setContentType("application/json;charset=UTF-8");
            servletResponse.getWriter().write("{\"code\":400,\"data\":\"分页大小超出安全限制\"}");
            return;
        }

        Object userId = redisService.getObjectFromSessionByKey(servletRequest, "userId");
        if (userId != null) {
            chain.doFilter(request, response);
            return;
        }

        if ((swaggerEnabled && requestUrl.equals("/jshERP-boot/doc.html"))
                || requestUrl.equals("/jshERP-boot/user/login")
                || requestUrl.equals("/jshERP-boot/user/register")
                || requestUrl.equals("/jshERP-boot/user/weixinLogin")
                || requestUrl.equals("/jshERP-boot/user/weixinBind")
                || requestUrl.equals("/jshERP-boot/user/registerUser")
                || requestUrl.equals("/jshERP-boot/user/randomImage")) {
            chain.doFilter(request, response);
            return;
        }
        if (null != allowUrls && allowUrls.length > 0) {
            for (String url : allowUrls) {
                if (requestUrl.startsWith(url)) {
                    chain.doFilter(request, response);
                    return;
                }
            }
        }
        servletResponse.setStatus(500);
        if (!requestUrl.equals("/jshERP-boot/user/logout") && !requestUrl.equals("/jshERP-boot/function/findMenuByPNumber")) {
            servletResponse.getWriter().write("loginOut");
        }
    }

    @Override
    public void destroy() {
    }
}
