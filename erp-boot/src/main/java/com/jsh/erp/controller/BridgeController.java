package com.jsh.erp.controller;

import com.alibaba.fastjson.JSONArray;
import com.alibaba.fastjson.JSONObject;
import com.jsh.erp.constants.BusinessConstants;
import com.jsh.erp.datasource.entities.*;
import com.jsh.erp.service.*;
import com.jsh.erp.utils.BaseResponseInfo;
import com.jsh.erp.utils.StringUtil;
import com.jsh.erp.utils.Tools;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.bind.annotation.*;

import javax.annotation.Resource;
import javax.servlet.http.HttpServletRequest;
import java.math.BigDecimal;
import java.util.*;

/**
 * 内部跨系统联动桥接控制器（仅允许携带有效 X-Internal-Secret 的统一网关调用）
 */
@RestController
@RequestMapping("/bridge")
public class BridgeController {

    private static final Logger logger = LoggerFactory.getLogger(BridgeController.class);
    private static final String AE_HOSTED_DEPOT_NAME = "速卖通平台托管仓";
    private static final String AE_CUSTOMER_NAME = "速卖通全托管";

    @Resource
    private RedisService redisService;
    @Resource
    private UserService userService;
    @Resource
    private DepotService depotService;
    @Resource
    private MaterialService materialService;
    @Resource
    private MaterialExtendService materialExtendService;
    @Resource
    private DepotItemService depotItemService;
    @Resource
    private DepotHeadService depotHeadService;
    @Resource
    private AccountService accountService;
    @Resource
    private AccountHeadService accountHeadService;
    @Resource
    private SupplierService supplierService;
    @Resource
    private InOutItemService inOutItemService;
    @Resource
    private SequenceService sequenceService;

