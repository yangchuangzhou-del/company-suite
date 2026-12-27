package com.jsh.erp.service;

import com.alibaba.fastjson.JSONArray;
import com.alibaba.fastjson.JSONObject;
import com.jsh.erp.constants.BusinessConstants;
import com.jsh.erp.constants.ExceptionConstants;
import com.jsh.erp.datasource.entities.Material;
import com.jsh.erp.datasource.entities.MaterialAttribute;
import com.jsh.erp.datasource.entities.MaterialAttributeExample;
import com.jsh.erp.datasource.entities.MaterialExample;
import com.jsh.erp.datasource.mappers.MaterialAttributeMapper;
import com.jsh.erp.datasource.mappers.MaterialAttributeMapperEx;
import com.jsh.erp.datasource.mappers.MaterialMapper;
import com.jsh.erp.exception.BusinessRunTimeException;
import com.jsh.erp.exception.JshException;
import com.jsh.erp.utils.PageUtils;
import com.jsh.erp.utils.StringUtil;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import javax.annotation.Resource;
import javax.servlet.http.HttpServletRequest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

@Service
public class MaterialAttributeService {
    private Logger logger = LoggerFactory.getLogger(MaterialAttributeService.class);

    @Resource
    private LogService logService;

    @Resource
    private MaterialAttributeMapper materialAttributeMapper;

    @Resource
    private MaterialAttributeMapperEx materialAttributeMapperEx;

    @Resource
    private MaterialMapper materialMapper;

