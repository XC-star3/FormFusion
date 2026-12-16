# 接口与单位

原生工具集合随版本变化。查询 capabilities 的 detail=true，在 full 模式用 native.schema 读取准确定义。可用时通过 api_search.search 的 searchPattern 查方法签名。原生 CRUD 与 Bridge 使用不同的引用格式。
Fusion API 内部长度 cm、面积 cm²、体积 cm³、角度 rad，转换到 mm、mm²、mm³ 分别乘 10、100、1000。Bridge 的 internal_value 保留 Fusion 内部值，测量结果字段含实际单位。原生后端返回原始格式，先查其说明。
