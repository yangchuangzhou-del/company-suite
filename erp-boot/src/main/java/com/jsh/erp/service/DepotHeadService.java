package com.jsh.erp.service;

import com.alibaba.fastjson.JSONArray;
import com.alibaba.fastjson.JSONObject;
import com.jsh.erp.constants.BusinessConstants;
import com.jsh.erp.constants.ExceptionConstants;
import com.jsh.erp.datasource.entities.*;
import com.jsh.erp.datasource.mappers.DepotHeadMapper;
import com.jsh.erp.datasource.mappers.DepotHeadMapperEx;
import com.jsh.erp.datasource.mappers.DepotItemMapperEx;
import com.jsh.erp.datasource.mappers.MaterialExtendMapper;
import com.jsh.erp.datasource.mappers.MaterialMapper;
import com.jsh.erp.datasource.vo.*;
import com.jsh.erp.exception.BusinessRunTimeException;
import com.jsh.erp.exception.JshException;
import com.jsh.erp.utils.ExcelUtils;
import com.jsh.erp.utils.PageUtils;
import com.jsh.erp.utils.StringUtil;
import com.jsh.erp.utils.Tools;
import jxl.Workbook;
import jxl.write.WritableWorkbook;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import javax.annotation.Resource;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import java.io.File;
import java.math.BigDecimal;
import java.sql.Timestamp;
import java.util.*;
import java.util.stream.Collectors;

import static com.jsh.erp.utils.Tools.getCenternTime;
import static com.jsh.erp.utils.Tools.getNow3;

@Service
public class DepotHeadService {
    private Logger logger = LoggerFactory.getLogger(DepotHeadService.class);

    @Resource
    private DepotHeadMapper depotHeadMapper;
    @Resource
    private DepotHeadMapperEx depotHeadMapperEx;
    @Resource
    private UserService userService;
    @Resource
    private RoleService roleService;
    @Resource
    private DepotService depotService;
    @Resource
    DepotItemService depotItemService;
    @Resource
    private SupplierService supplierService;
    @Resource
    private UserBusinessService userBusinessService;
    @Resource
    private SystemConfigService systemConfigService;
    @Resource
    private SerialNumberService serialNumberService;
    @Resource
    private OrgaUserRelService orgaUserRelService;
    @Resource
    private PersonService personService;
    @Resource
    private AccountService accountService;
    @Resource
    private AccountHeadService accountHeadService;
    @Resource
    private AccountItemService accountItemService;
    @Resource
    private SequenceService sequenceService;
    @Resource
    private RedisService redisService;
    @Resource
    DepotItemMapperEx depotItemMapperEx;
    @Resource
    private MaterialExtendMapper materialExtendMapper;
    @Resource
    private MaterialMapper materialMapper;
    @Resource
    private LogService logService;

    @Value(value="${file.exportTmp}")
    private String fileExportTmp;