    /**
     * 校验 X-Access-Token 并返回当前登录用户上下文（供统一网关 SSO 鉴权使用）
     */
    @GetMapping("/auth/verify")
    public BaseResponseInfo verifyToken(HttpServletRequest request) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            String token = request.getHeader(RedisService.ACCESS_TOKEN);
            Map<String, String> sessionMap = redisService.getTokenSessionMap(token);
            String userIdStr = sessionMap.get("userId");
            if (StringUtil.isEmpty(userIdStr)) {
                res.code = 401;
                res.data = Collections.singletonMap("valid", false);
                return res;
            }
            Long userId = Long.parseLong(userIdStr);
            User user = userService.getUser(userId);
            if (user == null || user.getStatus() == null || user.getStatus() != 0) {
                res.code = 401;
                res.data = Collections.singletonMap("valid", false);
                return res;
            }
            Role role = userService.getRoleTypeByUserId(userId);
            Map<String, Object> out = new HashMap<>();
            out.put("valid", true);
            out.put("userId", user.getId());
            out.put("loginName", user.getLoginName());
            out.put("username", user.getUsername());
            out.put("tenantId", user.getTenantId());
            out.put("isSystem", user.getIsystem());
            out.put("roleName", role != null ? role.getName() : "");
            out.put("roleType", role != null ? role.getType() : "");
            res.code = 200;
            res.data = out;
        } catch (Exception e) {
            logger.error("verifyToken failed", e);
            res.code = 500;
            res.data = "鉴权校验异常";
        }
        return res;
    }

    /**
     * 获取当前租户下的员工成员列表（仅安全字段，供统一门户员工分权面板使用）
     */
    @GetMapping("/users/tenant-members")
    public BaseResponseInfo listTenantMembers(HttpServletRequest request) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            User current = userService.getCurrentUser();
            if (current == null) {
                res.code = 401;
                res.data = "未登录";
                return res;
            }
            List<User> users = userService.getUser(request);
            List<Map<String, Object>> items = new ArrayList<>();
            if (users != null) {
                for (User u : users) {
                    if ("admin".equalsIgnoreCase(u.getLoginName())) {
                        continue;
                    }
                    Map<String, Object> m = new HashMap<>();
                    m.put("id", u.getId());
                    m.put("loginName", u.getLoginName());
                    m.put("username", u.getUsername());
                    m.put("position", u.getPosition());
                    m.put("tenantId", u.getTenantId());
                    boolean isOwner = u.getId() != null && u.getId().equals(u.getTenantId());
                    m.put("isTenantOwner", isOwner);
                    m.put("isManager", isOwner || (u.getIsmanager() != null && u.getIsmanager() == 0));
                    items.add(m);
                }
            }
            res.code = 200;
            res.data = items;
        } catch (Exception e) {
            logger.error("listTenantMembers failed", e);
            res.code = 500;
            res.data = "获取成员列表失败";
        }
        return res;
    }

    /**
     * 获取所有仓库，并确保存在“速卖通平台托管仓”与“速卖通全托管”客户
     */
    @GetMapping("/depots/ensure-ae")
    public BaseResponseInfo ensureAeDepotAndCustomer(HttpServletRequest request) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            List<Depot> depots = depotService.getDepot();
            Depot aeDepot = null;
            Depot defaultDepot = null;
            for (Depot d : depots) {
                if (AE_HOSTED_DEPOT_NAME.equals(d.getName())) {
                    aeDepot = d;
                } else if (Boolean.TRUE.equals(d.getIsDefault())) {
                    defaultDepot = d;
                }
            }
            if (defaultDepot == null && !depots.isEmpty()) {
                for (Depot d : depots) {
                    if (!AE_HOSTED_DEPOT_NAME.equals(d.getName())) {
                        defaultDepot = d;
                        break;
                    }
                }
            }
            if (aeDepot == null) {
                JSONObject obj = new JSONObject();
                obj.put("name", AE_HOSTED_DEPOT_NAME);
                obj.put("address", "速卖通官方全托管平台仓");
                obj.put("remark", "系统自动创建：用于承接速卖通备货调拨在途与托管库存");
                depotService.insertDepot(obj, request);
                depots = depotService.getDepot();
                for (Depot d : depots) {
                    if (AE_HOSTED_DEPOT_NAME.equals(d.getName())) {
                        aeDepot = d;
                        break;
                    }
                }
            }

            Supplier aeCustomer = supplierService.getInfoByName(AE_CUSTOMER_NAME, "客户");
            if (aeCustomer == null) {
                JSONObject custObj = new JSONObject();
                custObj.put("supplier", AE_CUSTOMER_NAME);
                custObj.put("type", "客户");
                custObj.put("enabled", true);
                custObj.put("description", "系统自动创建：速卖通全托管业务销售出库主体");
                supplierService.insertSupplier(custObj, request);
                aeCustomer = supplierService.getInfoByName(AE_CUSTOMER_NAME, "客户");
            }

            Map<String, Object> out = new HashMap<>();
            out.put("depots", depots);
            out.put("aeDepotId", aeDepot != null ? aeDepot.getId() : null);
            out.put("defaultDepotId", defaultDepot != null ? defaultDepot.getId() : null);
            out.put("aeCustomerId", aeCustomer != null ? aeCustomer.getId() : null);
            res.code = 200;
            res.data = out;
        } catch (Exception e) {
            logger.error("ensureAeDepotAndCustomer failed", e);
            res.code = 500;
            res.data = e.getMessage();
        }
        return res;
    }

    /**
     * 搜索 ERP 商品及其实时库存
     */
    @GetMapping("/materials/search")
    public BaseResponseInfo searchMaterials(@RequestParam(value = "q", required = false) String q,
                                            @RequestParam(value = "depotId", required = false) Long depotId,
                                            @RequestParam(value = "materialType", required = false) String materialType,
                                            @RequestParam(value = "limit", defaultValue = "30") Integer limit) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            int safeLimit = Math.min(Math.max(limit == null ? 30 : limit, 1), 100);
            List<MaterialVo4Unit> list = materialService.findBySelectWithBarCode(
                    null, q, null, null, null, null, null, null, null, null, null, StringUtil.toNull(materialType), 0, safeLimit);
            List<Map<String, Object>> rows = new ArrayList<>();
            if (list != null) {
                for (MaterialVo4Unit m : list) {
                    Map<String, Object> item = new HashMap<>();
                    item.put("materialId", m.getId());
                    item.put("materialExtendId", m.getMeId());
                    item.put("barCode", m.getmBarCode());
                    item.put("name", m.getName());
                    item.put("standard", m.getStandard());
                    item.put("model", m.getModel());
                    item.put("unit", m.getCommodityUnit());
                    item.put("purchaseDecimal", m.getPurchaseDecimal());
                    BigDecimal totalStock = depotItemService.getCurrentStockByParam(null, m.getId());
                    BigDecimal depotStock = depotId != null
                            ? depotItemService.getCurrentStockByParam(depotId, m.getId())
                            : totalStock;
                    item.put("totalStock", totalStock);
                    item.put("depotStock", depotStock);
                    rows.add(item);
                }
            }
            res.code = 200;
            res.data = rows;
        } catch (Exception e) {
            logger.error("searchMaterials failed", e);
            res.code = 500;
            res.data = e.getMessage();
        }
        return res;
    }

    /**
     * 批量按条码查询 ERP 商品库存与最新采购成本
     */
    @PostMapping("/materials/stock-batch")
    public BaseResponseInfo stockBatch(@RequestBody JSONObject body) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            JSONArray barCodes = body.getJSONArray("barCodes");
            Long depotId = body.getLong("depotId");
            Map<String, Object> resultMap = new HashMap<>();
            if (barCodes != null) {
                for (int i = 0; i < barCodes.size(); i++) {
                    String barCode = barCodes.getString(i);
                    if (StringUtil.isEmpty(barCode)) {
                        continue;
                    }
                    MaterialExtend me = materialExtendService.getInfoByBarCode(barCode);
                    if (me != null) {
                        Material mat = materialService.getMaterial(me.getMaterialId());
                        BigDecimal totalStock = depotItemService.getCurrentStockByParam(null, me.getMaterialId());
                        BigDecimal depotStock = depotId != null
                                ? depotItemService.getCurrentStockByParam(depotId, me.getMaterialId())
                                : totalStock;
                        Map<String, Object> info = new HashMap<>();
                        info.put("materialId", me.getMaterialId());
                        info.put("materialExtendId", me.getId());
                        info.put("barCode", me.getBarCode());
                        info.put("name", mat != null ? mat.getName() : "");
                        info.put("unit", me.getCommodityUnit());
                        info.put("purchaseDecimal", me.getPurchaseDecimal());
                        info.put("totalStock", totalStock);
                        info.put("depotStock", depotStock);
                        resultMap.put(barCode, info);
                    }
                }
            }
            res.code = 200;
            res.data = resultMap;
        } catch (Exception e) {
            logger.error("stockBatch failed", e);
            res.code = 500;
            res.data = e.getMessage();
        }
        return res;
    }

    /**
     * 同步更新 ERP 商品参考采购成本（BOM -> ERP）
     */
    @PostMapping("/materials/update-cost")
    public BaseResponseInfo updateMaterialCost(@RequestBody JSONObject body) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            String barCode = body.getString("barCode");
            BigDecimal purchaseDecimal = body.getBigDecimal("purchaseDecimal");
            if (StringUtil.isEmpty(barCode) || purchaseDecimal == null) {
                res.code = 400;
                res.data = "缺少 barCode 或 purchaseDecimal";
                return res;
            }
            MaterialExtend me = materialExtendService.getInfoByBarCode(barCode);
            if (me == null) {
                res.code = 404;
                res.data = "ERP中未找到条码: " + barCode;
                return res;
            }
            MaterialExtend updateObj = new MaterialExtend();
            updateObj.setId(me.getId());
            updateObj.setPurchaseDecimal(purchaseDecimal);
            materialExtendService.updateMaterialExtend(updateObj);
            res.code = 200;
            res.data = Collections.singletonMap("updated", true);
        } catch (Exception e) {
            logger.error("updateMaterialCost failed", e);
            res.code = 500;
            res.data = e.getMessage();
        }
        return res;
    }

    /**
     * 跨系统生成 ERP 业务单据：
     * - PURCHASE_ORDER: 采购订单草稿
     * - SALE_OUT: 销售出库单 (JIT 发货)
     * - DEPOT_TRANSFER: 仓库调拨单 (备货发往速卖通平台托管仓)
     */
    @PostMapping("/bill/create")
    public BaseResponseInfo createErpBill(@RequestBody JSONObject body, HttpServletRequest request) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            String billType = body.getString("billType");
            Long depotId = body.getLong("depotId");
            Long anotherDepotId = body.getLong("anotherDepotId");
            Long organId = body.getLong("organId");
            String remark = body.getString("remark");
            String status = StringUtil.isEmpty(body.getString("status")) ? "0" : body.getString("status");
            JSONArray items = body.getJSONArray("items");
            if (items == null || items.isEmpty()) {
                res.code = 400;
                res.data = "单据明细 items 不能为空";
                return res;
            }

            List<Depot> depots = depotService.getDepot();
            if (depotId == null && !depots.isEmpty()) {
                for (Depot d : depots) {
                    if (!AE_HOSTED_DEPOT_NAME.equals(d.getName())) {
                        depotId = d.getId();
                        break;
                    }
                }
            }
            if ("DEPOT_TRANSFER".equals(billType) && anotherDepotId == null) {
                for (Depot d : depots) {
                    if (AE_HOSTED_DEPOT_NAME.equals(d.getName())) {
                        anotherDepotId = d.getId();
                        break;
                    }
                }
            }

            if (organId == null && "SALE_OUT".equals(billType)) {
                Supplier cust = supplierService.getInfoByName(AE_CUSTOMER_NAME, "客户");
                if (cust != null) {
                    organId = cust.getId();
                }
            }

            List<Account> accounts = accountService.getAccount();
            Long accountId = null;
            for (Account a : accounts) {
                if (Boolean.TRUE.equals(a.getIsDefault())) {
                    accountId = a.getId();
                    break;
                }
            }
            if (accountId == null && !accounts.isEmpty()) {
                accountId = accounts.get(0).getId();
            }

            String prefix;
            String type;
            String subType;
            if ("PURCHASE_ORDER".equals(billType)) {
                prefix = "CGDD";
                type = "其它";
                subType = "采购订单";
            } else if ("DEPOT_TRANSFER".equals(billType)) {
                prefix = "DBCK";
                type = "出库";
                subType = "调拨";
            } else {
                prefix = "XSCK";
                type = "出库";
                subType = "销售";
            }

            String seq = sequenceService.buildOnlyNumber();
            String billNumber = prefix + seq;

            BigDecimal totalPrice = BigDecimal.ZERO;
            JSONArray rowsArr = new JSONArray();
            for (int i = 0; i < items.size(); i++) {
                JSONObject it = items.getJSONObject(i);
                String barCode = it.getString("barCode");
                MaterialExtend me = materialExtendService.getInfoByBarCode(barCode);
                if (me == null) {
                    res.code = 404;
                    res.data = "ERP中不存在条码商品: " + barCode;
                    return res;
                }
                BigDecimal operNum = it.getBigDecimal("operNumber");
                if (operNum == null || operNum.compareTo(BigDecimal.ZERO) <= 0) {
                    continue;
                }
                BigDecimal unitPrice = it.getBigDecimal("unitPrice");
                if (unitPrice == null) {
                    unitPrice = me.getPurchaseDecimal() != null ? me.getPurchaseDecimal() : BigDecimal.ZERO;
                }
                BigDecimal lineTotal = unitPrice.multiply(operNum);
                totalPrice = totalPrice.add(lineTotal);

                JSONObject row = new JSONObject();
                row.put("depotId", depotId);
                if ("DEPOT_TRANSFER".equals(billType)) {
                    row.put("anotherDepotId", anotherDepotId);
                }
                row.put("barCode", barCode);
                row.put("unit", StringUtil.isEmpty(me.getCommodityUnit()) ? "件" : me.getCommodityUnit());
                row.put("operNumber", operNum);
                row.put("unitPrice", unitPrice);
                row.put("allPrice", lineTotal);
                row.put("taxRate", BigDecimal.ZERO);
                row.put("taxMoney", BigDecimal.ZERO);
                row.put("taxLastMoney", lineTotal);
                row.put("remark", it.getString("remark"));
                rowsArr.add(row);
            }

            if (rowsArr.isEmpty()) {
                res.code = 400;
                res.data = "无有效商品明细行";
                return res;
            }

            JSONObject headObj = new JSONObject();
            headObj.put("type", type);
            headObj.put("subType", subType);
            headObj.put("number", billNumber);
            headObj.put("defaultNumber", billNumber);
            headObj.put("operTime", Tools.getCenternTime(new Date()));
            headObj.put("organId", organId);
            if ("SALE_OUT".equals(billType)) {
                headObj.put("accountId", accountId);
                headObj.put("changeAmount", BigDecimal.ZERO);
                headObj.put("totalPrice", totalPrice);
                headObj.put("discountLastMoney", totalPrice);
                headObj.put("debt", totalPrice);
            } else {
                headObj.put("totalPrice", totalPrice);
                headObj.put("discountLastMoney", totalPrice);
                headObj.put("changeAmount", BigDecimal.ZERO);
            }
            headObj.put("status", status);
            headObj.put("remark", remark);

            depotHeadService.addDepotHeadAndDetail(headObj.toJSONString(), rowsArr.toJSONString(), request);
            DepotHead created = depotHeadService.getDepotHead(billNumber);

            Map<String, Object> out = new HashMap<>();
            out.put("id", created != null ? created.getId() : null);
            out.put("number", billNumber);
            out.put("totalPrice", totalPrice);
            res.code = 200;
            res.data = out;
        } catch (Exception e) {
            logger.error("createErpBill failed", e);
            res.code = 500;
            res.data = e.getMessage();
        }
        return res;
    }

    /**
     * 跨系统生成 ERP 财务收支单（速卖通月结回款、运费、杂费入总账）
     */
    @PostMapping("/finance/create")
    public BaseResponseInfo createFinanceBill(@RequestBody JSONObject body, HttpServletRequest request) {
        BaseResponseInfo res = new BaseResponseInfo();
        try {
            String type = body.getString("type"); // "收入" or "支出"
            String itemName = body.getString("inOutItemName");
            BigDecimal amount = body.getBigDecimal("amount");
            String remark = body.getString("remark");
            String status = StringUtil.isEmpty(body.getString("status")) ? "0" : body.getString("status");

            if (StringUtil.isEmpty(type) || amount == null) {
                res.code = 400;
                res.data = "type 与 amount 不能为空";
                return res;
            }
            if (StringUtil.isEmpty(itemName)) {
                itemName = "收入".equals(type) ? "速卖通结算回款" : "速卖通平台费用";
            }

            List<Account> accounts = accountService.getAccount();
            Long accountId = null;
            for (Account a : accounts) {
                if (Boolean.TRUE.equals(a.getIsDefault())) {
                    accountId = a.getId();
                    break;
                }
            }
            if (accountId == null && !accounts.isEmpty()) {
                accountId = accounts.get(0).getId();
            }

            List<InOutItem> inOutItems = inOutItemService.findBySelect(type);
            Long inOutItemId = null;
            if (inOutItems != null) {
                for (InOutItem io : inOutItems) {
                    if (itemName.equals(io.getName())) {
                        inOutItemId = io.getId();
                        break;
                    }
                }
            }
            if (inOutItemId == null) {
                JSONObject ioObj = new JSONObject();
                ioObj.put("name", itemName);
                ioObj.put("type", type);
                ioObj.put("remark", "系统自动创建：速卖通财务联动科目");
                inOutItemService.insertInOutItem(ioObj, request);
                inOutItems = inOutItemService.findBySelect(type);
                if (inOutItems != null) {
                    for (InOutItem io : inOutItems) {
                        if (itemName.equals(io.getName())) {
                            inOutItemId = io.getId();
                            break;
                        }
                    }
                }
            }

            String seq = sequenceService.buildOnlyNumber();
            String billNo = ("收入".equals(type) ? "SR" : "ZC") + seq;

            JSONObject headObj = new JSONObject();
            headObj.put("type", type);
            headObj.put("billNo", billNo);
            headObj.put("billTime", Tools.getCenternTime(new Date()));
            headObj.put("accountId", accountId);
            headObj.put("totalPrice", amount);
            headObj.put("changeAmount", amount);
            headObj.put("status", status);
            headObj.put("remark", remark);

            JSONArray rowsArr = new JSONArray();
            JSONObject row = new JSONObject();
            row.put("inOutItemId", inOutItemId);
            row.put("eachAmount", amount);
            row.put("remark", remark);
            rowsArr.add(row);

            accountHeadService.addAccountHeadAndDetail(headObj.toJSONString(), rowsArr.toJSONString(), request);
            Map<String, Object> out = new HashMap<>();
            out.put("billNo", billNo);
            out.put("amount", amount);
            res.code = 200;
            res.data = out;
        } catch (Exception e) {
            logger.error("createFinanceBill failed", e);
            res.code = 500;
            res.data = e.getMessage();
        }
        return res;
    }
}