    public MaterialAttribute getMaterialAttribute(long id)throws Exception {
        MaterialAttribute result=null;
        try{
            result=materialAttributeMapper.selectByPrimaryKey(id);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return result;
    }

    public List<MaterialAttribute> getMaterialAttribute() throws Exception{
        MaterialAttributeExample example = new MaterialAttributeExample();
        example.createCriteria().andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        example.setOrderByClause("id desc");
        List<MaterialAttribute> list=null;
        try{
            list=materialAttributeMapper.selectByExample(example);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    public List<MaterialAttribute> select(String attributeName, String attributeValue) throws Exception{
        List<MaterialAttribute> list = new ArrayList<>();
        try{
            PageUtils.startPage();
            list = materialAttributeMapperEx.selectByConditionMaterialAttribute(attributeName, attributeValue);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int insertMaterialAttribute(JSONObject obj, HttpServletRequest request)throws Exception {
        MaterialAttribute m = JSONObject.parseObject(obj.toJSONString(), MaterialAttribute.class);
        try{
            materialAttributeMapper.insertSelective(m);
            logService.insertLog("商品属性",
                    new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_ADD).append(m.getAttributeName()).toString(), request);
            return 1;
        }
        catch (BusinessRunTimeException ex) {
            throw new BusinessRunTimeException(ex.getCode(), ex.getMessage());
        }
        catch(Exception e){
            JshException.writeFail(logger, e);
            return 0;
        }
    }

    private List<Material> findActiveMaterialsWithAttribute() {
        MaterialExample example = new MaterialExample();
        example.createCriteria()
                .andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED)
                .andAttributeIsNotNull();
        return materialMapper.selectByExample(example);
    }

    private List<String> findMaterialNamesUsingAttribute(Long attrId) {
        List<String> names = new ArrayList<>();
        if (attrId == null) {
            return names;
        }
        String target = String.valueOf(attrId);
        List<Material> materials = findActiveMaterialsWithAttribute();
        if (materials == null) {
            return names;
        }
        for (Material m : materials) {
            if (StringUtil.isEmpty(m.getAttribute())) {
                continue;
            }
            try {
                JSONObject attrObj = JSONObject.parseObject(m.getAttribute());
                if (attrObj == null) {
                    continue;
                }
                JSONArray manySku = attrObj.getJSONArray("manySku");
                if (manySku != null) {
                    for (int i = 0; i < manySku.size(); i++) {
                        if (target.equals(String.valueOf(manySku.get(i)))) {
                            names.add(StringUtil.isNotEmpty(m.getName()) ? m.getName() : ("商品ID=" + m.getId()));
                            break;
                        }
                    }
                }
            } catch (Exception ignore) {
            }
        }
        return names;
    }

    private String findMaterialUsingRemovedValue(Long attrId, Set<String> removedValues) {
        if (attrId == null || removedValues == null || removedValues.isEmpty()) {
            return null;
        }
        String target = String.valueOf(attrId);
        String[] slotKeys = new String[]{"skuOne", "skuTwo", "skuThree"};
        List<Material> materials = findActiveMaterialsWithAttribute();
        if (materials == null) {
            return null;
        }
        for (Material m : materials) {
            if (StringUtil.isEmpty(m.getAttribute())) {
                continue;
            }
            try {
                JSONObject attrObj = JSONObject.parseObject(m.getAttribute());
                if (attrObj == null) {
                    continue;
                }
                JSONArray manySku = attrObj.getJSONArray("manySku");
                if (manySku == null) {
                    continue;
                }
                int slotIdx = -1;
                for (int i = 0; i < manySku.size() && i < slotKeys.length; i++) {
                    if (target.equals(String.valueOf(manySku.get(i)))) {
                        slotIdx = i;
                        break;
                    }
                }
                if (slotIdx >= 0) {
                    JSONArray selectedVals = attrObj.getJSONArray(slotKeys[slotIdx]);
                    if (selectedVals != null) {
                        for (int j = 0; j < selectedVals.size(); j++) {
                            String v = String.valueOf(selectedVals.get(j));
                            if (removedValues.contains(v)) {
                                String mName = StringUtil.isNotEmpty(m.getName()) ? m.getName() : ("商品ID=" + m.getId());
                                return "属性值【" + v + "】已被商品【" + mName + "】使用，禁止移除！（您可以新增属性值，但不能删除已被引用的值）";
                            }
                        }
                    }
                }
            } catch (Exception ignore) {
            }
        }
        return null;
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int updateMaterialAttribute(JSONObject obj, HttpServletRequest request) throws Exception{
        MaterialAttribute materialAttribute = JSONObject.parseObject(obj.toJSONString(), MaterialAttribute.class);
        if (materialAttribute.getId() != null && materialAttribute.getAttributeValue() != null) {
            MaterialAttribute existing = materialAttributeMapper.selectByPrimaryKey(materialAttribute.getId());
            if (existing != null && StringUtil.isNotEmpty(existing.getAttributeValue())) {
                Set<String> oldVals = new LinkedHashSet<>(Arrays.asList(existing.getAttributeValue().split("\\|")));
                Set<String> newVals = new LinkedHashSet<>(Arrays.asList(materialAttribute.getAttributeValue().split("\\|")));
                oldVals.removeAll(newVals);
                oldVals.remove("");
                if (!oldVals.isEmpty()) {
                    String errMsg = findMaterialUsingRemovedValue(materialAttribute.getId(), oldVals);
                    if (errMsg != null) {
                        throw new BusinessRunTimeException(ExceptionConstants.MATERIAL_PROPERTY_EDIT_FAILED_CODE, errMsg);
                    }
                }
            }
        }
        try{
            materialAttributeMapper.updateByPrimaryKeySelective(materialAttribute);
            logService.insertLog("商品属性",
                    new StringBuffer(BusinessConstants.LOG_OPERATION_TYPE_EDIT).append(materialAttribute.getAttributeName()).toString(), request);
            return 1;
        }catch (BusinessRunTimeException ex) {
            throw ex;
        }catch(Exception e){
            JshException.writeFail(logger, e);
            return 0;
        }
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public JSONArray appendAttributeValue(Long id, String rawValue, HttpServletRequest request) throws Exception {
        if (id == null) {
            throw new BusinessRunTimeException(ExceptionConstants.MATERIAL_PROPERTY_EDIT_FAILED_CODE, "属性ID不能为空");
        }
        String newVal = rawValue == null ? "" : rawValue.trim();
        if (StringUtil.isEmpty(newVal)) {
            throw new BusinessRunTimeException(ExceptionConstants.MATERIAL_PROPERTY_EDIT_FAILED_CODE, "属性值不能为空");
        }
        if (newVal.contains("|")) {
            throw new BusinessRunTimeException(ExceptionConstants.MATERIAL_PROPERTY_EDIT_FAILED_CODE, "单个属性值不能包含竖线 |");
        }
        MaterialAttribute existing = getInfoById(id);
        if (existing == null) {
            throw new BusinessRunTimeException(ExceptionConstants.MATERIAL_PROPERTY_EDIT_FAILED_CODE, "属性不存在或已删除");
        }
        Set<String> vals = new LinkedHashSet<>();
        if (StringUtil.isNotEmpty(existing.getAttributeValue())) {
            for (String s : existing.getAttributeValue().split("\\|")) {
                if (StringUtil.isNotEmpty(s.trim())) {
                    vals.add(s.trim());
                }
            }
        }
        vals.add(newVal);
        MaterialAttribute upd = new MaterialAttribute();
        upd.setId(id);
        upd.setAttributeValue(String.join("|", vals));
        materialAttributeMapper.updateByPrimaryKeySelective(upd);
        logService.insertLog("商品属性", "快速追加属性值：" + existing.getAttributeName() + "=" + newVal, request);
        return getValueArrById(id);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int deleteMaterialAttribute(Long id, HttpServletRequest request)throws Exception {
        return batchDeleteMaterialAttributeByIds(id.toString());
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchDeleteMaterialAttribute(String ids, HttpServletRequest request)throws Exception {
        return batchDeleteMaterialAttributeByIds(ids);
    }

    @Transactional(value = "transactionManager", rollbackFor = Exception.class)
    public int batchDeleteMaterialAttributeByIds(String ids) throws Exception{
        String [] idArray=ids.split(",");
        for (String idStr : idArray) {
            if (StringUtil.isEmpty(idStr)) {
                continue;
            }
            Long attrId;
            try {
                attrId = Long.parseLong(idStr.trim());
            } catch (NumberFormatException ignore) {
                continue;
            }
            List<String> usedBy = findMaterialNamesUsingAttribute(attrId);
            if (!usedBy.isEmpty()) {
                MaterialAttribute ma = materialAttributeMapper.selectByPrimaryKey(attrId);
                String attrName = (ma != null && StringUtil.isNotEmpty(ma.getAttributeName())) ? ma.getAttributeName() : ("ID=" + attrId);
                List<String> preview = usedBy.size() > 3 ? usedBy.subList(0, 3) : usedBy;
                String suffix = usedBy.size() > 3 ? (" 等 " + usedBy.size() + " 个商品") : ("（共 " + usedBy.size() + " 个商品）");
                throw new BusinessRunTimeException(
                        ExceptionConstants.MATERIAL_PROPERTY_DELETE_FAILED_CODE,
                        "属性【" + attrName + "】已被商品【" + String.join("、", preview) + "】" + suffix + "使用，禁止删除！"
                );
            }
        }
        try{
            return materialAttributeMapperEx.batchDeleteMaterialAttributeByIds(idArray);
        }catch(Exception e){
            JshException.writeFail(logger, e);
            return 0;
        }
    }

    public int checkIsNameExist(Long id, String name)throws Exception {
        MaterialAttributeExample example = new MaterialAttributeExample();
        example.createCriteria().andIdNotEqualTo(id).andAttributeNameEqualTo(name).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<MaterialAttribute> list =null;
        try{
            list = materialAttributeMapper.selectByExample(example);
        }catch(Exception e){
            JshException.readFail(logger, e);
        }
        return list==null?0:list.size();
    }

    public JSONArray getValueArrById(Long id) {
        JSONArray valueArr = new JSONArray();
        MaterialAttribute ma = getInfoById(id);
        if(ma!=null) {
            String value = ma.getAttributeValue();
            if(StringUtil.isNotEmpty(value)){
                String[] arr = value.split("\\|");
                for(String v: arr) {
                    JSONObject item = new JSONObject();
                    item.put("value",v);
                    item.put("name",v);
                    valueArr.add(item);
                }
            }
        }
        return valueArr;
    }

    public MaterialAttribute getInfoById(Long id) {
        MaterialAttributeExample example = new MaterialAttributeExample();
        example.createCriteria().andIdEqualTo(id).andDeleteFlagNotEqualTo(BusinessConstants.DELETE_FLAG_DELETED);
        List<MaterialAttribute> list = materialAttributeMapper.selectByExample(example);
        if(list!=null && list.size()>0) {
            return list.get(0);
        } else {
            return null;
        }
    }
}