    public DepotHead getDepotHead(long id)throws Exception {
        DepotHead result=null;
        try{
            result=depotHeadMapper.selectByPrimaryKey(id);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    public List<DepotHead> getDepotHead()throws Exception {
        DepotHeadExample example = new DepotHeadExample();
        example.createCriteria().andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> list=null;
        try{
            list=depotHeadMapper.selectByExample(example);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public List<DepotHeadVo4List> select(String type, String subType, String hasDebt, String hasLastDebt, String status, String execStatus, String purchaseStatus, String number, String linkApply, String linkNumber,
           String beginTime, String endTime, String materialParam, Long organId, Long creator, Long depotId, Long accountId, String salesMan, String remark, String isValid, String dateField, String trackingNo) throws Exception {
        List<DepotHeadVo4List> list = new ArrayList<>();
        try{
            HttpServletRequest request = ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest();
            Long userId = userService.getUserId(request);
            String priceLimit = userService.getRoleTypeByUserId(userId).getPriceLimit();
            String billCategory = getBillCategory(subType);
            String [] depotArray = getDepotArray(subType);
            String [] creatorArray = getCreatorArray();
            String [] statusArray = StringUtil.isNotEmpty(status) ? status.split(",") : null;
            String [] execStatusArray = StringUtil.isNotEmpty(execStatus) ? execStatus.split(",") : null;
            String [] purchaseStatusArray = StringUtil.isNotEmpty(purchaseStatus) ? purchaseStatus.split(",") : null;
            String [] organArray = getOrganArray(subType, purchaseStatus);
            //以销定购，查看全部数据
            creatorArray = StringUtil.isNotEmpty(purchaseStatus) ? null: creatorArray;
            Map<Long,String> personMap = personService.getPersonMap();
            Map<Long,String> accountMap = accountService.getAccountMap();
            beginTime = Tools.parseDayToTime(beginTime,BusinessConstants.DAY_FIRST_TIME);
            endTime = Tools.parseDayToTime(endTime,BusinessConstants.DAY_LAST_TIME);
            PageUtils.startPage();
            list = depotHeadMapperEx.selectByConditionDepotHead(type, subType, creatorArray, hasDebt, hasLastDebt,
                    statusArray, execStatusArray, purchaseStatusArray, number, linkApply, linkNumber, beginTime, endTime,
                    materialParam, organId, organArray, creator, depotId, depotArray, accountId, salesMan, remark, isValid, dateField, trackingNo);
            if (null != list) {
                List<Long> idList = new ArrayList<>();
                List<String> numberList = new ArrayList<>();
                for (DepotHeadVo4List dh : list) {
                    idList.add(dh.getId());
                    numberList.add(dh.getNumber());
                }
                //通过批量查询去构造map
                Map<String,BigDecimal> finishDepositMap = getFinishDepositMapByNumberList(numberList);
                Map<Long,BigDecimal> financialBillPriceMap = getFinancialBillPriceMapByBillIdList(idList);
                Map<String,Integer> billSizeMap = getBillSizeMapByLinkNumberList(numberList);
                Map<Long,String> materialsListMap = findMaterialsListMapByHeaderIdList(idList);
                Map<Long,BigDecimal> materialCountListMap = getMaterialCountListMapByHeaderIdList(idList);
                Map<Long,Map<String,Object>> depotInfoMap = new HashMap<>();
                if (!idList.isEmpty()) {
                    List<Map<String, Object>> depotInfoRows = depotHeadMapperEx.findDepotInfoListByHeaderIdList(idList);
                    if (depotInfoRows != null) {
                        for (Map<String, Object> row : depotInfoRows) {
                            if (row != null && row.get("headerId") != null) {
                                depotInfoMap.put(Long.valueOf(row.get("headerId").toString()), row);
                            }
                        }
                    }
                }
                for (DepotHeadVo4List dh : list) {
                    String rowBillCategory = StringUtil.isNotEmpty(dh.getSubType()) ? getBillCategory(dh.getSubType()) : billCategory;
                    if(accountMap!=null && StringUtil.isNotEmpty(dh.getAccountIdList()) && StringUtil.isNotEmpty(dh.getAccountMoneyList())) {
                        String accountStr = accountService.getAccountStrByIdAndMoney(accountMap, dh.getAccountIdList(), dh.getAccountMoneyList());
                        dh.setAccountName(accountStr);
                    }
                    if(dh.getAccountIdList() != null) {
                        String accountidlistStr = dh.getAccountIdList().replace("[", "").replace("]", "").replaceAll("\"", "");
                        dh.setAccountIdList(accountidlistStr);
                    }
                    if(dh.getAccountMoneyList() != null) {
                        String accountmoneylistStr = dh.getAccountMoneyList().replace("[", "").replace("]", "").replaceAll("\"", "");
                        dh.setAccountMoneyList(accountmoneylistStr);
                    }
                    if(dh.getChangeAmount() != null) {
                        dh.setChangeAmount(roleService.parseBillPriceByLimit(dh.getChangeAmount().abs(), rowBillCategory, priceLimit, request));
                    } else {
                        dh.setChangeAmount(BigDecimal.ZERO);
                    }
                    if(dh.getTotalPrice() != null) {
                        BigDecimal lastTotalPrice = BusinessConstants.SUB_TYPE_CHECK_ENTER.equals(dh.getSubType())||
                                BusinessConstants.SUB_TYPE_REPLAY.equals(dh.getSubType())?dh.getTotalPrice():dh.getTotalPrice().abs();
                        dh.setTotalPrice(roleService.parseBillPriceByLimit(lastTotalPrice, rowBillCategory, priceLimit, request));
                    }
                    BigDecimal discountLastMoney = dh.getDiscountLastMoney()!=null?dh.getDiscountLastMoney():BigDecimal.ZERO;
                    dh.setDiscountLastMoney(roleService.parseBillPriceByLimit(discountLastMoney, rowBillCategory, priceLimit, request));
                    BigDecimal backAmount = dh.getBackAmount()!=null?dh.getBackAmount():BigDecimal.ZERO;
                    dh.setBackAmount(roleService.parseBillPriceByLimit(backAmount, rowBillCategory, priceLimit, request));
                    if(dh.getDeposit() == null) {
                        dh.setDeposit(BigDecimal.ZERO);
                    } else {
                        dh.setDeposit(roleService.parseBillPriceByLimit(dh.getDeposit(), rowBillCategory, priceLimit, request));
                    }
                    //已经完成的欠款
                    if(finishDepositMap!=null) {
                        BigDecimal finishDeposit = finishDepositMap.get(dh.getNumber()) != null ? finishDepositMap.get(dh.getNumber()) : BigDecimal.ZERO;
                        dh.setFinishDeposit(roleService.parseBillPriceByLimit(finishDeposit, rowBillCategory, priceLimit, request));
                    }
                    //欠款计算
                    BigDecimal otherMoney = dh.getOtherMoney()!=null?dh.getOtherMoney():BigDecimal.ZERO;
                    BigDecimal deposit = dh.getDeposit()!=null?dh.getDeposit():BigDecimal.ZERO;
                    BigDecimal changeAmount = dh.getChangeAmount()!=null?dh.getChangeAmount():BigDecimal.ZERO;
                    BigDecimal debt = discountLastMoney.add(otherMoney).subtract((deposit.add(changeAmount)));
                    dh.setDebt(roleService.parseBillPriceByLimit(debt, rowBillCategory, priceLimit, request));
                    //最终欠款的金额
                    //TODO 暂时还是先通过计算获取，半年后改成从数据库直接去读last_dept time:20260601
                    if(financialBillPriceMap!=null) {
                        BigDecimal financialBillPrice = financialBillPriceMap.get(dh.getId())!=null?financialBillPriceMap.get(dh.getId()):BigDecimal.ZERO;
                        BigDecimal lastDebt = debt.subtract(financialBillPrice);
                        dh.setLastDebt(roleService.parseBillPriceByLimit(lastDebt, rowBillCategory, priceLimit, request));
                    }
                    //是否有退款单
                    if(billSizeMap!=null) {
                        Integer billListSize = billSizeMap.get(dh.getNumber());
                        dh.setHasBackFlag(billListSize!=null && billListSize>0);
                    }
                    if(StringUtil.isNotEmpty(dh.getSalesMan())) {
                        dh.setSalesManStr(personService.getPersonByMapAndIds(personMap,dh.getSalesMan()));
                    }
                    if(dh.getOperTime() != null) {
                        dh.setOperTimeStr(getCenternTime(dh.getOperTime()));
                    }
                    if(dh.getCreateTime() != null) {
                        dh.setCreateTimeStr(getCenternTime(dh.getCreateTime()));
                    }
                    if(dh.getUpdateTime() != null) {
                        dh.setUpdateTimeStr(getCenternTime(dh.getUpdateTime()));
                    }
                    //商品信息简述
                    if(materialsListMap!=null) {
                        dh.setMaterialsList(materialsListMap.get(dh.getId()));
                    }
                    //商品总数量
                    if(materialCountListMap!=null) {
                        dh.setMaterialCount(materialCountListMap.get(dh.getId()));
                    }
                    //若采购入库单本身未存 linkApply，从上游采购订单带出关联请购单号
                    if (StringUtil.isEmpty(dh.getLinkApply()) && StringUtil.isNotEmpty(dh.getPoLinkApply())) {
                        dh.setLinkApply(dh.getPoLinkApply());
                    }
                    //仓库信息
                    Map<String, Object> dInfo = depotInfoMap.get(dh.getId());
                    if (dInfo != null) {
                        if (dInfo.get("depotId") != null) {
                            dh.setDepotId(Long.valueOf(dInfo.get("depotId").toString()));
                        }
                        if (dInfo.get("depotName") != null) {
                            dh.setDepotName(dInfo.get("depotName").toString());
                        }
                        if (dInfo.get("shelfPositions") != null) {
                            dh.setShelfPositions(dInfo.get("shelfPositions").toString());
                        }
                    }
                    //以销定购的情况（不能显示销售单据的金额和客户名称）
                    if(StringUtil.isNotEmpty(purchaseStatus)) {
                        dh.setOrganName("****");
                        dh.setTotalPrice(null);
                        dh.setDiscountLastMoney(null);
                    }
                }
            }
        } catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    /**
     * 根据单据类型获取仓库数组
     * @param subType
     * @return
     * @throws Exception
     */
    public String[] getDepotArray(String subType) throws Exception {
        String [] depotArray = null;
        if(!BusinessConstants.SUB_TYPE_PURCHASE_APPLY.equals(subType)
                && !BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(subType)
                && !BusinessConstants.SUB_TYPE_SALES_ORDER.equals(subType)) {
            String depotIds = depotService.findDepotStrByCurrentUser();
            depotArray = StringUtil.isNotEmpty(depotIds) ? depotIds.split(",") : null;
        }
        return depotArray;
    }

    /**
     * 根据角色类型获取操作员数组
     * @return
     * @throws Exception
     */
    public String[] getCreatorArray() throws Exception {
        String creator = getCreatorByCurrentUser();
        String [] creatorArray=null;
        if(StringUtil.isNotEmpty(creator)){
            creatorArray = creator.split(",");
        }
        return creatorArray;
    }

    /**
     * 根据角色类型获取操作员数组
     * @param organizationId
     * @return
     * @throws Exception
     */
    public String[] getCreatorArrayByOrg(Long organizationId) throws Exception {
        List<Long> userIdList = orgaUserRelService.getUserIdListByOrgId(organizationId);
        if(userIdList.size()>0) {
            List<String> userIdStrList = userIdList.stream().map(Object::toString).collect(Collectors.toList());
            return StringUtil.listToStringArray(userIdStrList);
        } else {
            return "-1".split(",");
        }
    }

    /**
     * 获取部门数组
     * @return
     */
    public String[] getOrganArray(String subType, String purchaseStatus) throws Exception {
        String [] organArray = null;
        String type = "UserCustomer";
        Long userId = userService.getCurrentUser().getId();
        //获取权限信息
        String ubValue = userBusinessService.getUBValueByTypeAndKeyId(type, userId.toString());
        List<SupplierSimple> supplierList = supplierService.getAllCustomer();
        if(BusinessConstants.SUB_TYPE_SALES_ORDER.equals(subType) || BusinessConstants.SUB_TYPE_SALES.equals(subType)
                ||BusinessConstants.SUB_TYPE_SALES_RETURN.equals(subType) ) {
            //采购订单里面选择销售订单的时候不要过滤
            if(StringUtil.isEmpty(purchaseStatus)) {
                if (null != supplierList && supplierList.size() > 0) {
                    boolean customerFlag = systemConfigService.getCustomerFlag();
                    List<String> organList = new ArrayList<>();
                    for (SupplierSimple supplier : supplierList) {
                        boolean flag = ubValue.contains("[" + supplier.getId().toString() + "]");
                        if (!customerFlag || flag) {
                            organList.add(supplier.getId().toString());
                        }
                    }
                    if(organList.size() > 0) {
                        organArray = StringUtil.listToStringArray(organList);
                    }
                }
            }
        }
        return organArray;
    }

    /**
     * 根据角色类型获取操作员
     * @return
     * @throws Exception
     */
    public String getCreatorByCurrentUser() throws Exception {
        String creator = "";
        User user = userService.getCurrentUser();
        String roleType = userService.getRoleTypeByUserId(user.getId()).getType(); //角色类型
        if(BusinessConstants.ROLE_TYPE_PRIVATE.equals(roleType)) {
            creator = user.getId().toString();
        } else if(BusinessConstants.ROLE_TYPE_THIS_ORG.equals(roleType)) {
            creator = orgaUserRelService.getUserIdListByUserId(user.getId());
        }
        return creator;
    }

    public Map<String, BigDecimal> getFinishDepositMapByNumberList(List<String> numberList) {
        Map<String,BigDecimal> finishDepositMap = new HashMap<>();
        if(numberList.size()>0) {
            List<FinishDepositVo> list = depotHeadMapperEx.getFinishDepositByNumberList(numberList);
            if(list!=null && list.size()>0) {
                for (FinishDepositVo finishDepositVo : list) {
                    if(finishDepositVo!=null) {
                        finishDepositMap.put(finishDepositVo.getNumber(), finishDepositVo.getFinishDeposit());
                    }
                }
            }
        }
        return finishDepositMap;
    }

    public Map<String, Integer> getBillSizeMapByLinkNumberList(List<String> numberList) throws Exception {
        Map<String, Integer> billListMap = new HashMap<>();
        if(numberList.size()>0) {
            List<DepotHead> list = getBillListByLinkNumberList(numberList);
            if(list!=null && list.size()>0) {
                for (DepotHead depotHead : list) {
                    if(depotHead!=null) {
                        billListMap.put(depotHead.getLinkNumber(), list.size());
                    }
                }
            }
        }
        return billListMap;
    }

    public Map<Long, BigDecimal> getFinancialBillPriceMapByBillIdList(List<Long> idList) {
        Map<Long, BigDecimal> billListMap = new HashMap<>();
        if(!idList.isEmpty()) {
            List<AccountItem> list = accountHeadService.getFinancialBillPriceByBillIdList(idList);
            if(list!=null && !list.isEmpty()) {
                for (AccountItem accountItem : list) {
                    if(accountItem!=null) {
                        billListMap.put(accountItem.getBillId(), accountItem.getEachAmount().abs());
                    }
                }
            }
        }
        return billListMap;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int insertDepotHead(JSONObject obj, HttpServletRequest request)throws Exception {
        DepotHead depotHead = JSONObject.parseObject(obj.toJSONString(), DepotHead.class);
        depotHead.setCreateTime(new Timestamp(System.currentTimeMillis()));
        depotHead.setStatus(BusinessConstants.BILLS_STATUS_UN_AUDIT);
        int result=0;
        try{
            result=depotHeadMapper.insert(depotHead);
            logService.insertLog("单据", BusinessConstants.LOG_OPERATION_TYPE_ADD, request);
        }catch(Exception e){
            JshException.writeFail(logger, e);
        }
        return result;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int updateDepotHead(JSONObject obj, HttpServletRequest request) throws Exception{
        DepotHead depotHead = JSONObject.parseObject(obj.toJSONString(), DepotHead.class);
        DepotHead dh=null;
        try{
            dh = depotHeadMapper.selectByPrimaryKey(depotHead.getId());
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        depotHead.setStatus(dh.getStatus());
        depotHead.setCreateTime(dh.getCreateTime());
        int result=0;
        try{
            result = depotHeadMapper.updateByPrimaryKey(depotHead);
            logService.insertLog("单据",
                    new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_EDIT).append(depotHead.getId()).toString(), request);
        }catch(Exception e){
            JshException.writeFail(logger, e);
        }
        return result;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int deleteDepotHead(Long id, HttpServletRequest request)throws Exception {
        return batchDeleteBillByIds(id.toString());
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchDeleteDepotHead(String ids, HttpServletRequest request)throws Exception {
        return batchDeleteBillByIds(ids);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchDeleteBillByIds(String ids)throws Exception {
        StringBuffer sb = new StringBuffer();
        sb.append(BusinessConstants.LOG_OPERATION_TYPE_DELETE);
        List<DepotHead> dhList = getDepotHeadListByIds(ids);
        for(DepotHead depotHead: dhList){
            //只有未审核的单据才能被删除
            if(!"0".equals(depotHead.getStatus())) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_DELETE_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_DELETE_FAILED_MSG));
            }
            //检查有没有被财务单据关联
            List<AccountHead> ahList = accountHeadService.getFinancialBillNoByBillId(depotHead.getId());
            if (!ahList.isEmpty()) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_FINANCIAL_ASSOCIATED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_FINANCIAL_ASSOCIATED_MSG, depotHead.getNumber(), ahList.get(0).getBillNo()));
            }
        }
        for(DepotHead depotHead: dhList){
            sb.append("[").append(depotHead.getNumber()).append("]");
            User userInfo = userService.getCurrentUser();
            //删除入库单据，先校验序列号是否出库，如果未出库则同时删除序列号，如果已出库则不能删除单据
            if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())) {
                List<DepotItem> depotItemList = depotItemMapperEx.findDepotItemListBydepotheadId(depotHead.getId(), BusinessConstants.ENABLE_SERIAL_NUMBER_ENABLED);
                if (depotItemList != null && depotItemList.size() > 0) {
                    //单据明细里面存在序列号商品
                    int serialNumberSellCount = depotHeadMapperEx.getSerialNumberBySell(depotHead.getNumber());
                    if (serialNumberSellCount > 0) {
                        //已出库则不能删除单据
                        throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_SERIAL_IS_SELL_CODE,
                                String.format(ExceptionConstants.DEPOT_HEAD_SERIAL_IS_SELL_MSG, depotHead.getNumber()));
                    } else {
                        //删除序列号
                        SerialNumberExample example = new SerialNumberExample();
                        example.createCriteria().andInBillNoEqualTo(depotHead.getNumber());
                        serialNumberService.deleteByExample(example);
                    }
                }
            }
            //删除出库数据回收序列号
            if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType())
                    && !BusinessConstants.SUB_TYPE_TRANSFER.equals(depotHead.getSubType())) {
                //查询单据子表列表
                List<DepotItem> depotItemList = depotItemMapperEx.findDepotItemListBydepotheadId(depotHead.getId(), BusinessConstants.ENABLE_SERIAL_NUMBER_ENABLED);
                /**回收序列号*/
                if (depotItemList != null && depotItemList.size() > 0) {
                    for (DepotItem depotItem : depotItemList) {
                        //BasicNumber=OperNumber*ratio
                        serialNumberService.cancelSerialNumber(depotItem.getMaterialId(), depotHead.getNumber(), (depotItem.getBasicNumber() == null ? 0 : depotItem.getBasicNumber()).intValue(), userInfo);
                    }
                }
            }
            List<DepotItem> list = depotItemService.getListByHeaderId(depotHead.getId());
            //删除单据子表数据
            depotItemMapperEx.batchDeleteDepotItemByDepotHeadIds(new Long[]{depotHead.getId()});
            //删除单据主表信息
            batchDeleteDepotHeadByIds(depotHead.getId().toString());
            //将关联的单据置为审核状态-针对采购入库、销售出库、盘点复盘、其它入库、其它出库
            if(StringUtil.isNotEmpty(depotHead.getLinkNumber())){
                if((BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_PURCHASE.equals(depotHead.getSubType()))
                        || (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_SALES.equals(depotHead.getSubType()))
                        || (BusinessConstants.DEPOTHEAD_TYPE_OTHER.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_REPLAY.equals(depotHead.getSubType()))
                        || (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_OTHER.equals(depotHead.getSubType()))
                        || (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_OTHER.equals(depotHead.getSubType()))) {
                    Integer execStatus = BusinessConstants.EXEC_STATUS_NONE;
                    //查询除当前单据之外的关联单据列表
                    List<DepotHead> exceptCurrentList = getListByLinkNumberExceptCurrent(depotHead.getLinkNumber(), depotHead.getNumber(), depotHead.getType());
                    if(exceptCurrentList!=null && exceptCurrentList.size()>0) {
                        execStatus = BusinessConstants.EXEC_STATUS_PARTIAL;
                    }
                    DepotHead dh = new DepotHead();
                    dh.setExecStatus(execStatus);
                    DepotHeadExample example = new DepotHeadExample();
                    example.createCriteria().andNumberEqualTo(depotHead.getLinkNumber());
                    depotHeadMapper.updateByExampleSelective(dh, example);
                }
            }
            //将关联的单据更新下游执行状态-针对请购单转采购订单的情况
            if(StringUtil.isNotEmpty(depotHead.getLinkApply())){
                if(BusinessConstants.DEPOTHEAD_TYPE_OTHER.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(depotHead.getSubType())) {
                    Integer execStatus = BusinessConstants.EXEC_STATUS_NONE;
                    //查询除当前单据之外的关联单据列表
                    List<DepotHead> exceptCurrentList = getListByLinkApplyExceptCurrent(depotHead.getLinkApply(), depotHead.getNumber(), depotHead.getType());
                    if(exceptCurrentList!=null && exceptCurrentList.size()>0) {
                        execStatus = BusinessConstants.EXEC_STATUS_PARTIAL;
                    }
                    DepotHead dh = new DepotHead();
                    dh.setExecStatus(execStatus);
                    DepotHeadExample example = new DepotHeadExample();
                    example.createCriteria().andNumberEqualTo(depotHead.getLinkApply());
                    depotHeadMapper.updateByExampleSelective(dh, example);
                }
            }
            //将关联的销售订单单据置为未采购状态-针对销售订单转采购订单的情况
            if(StringUtil.isNotEmpty(depotHead.getLinkNumber())){
                if(BusinessConstants.DEPOTHEAD_TYPE_OTHER.equals(depotHead.getType()) &&
                        BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(depotHead.getSubType())) {
                    DepotHead dh = new DepotHead();
                    //获取分批操作后单据的商品和商品数量（汇总）
                    List<DepotItemVo4MaterialAndSum> batchList = depotItemMapperEx.getBatchBillDetailMaterialSum(depotHead.getLinkNumber(), "normal", depotHead.getType());
                    if(batchList.size()>0) {
                        dh.setPurchaseStatus(BusinessConstants.PURCHASE_STATUS_SKIPING);
                    } else {
                        dh.setPurchaseStatus(BusinessConstants.PURCHASE_STATUS_UN_AUDIT);
                    }
                    DepotHeadExample example = new DepotHeadExample();
                    example.createCriteria().andNumberEqualTo(depotHead.getLinkNumber());
                    depotHeadMapper.updateByExampleSelective(dh, example);
                }
            }
            //对于零售出库单据，更新会员的预收款信息
            if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType())
                    && BusinessConstants.SUB_TYPE_RETAIL.equals(depotHead.getSubType())){
                if(BusinessConstants.PAY_TYPE_PREPAID.equals(depotHead.getPayType())) {
                    if (depotHead.getOrganId() != null) {
                        //更新会员预付款
                        supplierService.updateAdvanceIn(depotHead.getOrganId());
                    }
                }
            }
            for (DepotItem depotItem : list) {
                //更新当前库存
                depotItemService.updateCurrentStock(depotItem);
                //更新当前成本价
                depotItemService.updateCurrentUnitPrice(depotItem);
            }
        }
        //路径列表
        List<String> pathList = new ArrayList<>();
        for(DepotHead depotHead: dhList){
            if(StringUtil.isNotEmpty(depotHead.getFileName())) {
                pathList.add(depotHead.getFileName());
            }
        }
        //逻辑删除文件
        systemConfigService.deleteFileByPathList(pathList);
        logService.insertLog("单据", sb.toString(),
                ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
        return 1;
    }

    /**
     * 删除单据主表信息
     * @param ids
     * @return
     * @throws Exception
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchDeleteDepotHeadByIds(String ids)throws Exception {
        User userInfo=userService.getCurrentUser();
        String [] idArray=ids.split(",");
        int result=0;
        try{
            result = depotHeadMapperEx.batchDeleteDepotHeadByIds(new Date(),userInfo==null?null:userInfo.getId(),idArray);
        }catch(Exception e){
            JshException.writeFail(logger, e);
        }
        return result;
    }

    public List<DepotHead> getDepotHeadListByIds(String ids)throws Exception {
        List<Long> idList = StringUtil.strToLongList(ids);
        List<DepotHead> list = new ArrayList<>();
        try{
            DepotHeadExample example = new DepotHeadExample();
            example.createCriteria().andIdIn(idList);
            list = depotHeadMapper.selectByExample(example);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    /**
     * 校验单据编号是否存在
     * @param id
     * @param number
     * @return
     * @throws Exception
     */
    public int checkIsBillNumberExist(Long id, String number)throws Exception {
        DepotHeadExample example = new DepotHeadExample();
        example.createCriteria().andIdNotEqualTo(id).andNumberEqualTo(number).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> list = null;
        try{
            list = depotHeadMapper.selectByExample(example);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list==null?0:list.size();
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchForceClose(String ids, HttpServletRequest request) throws Exception {
        int result = 0;
        StringBuilder billNoStr = new StringBuilder();
        List<Long> idList = StringUtil.strToLongList(ids);
        for(Long id: idList) {
            DepotHead depotHead = getDepotHead(id);
            //下游执行状态不是“部分执行(1)”不能强制结单
            if(!BusinessConstants.EXEC_STATUS_PARTIAL.equals(depotHead.getExecStatus())) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_FORCE_CLOSE_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_FORCE_CLOSE_FAILED_MSG, depotHead.getNumber()));
            } else {
                billNoStr.append(depotHead.getNumber()).append(" ");
            }
        }
        if(idList.size()>0) {
            DepotHead depotHead = new DepotHead();
            //下游执行状态置为已完成(2)，审核状态 status 保持不变
            depotHead.setExecStatus(BusinessConstants.EXEC_STATUS_DONE);
            //给备注后面追加：强制结单
            String remark = StringUtil.isNotEmpty(depotHead.getRemark())? depotHead.getRemark() + "[强制结单]": "[强制结单]";
            depotHead.setRemark(remark);
            DepotHeadExample example = new DepotHeadExample();
            example.createCriteria().andIdIn(idList);
            result = depotHeadMapper.updateByExampleSelective(depotHead, example);
            //记录日志
            String billNos = billNoStr.toString();
            if(StringUtil.isNotEmpty(billNos)) {
                logService.insertLog("单据", "强制结单：" + billNos,
                        ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
            }
        }
        return result;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchForceClosePurchase(String ids, HttpServletRequest request) throws Exception {
        int result = 0;
        StringBuilder billNoStr = new StringBuilder();
        List<Long> idList = StringUtil.strToLongList(ids);
        for(Long id: idList) {
            DepotHead depotHead = getDepotHead(id);
            //状态里面不包含部分不能强制结单
            if(!"3".equals(depotHead.getPurchaseStatus())) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_FORCE_CLOSE_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_FORCE_CLOSE_FAILED_MSG, depotHead.getNumber()));
            } else {
                billNoStr.append(depotHead.getNumber()).append(" ");
            }
        }
        if(idList.size()>0) {
            DepotHead depotHead = new DepotHead();
            //完成状态
            depotHead.setPurchaseStatus("2");
            //给备注后面追加：强制结单-以销定购
            String remark = StringUtil.isNotEmpty(depotHead.getRemark())? depotHead.getRemark() + "[强制结单-以销定购]": "[强制结单-以销定购]";
            depotHead.setRemark(remark);
            DepotHeadExample example = new DepotHeadExample();
            example.createCriteria().andIdIn(idList);
            result = depotHeadMapper.updateByExampleSelective(depotHead, example);
            //记录日志
            String billNos = billNoStr.toString();
            if(StringUtil.isNotEmpty(billNos)) {
                logService.insertLog("单据", "强制结单-以销定购：" + billNos,
                        ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
            }
        }
        return result;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetLastDebt(String ids, HttpServletRequest request) throws Exception {
        int result = 0;
        StringBuilder billNoStr = new StringBuilder();
        List<Long> idList = StringUtil.strToLongList(ids);
        for(Long id: idList) {
            DepotHead dh = getDepotHead(id);
            BigDecimal debt = getDebtByBill(dh);
            if(debt.compareTo(BigDecimal.ZERO)!=0) {
                //更新最终欠款
                updateLastDebtByBillId(debt, id);
                billNoStr.append(dh.getNumber()).append(" ");
            }
            result = 1;
        }
        //记录日志
        String billNos = billNoStr.toString();
        if(StringUtil.isNotEmpty(billNos)) {
            logService.insertLog("单据", "修正最终欠款：" + billNos,
                    ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
        }
        return result;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetLastDeposit(String ids, HttpServletRequest request) throws Exception {
        int result = 0;
        StringBuilder billNoStr = new StringBuilder();
        List<Long> idList = StringUtil.strToLongList(ids);
        for(Long id: idList) {
            DepotHead dh = getDepotHead(id);
            //订单中的原订金
            BigDecimal originalDeposit = dh.getChangeAmount()!=null?dh.getChangeAmount().abs():BigDecimal.ZERO;
            if(originalDeposit.compareTo(BigDecimal.ZERO)!=0) {
                //更新剩余订金
                updateLastDepositByNumber(dh.getNumber());
                billNoStr.append(dh.getNumber()).append(" ");
            }
            result = 1;
        }
        //记录日志
        String billNos = billNoStr.toString();
        if(StringUtil.isNotEmpty(billNos)) {
            logService.insertLog("单据", "修正剩余订金：" + billNos,
                    ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
        }
        return result;
    }

    /**
     * 获取单据的本次欠款
     * @param dh
     * @return
     */
    public BigDecimal getDebtByBill(DepotHead dh) {
        BigDecimal discountLastMoney = dh.getDiscountLastMoney()!=null? dh.getDiscountLastMoney():BigDecimal.ZERO;
        BigDecimal otherMoney = dh.getOtherMoney()!=null? dh.getOtherMoney():BigDecimal.ZERO;
        BigDecimal deposit = dh.getDeposit()!=null? dh.getDeposit():BigDecimal.ZERO;
        BigDecimal changeAmount = dh.getChangeAmount()!=null? dh.getChangeAmount().abs():BigDecimal.ZERO;
        //本次欠款
        return discountLastMoney.add(otherMoney).subtract((deposit.add(changeAmount)));
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetStatus(String status, String depotHeadIDs)throws Exception {
        return batchSetStatus(status, depotHeadIDs, null, null, null);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetStatus(String status, String depotHeadIDs, Long targetDepotId)throws Exception {
        return batchSetStatus(status, depotHeadIDs, targetDepotId, null, null);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetStatus(String status, String depotHeadIDs, Long targetDepotId, String actualTrackingNo, String trackingDiffRemark)throws Exception {
        return batchSetStatus(status, depotHeadIDs, targetDepotId, actualTrackingNo, trackingDiffRemark, null);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetStatus(String status, String depotHeadIDs, Long targetDepotId, String actualTrackingNo, String trackingDiffRemark, String auditRemark)throws Exception {
        return batchSetStatus(status, depotHeadIDs, targetDepotId, actualTrackingNo, trackingDiffRemark, auditRemark, null);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetStatus(String status, String depotHeadIDs, Long targetDepotId, String actualTrackingNo, String trackingDiffRemark, String auditRemark, String deliveryMethod)throws Exception {
        return batchSetStatus(status, depotHeadIDs, targetDepotId, actualTrackingNo, trackingDiffRemark, auditRemark, deliveryMethod, null);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchSetStatus(String status, String depotHeadIDs, Long targetDepotId, String actualTrackingNo, String trackingDiffRemark, String auditRemark, String deliveryMethod, JSONArray itemQuantities)throws Exception {
        int result = 0;
        boolean forceApprovalFlag = systemConfigService.getForceApprovalFlag();
        boolean minusStockFlag = systemConfigService.getMinusStockFlag();
        boolean inOutManageFlag = systemConfigService.getInOutManageFlag();
        List<Long> dhIds = new ArrayList<>();
        List<String> noList = new ArrayList<>();
        List<Long> ids = StringUtil.strToLongList(depotHeadIDs);
        String trimmedAuditRemark = auditRemark == null ? "" : auditRemark.trim();
        if ("4".equals(status) && trimmedAuditRemark.isEmpty()) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_CODE,
                    "审核不通过时必须填写不通过原因！");
        }
        for(Long id: ids) {
            DepotHead depotHead = getDepotHead(id);
            if("0".equals(status)){
                // 系统已全局移除反审核功能
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_AUDIT_TO_UN_AUDIT_FAILED_CODE,
                        "系统已移除反审核功能！");
            } else if("1".equals(status) || "4".equals(status)){
                //进行审核通过(1)或审核不通过(4)操作，均允许从未审核(0)或审核不通过(4)发起
                if("0".equals(depotHead.getStatus()) || "4".equals(depotHead.getStatus())) {
                    dhIds.add(id);
                    noList.add(depotHead.getNumber());
                } else {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_CODE,
                            String.format(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_MSG));
                }
            }
        }
        if(!dhIds.isEmpty()) {
            // 若审核时指定了目标仓库（例如采购入库确认入库仓库、销售出库确认出库仓库），先更新单据明细的仓库与数量，再做悲观锁库存校验与库存重算
            if ("1".equals(status)) {
                for (Long dhId : dhIds) {
                    DepotHead targetHead = getDepotHead(dhId);
                    if (targetHead == null) {
                        continue;
                    }
                    boolean isInOrOut = BusinessConstants.DEPOTHEAD_TYPE_IN.equals(targetHead.getType())
                            || BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(targetHead.getType());
                    if (isInOrOut) {
                        Map<Long, BigDecimal> qtyOverrideMap = new HashMap<>();
                        Map<Long, Long> depotOverrideMap = new HashMap<>();
                        if (itemQuantities != null && !itemQuantities.isEmpty()) {
                            for (int qi = 0; qi < itemQuantities.size(); qi++) {
                                JSONObject qObj = itemQuantities.getJSONObject(qi);
                                if (qObj != null && qObj.getLong("id") != null) {
                                    Long itemId = qObj.getLong("id");
                                    if (qObj.getBigDecimal("operNumber") != null) {
                                        BigDecimal qVal = qObj.getBigDecimal("operNumber");
                                        if (qVal.compareTo(BigDecimal.ZERO) > 0) {
                                            qtyOverrideMap.put(itemId, qVal);
                                        }
                                    }
                                    if (qObj.getLong("depotId") != null) {
                                        depotOverrideMap.put(itemId, qObj.getLong("depotId"));
                                    }
                                }
                            }
                        }
                        List<DepotItem> itemList = depotItemService.getListByHeaderId(dhId);
                        if (itemList != null) {
                            boolean qtyChanged = false;
                            BigDecimal newTotalAbs = BigDecimal.ZERO;
                            for (DepotItem item : itemList) {
                                DepotItem updItem = new DepotItem();
                                updItem.setId(item.getId());
                                boolean needItemUpd = false;
                                Long effectiveDepotId = depotOverrideMap.containsKey(item.getId())
                                        ? depotOverrideMap.get(item.getId())
                                        : (targetDepotId != null ? targetDepotId : item.getDepotId());
                                if (effectiveDepotId != null && !effectiveDepotId.equals(item.getDepotId())) {
                                    updItem.setDepotId(effectiveDepotId);
                                    needItemUpd = true;
                                } else if (effectiveDepotId == null) {
                                    if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(targetHead.getType())
                                            && BusinessConstants.SUB_TYPE_PURCHASE.equals(targetHead.getSubType())) {
                                        throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_CODE,
                                                "请先选择入库仓库后再审核入库！");
                                    }
                                    if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(targetHead.getType())
                                            && BusinessConstants.SUB_TYPE_SALES.equals(targetHead.getSubType())) {
                                        throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_CODE,
                                                "请先选择出库仓库后再审核出库！");
                                    }
                                }
                                BigDecimal curAllPrice = item.getAllPrice() != null ? item.getAllPrice() : BigDecimal.ZERO;
                                if (qtyOverrideMap.containsKey(item.getId())) {
                                    BigDecimal newQty = qtyOverrideMap.get(item.getId());
                                    BigDecimal oldQty = item.getOperNumber();
                                    if (oldQty == null || newQty.compareTo(oldQty) != 0) {
                                        BigDecimal ratio = BigDecimal.ONE;
                                        if (oldQty != null && oldQty.compareTo(BigDecimal.ZERO) > 0 && item.getBasicNumber() != null) {
                                            ratio = item.getBasicNumber().divide(oldQty, 6, BigDecimal.ROUND_HALF_UP);
                                        }
                                        BigDecimal unitPrice = item.getUnitPrice() != null ? item.getUnitPrice() : BigDecimal.ZERO;
                                        BigDecimal newAllPrice = unitPrice.multiply(newQty).setScale(6, BigDecimal.ROUND_HALF_UP);
                                        updItem.setOperNumber(newQty);
                                        updItem.setBasicNumber(newQty.multiply(ratio));
                                        updItem.setAllPrice(newAllPrice);
                                        if (item.getTaxRate() != null && item.getTaxRate().compareTo(BigDecimal.ZERO) > 0) {
                                            BigDecimal taxMoney = newAllPrice.multiply(item.getTaxRate()).divide(new BigDecimal("100"), 2, BigDecimal.ROUND_HALF_UP);
                                            updItem.setTaxMoney(taxMoney);
                                            updItem.setTaxLastMoney(newAllPrice.add(taxMoney));
                                        } else {
                                            updItem.setTaxLastMoney(newAllPrice);
                                        }
                                        curAllPrice = newAllPrice;
                                        needItemUpd = true;
                                        qtyChanged = true;
                                    }
                                }
                                newTotalAbs = newTotalAbs.add(curAllPrice.abs());
                                if (needItemUpd) {
                                    depotItemService.updateDepotItemWithObj(updItem);
                                }
                            }
                            if (qtyChanged) {
                                DepotHead priceUpd = new DepotHead();
                                priceUpd.setId(dhId);
                                BigDecimal signedTotal = BusinessConstants.DEPOTHEAD_TYPE_IN.equals(targetHead.getType())
                                        ? newTotalAbs.negate() : newTotalAbs;
                                priceUpd.setTotalPrice(signedTotal);
                                priceUpd.setDiscountLastMoney(newTotalAbs);
                                depotHeadMapper.updateByPrimaryKeySelective(priceUpd);
                            }
                        }
                    }
                    // 审核前校验关联采购订单/销售出库单边界（防止绕过通用接口超收、未审收货、超退）
                    if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(targetHead.getType())
                            && BusinessConstants.SUB_TYPE_PURCHASE.equals(targetHead.getSubType())
                            && StringUtil.isNotEmpty(targetHead.getLinkNumber())) {
                        validatePurchaseInAgainstOrder(targetHead, null, dhId);
                    }
                    if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(targetHead.getType())
                            && BusinessConstants.SUB_TYPE_SALES_RETURN.equals(targetHead.getSubType())
                            && StringUtil.isNotEmpty(targetHead.getLinkNumber())) {
                        validateSalesReturnAgainstOut(targetHead, null, dhId);
                    }
                    if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(targetHead.getType())
                            && BusinessConstants.SUB_TYPE_SALES.equals(targetHead.getSubType())
                            && StringUtil.isNotEmpty(targetHead.getLinkNumber())) {
                        validateSalesOutAgainstOrder(targetHead, null, dhId);
                    }
                    // 更新完仓库与数量后，再执行悲观锁（FOR UPDATE）库存校验，确保审核选仓、调拨、组装场景下严格防超卖/防负库存
                    if (forceApprovalFlag && !minusStockFlag) {
                        if (inOutManageFlag) {
                            if (("出库".equals(targetHead.getType()) && "其它".equals(targetHead.getSubType()))
                                || ("其它".equals(targetHead.getType()) && "调拨".equals(targetHead.getSubType()))
                                || ("其它".equals(targetHead.getType()) && "组装单".equals(targetHead.getSubType()))
                                || ("其它".equals(targetHead.getType()) && "拆卸单".equals(targetHead.getSubType()))) {
                                depotItemService.checkMaterialStock(targetHead.getNumber(), targetHead.getId());
                            }
                        } else {
                            if (("出库".equals(targetHead.getType()) && "销售".equals(targetHead.getSubType()))
                                || ("出库".equals(targetHead.getType()) && "采购退货".equals(targetHead.getSubType()))
                                || ("出库".equals(targetHead.getType()) && "其它".equals(targetHead.getSubType()))
                                || ("其它".equals(targetHead.getType()) && "调拨".equals(targetHead.getSubType()))
                                || ("其它".equals(targetHead.getType()) && "组装单".equals(targetHead.getSubType()))
                                || ("其它".equals(targetHead.getType()) && "拆卸单".equals(targetHead.getSubType()))) {
                                depotItemService.checkMaterialStock(targetHead.getNumber(), targetHead.getId());
                            }
                        }
                    }
                    // 采购入库审核时，记录实收快递单号与可选差异说明（不覆盖上游采购订单原登记单号）
                    if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(targetHead.getType())
                            && BusinessConstants.SUB_TYPE_PURCHASE.equals(targetHead.getSubType())) {
                        String trimmedTrack = actualTrackingNo == null ? null : actualTrackingNo.trim();
                        String trimmedDiff = trackingDiffRemark == null ? null : trackingDiffRemark.trim();
                        boolean needUpdateHead = false;
                        DepotHead trackUpd = new DepotHead();
                        trackUpd.setId(dhId);
                        if (StringUtil.isNotEmpty(deliveryMethod)) {
                            trackUpd.setDeliveryMethod(deliveryMethod.trim());
                            if ("SELF_DELIVERY".equals(deliveryMethod.trim())) {
                                trackUpd.setTrackingNo("");
                            }
                            needUpdateHead = true;
                        }
                        if (trimmedTrack != null && !trimmedTrack.isEmpty() && !"SELF_DELIVERY".equals(deliveryMethod)) {
                            trackUpd.setTrackingNo(trimmedTrack);
                            needUpdateHead = true;
                        }
                        if (trimmedDiff != null && !trimmedDiff.isEmpty()) {
                            String curRemark = targetHead.getRemark() == null ? "" : targetHead.getRemark().trim();
                            String diffNote = "[快递单号差异: " + trimmedDiff + "]";
                            String nextRemark = curRemark.isEmpty() ? diffNote : (curRemark + " | " + diffNote);
                            if (nextRemark.length() > 1000) {
                                nextRemark = nextRemark.substring(0, 1000);
                            }
                            trackUpd.setRemark(nextRemark);
                            needUpdateHead = true;
                        }
                        if (needUpdateHead) {
                            depotHeadMapper.updateByPrimaryKeySelective(trackUpd);
                        }
                    }
                }
            }
            DepotHead depotHead = new DepotHead();
            depotHead.setStatus(status);
            if ("4".equals(status)) {
                depotHead.setAuditRemark(trimmedAuditRemark.length() > 500 ? trimmedAuditRemark.substring(0, 500) : trimmedAuditRemark);
            } else if ("1".equals(status)) {
                depotHead.setAuditRemark("");
            }
            DepotHeadExample example = new DepotHeadExample();
            example.createCriteria().andIdIn(dhIds).andStatusIn(Arrays.asList("0", "4"));
            result = depotHeadMapper.updateByExampleSelective(depotHead, example);
            if (result != dhIds.size()) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_UN_AUDIT_TO_AUDIT_FAILED_MSG));
            }
            //更新当前库存（审核通过时无条件重算受影响仓库的实时库存，修复未开启强制审核时自动生成的待审入库单审后未入账缺陷）
            if("1".equals(status)) {
                for(Long dhId: dhIds) {
                    List<DepotItem> list = depotItemService.getListByHeaderId(dhId);
                    for (DepotItem depotItem : list) {
                        depotItemService.updateCurrentStock(depotItem);
                    }
                }
            }
            // 请购单审核通过后自动生成采购订单；采购订单审核仅做审批（不自动生成入库单，由采购入库/分批收货驱动）；采购入库审核通过后推进上游采购订单为已入库/部分入库
            if ("1".equals(status)) {
                for (Long dhId : dhIds) {
                    DepotHead approvedHead = getDepotHead(dhId);
                    if (approvedHead == null) {
                        continue;
                    }
                    if (BusinessConstants.DEPOTHEAD_TYPE_OTHER.equals(approvedHead.getType())) {
                        if (BusinessConstants.SUB_TYPE_PURCHASE_APPLY.equals(approvedHead.getSubType())) {
                            autoCreatePurchaseOrderFromApply(approvedHead);
                        }
                    } else if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(approvedHead.getType())
                            && BusinessConstants.SUB_TYPE_PURCHASE.equals(approvedHead.getSubType())) {
                        syncPurchaseOrderExecStatusOnStockIn(approvedHead);
                    } else if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(approvedHead.getType())
                            && BusinessConstants.SUB_TYPE_SALES.equals(approvedHead.getSubType())) {
                        syncSaleOrderExecStatusOnStockOut(approvedHead);
                    }
                }
            }
            //记录日志
            if(!noList.isEmpty() && "1".equals(status)) {
                logService.insertLog("单据",
                        new StringBuffer("[审核]").append(String.join(", ", noList)).toString(),
                        ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
            }
        }
        return result;
    }

    /**
     * 请购单审核通过后，按每条物料明细各自生成一张独立采购订单（CGDD，不合并，默认未审核状态），
     * 每条物料独立维护审核状态与供应商，并将原请购单标记为完成采购（status=2）。
     */
    private void autoCreatePurchaseOrderFromApply(DepotHead applyHead) throws Exception {
        if (applyHead == null || StringUtil.isEmpty(applyHead.getNumber())) {
            return;
        }
        // 幂等检查：若已存在关联该请购单的未删除采购订单则不重复生成
        DepotHeadExample existEx = new DepotHeadExample();
        existEx.createCriteria()
                .andLinkApplyEqualTo(applyHead.getNumber())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_OTHER)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_PURCHASE_ORDER)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> existingOrders = depotHeadMapper.selectByExample(existEx);
        if (existingOrders != null && !existingOrders.isEmpty()) {
            return;
        }

        List<DepotItem> applyItems = depotItemService.getListByHeaderId(applyHead.getId());
        if (applyItems == null || applyItems.isEmpty()) {
            return;
        }

        Date now = new Date();
        for (DepotItem src : applyItems) {
            if (src == null || src.getMaterialId() == null) {
                continue;
            }
            String poNumber = "CGDD" + sequenceService.buildOnlyNumber();
            BigDecimal uPrice = src.getUnitPrice();
            if ((uPrice == null || uPrice.compareTo(BigDecimal.ZERO) <= 0) && src.getMaterialExtendId() != null) {
                MaterialExtend me = materialExtendMapper.selectByPrimaryKey(src.getMaterialExtendId());
                if (me != null && me.getPurchaseDecimal() != null) {
                    uPrice = me.getPurchaseDecimal();
                }
            }
            if (uPrice == null) {
                uPrice = BigDecimal.ZERO;
            }
            BigDecimal aPrice = (src.getAllPrice() != null && src.getAllPrice().compareTo(BigDecimal.ZERO) > 0)
                    ? src.getAllPrice()
                    : (src.getOperNumber() != null ? uPrice.multiply(src.getOperNumber()).setScale(6, BigDecimal.ROUND_HALF_UP) : BigDecimal.ZERO);

            Long snapshotOrganId = applyHead.getOrganId();
            if (src.getMaterialId() != null) {
                Material mat = materialMapper.selectByPrimaryKey(src.getMaterialId());
                if (mat != null && mat.getDefaultSupplierId() != null) {
                    snapshotOrganId = mat.getDefaultSupplierId();
                }
            }

            DepotHead poHead = new DepotHead();
            poHead.setType(BusinessConstants.DEPOTHEAD_TYPE_OTHER);
            poHead.setSubType(BusinessConstants.SUB_TYPE_PURCHASE_ORDER);
            poHead.setDefaultNumber(poNumber);
            poHead.setNumber(poNumber);
            poHead.setCreateTime(now);
            poHead.setOperTime(now);
            poHead.setCreator(applyHead.getCreator());
            poHead.setOrganId(snapshotOrganId);
            poHead.setTotalPrice(BigDecimal.ZERO.subtract(aPrice));
            poHead.setDiscount(BigDecimal.ZERO);
            poHead.setDiscountMoney(BigDecimal.ZERO);
            poHead.setDiscountLastMoney(aPrice);
            poHead.setChangeAmount(BigDecimal.ZERO);
            poHead.setLinkApply(applyHead.getNumber());
            poHead.setStatus(BusinessConstants.BILLS_STATUS_UN_AUDIT);
            poHead.setExecStatus(BusinessConstants.EXEC_STATUS_NONE);
            poHead.setSource("0");
            poHead.setDeleteFlag(BusinessConstants.DELETE_FLAG_EXISTS);
            String baseRemark = "由请购单 " + applyHead.getNumber() + " 审核自动生成";
            if (StringUtil.isNotEmpty(src.getRemark())) {
                baseRemark = baseRemark + " | " + src.getRemark();
            } else if (StringUtil.isNotEmpty(applyHead.getRemark())) {
                baseRemark = baseRemark + " | " + applyHead.getRemark();
            }
            poHead.setRemark(baseRemark.length() > 200 ? baseRemark.substring(0, 200) : baseRemark);
            depotHeadMapper.insertSelective(poHead);

            Long poHeaderId = poHead.getId();
            if (poHeaderId == null) {
                DepotHeadExample qEx = new DepotHeadExample();
                qEx.createCriteria().andNumberEqualTo(poNumber).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
                List<DepotHead> inserted = depotHeadMapper.selectByExample(qEx);
                if (inserted != null && !inserted.isEmpty()) {
                    poHeaderId = inserted.get(0).getId();
                }
            }
            if (poHeaderId == null) {
                continue;
            }

            DepotItem poItem = new DepotItem();
            poItem.setHeaderId(poHeaderId);
            poItem.setMaterialId(src.getMaterialId());
            poItem.setMaterialExtendId(src.getMaterialExtendId());
            poItem.setMaterialUnit(src.getMaterialUnit());
            poItem.setSku(src.getSku());
            poItem.setOperNumber(src.getOperNumber());
            poItem.setBasicNumber(src.getBasicNumber());
            poItem.setUnitPrice(uPrice);
            poItem.setTaxUnitPrice(uPrice);
            poItem.setAllPrice(aPrice);
            poItem.setTaxRate(BigDecimal.ZERO);
            poItem.setTaxMoney(BigDecimal.ZERO);
            poItem.setTaxLastMoney(aPrice);
            poItem.setRemark(src.getRemark());
            poItem.setDepotId(src.getDepotId());
            poItem.setLinkId(src.getId());
            poItem.setDeleteFlag(BusinessConstants.DELETE_FLAG_EXISTS);
            depotItemService.insertDepotItemWithObj(poItem);
        }

        // 将请购单下游执行状态更新为「已完成 (2)」，审核状态 status 保持「已审核 (1)」
        DepotHead updApply = new DepotHead();
        updApply.setId(applyHead.getId());
        updApply.setExecStatus(BusinessConstants.EXEC_STATUS_DONE);
        depotHeadMapper.updateByPrimaryKeySelective(updApply);
    }

    /**
     * 采购订单审核通过后，自动生成对应的采购入库单（CGRK，默认未审核状态，供仓库核验入库），
     * 采购订单发货（填写快递单号或选择供应商送货上门）后，按当前剩余待收数量自动生成一张待收货采购入库单（CGRK，默认未审核状态）。
     * 幂等保障：若该采购订单下已存在未审核的采购入库单，则不重复生成；若已全部入库（剩余待收<=0），则不生成。
     */
    private void autoCreatePurchaseInFromOrder(DepotHead poHead) throws Exception {
        if (poHead == null || StringUtil.isEmpty(poHead.getNumber())) {
            return;
        }
        // 幂等检查：若已存在关联该采购订单的「未审核」采购入库单则不重复生成（允许在上一批已审核入库后为剩余数量生成新批次）
        DepotHeadExample existEx = new DepotHeadExample();
        existEx.createCriteria()
                .andLinkNumberEqualTo(poHead.getNumber())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_IN)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_PURCHASE)
                .andStatusEqualTo(BusinessConstants.BILLS_STATUS_UN_AUDIT)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> existingPendingIns = depotHeadMapper.selectByExample(existEx);
        if (existingPendingIns != null && !existingPendingIns.isEmpty()) {
            return;
        }

        List<DepotItem> poItems = depotItemService.getListByHeaderId(poHead.getId());
        if (poItems == null || poItems.isEmpty()) {
            return;
        }

        // 统计该采购订单下各物料累计「已审核入库」数量，仅针对剩余待收数量 > 0 的明细生成待收货入库单
        Map<Long, BigDecimal> receivedByMat = new HashMap<>();
        DepotHeadExample approvedEx = new DepotHeadExample();
        approvedEx.createCriteria()
                .andLinkNumberEqualTo(poHead.getNumber())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_IN)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_PURCHASE)
                .andStatusEqualTo(BusinessConstants.BILLS_STATUS_AUDIT)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> approvedIns = depotHeadMapper.selectByExample(approvedEx);
        if (approvedIns != null) {
            for (DepotHead ah : approvedIns) {
                List<DepotItem> aItems = depotItemService.getListByHeaderId(ah.getId());
                if (aItems == null) continue;
                for (DepotItem ai : aItems) {
                    if (ai == null || ai.getMaterialId() == null || ai.getOperNumber() == null) continue;
                    receivedByMat.put(ai.getMaterialId(),
                            receivedByMat.getOrDefault(ai.getMaterialId(), BigDecimal.ZERO).add(ai.getOperNumber()));
                }
            }
        }

        List<DepotItem> pendingItems = new ArrayList<>();
        BigDecimal pendingTotalPrice = BigDecimal.ZERO;
        for (DepotItem src : poItems) {
            if (src == null || src.getMaterialId() == null) {
                continue;
            }
            BigDecimal ordered = src.getOperNumber() != null ? src.getOperNumber() : BigDecimal.ZERO;
            BigDecimal already = receivedByMat.getOrDefault(src.getMaterialId(), BigDecimal.ZERO);
            BigDecimal remain = ordered.subtract(already);
            if (remain.compareTo(BigDecimal.ZERO) <= 0) {
                continue;
            }
            // 若同物料跨行，扣减已抵扣量
            receivedByMat.put(src.getMaterialId(), BigDecimal.ZERO);
            DepotItem copy = new DepotItem();
            copy.setId(src.getId());
            copy.setMaterialId(src.getMaterialId());
            copy.setMaterialExtendId(src.getMaterialExtendId());
            copy.setMaterialUnit(src.getMaterialUnit());
            copy.setSku(src.getSku());
            copy.setOperNumber(remain);
            copy.setBasicNumber(remain);
            copy.setUnitPrice(src.getUnitPrice());
            copy.setTaxUnitPrice(src.getTaxUnitPrice());
            BigDecimal up = src.getUnitPrice() != null ? src.getUnitPrice() : BigDecimal.ZERO;
            BigDecimal linePrice = remain.multiply(up).setScale(6, BigDecimal.ROUND_HALF_UP);
            copy.setAllPrice(linePrice);
            copy.setTaxRate(src.getTaxRate() != null ? src.getTaxRate() : BigDecimal.ZERO);
            copy.setTaxMoney(BigDecimal.ZERO);
            copy.setTaxLastMoney(linePrice);
            copy.setRemark(src.getRemark());
            copy.setDepotId(src.getDepotId());
            pendingItems.add(copy);
            pendingTotalPrice = pendingTotalPrice.add(linePrice);
        }
        if (pendingItems.isEmpty()) {
            return;
        }

        // 解析默认原材料仓库（优先取 RAW/GENERAL 中的默认仓，其次取第一个 RAW/GENERAL 仓）
        Long defaultDepotId = null;
        List<Depot> allDepots = depotService.getAllList();
        if (allDepots != null && !allDepots.isEmpty()) {
            for (Depot d : allDepots) {
                String dt = d.getDepotType() == null ? "GENERAL" : d.getDepotType();
                if (("RAW".equals(dt) || "GENERAL".equals(dt)) && Boolean.TRUE.equals(d.getIsDefault())) {
                    defaultDepotId = d.getId();
                    break;
                }
            }
            if (defaultDepotId == null) {
                for (Depot d : allDepots) {
                    String dt = d.getDepotType() == null ? "GENERAL" : d.getDepotType();
                    if ("RAW".equals(dt)) {
                        defaultDepotId = d.getId();
                        break;
                    }
                }
            }
            if (defaultDepotId == null) {
                for (Depot d : allDepots) {
                    String dt = d.getDepotType() == null ? "GENERAL" : d.getDepotType();
                    if (!"PLATFORM".equals(dt)) {
                        defaultDepotId = d.getId();
                        break;
                    }
                }
            }
            if (defaultDepotId == null) {
                defaultDepotId = allDepots.get(0).getId();
            }
        }

        Date now = new Date();
        String inNumber = "CGRK" + sequenceService.buildOnlyNumber();
        DepotHead inHead = new DepotHead();
        inHead.setType(BusinessConstants.DEPOTHEAD_TYPE_IN);
        inHead.setSubType(BusinessConstants.SUB_TYPE_PURCHASE);
        inHead.setDefaultNumber(inNumber);
        inHead.setNumber(inNumber);
        inHead.setCreateTime(now);
        inHead.setOperTime(now);
        inHead.setCreator(poHead.getCreator());
        inHead.setOrganId(poHead.getOrganId());
        inHead.setAccountId(poHead.getAccountId());
        inHead.setTotalPrice(pendingTotalPrice.negate());
        inHead.setDiscount(BigDecimal.ZERO);
        inHead.setDiscountMoney(BigDecimal.ZERO);
        inHead.setDiscountLastMoney(pendingTotalPrice);
        inHead.setChangeAmount(BigDecimal.ZERO);
        inHead.setPayType(StringUtil.isNotEmpty(poHead.getPayType()) ? poHead.getPayType() : "现付");
        inHead.setLinkNumber(poHead.getNumber());
        inHead.setLinkApply(poHead.getLinkApply());
        inHead.setDeliveryMethod(poHead.getDeliveryMethod());
        inHead.setExpressCompany(poHead.getExpressCompany());
        inHead.setTrackingNo(poHead.getTrackingNo());
        inHead.setStatus(BusinessConstants.BILLS_STATUS_UN_AUDIT);
        inHead.setExecStatus(BusinessConstants.EXEC_STATUS_DONE);
        inHead.setSource("0");
        inHead.setDeleteFlag(BusinessConstants.DELETE_FLAG_EXISTS);
        String inRemark = "由采购订单 " + poHead.getNumber() + " 发货自动生成待收货入库单";
        if (StringUtil.isNotEmpty(poHead.getRemark())) {
            inRemark = inRemark + " | " + poHead.getRemark();
        }
        inHead.setRemark(inRemark.length() > 200 ? inRemark.substring(0, 200) : inRemark);
        depotHeadMapper.insertSelective(inHead);

        Long inHeaderId = inHead.getId();
        if (inHeaderId == null) {
            DepotHeadExample qEx = new DepotHeadExample();
            qEx.createCriteria().andNumberEqualTo(inNumber).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
            List<DepotHead> inserted = depotHeadMapper.selectByExample(qEx);
            if (inserted != null && !inserted.isEmpty()) {
                inHeaderId = inserted.get(0).getId();
            }
        }
        if (inHeaderId == null) {
            return;
        }

        for (DepotItem src : pendingItems) {
            DepotItem inItem = new DepotItem();
            inItem.setHeaderId(inHeaderId);
            inItem.setMaterialId(src.getMaterialId());
            inItem.setMaterialExtendId(src.getMaterialExtendId());
            inItem.setMaterialUnit(src.getMaterialUnit());
            inItem.setSku(src.getSku());
            inItem.setOperNumber(src.getOperNumber());
            inItem.setBasicNumber(src.getBasicNumber());
            inItem.setUnitPrice(src.getUnitPrice());
            inItem.setTaxUnitPrice(src.getTaxUnitPrice());
            inItem.setAllPrice(src.getAllPrice());
            inItem.setTaxRate(src.getTaxRate() != null ? src.getTaxRate() : BigDecimal.ZERO);
            inItem.setTaxMoney(BigDecimal.ZERO);
            inItem.setTaxLastMoney(src.getTaxLastMoney());
            inItem.setRemark(src.getRemark());
            // 严守采购与仓库边界：待收货入库单不预设仓库，由仓管员在审核入库时明确指定目标仓库
            inItem.setDepotId(null);
            inItem.setLinkId(src.getId());
            inItem.setDeleteFlag(BusinessConstants.DELETE_FLAG_EXISTS);
            depotItemService.insertDepotItemWithObj(inItem);
        }
    }

    /**
     * 采购入库单（CGRK）真正审核通过入库后，根据累计已审核入库数量对比上游采购订单数量，
     * 将上游采购订单 exec_status 推进为 4（部分入库）或 2（已入库）。
     */
    private void syncPurchaseOrderExecStatusOnStockIn(DepotHead inHead) throws Exception {
        if (inHead == null || StringUtil.isEmpty(inHead.getLinkNumber())) {
            return;
        }
        String poNo = inHead.getLinkNumber().trim();
        // 方案 B：优先同步更新 V2 采购订单表（erp_purchase_order / erp_purchase_order_item）
        depotHeadMapperEx.syncV2PurchaseOrderItemsOnStockIn(poNo);
        depotHeadMapperEx.syncV2PurchaseOrderExecOnStockIn(poNo);

        DepotHead poHead = getDepotHead(poNo);
        if (poHead == null || !BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(poHead.getSubType())) {
            return;
        }
        List<DepotItem> poItems = depotItemService.getListByHeaderId(poHead.getId());
        BigDecimal orderedQty = BigDecimal.ZERO;
        if (poItems != null) {
            for (DepotItem it : poItems) {
                if (it.getOperNumber() != null) {
                    orderedQty = orderedQty.add(it.getOperNumber());
                }
            }
        }
        // 汇总该采购订单下所有已审核（status='1'）的采购入库单实收数量
        DepotHeadExample inEx = new DepotHeadExample();
        inEx.createCriteria()
                .andLinkNumberEqualTo(poHead.getNumber())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_IN)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_PURCHASE)
                .andStatusEqualTo(BusinessConstants.BILLS_STATUS_AUDIT)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> auditedIns = depotHeadMapper.selectByExample(inEx);
        BigDecimal receivedQty = BigDecimal.ZERO;
        if (auditedIns != null) {
            for (DepotHead ah : auditedIns) {
                List<DepotItem> inItems = depotItemService.getListByHeaderId(ah.getId());
                if (inItems != null) {
                    for (DepotItem it : inItems) {
                        if (it.getOperNumber() != null) {
                            receivedQty = receivedQty.add(it.getOperNumber());
                        }
                    }
                }
            }
        }
        Integer nextExec = BusinessConstants.EXEC_STATUS_NONE;
        if (orderedQty.compareTo(BigDecimal.ZERO) > 0 && receivedQty.compareTo(orderedQty) >= 0) {
            nextExec = BusinessConstants.EXEC_STATUS_DONE;
        } else if (receivedQty.compareTo(BigDecimal.ZERO) > 0) {
            nextExec = BusinessConstants.EXEC_STATUS_PARTIAL_IN;
        }
        DepotHead updPo = new DepotHead();
        updPo.setId(poHead.getId());
        updPo.setExecStatus(nextExec);
        depotHeadMapper.updateByPrimaryKeySelective(updPo);
    }

    /**
     * 销售出库单（XSCK）审核通过后，同步推进 V2 销售订单（erp_sale_order / erp_sale_order_item）累计出库数量与执行状态。
     */
    private void syncSaleOrderExecStatusOnStockOut(DepotHead outHead) {
        if (outHead == null || StringUtil.isEmpty(outHead.getLinkNumber())) {
            return;
        }
        String soNo = outHead.getLinkNumber().trim();
        depotHeadMapperEx.syncV2SaleOrderItemsOnStockOut(soNo);
        depotHeadMapperEx.syncV2SaleOrderExecOnStockOut(soNo);
    }

    /**
     * 销售出库前加行锁（FOR UPDATE）校验 V2 销售订单，严格禁止已全量出库的订单重复转出库或累计出库超出下单数量。
     */
    private void validateV2SaleOrderBeforeStockOut(String soNo, String rowsJson, Long excludeHeaderId) throws Exception {
        if (StringUtil.isEmpty(soNo) || StringUtil.isEmpty(rowsJson)) {
            return;
        }
        Map<String, Object> soRow = depotHeadMapperEx.findV2SaleOrderForLock(soNo.trim());
        if (soRow == null || soRow.isEmpty()) {
            return;
        }
        if (soRow.get("auditStatus") != null && Integer.parseInt(soRow.get("auditStatus").toString()) != 1) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "销售订单「" + soNo + "」尚未审核通过，禁止出库！");
        }
        int execStatus = soRow.get("execStatus") == null ? 0 : Integer.parseInt(soRow.get("execStatus").toString());
        if (execStatus == 2) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "销售订单「" + soNo + "」已全部出库，不允许重复转销售出库！");
        }
        List<Map<String, Object>> soItems = depotHeadMapperEx.findV2SaleOrderItemsForCheck(soNo.trim());
        Map<Long, BigDecimal> orderedMap = new HashMap<>();
        Map<Long, String> nameMap = new HashMap<>();
        if (soItems != null) {
            for (Map<String, Object> it : soItems) {
                if (it != null && it.get("materialId") != null) {
                    Long mid = Long.valueOf(it.get("materialId").toString());
                    BigDecimal oq = it.get("orderedQty") == null ? BigDecimal.ZERO : new BigDecimal(it.get("orderedQty").toString());
                    orderedMap.put(mid, oq);
                    nameMap.put(mid, it.get("materialName") == null ? ("商品ID=" + mid) : it.get("materialName").toString());
                }
            }
        }
        JSONArray rowArr = JSONArray.parseArray(rowsJson);
        if (rowArr == null || rowArr.isEmpty()) {
            return;
        }
        Map<Long, BigDecimal> reqMap = new HashMap<>();
        for (int i = 0; i < rowArr.size(); i++) {
            JSONObject obj = JSONObject.parseObject(rowArr.getString(i));
            String barCode = obj.getString("barCode");
            if (StringUtil.isEmpty(barCode)) continue;
            MaterialExtendExample meEx = new MaterialExtendExample();
            meEx.createCriteria().andBarCodeEqualTo(barCode).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
            List<MaterialExtend> meList = materialExtendMapper.selectByExample(meEx);
            if (meList == null || meList.isEmpty() || meList.get(0).getMaterialId() == null) continue;
            MaterialExtend me = meList.get(0);
            BigDecimal q = obj.getBigDecimal("operNumber");
            if (q == null) q = BigDecimal.ZERO;
            reqMap.put(me.getMaterialId(), reqMap.getOrDefault(me.getMaterialId(), BigDecimal.ZERO).add(q));
        }
        for (Map.Entry<Long, BigDecimal> e : reqMap.entrySet()) {
            Long mid = e.getKey();
            BigDecimal reqQty = e.getValue();
            if (!orderedMap.containsKey(mid)) {
                throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                        "商品ID=" + mid + " 不在销售订单「" + soNo + "」明细中，禁止超范围出库！");
            }
            BigDecimal orderedQty = orderedMap.get(mid);
            BigDecimal shippedQty = depotHeadMapperEx.getShippedQtyForV2SaleOrderItem(soNo.trim(), mid, excludeHeaderId);
            if (shippedQty == null) shippedQty = BigDecimal.ZERO;
            BigDecimal nextTotal = shippedQty.add(reqQty);
            if (nextTotal.compareTo(orderedQty) > 0) {
                BigDecimal remain = orderedQty.subtract(shippedQty).max(BigDecimal.ZERO);
                throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                        "商品【" + nameMap.getOrDefault(mid, String.valueOf(mid)) + "】超出销售订单剩余可出库数量：下单 "
                                + orderedQty.stripTrailingZeros().toPlainString()
                                + "，已建出库 " + shippedQty.stripTrailingZeros().toPlainString()
                                + "，剩余可出 " + remain.stripTrailingZeros().toPlainString() + "！");
            }
        }
    }

    /**
     * 登记采购订单的真实采购执行与物流信息（购买途径、平台、外部采购订单号、快递公司、快递单号），
     * 并根据填写情况自动推进 exec_status：有快递单号->3(已发货)，有途径/外部单号->1(采购中)，否则->0(待采购)；
     * 若已部分入库(4)或已入库(2)则保持入库状态不被回退。
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public Integer updatePurchaseExec(Long id, Long organId, String purchaseChannel, String purchasePlatform,
                                      String externalOrderNo, String deliveryMethod,
                                      String expressCompany, String trackingNo,
                                      HttpServletRequest request) throws Exception {
        DepotHead po = getDepotHead(id);
        if (po == null) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_READ_FAIL_CODE, "采购订单不存在");
        }
        if (!BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(po.getSubType())) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "仅支持对采购订单登记采购与物流信息");
        }
        if (!BusinessConstants.BILLS_STATUS_AUDIT.equals(po.getStatus())) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "请先审核该采购订单后再登记采购与物流信息");
        }
        String ch = purchaseChannel == null ? "" : purchaseChannel.trim();
        String plat = purchasePlatform == null ? "" : purchasePlatform.trim();
        String extNo = externalOrderNo == null ? "" : externalOrderNo.trim();
        String dm = deliveryMethod == null ? "" : deliveryMethod.trim();
        if (!"SELF_DELIVERY".equals(dm)) {
            dm = "EXPRESS";
        }
        String expCo = "SELF_DELIVERY".equals(dm) ? "" : (expressCompany == null ? "" : expressCompany.trim());
        String track = "SELF_DELIVERY".equals(dm) ? "" : (trackingNo == null ? "" : trackingNo.trim());

        // 供应商直采：优先沿用各采购订单在物料中心/请购阶段快照的供应商，仅当显式传入 organId 时才覆盖
        if ("ECOMMERCE".equals(ch)) {
            if (StringUtil.isEmpty(plat)) {
                throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "电商平台采购必须选择采购平台");
            }
        }

        Integer curExec = po.getExecStatus() != null ? po.getExecStatus() : BusinessConstants.EXEC_STATUS_NONE;
        Integer nextExec = curExec;
        if (!BusinessConstants.EXEC_STATUS_DONE.equals(curExec) && !BusinessConstants.EXEC_STATUS_PARTIAL_IN.equals(curExec)) {
            if ("SELF_DELIVERY".equals(dm) || StringUtil.isNotEmpty(track)) {
                nextExec = BusinessConstants.EXEC_STATUS_SHIPPED;
            } else if (StringUtil.isNotEmpty(extNo) || StringUtil.isNotEmpty(ch)) {
                nextExec = BusinessConstants.EXEC_STATUS_PARTIAL;
            } else {
                nextExec = BusinessConstants.EXEC_STATUS_NONE;
            }
        }
        DepotHead upd = new DepotHead();
        upd.setId(po.getId());
        if ("SUPPLIER".equals(ch) && organId != null) {
            upd.setOrganId(organId);
        }
        upd.setPurchaseChannel(ch);
        upd.setPurchasePlatform(plat);
        upd.setExternalOrderNo(extNo);
        upd.setDeliveryMethod(dm);
        upd.setExpressCompany(expCo);
        upd.setTrackingNo(track);
        upd.setExecStatus(nextExec);
        depotHeadMapper.updateByPrimaryKeySelective(upd);

        // 同步更新关联未审核采购入库单的物流信息（及供应商直采时的供应商）；若尚未有待收货入库单且已发货（填了快递单号或选送货上门）且未全部入库，自动按剩余待收数量生成一条待收货入库单（ASN 到货预告）
        DepotHeadExample inEx = new DepotHeadExample();
        inEx.createCriteria()
                .andLinkNumberEqualTo(po.getNumber())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_IN)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_PURCHASE)
                .andStatusEqualTo(BusinessConstants.BILLS_STATUS_UN_AUDIT)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> existingPending = depotHeadMapper.selectByExample(inEx);
        boolean isShipped = "SELF_DELIVERY".equals(dm) || StringUtil.isNotEmpty(track);
        if (existingPending != null && !existingPending.isEmpty()) {
            DepotHead inUpd = new DepotHead();
            if ("SUPPLIER".equals(ch) && organId != null) {
                inUpd.setOrganId(organId);
            }
            inUpd.setDeliveryMethod(dm);
            inUpd.setExpressCompany(expCo);
            inUpd.setTrackingNo(track);
            depotHeadMapper.updateByExampleSelective(inUpd, inEx);
        } else if (isShipped && !BusinessConstants.EXEC_STATUS_DONE.equals(curExec)) {
            DepotHead refreshedPo = getDepotHead(po.getId());
            if (refreshedPo != null) {
                autoCreatePurchaseInFromOrder(refreshedPo);
            }
        }

        logService.insertLog("单据",
                "[登记采购/物流]" + po.getNumber() + " 途径:" + ch + " 配送:" + dm + " 外部单号:" + extNo + " 快递:" + track,
                request);
        return nextExec;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchUpdatePurchaseExec(String ids, Long organId, String purchaseChannel, String purchasePlatform,
                                       String externalOrderNo, String deliveryMethod,
                                       String expressCompany, String trackingNo,
                                       HttpServletRequest request) throws Exception {
        List<Long> idList = StringUtil.strToLongList(ids);
        if (idList == null || idList.isEmpty()) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "请先选择要登记的采购订单");
        }
        int updated = 0;
        for (Long id : idList) {
            updatePurchaseExec(id, organId, purchaseChannel, purchasePlatform, externalOrderNo,
                    deliveryMethod, expressCompany, trackingNo, request);
            updated++;
        }
        return updated;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchUpdateInTracking(String ids, String deliveryMethod, String expressCompany,
                                     String trackingNo, HttpServletRequest request) throws Exception {
        List<Long> idList = StringUtil.strToLongList(ids);
        if (idList == null || idList.isEmpty()) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "请先选择要登记物流的采购入库单");
        }
        String dm = "SELF_DELIVERY".equals(deliveryMethod) ? "SELF_DELIVERY" : "EXPRESS";
        String expCo = "SELF_DELIVERY".equals(dm) ? "" : (expressCompany == null ? "" : expressCompany.trim());
        String track = "SELF_DELIVERY".equals(dm) ? "" : (trackingNo == null ? "" : trackingNo.trim());
        int updated = 0;
        for (Long id : idList) {
            DepotHead dh = getDepotHead(id);
            if (dh == null || !BusinessConstants.DEPOTHEAD_TYPE_IN.equals(dh.getType())
                    || !BusinessConstants.SUB_TYPE_PURCHASE.equals(dh.getSubType())
                    || "1".equals(dh.getStatus())) {
                continue;
            }
            DepotHead upd = new DepotHead();
            upd.setId(id);
            upd.setDeliveryMethod(dm);
            upd.setExpressCompany(expCo);
            upd.setTrackingNo(track);
            depotHeadMapper.updateByPrimaryKeySelective(upd);
            updated++;
        }
        if (updated > 0) {
            logService.insertLog("单据",
                    "[批量登记入库物流] 共" + updated + "条 配送:" + dm + " 快递:" + expCo + " " + track,
                    request);
        }
        return updated;
    }

    public Map<Long,String> findMaterialsListMapByHeaderIdList(List<Long> idList)throws Exception {
        Map<Long,String> materialsListMap = new HashMap<>();
        if(idList.size()>0) {
            List<MaterialsListVo> list = depotHeadMapperEx.findMaterialsListMapByHeaderIdList(idList);
            for (MaterialsListVo materialsListVo : list) {
                String materialsList = materialsListVo.getMaterialsList();
                if(StringUtil.isNotEmpty(materialsList)) {
                    materialsList = materialsList.replace(",","，");
                }
                materialsListMap.put(materialsListVo.getHeaderId(), materialsList);
            }
        }
        return materialsListMap;
    }

    public Map<Long,BigDecimal> getMaterialCountListMapByHeaderIdList(List<Long> idList)throws Exception {
        Map<Long,BigDecimal> materialCountListMap = new HashMap<>();
        if(idList.size()>0) {
            List<MaterialCountVo> list = depotHeadMapperEx.getMaterialCountListByHeaderIdList(idList);
            for(MaterialCountVo materialCountVo : list){
                materialCountListMap.put(materialCountVo.getHeaderId(), materialCountVo.getMaterialCount());
            }
        }
        return materialCountListMap;
    }

    public List<DepotHeadVo4InDetail> findInOutDetail(String beginTime, String endTime, String type, String[] creatorArray,
                                                      String[] organArray, List<Long> categoryList, Boolean forceFlag, Boolean inOutManageFlag,
                                                      String materialParam, List<Long> depotList, Integer oId, String number,
                                                      Long creator, String remark, String column, String order, Integer offset, Integer rows) throws Exception{
        List<DepotHeadVo4InDetail> list = null;
        try{
            list =depotHeadMapperEx.findInOutDetail(beginTime, endTime, type, creatorArray, organArray, categoryList, forceFlag, inOutManageFlag,
                    materialParam, depotList, oId, number, creator, remark, column, order, offset, rows);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public int findInOutDetailCount(String beginTime, String endTime, String type, String[] creatorArray,
                                    String[] organArray, List<Long> categoryList, Boolean forceFlag, Boolean inOutManageFlag, String materialParam, List<Long> depotList, Integer oId, String number,
                                    Long creator, String remark) throws Exception{
        int result = 0;
        try{
            result =depotHeadMapperEx.findInOutDetailCount(beginTime, endTime, type, creatorArray, organArray, categoryList, forceFlag, inOutManageFlag,
                    materialParam, depotList, oId, number, creator, remark);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    public DepotHeadVo4InDetail findInOutDetailStatistic(String beginTime, String endTime, String type, String [] creatorArray,
                                                      String [] organArray, List<Long> categoryList, Boolean forceFlag, Boolean inOutManageFlag,
                                                      String materialParam, List<Long> depotList, Integer oId, String number,
                                                      Long creator, String remark) throws Exception{
        DepotHeadVo4InDetail item = new DepotHeadVo4InDetail();
        try{
            List<DepotHeadVo4InDetail> list =depotHeadMapperEx.findInOutDetailStatistic(beginTime, endTime, type, creatorArray, organArray, categoryList, forceFlag, inOutManageFlag,
                    materialParam, depotList, oId, number, creator, remark);
            if(list.size()>0) {
                item.setOperNumber(list.get(0).getOperNumber());
                item.setAllPrice(list.get(0).getAllPrice());
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return item;
    }

    public List<DepotHeadVo4InOutMCount> findInOutMaterialCount(String beginTime, String endTime, String type, List<Long> categoryList,
                                                                Boolean forceFlag, Boolean inOutManageFlag, String materialParam,
                                                                List<Long> depotList, Long organizationId, Integer oId, String column, String order,
                                                                Integer offset, Integer rows)throws Exception {
        List<DepotHeadVo4InOutMCount> list = null;
        try{
            String [] creatorArray = getCreatorArray();
            if(creatorArray == null && organizationId != null) {
                creatorArray = getCreatorArrayByOrg(organizationId);
            }
            String subType = "出库".equals(type)? "销售" : "";
            String [] organArray = getOrganArray(subType, "");
            list =depotHeadMapperEx.findInOutMaterialCount(beginTime, endTime, type, categoryList, forceFlag, inOutManageFlag, materialParam, depotList, oId,
                    creatorArray, organArray, column, order, offset, rows);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public int findInOutMaterialCountTotal(String beginTime, String endTime, String type, List<Long> categoryList,
                                           Boolean forceFlag, Boolean inOutManageFlag, String materialParam,
                                           List<Long> depotList, Long organizationId, Integer oId)throws Exception {
        int result = 0;
        try{
            String [] creatorArray = getCreatorArray();
            if(creatorArray == null && organizationId != null) {
                creatorArray = getCreatorArrayByOrg(organizationId);
            }
            String subType = "出库".equals(type)? "销售" : "";
            String [] organArray = getOrganArray(subType, "");
            result =depotHeadMapperEx.findInOutMaterialCountTotal(beginTime, endTime, type, categoryList, forceFlag, inOutManageFlag, materialParam, depotList, oId,
                    creatorArray, organArray);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    public DepotHeadVo4InOutMCount findInOutMaterialCountStatistic(String beginTime, String endTime, String type, List<Long> categoryList,
                                                                Boolean forceFlag, Boolean inOutManageFlag, String materialParam,
                                                                List<Long> depotList, Long organizationId, Integer oId) throws Exception {
        DepotHeadVo4InOutMCount item = new DepotHeadVo4InOutMCount();
        try{
            String [] creatorArray = getCreatorArray();
            if(creatorArray == null && organizationId != null) {
                creatorArray = getCreatorArrayByOrg(organizationId);
            }
            String subType = "出库".equals(type)? "销售" : "";
            String [] organArray = getOrganArray(subType, "");
            List<DepotHeadVo4InOutMCount> list = depotHeadMapperEx.findInOutMaterialCountStatistic(beginTime, endTime, type, categoryList,
                    forceFlag, inOutManageFlag, materialParam, depotList, oId, creatorArray, organArray);
            if(list.size()>0) {
                item.setNumSum(list.get(0).getNumSum());
                item.setPriceSum(list.get(0).getPriceSum());
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return item;
    }

    public List<DepotHeadVo4InDetail> findAllocationDetail(String beginTime, String endTime, String subType, String number,
                            String [] creatorArray, List<Long> categoryList, Boolean forceFlag, String materialParam, List<Long> depotList, List<Long> depotFList,
                            String remark, String column, String order, Integer offset, Integer rows) throws Exception{
        List<DepotHeadVo4InDetail> list = null;
        try{
            list =depotHeadMapperEx.findAllocationDetail(beginTime, endTime, subType, number, creatorArray, categoryList, forceFlag,
                    materialParam, depotList, depotFList, remark, column, order, offset, rows);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public int findAllocationDetailCount(String beginTime, String endTime, String subType, String number,
                            String [] creatorArray, List<Long> categoryList, Boolean forceFlag, String materialParam, List<Long> depotList,  List<Long> depotFList,
                            String remark) throws Exception{
        int result = 0;
        try{
            result =depotHeadMapperEx.findAllocationDetailCount(beginTime, endTime, subType, number, creatorArray, categoryList, forceFlag,
                    materialParam, depotList, depotFList, remark);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    public DepotHeadVo4InDetail findAllocationStatistic(String beginTime, String endTime, String subType, String number,
                                                        String [] creatorArray, List<Long> categoryList, Boolean forceFlag, String materialParam, List<Long> depotList, List<Long> depotFList,
                                                        String remark) throws Exception{
        DepotHeadVo4InDetail item = new DepotHeadVo4InDetail();
        try{
            List<DepotHeadVo4InDetail> list =depotHeadMapperEx.findAllocationStatistic(beginTime, endTime, subType, number, creatorArray, categoryList, forceFlag,
                    materialParam, depotList, depotFList, remark);
            if(list.size()>0) {
                item.setOperNumber(list.get(0).getOperNumber());
                item.setAllPrice(list.get(0).getAllPrice());
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return item;
    }

    public List<DepotHeadVo4StatementAccount> getStatementAccount(String beginTime, String endTime, Integer organId, String [] organArray,
                                                                  Integer hasDebt, String supplierType, String type, String subType, String typeBack,
                                                                  String subTypeBack, String billType, Integer offset, Integer rows) {
        List<DepotHeadVo4StatementAccount> list = null;
        try{
            list = depotHeadMapperEx.getStatementAccount(beginTime, endTime, organId, organArray, hasDebt, supplierType, type, subType,typeBack, subTypeBack, billType, offset, rows);
        } catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public int getStatementAccountCount(String beginTime, String endTime, Integer organId, String [] organArray,
                                        Integer hasDebt, String supplierType, String type, String subType, String typeBack, String subTypeBack, String billType) {
        int result = 0;
        try{
            result = depotHeadMapperEx.getStatementAccountCount(beginTime, endTime, organId, organArray, hasDebt, supplierType, type, subType,typeBack, subTypeBack, billType);
        } catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    public List<DepotHeadVo4StatementAccount> getStatementAccountTotalPay(String beginTime, String endTime, Integer organId, String [] organArray,
                                                                          Integer hasDebt, String supplierType, String type, String subType,
                                                                          String typeBack, String subTypeBack, String billType) {
        List<DepotHeadVo4StatementAccount> list = null;
        try{
            list = depotHeadMapperEx.getStatementAccountTotalPay(beginTime, endTime, organId, organArray, hasDebt, supplierType, type, subType,typeBack, subTypeBack, billType);
        } catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public int getNeedCount(String supplierType) throws Exception {
        String type = "";
        String subType = "";
        String typeBack = "";
        String subTypeBack = "";
        String billType = "";
        if (("供应商").equals(supplierType)) {
            type = "入库";
            subType = "采购";
            typeBack = "出库";
            subTypeBack = "采购退货";
            billType = "付款";
        } else if (("客户").equals(supplierType)) {
            type = "出库";
            subType = "销售";
            typeBack = "入库";
            subTypeBack = "销售退货";
            billType = "收款";
        }
        String beginTime = Tools.parseDayToTime(Tools.getYearBegin(), BusinessConstants.DAY_FIRST_TIME);
        String endTime = Tools.getCenternTime(new Date());
        String [] organArray = getOrganArray(subType, "");
        return getStatementAccountCount(beginTime, endTime, null, organArray,
                1, supplierType, type, subType,typeBack, subTypeBack, billType);
    }

    public List<DepotHeadVo4List> getDetailByNumber(String number, HttpServletRequest request)throws Exception {
        List<DepotHeadVo4List> resList = new ArrayList<>();
        try{
            Long userId = userService.getUserId(request);
            String priceLimit = userService.getRoleTypeByUserId(userId).getPriceLimit();
            Map<Long,String> personMap = personService.getPersonMap();
            Map<Long,String> accountMap = accountService.getAccountMap();
            List<DepotHeadVo4List> list = depotHeadMapperEx.getDetailByNumber(number);
            if (null != list) {
                List<Long> idList = new ArrayList<>();
                List<String> numberList = new ArrayList<>();
                for (DepotHeadVo4List dh : list) {
                    idList.add(dh.getId());
                    numberList.add(dh.getNumber());
                }
                //通过批量查询去构造map
                Map<String,Integer> billSizeMap = getBillSizeMapByLinkNumberList(numberList);
                Map<Long,String> materialsListMap = findMaterialsListMapByHeaderIdList(idList);
                Map<Long,BigDecimal> materialCountListMap = getMaterialCountListMapByHeaderIdList(idList);
                Map<Long,Map<String,Object>> depotInfoMap = new HashMap<>();
                if (!idList.isEmpty()) {
                    List<Map<String, Object>> depotInfoRows = depotHeadMapperEx.findDepotInfoListByHeaderIdList(idList);
                    if (depotInfoRows != null) {
                        for (Map<String, Object> row : depotInfoRows) {
                            if (row != null && row.get("headerId") != null) {
                                depotInfoMap.put(Long.valueOf(row.get("headerId").toString()), row);
                            }
                        }
                    }
                }
                DepotHeadVo4List dh = list.get(0);
                String billCategory = getBillCategory(dh.getSubType());
                if(accountMap!=null && StringUtil.isNotEmpty(dh.getAccountIdList()) && StringUtil.isNotEmpty(dh.getAccountMoneyList())) {
                    String accountStr = accountService.getAccountStrByIdAndMoney(accountMap, dh.getAccountIdList(), dh.getAccountMoneyList());
                    dh.setAccountName(accountStr);
                }
                if(dh.getAccountIdList() != null) {
                    String accountidlistStr = dh.getAccountIdList().replace("[", "").replace("]", "").replaceAll("\"", "");
                    dh.setAccountIdList(accountidlistStr);
                }
                if(dh.getAccountMoneyList() != null) {
                    String accountmoneylistStr = dh.getAccountMoneyList().replace("[", "").replace("]", "").replaceAll("\"", "");
                    dh.setAccountMoneyList(accountmoneylistStr);
                }
                if(dh.getChangeAmount() != null) {
                    dh.setChangeAmount(roleService.parseBillPriceByLimit(dh.getChangeAmount().abs(), billCategory, priceLimit, request));
                } else {
                    dh.setChangeAmount(BigDecimal.ZERO);
                }
                if(dh.getTotalPrice() != null) {
                    dh.setTotalPrice(roleService.parseBillPriceByLimit(dh.getTotalPrice().abs(), billCategory, priceLimit, request));
                }
                BigDecimal discountLastMoney = dh.getDiscountLastMoney()!=null?dh.getDiscountLastMoney():BigDecimal.ZERO;
                dh.setDiscountLastMoney(roleService.parseBillPriceByLimit(discountLastMoney, billCategory, priceLimit, request));
                BigDecimal backAmount = dh.getBackAmount()!=null?dh.getBackAmount():BigDecimal.ZERO;
                dh.setBackAmount(roleService.parseBillPriceByLimit(backAmount, billCategory, priceLimit, request));
                if(dh.getDeposit() == null) {
                    dh.setDeposit(BigDecimal.ZERO);
                } else {
                    dh.setDeposit(roleService.parseBillPriceByLimit(dh.getDeposit(), billCategory, priceLimit, request));
                }
                //欠款计算
                BigDecimal otherMoney = dh.getOtherMoney()!=null?dh.getOtherMoney():BigDecimal.ZERO;
                BigDecimal deposit = dh.getDeposit()!=null?dh.getDeposit():BigDecimal.ZERO;
                BigDecimal changeAmount = dh.getChangeAmount()!=null?dh.getChangeAmount():BigDecimal.ZERO;
                BigDecimal debt = discountLastMoney.add(otherMoney).subtract((deposit.add(changeAmount)));
                dh.setDebt(roleService.parseBillPriceByLimit(debt, billCategory, priceLimit, request));
                //是否有退款单
                if(billSizeMap!=null) {
                    Integer billListSize = billSizeMap.get(dh.getNumber());
                    dh.setHasBackFlag(billListSize!=null && billListSize>0);
                }
                if(StringUtil.isNotEmpty(dh.getSalesMan())) {
                    dh.setSalesManStr(personService.getPersonByMapAndIds(personMap,dh.getSalesMan()));
                }
                if(dh.getOperTime() != null) {
                    dh.setOperTimeStr(getCenternTime(dh.getOperTime()));
                }
                if(dh.getCreateTime() != null) {
                    dh.setCreateTimeStr(getCenternTime(dh.getCreateTime()));
                }
                if(dh.getUpdateTime() != null) {
                    dh.setUpdateTimeStr(getCenternTime(dh.getUpdateTime()));
                }
                if("采购".equals(dh.getSubType()) && StringUtil.isNotEmpty(dh.getLinkNumber())) {
                    DepotHead po = getDepotHead(dh.getLinkNumber());
                    if(po != null) {
                        if(StringUtil.isEmpty(dh.getLinkApply()) && StringUtil.isNotEmpty(po.getLinkApply())) {
                            dh.setLinkApply(po.getLinkApply());
                        }
                        if(StringUtil.isEmpty(dh.getTrackingNo()) && StringUtil.isNotEmpty(po.getTrackingNo())) {
                            dh.setTrackingNo(po.getTrackingNo());
                        }
                        if(StringUtil.isEmpty(dh.getExpressCompany()) && StringUtil.isNotEmpty(po.getExpressCompany())) {
                            dh.setExpressCompany(po.getExpressCompany());
                        }
                        if(StringUtil.isEmpty(dh.getDeliveryMethod()) && StringUtil.isNotEmpty(po.getDeliveryMethod())) {
                            dh.setDeliveryMethod(po.getDeliveryMethod());
                        }
                    }
                }
                //商品信息简述
                if(materialsListMap!=null) {
                    dh.setMaterialsList(materialsListMap.get(dh.getId()));
                }
                //商品总数量
                if(materialCountListMap!=null) {
                    dh.setMaterialCount(materialCountListMap.get(dh.getId()));
                }
                User creatorUser = userService.getUser(dh.getCreator());
                if(creatorUser!=null) {
                    dh.setCreatorName(creatorUser.getUsername());
                }
                resList.add(dh);
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return resList;
    }

    /**
     * 查询除当前单据之外的关联单据列表
     * @param linkNumber
     * @param number
     * @return
     * @throws Exception
     */
    public List<DepotHead> getListByLinkNumberExceptCurrent(String linkNumber, String number, String type)throws Exception {
        DepotHeadExample example = new DepotHeadExample();
        example.createCriteria().andLinkNumberEqualTo(linkNumber).andNumberNotEqualTo(number).andTypeEqualTo(type)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        return depotHeadMapper.selectByExample(example);
    }

    /**
     * 查询除当前单据之外的关联单据列表
     * @param linkApply
     * @param number
     * @return
     * @throws Exception
     */
    public List<DepotHead> getListByLinkApplyExceptCurrent(String linkApply, String number, String type)throws Exception {
        DepotHeadExample example = new DepotHeadExample();
        example.createCriteria().andLinkApplyEqualTo(linkApply).andNumberNotEqualTo(number).andTypeEqualTo(type)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        return depotHeadMapper.selectByExample(example);
    }

    /**
     * 根据原单号查询关联的单据列表(批量)
     * @param linkNumberList
     * @return
     * @throws Exception
     */
    public List<DepotHead> getBillListByLinkNumberList(List<String> linkNumberList)throws Exception {
        if(linkNumberList!=null && linkNumberList.size()>0) {
            DepotHeadExample example = new DepotHeadExample();
            example.createCriteria().andLinkNumberIn(linkNumberList).andSubTypeLike("退货").andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
            return depotHeadMapper.selectByExample(example);
        } else {
            return new ArrayList<>();
        }
    }

    /**
     * 根据原单号查询关联的单据列表
     * @param linkNumber
     * @return
     * @throws Exception
     */
    public List<DepotHead> getBillListByLinkNumber(String linkNumber)throws Exception {
        DepotHeadExample example = new DepotHeadExample();
        example.createCriteria().andLinkNumberEqualTo(linkNumber).andSubTypeLike("退货").andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        return depotHeadMapper.selectByExample(example);
    }

    /**
     * 新增单据主表及单据子表信息
     * @param beanJson
     * @param rows
     * @param request
     * @throws Exception
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public void addDepotHeadAndDetail(String beanJson, String rows,
                                      HttpServletRequest request) throws Exception {
        /**处理单据主表数据*/
        DepotHead depotHead = JSONObject.parseObject(beanJson, DepotHead.class);
        // 若前端隐藏单号未传 number，由服务端按单据类型自动生成唯一流水单号
        if (StringUtil.isEmpty(depotHead.getNumber())) {
            String autoPrefix = "DJ";
            String t = depotHead.getType();
            String st = depotHead.getSubType();
            if ("请购单".equals(st)) autoPrefix = "QGD";
            else if ("采购订单".equals(st)) autoPrefix = "CGDD";
            else if ("采购".equals(st) && "入库".equals(t)) autoPrefix = "CGRK";
            else if ("采购退货".equals(st)) autoPrefix = "CGTH";
            else if ("销售订单".equals(st)) autoPrefix = "XSDD";
            else if ("销售".equals(st) && "出库".equals(t)) autoPrefix = "XSCK";
            else if ("销售退货".equals(st)) autoPrefix = "XSTH";
            else if ("其它".equals(st) && "入库".equals(t)) autoPrefix = "QTRK";
            else if ("其它".equals(st) && "出库".equals(t)) autoPrefix = "QTCK";
            else if ("调拨".equals(st)) autoPrefix = "DBCK";
            else if ("组装单".equals(st)) autoPrefix = "ZZD";
            else if ("拆卸单".equals(st)) autoPrefix = "CXD";
            String genNo = autoPrefix + sequenceService.buildOnlyNumber();
            depotHead.setNumber(genNo);
            depotHead.setDefaultNumber(genNo);
        }
        //判断用户是否已经登录过，登录过不再处理
        User userInfo=userService.getCurrentUser();
        //校验单据类型与子类型白名单，防止类型错配（如 入库+组装单）
        validateBillTypeAndSubType(depotHead.getType(), depotHead.getSubType());
        //校验往来单位类型匹配
        validateOrganType(depotHead);
        //校验总金额上限
        if (depotHead.getTotalPrice() != null && depotHead.getTotalPrice().abs().compareTo(new BigDecimal("1000000000")) > 0) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "单据总金额超出合理上限！");
        }
        //销售订单收取订金时，同步写入 changeAmount，确保审核后计入账户余额与资金流水
        if (BusinessConstants.SUB_TYPE_SALES_ORDER.equals(depotHead.getSubType())
                && depotHead.getDeposit() != null && depotHead.getDeposit().compareTo(BigDecimal.ZERO) > 0
                && (depotHead.getChangeAmount() == null || depotHead.getChangeAmount().compareTo(BigDecimal.ZERO) == 0)) {
            depotHead.setChangeAmount(depotHead.getDeposit());
        }
        //通过短窗口内容指纹防并发重复提交（与 checkExistByRedis 均在失败回滚时清理，避免污染后续正常请求）
        String fpKey = checkDuplicateSubmitFingerprint(userInfo, depotHead, rows);
        String noKey = (userInfo != null && StringUtil.isNotEmpty(userInfo.getLoginName()))
                ? (userInfo.getLoginName() + "_" + depotHead.getNumber()) : null;
        try {
        //通过redis去校验重复
        checkExistByRedis(userInfo, depotHead);
        //校验单号是否重复
        if(checkIsBillNumberExist(0L, depotHead.getNumber())>0) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_BILL_NUMBER_EXIST_CODE,
                    String.format(ExceptionConstants.DEPOT_HEAD_BILL_NUMBER_EXIST_MSG));
        }
        //校验是否同时录入关联请购单号和关联订单号
        if(StringUtil.isNotEmpty(depotHead.getLinkNumber()) && StringUtil.isNotEmpty(depotHead.getLinkApply())) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_ITEM_EXIST_REPEAT_NO_FAILED_CODE,
                    String.format(ExceptionConstants.DEPOT_ITEM_EXIST_REPEAT_NO_FAILED_MSG));
        }
        String subType = depotHead.getSubType();
        //结算账户校验
        if("采购".equals(subType) || "采购退货".equals(subType) || "销售".equals(subType) || "销售退货".equals(subType)) {
            if (StringUtil.isEmpty(depotHead.getAccountIdList()) && depotHead.getAccountId() == null) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_ACCOUNT_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_ACCOUNT_FAILED_MSG));
            }
        }
        depotHead.setCreator(userInfo==null?null:userInfo.getId());
        Timestamp nowTs = new Timestamp(System.currentTimeMillis());
        depotHead.setCreateTime(nowTs);
        depotHead.setOperTime(nowTs);
        if(StringUtil.isEmpty(depotHead.getStatus())) {
            depotHead.setStatus(BusinessConstants.BILLS_STATUS_UN_AUDIT);
        }
        depotHead.setLastDeposit(BigDecimal.ZERO);
        depotHead.setPurchaseStatus(BusinessConstants.BILLS_STATUS_UN_AUDIT);
        depotHead.setPayType(depotHead.getPayType()==null?"现付":depotHead.getPayType());
        if(StringUtil.isNotEmpty(depotHead.getAccountIdList())){
            depotHead.setAccountIdList(depotHead.getAccountIdList().replace("[", "").replace("]", "").replaceAll("\"", ""));
        }
        if(StringUtil.isNotEmpty(depotHead.getAccountMoneyList())) {
            //校验多账户的结算金额
            String accountMoneyList = depotHead.getAccountMoneyList().replace("[", "").replace("]", "").replaceAll("\"", "");
            BigDecimal sum = StringUtil.getArrSum(accountMoneyList.split(","));
            BigDecimal manyAccountSum = sum.abs();
            if(manyAccountSum.compareTo(depotHead.getChangeAmount().abs())!=0) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_MANY_ACCOUNT_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_MANY_ACCOUNT_FAILED_MSG));
            }
            depotHead.setAccountMoneyList(accountMoneyList);
        }
        //销售出库关联销售订单时（兼容 V2 erp_sale_order 与 jsh_depot_head）：严格校验订单已审核且累计出库不超订单量
        if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType())
                && BusinessConstants.SUB_TYPE_SALES.equals(subType)
                && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            validateV2SaleOrderBeforeStockOut(depotHead.getLinkNumber(), rows, null);
            validateSalesOutAgainstOrder(depotHead, rows, null);
        }
        //采购入库关联采购订单时：严格校验采购订单已审核且累计收货不超订
        if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())
                && BusinessConstants.SUB_TYPE_PURCHASE.equals(subType)
                && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            validatePurchaseInAgainstOrder(depotHead, rows, null);
        }
        //销售退货关联销售出库单时：严格校验原出库单已审核且累计退货不超已出库数量
        if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())
                && BusinessConstants.SUB_TYPE_SALES_RETURN.equals(subType)
                && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            validateSalesReturnAgainstOut(depotHead, rows, null);
        }
        //校验累计扣除订金是否超出订单中的金额（兼容 jsh_depot_head 与 V2 erp_sale_order）
        if(depotHead.getDeposit()!=null && depotHead.getDeposit().compareTo(BigDecimal.ZERO) > 0 && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            BigDecimal finishDeposit = depotHeadMapperEx.getFinishDepositByNumberExceptCurrent(depotHead.getLinkNumber(), depotHead.getNumber());
            if (finishDeposit == null) finishDeposit = BigDecimal.ZERO;
            BigDecimal changeAmount = null;
            DepotHead linkHead = getDepotHead(depotHead.getLinkNumber());
            if (linkHead != null) {
                changeAmount = linkHead.getChangeAmount();
            } else {
                Map<String, Object> v2So = depotHeadMapperEx.findV2SaleOrderForLock(depotHead.getLinkNumber().trim());
                if (v2So != null && v2So.get("deposit") != null) {
                    changeAmount = new BigDecimal(v2So.get("deposit").toString());
                }
            }
            if(changeAmount!=null) {
                BigDecimal preDeposit = changeAmount.abs();
                if(depotHead.getDeposit().add(finishDeposit).compareTo(preDeposit)>0) {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_DEPOSIT_OVER_PRE_CODE,
                            String.format(ExceptionConstants.DEPOT_HEAD_DEPOSIT_OVER_PRE_MSG));
                }
            }
        }
        //校验附件的数量
        if(StringUtil.isNotEmpty(depotHead.getFileName())) {
            String[] fileArr = depotHead.getFileName().split(",");
            if(fileArr.length>4) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_FILE_NUM_LIMIT_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_FILE_NUM_LIMIT_MSG, 4));
            }
        }
        depotHeadMapper.insertSelective(depotHead);
        /**入库和出库处理预付款信息*/
        if(BusinessConstants.PAY_TYPE_PREPAID.equals(depotHead.getPayType())){
            if(depotHead.getOrganId()!=null) {
                BigDecimal currentAdvanceIn = supplierService.getSupplier(depotHead.getOrganId()).getAdvanceIn();
                if(currentAdvanceIn.compareTo(depotHead.getTotalPrice())>=0) {
                    //更新会员的预付款
                    supplierService.updateAdvanceIn(depotHead.getOrganId());
                } else {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_MEMBER_PAY_LACK_CODE,
                            String.format(ExceptionConstants.DEPOT_HEAD_MEMBER_PAY_LACK_MSG));
                }
            }
        }
        //根据单据编号查询单据id
        DepotHeadExample dhExample = new DepotHeadExample();
        dhExample.createCriteria().andNumberEqualTo(depotHead.getNumber()).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> list = depotHeadMapper.selectByExample(dhExample);
        if(list!=null) {
            Long headId = list.get(0).getId();
            /*入库和出库处理单据子表信息*/
            depotItemService.saveDetials(rows,headId, "add", null, request);
            /*更新最终欠款*/
            updateLastDebtByBillId(depotHead.getDebt(), headId);
            /*更新剩余订金*/
            updateLastDepositByNumber(depotHead.getLinkNumber());
            // 保存并审核时同步触发请购单转采购订单 / 采购订单转采购入库 / 采购入库推进上游采购订单
            if (BusinessConstants.BILLS_STATUS_AUDIT.equals(depotHead.getStatus())) {
                DepotHead savedHead = getDepotHead(headId);
                if (BusinessConstants.DEPOTHEAD_TYPE_OTHER.equals(depotHead.getType())) {
                    if (BusinessConstants.SUB_TYPE_PURCHASE_APPLY.equals(depotHead.getSubType())) {
                        autoCreatePurchaseOrderFromApply(savedHead);
                    } else if (BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(depotHead.getSubType())) {
                        autoCreatePurchaseInFromOrder(savedHead);
                    }
                } else if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())
                        && BusinessConstants.SUB_TYPE_PURCHASE.equals(depotHead.getSubType())) {
                    syncPurchaseOrderExecStatusOnStockIn(savedHead);
                } else if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType())
                        && BusinessConstants.SUB_TYPE_SALES.equals(depotHead.getSubType())) {
                    syncSaleOrderExecStatusOnStockOut(savedHead);
                }
            }
        }
        String statusStr = depotHead.getStatus().equals("1")?"[审核]":"";
        logService.insertLog("单据",
                new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_ADD).append(depotHead.getNumber()).append(statusStr).toString(),
                ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
        } catch (Exception ex) {
            boolean isRepeatErr = (ex instanceof BusinessRunTimeException)
                    && ((BusinessRunTimeException) ex).getCode() == ExceptionConstants.DEPOT_HEAD_SUBMIT_REPEAT_FAILED_CODE;
            if (!isRepeatErr) {
                if (StringUtil.isNotEmpty(fpKey)) {
                    redisService.deleteObject(fpKey);
                }
                if (StringUtil.isNotEmpty(noKey)) {
                    redisService.deleteObject(noKey);
                }
            }
            throw ex;
        }
    }

    /**
     * 更新单据主表及单据子表信息
     * @param beanJson
     * @param rows
     * @param request
     * @throws Exception
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public void updateDepotHeadAndDetail(String beanJson, String rows,HttpServletRequest request)throws Exception {
        /**更新单据主表信息*/
        DepotHead depotHead = JSONObject.parseObject(beanJson, DepotHead.class);
        //判断用户是否已经登录过，登录过不再处理
        User userInfo=userService.getCurrentUser();
        //校验单据类型与子类型白名单及往来单位类型
        validateBillTypeAndSubType(depotHead.getType(), depotHead.getSubType());
        validateOrganType(depotHead);
        if (depotHead.getTotalPrice() != null && depotHead.getTotalPrice().abs().compareTo(new BigDecimal("1000000000")) > 0) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "单据总金额超出合理上限！");
        }
        if (BusinessConstants.SUB_TYPE_SALES_ORDER.equals(depotHead.getSubType())
                && depotHead.getDeposit() != null && depotHead.getDeposit().compareTo(BigDecimal.ZERO) > 0
                && (depotHead.getChangeAmount() == null || depotHead.getChangeAmount().compareTo(BigDecimal.ZERO) == 0)) {
            depotHead.setChangeAmount(depotHead.getDeposit());
        }
        //通过redis去校验重复
        checkExistByRedis(userInfo, depotHead);
        //校验单号是否重复
        if(checkIsBillNumberExist(depotHead.getId(), depotHead.getNumber())>0) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_BILL_NUMBER_EXIST_CODE,
                    String.format(ExceptionConstants.DEPOT_HEAD_BILL_NUMBER_EXIST_MSG));
        }
        //校验是否同时录入关联请购单号和关联订单号
        if(StringUtil.isNotEmpty(depotHead.getLinkNumber()) && StringUtil.isNotEmpty(depotHead.getLinkApply())) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_ITEM_EXIST_REPEAT_NO_FAILED_CODE,
                    String.format(ExceptionConstants.DEPOT_ITEM_EXIST_REPEAT_NO_FAILED_MSG));
        }
        //校验单据状态，如果不是未审核则提示
        if(!"0".equals(getDepotHead(depotHead.getId()).getStatus())) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_BILL_CANNOT_EDIT_CODE,
                    String.format(ExceptionConstants.DEPOT_HEAD_BILL_CANNOT_EDIT_MSG));
        }
        //获取之前的关联单据信息
        DepotHead preDepotHead = getDepotHead(depotHead.getId());
        if (depotHead.getOperTime() == null && preDepotHead != null) {
            depotHead.setOperTime(preDepotHead.getOperTime() != null ? preDepotHead.getOperTime() : preDepotHead.getCreateTime());
        }
        //获取之前的会员id
        Long preOrganId = getDepotHead(depotHead.getId()).getOrganId();
        String subType = depotHead.getSubType();
        //结算账户校验
        if("采购".equals(subType) || "采购退货".equals(subType) || "销售".equals(subType) || "销售退货".equals(subType)) {
            if (StringUtil.isEmpty(depotHead.getAccountIdList()) && depotHead.getAccountId() == null) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_ACCOUNT_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_ACCOUNT_FAILED_MSG));
            }
        }
        if(StringUtil.isNotEmpty(depotHead.getAccountIdList())){
            depotHead.setAccountIdList(depotHead.getAccountIdList().replace("[", "").replace("]", "").replaceAll("\"", ""));
        }
        if(StringUtil.isNotEmpty(depotHead.getAccountMoneyList())) {
            //校验多账户的结算金额
            String accountMoneyList = depotHead.getAccountMoneyList().replace("[", "").replace("]", "").replaceAll("\"", "");
            BigDecimal sum = StringUtil.getArrSum(accountMoneyList.split(","));
            BigDecimal manyAccountSum = sum.abs();
            if(manyAccountSum.compareTo(depotHead.getChangeAmount().abs())!=0) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_MANY_ACCOUNT_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_MANY_ACCOUNT_FAILED_MSG));
            }
            depotHead.setAccountMoneyList(accountMoneyList);
        }
        //销售出库关联销售订单时（兼容 V2 erp_sale_order 与 jsh_depot_head）：严格校验订单已审核且累计出库不超订单量
        if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType())
                && BusinessConstants.SUB_TYPE_SALES.equals(subType)
                && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            validateV2SaleOrderBeforeStockOut(depotHead.getLinkNumber(), rows, depotHead.getId());
            validateSalesOutAgainstOrder(depotHead, rows, depotHead.getId());
        }
        //采购入库关联采购订单时：严格校验采购订单已审核且累计收货不超订
        if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())
                && BusinessConstants.SUB_TYPE_PURCHASE.equals(subType)
                && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            validatePurchaseInAgainstOrder(depotHead, rows, depotHead.getId());
        }
        //销售退货关联销售出库单时：严格校验原出库单已审核且累计退货不超已出库数量
        if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())
                && BusinessConstants.SUB_TYPE_SALES_RETURN.equals(subType)
                && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            validateSalesReturnAgainstOut(depotHead, rows, depotHead.getId());
        }
        //校验累计扣除订金是否超出订单中的金额（兼容 jsh_depot_head 与 V2 erp_sale_order）
        if(depotHead.getDeposit()!=null && depotHead.getDeposit().compareTo(BigDecimal.ZERO) > 0 && StringUtil.isNotEmpty(depotHead.getLinkNumber())) {
            BigDecimal finishDeposit = depotHeadMapperEx.getFinishDepositByNumberExceptCurrent(depotHead.getLinkNumber(), depotHead.getNumber());
            if (finishDeposit == null) finishDeposit = BigDecimal.ZERO;
            BigDecimal changeAmount = null;
            DepotHead linkHead = getDepotHead(depotHead.getLinkNumber());
            if (linkHead != null) {
                changeAmount = linkHead.getChangeAmount();
            } else {
                Map<String, Object> v2So = depotHeadMapperEx.findV2SaleOrderForLock(depotHead.getLinkNumber().trim());
                if (v2So != null && v2So.get("deposit") != null) {
                    changeAmount = new BigDecimal(v2So.get("deposit").toString());
                }
            }
            if(changeAmount!=null) {
                BigDecimal preDeposit = changeAmount.abs();
                if(depotHead.getDeposit().add(finishDeposit).compareTo(preDeposit)>0) {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_DEPOSIT_OVER_PRE_CODE,
                            String.format(ExceptionConstants.DEPOT_HEAD_DEPOSIT_OVER_PRE_MSG));
                }
            }
        }
        //校验附件的数量
        if(StringUtil.isNotEmpty(depotHead.getFileName())) {
            String[] fileArr = depotHead.getFileName().split(",");
            if(fileArr.length>4) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_FILE_NUM_LIMIT_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_FILE_NUM_LIMIT_MSG, 4));
            }
        }
        depotHeadMapper.updateByPrimaryKeySelective(depotHead);
        //如果存在多账户结算需要将原账户的id置空
        if(StringUtil.isNotEmpty(depotHead.getAccountIdList())) {
            depotHeadMapperEx.setAccountIdToNull(depotHead.getId());
        }
        /**入库和出库处理预付款信息*/
        if(BusinessConstants.PAY_TYPE_PREPAID.equals(depotHead.getPayType())){
            if(depotHead.getOrganId()!=null){
                BigDecimal currentAdvanceIn = supplierService.getSupplier(depotHead.getOrganId()).getAdvanceIn();
                if(currentAdvanceIn.compareTo(depotHead.getTotalPrice())>=0) {
                    //更新会员的预付款
                    supplierService.updateAdvanceIn(depotHead.getOrganId());
                    if(null != preOrganId && !preOrganId.equals(depotHead.getOrganId())) {
                        //更新之前会员的预付款
                        supplierService.updateAdvanceIn(preOrganId);
                    }
                } else {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_MEMBER_PAY_LACK_CODE,
                            String.format(ExceptionConstants.DEPOT_HEAD_MEMBER_PAY_LACK_MSG));
                }
            }
        }
        /*入库和出库处理单据子表信息*/
        depotItemService.saveDetials(rows,depotHead.getId(), "update", preDepotHead, request);
        /*更新最终欠款*/
        updateLastDebtByBillId(depotHead.getDebt(), depotHead.getId());
        /*更新剩余订金*/
        updateLastDepositByNumber(depotHead.getLinkNumber());
        // 保存并审核时同步触发请购单转采购订单 / 采购订单转采购入库 / 采购入库推进上游采购订单
        if (BusinessConstants.BILLS_STATUS_AUDIT.equals(depotHead.getStatus())) {
            DepotHead savedHead = getDepotHead(depotHead.getId());
            if (BusinessConstants.DEPOTHEAD_TYPE_OTHER.equals(depotHead.getType())) {
                if (BusinessConstants.SUB_TYPE_PURCHASE_APPLY.equals(depotHead.getSubType())) {
                    autoCreatePurchaseOrderFromApply(savedHead);
                } else if (BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(depotHead.getSubType())) {
                    autoCreatePurchaseInFromOrder(savedHead);
                }
            } else if (BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())
                    && BusinessConstants.SUB_TYPE_PURCHASE.equals(depotHead.getSubType())) {
                syncPurchaseOrderExecStatusOnStockIn(savedHead);
            } else if (BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(depotHead.getType())
                    && BusinessConstants.SUB_TYPE_SALES.equals(depotHead.getSubType())) {
                syncSaleOrderExecStatusOnStockOut(savedHead);
            }
        }
        String statusStr = depotHead.getStatus().equals("1")?"[审核]":"";
        logService.insertLog("单据",
                new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_EDIT).append(depotHead.getNumber()).append(statusStr).toString(),
                ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
    }

    /**
     * 通过redis去校验重复
     * @param userInfo
     * @param depotHead
     */
    private static final Object DUP_SUBMIT_LOCK = new Object();

    private String checkDuplicateSubmitFingerprint(User userInfo, DepotHead depotHead, String rows) {
        if (userInfo == null || StringUtil.isEmpty(userInfo.getLoginName())) {
            return null;
        }
        String raw = userInfo.getLoginName() + "|" + depotHead.getType() + "|" + depotHead.getSubType()
                + "|" + depotHead.getOrganId() + "|" + depotHead.getLinkNumber()
                + "|" + depotHead.getTotalPrice() + "|" + (rows == null ? "" : rows.trim());
        String fp = Integer.toHexString(raw.hashCode()) + "_" + raw.length();
        String key = "DUP_SUBMIT_FP_" + userInfo.getLoginName() + "_" + fp;
        synchronized (DUP_SUBMIT_LOCK) {
            String existed = redisService.getCacheObject(key);
            if (StringUtil.isNotEmpty(existed)) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_SUBMIT_REPEAT_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_HEAD_SUBMIT_REPEAT_FAILED_MSG));
            }
            redisService.storageKeyWithTime(key, "1", 2L);
        }
        return key;
    }

    private void validateBillTypeAndSubType(String type, String subType) {
        if (StringUtil.isEmpty(type) || StringUtil.isEmpty(subType)) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE, "单据类型与子类型不能为空！");
        }
        boolean valid = false;
        if ("入库".equals(type)) {
            valid = Arrays.asList("采购", "销售退货", "其它", "期初库存", "零售退货", "盘盈入库").contains(subType);
        } else if ("出库".equals(type)) {
            valid = Arrays.asList("销售", "采购退货", "其它", "零售", "盘亏出库", "领料").contains(subType);
        } else if ("其它".equals(type)) {
            valid = Arrays.asList("请购单", "采购订单", "销售订单", "调拨", "组装单", "拆卸单", "盘点").contains(subType);
        }
        if (!valid) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "不允许的单据类型组合：" + type + " / " + subType + "！");
        }
    }

    private void validateOrganType(DepotHead depotHead) throws Exception {
        if (depotHead == null || depotHead.getOrganId() == null) {
            return;
        }
        String st = depotHead.getSubType();
        Supplier organ = supplierService.getSupplier(depotHead.getOrganId());
        if (organ == null) {
            return;
        }
        if (("采购".equals(st) || "采购订单".equals(st) || "采购退货".equals(st))
                && !"供应商".equals(organ.getType())) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "采购类单据往来单位必须为供应商！");
        }
        if (("销售".equals(st) || "销售订单".equals(st) || "销售退货".equals(st))
                && !"客户".equals(organ.getType()) && !"会员".equals(organ.getType())) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "销售类单据往来单位必须为客户！");
        }
    }

    private Map<Long, BigDecimal> parseRowsQtyByMaterial(String rowsJson, Long headId) throws Exception {
        Map<Long, BigDecimal> map = new HashMap<>();
        if (StringUtil.isNotEmpty(rowsJson)) {
            JSONArray arr = JSONArray.parseArray(rowsJson);
            if (arr != null) {
                for (int i = 0; i < arr.size(); i++) {
                    JSONObject obj = arr.getJSONObject(i);
                    if (obj == null) continue;
                    Long mid = obj.getLong("materialId");
                    if (mid == null && StringUtil.isNotEmpty(obj.getString("barCode"))) {
                        MaterialExtendExample meEx = new MaterialExtendExample();
                        meEx.createCriteria().andBarCodeEqualTo(obj.getString("barCode")).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
                        List<MaterialExtend> exts = materialExtendMapper.selectByExample(meEx);
                        if (exts != null && !exts.isEmpty()) {
                            mid = exts.get(0).getMaterialId();
                        }
                    }
                    BigDecimal qty = obj.getBigDecimal("operNumber");
                    if (mid != null && qty != null) {
                        map.put(mid, map.getOrDefault(mid, BigDecimal.ZERO).add(qty));
                    }
                }
            }
        } else if (headId != null) {
            List<DepotItem> items = depotItemService.getListByHeaderId(headId);
            if (items != null) {
                for (DepotItem it : items) {
                    if (it.getMaterialId() != null && it.getOperNumber() != null) {
                        map.put(it.getMaterialId(), map.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                    }
                }
            }
        }
        return map;
    }

    private void validatePurchaseInAgainstOrder(DepotHead depotHead, String rowsJson, Long excludeHeadId) throws Exception {
        String linkNo = depotHead.getLinkNumber();
        if (StringUtil.isEmpty(linkNo)) {
            return;
        }
        DepotHead poHead = getDepotHead(linkNo.trim());
        if (poHead == null) {
            return;
        }
        if (!BusinessConstants.SUB_TYPE_PURCHASE_ORDER.equals(poHead.getSubType())) {
            return;
        }
        String poStatus = poHead.getStatus();
        if (!"1".equals(poStatus) && !"2".equals(poStatus) && !"3".equals(poStatus)) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "采购订单「" + linkNo + "」尚未审核通过，禁止收货入库！");
        }
        List<DepotItem> poItems = depotItemService.getListByHeaderId(poHead.getId());
        Map<Long, BigDecimal> orderedMap = new HashMap<>();
        if (poItems != null) {
            for (DepotItem it : poItems) {
                if (it.getMaterialId() != null && it.getOperNumber() != null) {
                    orderedMap.put(it.getMaterialId(), orderedMap.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                }
            }
        }
        DepotHeadExample ex = new DepotHeadExample();
        ex.createCriteria()
                .andLinkNumberEqualTo(linkNo.trim())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_IN)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_PURCHASE)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> existingIns = depotHeadMapper.selectByExample(ex);
        Map<Long, BigDecimal> receivedMap = new HashMap<>();
        if (existingIns != null) {
            for (DepotHead h : existingIns) {
                if (excludeHeadId != null && excludeHeadId.equals(h.getId())) continue;
                if ("4".equals(h.getStatus())) continue;
                List<DepotItem> items = depotItemService.getListByHeaderId(h.getId());
                if (items != null) {
                    for (DepotItem it : items) {
                        if (it.getMaterialId() != null && it.getOperNumber() != null) {
                            receivedMap.put(it.getMaterialId(), receivedMap.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                        }
                    }
                }
            }
        }
        Map<Long, BigDecimal> curMap = parseRowsQtyByMaterial(rowsJson, excludeHeadId);
        for (Map.Entry<Long, BigDecimal> entry : curMap.entrySet()) {
            Long mid = entry.getKey();
            BigDecimal curQty = entry.getValue();
            BigDecimal ordered = orderedMap.getOrDefault(mid, BigDecimal.ZERO);
            BigDecimal received = receivedMap.getOrDefault(mid, BigDecimal.ZERO);
            if (received.add(curQty).compareTo(ordered) > 0) {
                BigDecimal remain = ordered.subtract(received).max(BigDecimal.ZERO);
                throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                        "禁止超收：采购订单「" + linkNo + "」剩余待收 " + remain.stripTrailingZeros().toPlainString()
                                + "，本次提交 " + curQty.stripTrailingZeros().toPlainString() + "！");
            }
        }
    }

    private void validateSalesOutAgainstOrder(DepotHead depotHead, String rowsJson, Long excludeHeadId) throws Exception {
        String linkNo = depotHead.getLinkNumber();
        if (StringUtil.isEmpty(linkNo)) {
            return;
        }
        DepotHead soHead = getDepotHead(linkNo.trim());
        if (soHead == null) {
            return;
        }
        if (!BusinessConstants.SUB_TYPE_SALES_ORDER.equals(soHead.getSubType())) {
            return;
        }
        String soStatus = soHead.getStatus();
        if (!"1".equals(soStatus) && !"2".equals(soStatus) && !"3".equals(soStatus)) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "销售订单「" + linkNo + "」尚未审核通过，禁止销售出库！");
        }
        List<DepotItem> soItems = depotItemService.getListByHeaderId(soHead.getId());
        Map<Long, BigDecimal> orderedMap = new HashMap<>();
        if (soItems != null) {
            for (DepotItem it : soItems) {
                if (it.getMaterialId() != null && it.getOperNumber() != null) {
                    orderedMap.put(it.getMaterialId(), orderedMap.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                }
            }
        }
        DepotHeadExample ex = new DepotHeadExample();
        ex.createCriteria()
                .andLinkNumberEqualTo(linkNo.trim())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_OUT)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_SALES)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> existingOuts = depotHeadMapper.selectByExample(ex);
        Map<Long, BigDecimal> shippedMap = new HashMap<>();
        if (existingOuts != null) {
            for (DepotHead h : existingOuts) {
                if (excludeHeadId != null && excludeHeadId.equals(h.getId())) continue;
                if ("4".equals(h.getStatus())) continue;
                List<DepotItem> items = depotItemService.getListByHeaderId(h.getId());
                if (items != null) {
                    for (DepotItem it : items) {
                        if (it.getMaterialId() != null && it.getOperNumber() != null) {
                            shippedMap.put(it.getMaterialId(), shippedMap.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                        }
                    }
                }
            }
        }
        Map<Long, BigDecimal> curMap = parseRowsQtyByMaterial(rowsJson, excludeHeadId);
        for (Map.Entry<Long, BigDecimal> entry : curMap.entrySet()) {
            Long mid = entry.getKey();
            BigDecimal curQty = entry.getValue();
            BigDecimal ordered = orderedMap.getOrDefault(mid, BigDecimal.ZERO);
            BigDecimal shipped = shippedMap.getOrDefault(mid, BigDecimal.ZERO);
            if (shipped.add(curQty).compareTo(ordered) > 0) {
                BigDecimal remain = ordered.subtract(shipped).max(BigDecimal.ZERO);
                throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                        "禁止超发：销售订单「" + linkNo + "」剩余待出库 " + remain.stripTrailingZeros().toPlainString()
                                + "，本次提交 " + curQty.stripTrailingZeros().toPlainString() + "！");
            }
        }
    }

    private void validateSalesReturnAgainstOut(DepotHead depotHead, String rowsJson, Long excludeHeadId) throws Exception {
        String linkNo = depotHead.getLinkNumber();
        if (StringUtil.isEmpty(linkNo)) {
            return;
        }
        DepotHead outHead = getDepotHead(linkNo.trim());
        if (outHead == null) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "关联的原销售出库单「" + linkNo + "」不存在！");
        }
        if (!BusinessConstants.DEPOTHEAD_TYPE_OUT.equals(outHead.getType())
                || !BusinessConstants.SUB_TYPE_SALES.equals(outHead.getSubType())) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "销售退货关联的单据「" + linkNo + "」不是有效的销售出库单！");
        }
        String outStatus = outHead.getStatus();
        if (!"1".equals(outStatus) && !"2".equals(outStatus) && !"3".equals(outStatus)) {
            throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                    "原销售出库单「" + linkNo + "」尚未审核出库，禁止退货！");
        }
        List<DepotItem> outItems = depotItemService.getListByHeaderId(outHead.getId());
        Map<Long, BigDecimal> soldMap = new HashMap<>();
        if (outItems != null) {
            for (DepotItem it : outItems) {
                if (it.getMaterialId() != null && it.getOperNumber() != null) {
                    soldMap.put(it.getMaterialId(), soldMap.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                }
            }
        }
        DepotHeadExample ex = new DepotHeadExample();
        ex.createCriteria()
                .andLinkNumberEqualTo(linkNo.trim())
                .andTypeEqualTo(BusinessConstants.DEPOTHEAD_TYPE_IN)
                .andSubTypeEqualTo(BusinessConstants.SUB_TYPE_SALES_RETURN)
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<DepotHead> existingRets = depotHeadMapper.selectByExample(ex);
        Map<Long, BigDecimal> returnedMap = new HashMap<>();
        if (existingRets != null) {
            for (DepotHead h : existingRets) {
                if (excludeHeadId != null && excludeHeadId.equals(h.getId())) continue;
                if ("4".equals(h.getStatus())) continue;
                List<DepotItem> items = depotItemService.getListByHeaderId(h.getId());
                if (items != null) {
                    for (DepotItem it : items) {
                        if (it.getMaterialId() != null && it.getOperNumber() != null) {
                            returnedMap.put(it.getMaterialId(), returnedMap.getOrDefault(it.getMaterialId(), BigDecimal.ZERO).add(it.getOperNumber()));
                        }
                    }
                }
            }
        }
        Map<Long, BigDecimal> curMap = parseRowsQtyByMaterial(rowsJson, excludeHeadId);
        for (Map.Entry<Long, BigDecimal> entry : curMap.entrySet()) {
            Long mid = entry.getKey();
            BigDecimal curQty = entry.getValue();
            BigDecimal sold = soldMap.getOrDefault(mid, BigDecimal.ZERO);
            BigDecimal returned = returnedMap.getOrDefault(mid, BigDecimal.ZERO);
            if (returned.add(curQty).compareTo(sold) > 0) {
                BigDecimal remain = sold.subtract(returned).max(BigDecimal.ZERO);
                throw new BusinessRunTimeException(ExceptionConstants.DATA_WRITE_FAIL_CODE,
                        "禁止超退：原销售出库单「" + linkNo + "」可退余量 " + remain.stripTrailingZeros().toPlainString()
                                + "，本次退货 " + curQty.stripTrailingZeros().toPlainString() + "！");
            }
        }
    }

    private void checkExistByRedis(User userInfo, DepotHead depotHead) {
        String keyNo = userInfo.getLoginName() + "_" + depotHead.getNumber();
        String keyValue = redisService.getCacheObject(keyNo);
        if(StringUtil.isNotEmpty(keyValue)) {
            throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_SUBMIT_REPEAT_FAILED_CODE,
                    String.format(ExceptionConstants.DEPOT_HEAD_SUBMIT_REPEAT_FAILED_MSG));
        } else {
            redisService.storageKeyWithTime(keyNo, depotHead.getNumber(), 2L);
        }
    }

    /**
     * 更新最终欠款
     * @param billId
     * @return
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public void updateLastDebtByBillId(BigDecimal debt, Long billId) throws Exception {
        BigDecimal financialBillPrice = accountHeadService.getFinancialBillPriceByBillId(billId);
        if(debt!=null && financialBillPrice!=null) {
            DepotHead dh = new DepotHead();
            dh.setId(billId);
            dh.setLastDebt(debt.subtract(financialBillPrice));
            depotHeadMapper.updateByPrimaryKeySelective(dh);
        }
    }

    /**
     * 更新剩余订金
     * @param linkNumber
     * @return
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public void updateLastDepositByNumber(String linkNumber) throws Exception {
        if(StringUtil.isNotEmpty(linkNumber)) {
            DepotHead originalBill = getDepotHead(linkNumber);
            //订单中的原订金
            BigDecimal originalDeposit = originalBill.getChangeAmount()!=null?originalBill.getChangeAmount().abs():BigDecimal.ZERO;
            BigDecimal allDeposit = depotHeadMapperEx.getAllDepositByLinkNumber(linkNumber);
            if(allDeposit != null) {
                DepotHead dh = new DepotHead();
                dh.setId(originalBill.getId());
                dh.setLastDeposit(originalDeposit.subtract(allDeposit));
                depotHeadMapper.updateByPrimaryKeySelective(dh);
            }
        }
    }

    public Map<String, Object> getBuyAndSaleStatistics(String today, String monthFirstDay, String yesterdayBegin, String yesterdayEnd,
                                                       String yearBegin, String yearEnd, HttpServletRequest request) throws Exception {
        Long userId = userService.getUserId(request);
        String priceLimit = userService.getRoleTypeByUserId(userId).getPriceLimit();
        Boolean forceFlag = systemConfigService.getForceApprovalFlag();
        String[] creatorArray = getCreatorArray();
        List<InOutPriceVo> inOutPriceVoList = depotHeadMapperEx.getBuyAndSaleStatisticsList(yearBegin, yearEnd, creatorArray, forceFlag);

        String[] periods = {"today", "month", "yesterday", "year"};
        String[] types = {"Buy", "BuyBack", "Sale", "SaleBack", "RetailSale", "RetailSaleBack"};

        Map<String, BigDecimal> statistics = new HashMap<>();

        // 初始化 statistics Map
        for (String period : periods) {
            for (String type : types) {
                statistics.put(period + type, BigDecimal.ZERO);
            }
        }

        Date todayDate = Tools.strToDate(today);
        Date monthFirstDate = Tools.strToDate(monthFirstDay);
        Date yesterdayStartDate = Tools.strToDate(yesterdayBegin);
        Date yesterdayEndDate = Tools.strToDate(yesterdayEnd);
        Date yearStartDate = Tools.strToDate(yearBegin);
        Date yearEndDate = Tools.strToDate(yearEnd);

        for (InOutPriceVo item : inOutPriceVoList) {
            Date operTime = item.getOperTime();
            BigDecimal discountLastMoney = item.getDiscountLastMoney();
            BigDecimal totalPriceAbs = item.getTotalPrice().abs();

            if (isWithinRange(operTime, todayDate, Tools.strToDate(getNow3()))) {
                updateStatistics(statistics, item, "today", discountLastMoney, totalPriceAbs);
            }

            if (isWithinRange(operTime, monthFirstDate, Tools.strToDate(getNow3()))) {
                updateStatistics(statistics, item, "month", discountLastMoney, totalPriceAbs);
            }

            if (isWithinRange(operTime, yesterdayStartDate, yesterdayEndDate)) {
                updateStatistics(statistics, item, "yesterday", discountLastMoney, totalPriceAbs);
            }

            if (isWithinRange(operTime, yearStartDate, yearEndDate)) {
                updateStatistics(statistics, item, "year", discountLastMoney, totalPriceAbs);
            }
        }

        Map<String, Object> result = new HashMap<>();
        for (String period : periods) {
            result.put(period + "Buy", roleService.parseHomePriceByLimit(statistics.get(period + "Buy").subtract(statistics.get(period + "BuyBack")), "buy", priceLimit, "***", request));
            result.put(period + "Sale", roleService.parseHomePriceByLimit(statistics.get(period + "Sale").subtract(statistics.get(period + "SaleBack")), "sale", priceLimit, "***", request));
            result.put(period + "RetailSale", roleService.parseHomePriceByLimit(statistics.get(period + "RetailSale").subtract(statistics.get(period + "RetailSaleBack")), "retail", priceLimit, "***", request));
        }

        return result;
    }

    private boolean isWithinRange(Date operTime, Date startDate, Date endDate) {
        return operTime.compareTo(startDate) >= 0 && operTime.compareTo(endDate) <= 0;
    }

    private void updateStatistics(Map<String, BigDecimal> statistics, InOutPriceVo item, String period, BigDecimal discountLastMoney, BigDecimal totalPriceAbs) {
        switch (item.getType()) {
            case "入库":
                switch (item.getSubType()) {
                    case "采购":
                        statistics.put(period + "Buy", statistics.get(period + "Buy").add(discountLastMoney));
                        break;
                    case "销售退货":
                        statistics.put(period + "SaleBack", statistics.get(period + "SaleBack").add(discountLastMoney));
                        break;
                    case "零售退货":
                        statistics.put(period + "RetailSaleBack", statistics.get(period + "RetailSaleBack").add(totalPriceAbs));
                        break;
                }
                break;
            case "出库":
                switch (item.getSubType()) {
                    case "采购退货":
                        statistics.put(period + "BuyBack", statistics.get(period + "BuyBack").add(discountLastMoney));
                        break;
                    case "销售":
                        statistics.put(period + "Sale", statistics.get(period + "Sale").add(discountLastMoney));
                        break;
                    case "零售":
                        statistics.put(period + "RetailSale", statistics.get(period + "RetailSale").add(totalPriceAbs));
                        break;
                }
                break;
        }
    }


    public DepotHead getDepotHead(String number)throws Exception {
        DepotHead depotHead = new DepotHead();
        try{
            DepotHeadExample example = new DepotHeadExample();
            example.createCriteria().andNumberEqualTo(number).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
            List<DepotHead> list = depotHeadMapper.selectByExample(example);
            if(null!=list && list.size()>0) {
                depotHead = list.get(0);
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return depotHead;
    }

    public List<DepotHeadVo4List> debtList(Long organId, String materialParam, String number, String beginTime, String endTime,
                                           String status, Integer offset, Integer rows) {
        List<DepotHeadVo4List> resList = new ArrayList<>();
        try{
            String depotIds = depotService.findDepotStrByCurrentUser();
            String [] depotArray=depotIds.split(",");
            String [] creatorArray = getCreatorArray();
            beginTime = Tools.parseDayToTime(beginTime,BusinessConstants.DAY_FIRST_TIME);
            endTime = Tools.parseDayToTime(endTime,BusinessConstants.DAY_LAST_TIME);
            List<DepotHeadVo4List> list=depotHeadMapperEx.debtList(organId, creatorArray, status, number,
                    beginTime, endTime, materialParam, depotArray, offset, rows);
            if (null != list) {
                resList = parseDebtBillList(list);
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return resList;
    }

    public int debtListCount(Long organId, String materialParam, String number, String beginTime, String endTime,
                             String status) {
        int total = 0;
        try {
            String depotIds = depotService.findDepotStrByCurrentUser();
            String[] depotArray = depotIds.split(",");
            String[] creatorArray = getCreatorArray();
            beginTime = Tools.parseDayToTime(beginTime, BusinessConstants.DAY_FIRST_TIME);
            endTime = Tools.parseDayToTime(endTime, BusinessConstants.DAY_LAST_TIME);
            total = depotHeadMapperEx.debtListCount(organId, creatorArray, status, number,
                    beginTime, endTime, materialParam, depotArray);
        } catch(Exception e){
            JshException.readFail(logger, e);
        }
        return total;
    }

    public void debtExport(Long organId, String materialParam, String number, String type, String subType,
                           String beginTime, String endTime, String status, String mpList,
                           HttpServletRequest request, HttpServletResponse response) {
        try {
            Long userId = userService.getUserId(request);
            String priceLimit = userService.getRoleTypeByUserId(userId).getPriceLimit();
            String billCategory = getBillCategory(subType);
            String depotIds = depotService.findDepotStrByCurrentUser();
            String[] depotArray = depotIds.split(",");
            String[] creatorArray = getCreatorArray();
            status = StringUtil.isNotEmpty(status) ? status : null;
            beginTime = Tools.parseDayToTime(beginTime, BusinessConstants.DAY_FIRST_TIME);
            endTime = Tools.parseDayToTime(endTime, BusinessConstants.DAY_LAST_TIME);
            List<DepotHeadVo4List> dhList = new ArrayList<>();
            List<DepotHeadVo4List> list = depotHeadMapperEx.debtList(organId, creatorArray, status, number,
                    beginTime, endTime, materialParam, depotArray, null, null);
            if (null != list) {
                dhList = parseDebtBillList(list);
            }
            //生成Excel文件
            String fileName = "单据信息";
            File file = new File(fileExportTmp + fileName);
            WritableWorkbook wtwb = Workbook.createWorkbook(file);
            String oneTip = "";
            String sheetOneStr = "";
            if("采购".equals(subType)) {
                oneTip = "供应商对账列表";
                sheetOneStr = "供应商,单据编号,关联单据,商品信息,单据日期,操作员,单据金额,本单欠款,已付欠款,待付欠款,备注";
            } else if("出库".equals(type) && "销售".equals(subType)) {
                oneTip = "客户对账列表";
                sheetOneStr = "客户,单据编号,关联单据,商品信息,单据日期,操作员,单据金额,本单欠款,已收欠款,待收欠款,备注";
            }
            if(StringUtil.isNotEmpty(beginTime) && StringUtil.isNotEmpty(endTime)) {
                oneTip = oneTip + "（" + beginTime + "至" + endTime + "）";
            }
            List<String> sheetOneList = StringUtil.strToStringList(sheetOneStr);
            String[] sheetOneArr = StringUtil.listToStringArray(sheetOneList);
            List<Long> idList = new ArrayList<>();
            List<String[]> billList = new ArrayList<>();
            Map<Long, BillListCacheVo> billListCacheVoMap = new HashMap<>();
            for (DepotHeadVo4List dh : dhList) {
                idList.add(dh.getId());
                BillListCacheVo billListCacheVo = new BillListCacheVo();
                billListCacheVo.setNumber(dh.getNumber());
                billListCacheVo.setOrganName(dh.getOrganName());
                billListCacheVo.setOperTimeStr(getCenternTime(dh.getOperTime()));
                billListCacheVoMap.put(dh.getId(), billListCacheVo);
                String[] objs = new String[sheetOneArr.length];
                objs[0] = dh.getOrganName();
                objs[1] = dh.getNumber();
                objs[2] = dh.getLinkNumber();
                objs[3] = dh.getMaterialsList();
                objs[4] = dh.getOperTimeStr();
                objs[5] = dh.getUserName();
                BigDecimal discountLastMoney = dh.getDiscountLastMoney() == null ? BigDecimal.ZERO : dh.getDiscountLastMoney();
                BigDecimal otherMoney = dh.getOtherMoney() == null ? BigDecimal.ZERO : dh.getOtherMoney();
                BigDecimal deposit = dh.getDeposit() == null ? BigDecimal.ZERO : dh.getDeposit();
                objs[6] = parseDecimalToStr(discountLastMoney.add(otherMoney).subtract(deposit), 2);
                objs[7] = parseDecimalToStr(dh.getNeedDebt(), 2);
                objs[8] = parseDecimalToStr(dh.getFinishDebt(), 2);
                objs[9] = parseDecimalToStr(dh.getDebt(), 2);
                objs[10] = dh.getRemark();
                billList.add(objs);
            }
            ExcelUtils.exportObjectsManySheet(wtwb, oneTip, sheetOneArr, "单据列表", 0, billList);
            //导出明细数据
            if(idList.size()>0) {
                List<DepotItemVo4WithInfoEx> dataList = depotItemMapperEx.getBillDetailListByIds(idList);
                String twoTip = "";
                String sheetTwoStr = "";
                if ("采购".equals(subType)) {
                    twoTip = "供应商单据明细";
                    sheetTwoStr = "供应商,单据编号,单据日期,仓库名称,条码,名称,规格,型号,颜色,品牌,制造商," + mpList + ",单位,序列号,批号,有效期,多属性,数量,单价,金额,税率(%),税额,价税合计,重量,备注";
                } else if ("销售".equals(subType)) {
                    twoTip = "客户单据明细";
                    sheetTwoStr = "客户,单据编号,单据日期,仓库名称,条码,名称,规格,型号,颜色,品牌,制造商," + mpList + ",单位,序列号,批号,有效期,多属性,数量,单价,金额,税率(%),税额,价税合计,重量,备注";
                }
                if (StringUtil.isNotEmpty(beginTime) && StringUtil.isNotEmpty(endTime)) {
                    twoTip = twoTip + "（" + beginTime + "至" + endTime + "）";
                }
                List<String> sheetTwoList = StringUtil.strToStringList(sheetTwoStr);
                String[] sheetTwoArr = StringUtil.listToStringArray(sheetTwoList);
                List<String[]> billDetail = new ArrayList<>();
                for (DepotItemVo4WithInfoEx diEx : dataList) {
                    String[] objs = new String[sheetTwoArr.length];
                    BillListCacheVo billListCacheVo = billListCacheVoMap.get(diEx.getHeaderId());
                    objs[0] = billListCacheVo != null ? billListCacheVo.getOrganName() : "";
                    objs[1] = billListCacheVo != null ? billListCacheVo.getNumber() : "";
                    objs[2] = billListCacheVo != null ? billListCacheVo.getOperTimeStr() : "";
                    objs[3] = diEx.getDepotId() == null ? "" : diEx.getDepotName();
                    objs[4] = diEx.getBarCode();
                    objs[5] = diEx.getMName();
                    objs[6] = diEx.getMStandard();
                    objs[7] = diEx.getMModel();
                    objs[8] = diEx.getMColor();
                    objs[9] = diEx.getBrand();
                    objs[10] = diEx.getMMfrs();
                    objs[11] = diEx.getMOtherField1();
                    objs[12] = diEx.getMOtherField2();
                    objs[13] = diEx.getMOtherField3();
                    objs[14] = diEx.getMaterialUnit();
                    objs[15] = diEx.getSnList();
                    objs[16] = diEx.getBatchNumber();
                    objs[17] = Tools.parseDateToStr(diEx.getExpirationDate());
                    objs[18] = diEx.getSku();
                    objs[19] = parseDecimalToStr(diEx.getOperNumber(), 2);
                    objs[20] = parseDecimalToStr(roleService.parseBillPriceByLimit(diEx.getUnitPrice(), billCategory, priceLimit, request), 2);
                    objs[21] = parseDecimalToStr(roleService.parseBillPriceByLimit(diEx.getAllPrice(), billCategory, priceLimit, request), 2);
                    objs[22] = parseDecimalToStr(roleService.parseBillPriceByLimit(diEx.getTaxRate(), billCategory, priceLimit, request), 2);
                    objs[23] = parseDecimalToStr(roleService.parseBillPriceByLimit(diEx.getTaxMoney(), billCategory, priceLimit, request), 2);
                    objs[24] = parseDecimalToStr(roleService.parseBillPriceByLimit(diEx.getTaxLastMoney(), billCategory, priceLimit, request), 2);
                    BigDecimal allWeight = diEx.getBasicNumber() == null || diEx.getWeight() == null ? BigDecimal.ZERO : diEx.getBasicNumber().multiply(diEx.getWeight());
                    objs[25] = parseDecimalToStr(allWeight, 2);
                    objs[26] = diEx.getRemark();
                    billDetail.add(objs);
                }
                ExcelUtils.exportObjectsManySheet(wtwb, twoTip, sheetTwoArr, "单据明细", 1, billDetail);
            }
            wtwb.write();
            wtwb.close();
            ExcelUtils.downloadExcel(file, file.getName(), response);
        } catch(Exception e){
            JshException.readFail(logger, e);
        }
    }

    public List<DepotHeadVo4List> parseDebtBillList(List<DepotHeadVo4List> list) throws Exception {
        List<Long> idList = new ArrayList<>();
        List<DepotHeadVo4List> dhList = new ArrayList<>();
        for (DepotHeadVo4List dh : list) {
            idList.add(dh.getId());
        }
        //通过批量查询去构造map
        Map<Long,String> materialsListMap = findMaterialsListMapByHeaderIdList(idList);
        for (DepotHeadVo4List dh : list) {
            if(dh.getChangeAmount() != null) {
                dh.setChangeAmount(dh.getChangeAmount().abs());
            }
            if(dh.getTotalPrice() != null) {
                dh.setTotalPrice(dh.getTotalPrice().abs());
            }
            if(dh.getDeposit() == null) {
                dh.setDeposit(BigDecimal.ZERO);
            }
            if(dh.getOperTime() != null) {
                dh.setOperTimeStr(getCenternTime(dh.getOperTime()));
            }
            BigDecimal discountLastMoney = dh.getDiscountLastMoney()!=null?dh.getDiscountLastMoney():BigDecimal.ZERO;
            BigDecimal otherMoney = dh.getOtherMoney()!=null?dh.getOtherMoney():BigDecimal.ZERO;
            BigDecimal deposit = dh.getDeposit()!=null?dh.getDeposit():BigDecimal.ZERO;
            BigDecimal changeAmount = dh.getChangeAmount()!=null?dh.getChangeAmount().abs():BigDecimal.ZERO;
            //本单欠款(如果退货则为负数)
            dh.setNeedDebt(discountLastMoney.add(otherMoney).subtract(deposit.add(changeAmount)));
            if(BusinessConstants.SUB_TYPE_PURCHASE_RETURN.equals(dh.getSubType()) || BusinessConstants.SUB_TYPE_SALES_RETURN.equals(dh.getSubType())) {
                dh.setNeedDebt(BigDecimal.ZERO.subtract(dh.getNeedDebt()));
            }
            BigDecimal needDebt = dh.getNeedDebt()!=null?dh.getNeedDebt():BigDecimal.ZERO;
            BigDecimal finishDebt = accountItemService.getEachAmountByBillId(dh.getId());
            finishDebt = finishDebt!=null?finishDebt:BigDecimal.ZERO;
            //已收欠款
            dh.setFinishDebt(finishDebt);
            //待收欠款
            dh.setDebt(needDebt.subtract(finishDebt));
            //商品信息简述
            if(materialsListMap!=null) {
                dh.setMaterialsList(materialsListMap.get(dh.getId()));
            }
            dhList.add(dh);
        }
        return dhList;
    }

    public String getBillCategory(String subType) {
        if ("零售".equals(subType) || "零售退货".equals(subType)) {
            return "retail";
        } else if ("销售订单".equals(subType) || "销售".equals(subType) || "销售退货".equals(subType)) {
            return "sale";
        } else {
            return "buy";
        }
    }

    /**
     * 格式化金额样式
     * @param decimal
     * @param num
     * @return
     */
    private String parseDecimalToStr(BigDecimal decimal, Integer num) {
        return decimal == null ? "" : decimal.setScale(num, BigDecimal.ROUND_HALF_UP).toString();
    }

    private String parseStatusToStr(String status, String type) {
        if(StringUtil.isNotEmpty(status)) {
            if("purchase".equals(type)) {
                switch (status) {
                    case "2":
                        return "完成采购";
                    case "3":
                        return "部分采购";
                }
            } else if("sale".equals(type)) {
                switch (status) {
                    case "2":
                        return "完成销售";
                    case "3":
                        return "部分销售";
                }
            }
            switch (status) {
                case "0":
                    return "未审核";
                case "1":
                    return "已审核";
                case "9":
                    return "审核中";
            }
        }
        return "";
    }

    public List<DepotHeadVo4List> waitBillList(String number, String materialParam, String type, String subType,
                                               String beginTime, String endTime, String status, int offset, int rows) {
        List<DepotHeadVo4List> resList = new ArrayList<>();
        try{
            String [] depotArray = getDepotArray("其它");
            //给仓管可以看全部的单据（此时可以通过分配仓库去控制权限）
            String [] creatorArray = null;
            String [] subTypeArray = StringUtil.isNotEmpty(subType) ? subType.split(",") : null;
            String [] statusArray = StringUtil.isNotEmpty(status) ? status.split(",") : null;
            Map<Long,String> accountMap = accountService.getAccountMap();
            beginTime = Tools.parseDayToTime(beginTime,BusinessConstants.DAY_FIRST_TIME);
            endTime = Tools.parseDayToTime(endTime,BusinessConstants.DAY_LAST_TIME);
            List<DepotHeadVo4List> list = depotHeadMapperEx.waitBillList(type, subTypeArray, creatorArray, statusArray, number, beginTime, endTime,
                    materialParam, depotArray, offset, rows);
            if (null != list) {
                List<Long> idList = new ArrayList<>();
                for (DepotHeadVo4List dh : list) {
                    idList.add(dh.getId());
                }
                //通过批量查询去构造map
                Map<Long,String> materialsListMap = findMaterialsListMapByHeaderIdList(idList);
                Map<Long,BigDecimal> materialCountListMap = getMaterialCountListMapByHeaderIdList(idList);
                Map<Long,Map<String,Object>> depotInfoMap = new HashMap<>();
                if (!idList.isEmpty()) {
                    List<Map<String, Object>> depotInfoRows = depotHeadMapperEx.findDepotInfoListByHeaderIdList(idList);
                    if (depotInfoRows != null) {
                        for (Map<String, Object> row : depotInfoRows) {
                            if (row != null && row.get("headerId") != null) {
                                depotInfoMap.put(Long.valueOf(row.get("headerId").toString()), row);
                            }
                        }
                    }
                }
                for (DepotHeadVo4List dh : list) {
                    if(accountMap!=null && StringUtil.isNotEmpty(dh.getAccountIdList()) && StringUtil.isNotEmpty(dh.getAccountMoneyList())) {
                        String accountStr = accountService.getAccountStrByIdAndMoney(accountMap, dh.getAccountIdList(), dh.getAccountMoneyList());
                        dh.setAccountName(accountStr);
                    }
                    if(dh.getOperTime() != null) {
                        dh.setOperTimeStr(getCenternTime(dh.getOperTime()));
                    }
                    if(dh.getCreateTime() != null) {
                        dh.setCreateTimeStr(getCenternTime(dh.getCreateTime()));
                    }
                    if(dh.getUpdateTime() != null) {
                        dh.setUpdateTimeStr(getCenternTime(dh.getUpdateTime()));
                    }
                    //商品信息简述
                    if(materialsListMap!=null) {
                        dh.setMaterialsList(materialsListMap.get(dh.getId()));
                    }
                    //商品总数量
                    if(materialCountListMap!=null) {
                        dh.setMaterialCount(materialCountListMap.get(dh.getId()));
                    }
                    //若采购入库单本身未存 linkApply，从上游采购订单带出关联请购单号
                    if (StringUtil.isEmpty(dh.getLinkApply()) && StringUtil.isNotEmpty(dh.getPoLinkApply())) {
                        dh.setLinkApply(dh.getPoLinkApply());
                    }
                    //仓库信息
                    Map<String, Object> dInfo = depotInfoMap.get(dh.getId());
                    if (dInfo != null) {
                        if (dInfo.get("depotId") != null) {
                            dh.setDepotId(Long.valueOf(dInfo.get("depotId").toString()));
                        }
                        if (dInfo.get("depotName") != null) {
                            dh.setDepotName(dInfo.get("depotName").toString());
                        }
                        if (dInfo.get("shelfPositions") != null) {
                            dh.setShelfPositions(dInfo.get("shelfPositions").toString());
                        }
                    }
                    resList.add(dh);
                }
            }
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return resList;
    }

    public Long waitBillCount(String number, String materialParam, String type, String subType,
                             String beginTime, String endTime, String status) {
        Long result=null;
        try{
            String [] depotArray = getDepotArray("其它");
            //给仓管可以看全部的单据（此时可以通过分配仓库去控制权限）
            String [] creatorArray = null;
            String [] subTypeArray = StringUtil.isNotEmpty(subType) ? subType.split(",") : null;
            String [] statusArray = StringUtil.isNotEmpty(status) ? status.split(",") : null;
            beginTime = Tools.parseDayToTime(beginTime,BusinessConstants.DAY_FIRST_TIME);
            endTime = Tools.parseDayToTime(endTime,BusinessConstants.DAY_LAST_TIME);
            result=depotHeadMapperEx.waitBillCount(type, subTypeArray, creatorArray, statusArray, number, beginTime, endTime,
                    materialParam, depotArray);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public void batchAddDepotHeadAndDetail(String ids, HttpServletRequest request) throws Exception {
        List<DepotHead> dhList = getDepotHeadListByIds(ids);
        StringBuilder sb = new StringBuilder();
        User userInfo=userService.getCurrentUser();
        for(DepotHead depotHead : dhList) {
            String prefixNo = BusinessConstants.DEPOTHEAD_TYPE_IN.equals(depotHead.getType())?"QTRK":"QTCK";
            //关联单据单号
            String oldNumber = depotHead.getNumber();
            //校验单据最新状态不能进行批量操作
            if("0".equals(depotHead.getStatus()) || "2".equals(depotHead.getStatus()) || "9".equals(depotHead.getStatus())) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_ITEM_EXIST_NEW_STATUS_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_ITEM_EXIST_NEW_STATUS_FAILED_MSG, oldNumber, depotHead.getType()));
            }
            //校验是否是部分入库或者部分出库
            if("3".equals(depotHead.getStatus())) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_ITEM_EXIST_PARTIALLY_STATUS_FAILED_CODE,
                        String.format(ExceptionConstants.DEPOT_ITEM_EXIST_PARTIALLY_STATUS_FAILED_MSG, oldNumber, depotHead.getType()));
            }
            depotHead.setLinkNumber(oldNumber);
            //给单号重新赋值
            String number = prefixNo + sequenceService.buildOnlyNumber();
            depotHead.setNumber(number);
            depotHead.setDefaultNumber(number);
            depotHead.setOperTime(new Date());
            depotHead.setSubType(BusinessConstants.SUB_TYPE_OTHER);
            depotHead.setChangeAmount(BigDecimal.ZERO);
            depotHead.setTotalPrice(BigDecimal.ZERO);
            depotHead.setDiscountLastMoney(BigDecimal.ZERO);
            depotHead.setCreator(userInfo==null?null:userInfo.getId());
            depotHead.setAccountId(null);
            depotHead.setAccountIdList(null);
            depotHead.setAccountMoneyList(null);
            depotHead.setFileName(null);
            depotHead.setSalesMan(null);
            depotHead.setStatus("0");
            depotHead.setTenantId(null);
            //查询明细
            List<DepotItemVo4WithInfoEx> itemList = depotItemService.getDetailList(depotHead.getId());
            depotHead.setId(null);
            JSONArray rowArr = new JSONArray();
            for(DepotItemVo4WithInfoEx item: itemList) {
                if("1".equals(item.getEnableSerialNumber())) {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_ITEM_EXIST_SERIAL_NUMBER_FAILED_CODE,
                            String.format(ExceptionConstants.DEPOT_ITEM_EXIST_SERIAL_NUMBER_FAILED_MSG, oldNumber));
                }
                if("1".equals(item.getEnableBatchNumber())) {
                    throw new BusinessRunTimeException(ExceptionConstants.DEPOT_ITEM_EXIST_BATCH_NUMBER_FAILED_CODE,
                            String.format(ExceptionConstants.DEPOT_ITEM_EXIST_BATCH_NUMBER_FAILED_MSG, oldNumber));
                }
                item.setUnitPrice(BigDecimal.ZERO);
                item.setAllPrice(BigDecimal.ZERO);
                item.setLinkId(item.getId());
                item.setTenantId(null);
                String itemStr = JSONObject.toJSONString(item);
                JSONObject itemObj = JSONObject.parseObject(itemStr);
                itemObj.put("unit", itemObj.getString("materialUnit"));
                rowArr.add(itemObj.toJSONString());
            }
            String rows = rowArr.toJSONString();
            //新增其它入库单或其它出库单
            sb.append("[").append(depotHead.getNumber()).append("]");
            depotHeadMapper.insertSelective(depotHead);
            //根据单据编号查询单据id
            DepotHeadExample dhExample = new DepotHeadExample();
            dhExample.createCriteria().andNumberEqualTo(depotHead.getNumber()).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
            List<DepotHead> list = depotHeadMapper.selectByExample(dhExample);
            if(list!=null) {
                Long headId = list.get(0).getId();
                /**入库和出库处理单据子表信息*/
                depotItemService.saveDetials(rows, headId, "add", null, request);
            }
        }
        logService.insertLog("单据",
                new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_BATCH_ADD).append(sb).toString(),
                ((ServletRequestAttributes) RequestContextHolder.getRequestAttributes()).getRequest());
    }

    /**
     * 快捷编辑单据
     * @param id 单据id
     * @param remark 备注内容
     * @param request 请求对象
     */
    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public void quickEditDepotHead(Long id, String remark, HttpServletRequest request) throws Exception {
        try {
            // 查询单据获取编号
            DepotHead oldDepotHead = depotHeadMapper.selectByPrimaryKey(id);
            if (oldDepotHead == null) {
                throw new BusinessRunTimeException(ExceptionConstants.DEPOT_HEAD_EDIT_FAILED_CODE,
                        ExceptionConstants.DEPOT_HEAD_EDIT_FAILED_MSG);
            }
            DepotHead depotHead = new DepotHead();
            depotHead.setId(id);
            depotHead.setRemark(remark);
            depotHeadMapper.updateByPrimaryKeySelective(depotHead);
            // 记录日志，使用单据编号
            String oldRemark = StringUtil.isNotEmpty(oldDepotHead.getRemark())? "，原备注为:"+oldDepotHead.getRemark():"";
            logService.insertLog("单据",
                    new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_EDIT).append("备注，单据编号:")
                            .append(oldDepotHead.getNumber()).append(oldRemark).toString(),
                    request);
        } catch (Exception e) {
            JshException.writeFail(logger, e);
        }
    }
}
